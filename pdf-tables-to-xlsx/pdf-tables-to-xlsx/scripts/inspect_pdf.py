#!/usr/bin/env python3
"""Step 1: Inspect all pages of a PDF (text vs scan, native DPI, /Rotate) and render 4x4 contact sheets."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import fitz
from PIL import Image, ImageDraw


def inspect_pdf(pdf_path: Path, out_dir: Path, cols: int = 4, rows: int = 4, skip_sheets: bool = False) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    sheets_dir = out_dir / "contact_sheets"
    if not skip_sheets:
        sheets_dir.mkdir(parents=True, exist_ok=True)

    doc = fitz.open(str(pdf_path))
    n = len(doc)
    pages_meta: list[dict] = []

    for idx, page in enumerate(doc):
        rect = page.rect
        w_pt, h_pt = round(float(rect.width), 1), round(float(rect.height), 1)
        txt = page.get_text("text").strip()
        imgs = page.get_images(full=False)

        est_dpi = 0
        max_px = [0, 0]
        if imgs:
            max_w = max(int(im[2]) for im in imgs)
            max_h = max(int(im[3]) for im in imgs)
            max_px = [max_w, max_h]
            est_dpi = int(round(max(max_w / max(w_pt / 72.0, 1.0), max_h / max(h_pt / 72.0, 1.0))))

        prelim_mode = "digital" if (len(txt) >= 80 and len(imgs) == 0) else "vision"
        pages_meta.append(
            {
                "page": idx + 1,
                "width_pt": w_pt,
                "height_pt": h_pt,
                "orientation": "L" if w_pt > h_pt * 1.05 else "P",
                "pdf_rotate": int(page.rotation),
                "text_chars": len(txt),
                "image_count": len(imgs),
                "max_img_px": max_px,
                "est_dpi": est_dpi,
                "prelim_mode": prelim_mode,
                "text_sample": txt[:120].replace("\n", " "),
            }
        )

    sheet_paths: list[str] = []
    if not skip_sheets:
        cell_w, cell_h = 460, 520
        per_sheet = cols * rows
        for s in range(0, n, per_sheet):
            sheet = Image.new("RGB", (cols * cell_w, rows * cell_h), (240, 240, 240))
            draw = ImageDraw.Draw(sheet)
            for offset in range(per_sheet):
                pidx = s + offset
                if pidx >= n:
                    break
                r, c = divmod(offset, cols)
                x0, y0 = c * cell_w, r * cell_h
                page = doc[pidx]
                scale = min((cell_w - 16) / max(page.rect.width, 1.0), (cell_h - 36) / max(page.rect.height, 1.0))
                pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
                im = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                ox = x0 + (cell_w - pix.width) // 2
                oy = y0 + 28 + (cell_h - 32 - pix.height) // 2
                sheet.paste(im, (ox, oy))
                draw.rectangle([x0, y0, x0 + cell_w - 1, y0 + 26], fill=(30, 50, 90))
                pm = pages_meta[pidx]
                label = f"P{pm['page']:03d} ({pm['orientation']}, rot={pm['pdf_rotate']}, dpi={pm['est_dpi']}, txt={pm['text_chars']})"
                draw.text((x0 + 8, y0 + 6), label, fill=(255, 255, 255))
                draw.rectangle([x0, y0, x0 + cell_w - 1, y0 + cell_h - 1], outline=(160, 160, 160))

            end_p = min(s + per_sheet, n)
            sp = sheets_dir / f"sheet_{s + 1:03d}_{end_p:03d}.jpg"
            sheet.save(sp, quality=85)
            sheet_paths.append(str(sp.resolve()))

    doc.close()

    digital_pages = [p["page"] for p in pages_meta if p["prelim_mode"] == "digital"]
    low_dpi_pages = [p["page"] for p in pages_meta if 0 < p["est_dpi"] <= 85]
    summary = {
        "pdf_path": str(pdf_path.resolve()),
        "total_pages": n,
        "digital_candidate_pages": digital_pages,
        "low_dpi_pages_le_85": low_dpi_pages,
        "contact_sheets": sheet_paths,
        "pages": pages_meta,
    }
    report_path = out_dir / "pdf_inspection.json"
    report_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Inspected: {pdf_path.name} ({n} pages)")
    print(f"  Digital candidates ({len(digital_pages)}): {digital_pages[:20]}")
    print(f"  Low-DPI <=85 scans ({len(low_dpi_pages)}): {low_dpi_pages[:20]}")
    print(f"  Contact sheets ({len(sheet_paths)}): {sheets_dir}")
    print(f"  Report saved: {report_path}")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Inspect PDF pages and generate 4x4 visual contact sheets.")
    parser.add_argument("--pdf", required=True, help="Path to input PDF file")
    parser.add_argument("--out-dir", required=True, help="Working directory for outputs")
    parser.add_argument("--cols", type=int, default=4, help="Contact sheet columns (default: 4)")
    parser.add_argument("--rows", type=int, default=4, help="Contact sheet rows (default: 4)")
    parser.add_argument("--skip-sheets", action="store_true", help="Skip rendering contact sheet images")
    args = parser.parse_args()

    inspect_pdf(Path(args.pdf), Path(args.out_dir), cols=args.cols, rows=args.rows, skip_sheets=args.skip_sheets)


if __name__ == "__main__":
    main()
