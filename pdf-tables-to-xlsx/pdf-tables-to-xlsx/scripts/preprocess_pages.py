#!/usr/bin/env python3
"""Step 2: Render upright preprocessed page JPGs (rotation, selective HSV red-stamp removal, sharpening, half-splits)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2
import fitz
import numpy as np
from PIL import Image, ImageDraw


def remove_red_stamp_gentle(bgr: np.ndarray) -> np.ndarray:
    """Suppress red rubber-stamp ink in HSV while darkening overlapping black printed text."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    m1 = cv2.inRange(hsv, np.array([0, 70, 75]), np.array([12, 255, 255]))
    m2 = cv2.inRange(hsv, np.array([165, 70, 75]), np.array([180, 255, 255]))
    red = cv2.bitwise_or(m1, m2)

    out = bgr.copy()
    pure_stamp = (red > 0) & (gray >= 90)
    out[pure_stamp] = (252, 252, 252)

    overlap = (red > 0) & (gray < 90)
    if np.any(overlap):
        dark = np.clip(gray[overlap].astype(np.int16) - 25, 0, 255).astype(np.uint8)
        out[overlap] = np.stack([dark, dark, dark], axis=-1)
    return out


def enhance_sharp(bgr: np.ndarray) -> np.ndarray:
    """Mild unsharp mask to improve small diacritic and digit clarity on low-DPI scans."""
    blur = cv2.GaussianBlur(bgr, (0, 0), 1.0)
    return cv2.addWeighted(bgr, 1.35, blur, -0.35, 0)


def split_page_halves(img_path: Path, out_dir: Path, overlap: float = 0.02) -> tuple[Path, Path]:
    """Split an ultra-dense 2-column side-by-side table image vertically into left and right halves."""
    im = Image.open(img_path)
    w, h = im.size
    left_path = out_dir / f"{img_path.stem}_left.jpg"
    right_path = out_dir / f"{img_path.stem}_right.jpg"
    im.crop((0, 0, int(w * (0.5 + overlap)), h)).save(left_path, quality=94)
    im.crop((int(w * (0.5 - overlap)), 0, w, h)).save(right_path, quality=94)
    return left_path, right_path


def preprocess_from_manifest(
    manifest_path: Path,
    out_dir: Path,
    target_long_edge: int = 2400,
    jpeg_quality: int = 92,
    split_pages: list[int] | None = None,
    only_pages: list[int] | None = None,
) -> None:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    pdf_path = Path(manifest["pdf_path"])
    pages_dir = out_dir / "pages_upright"
    pages_dir.mkdir(parents=True, exist_ok=True)

    rot_map = {int(k): int(v) for k, v in (manifest.get("rot_map") or {}).items()}
    red_stamp_pages = {int(p) for p in (manifest.get("red_stamp_pages") or [])}
    color_catalog_pages = {int(p) for p in (manifest.get("color_catalog_pages") or [])}

    vision_pages: list[int] = []
    for sec in manifest.get("sections", []):
        if sec.get("mode", "vision") == "vision":
            vision_pages.extend(int(p) for p in sec.get("pages", []))
    vision_pages = sorted(set(vision_pages))
    if only_pages:
        only_set = set(only_pages)
        vision_pages = [p for p in vision_pages if p in only_set]

    doc = fitz.open(str(pdf_path))
    print(f"Rendering {len(vision_pages)} upright preprocessed pages from {pdf_path.name}...")

    for pg in vision_pages:
        page = doc[pg - 1]
        max_pt = max(float(page.rect.width), float(page.rect.height), 1.0)
        dpi = int(min(260, max(160, round(target_long_edge * 72.0 / max_pt))))
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

        rot = rot_map.get(pg, 0) % 360
        if rot == 90:
            bgr = cv2.rotate(bgr, cv2.ROTATE_90_CLOCKWISE)
        elif rot == 180:
            bgr = cv2.rotate(bgr, cv2.ROTATE_180)
        elif rot == 270:
            bgr = cv2.rotate(bgr, cv2.ROTATE_90_COUNTERCLOCKWISE)

        if pg in red_stamp_pages and pg not in color_catalog_pages:
            bgr = remove_red_stamp_gentle(bgr)
        if pg not in color_catalog_pages:
            bgr = enhance_sharp(bgr)

        out_jpg = pages_dir / f"p{pg:03d}.jpg"
        cv2.imwrite(str(out_jpg), bgr, [cv2.IMWRITE_JPEG_QUALITY, jpeg_quality])

    doc.close()

    if split_pages:
        for pg in split_pages:
            src = pages_dir / f"p{pg:03d}.jpg"
            if src.exists():
                lp, rp = split_page_halves(src, pages_dir)
                print(f"  Split P{pg:03d} -> {lp.name}, {rp.name}")

    # Generate verify_rotations.jpg for rotated pages (up to 36 samples)
    rotated_list = sorted(p for p in vision_pages if rot_map.get(p, 0) % 360 != 0)
    if rotated_list:
        sample = rotated_list if len(rotated_list) <= 36 else (rotated_list[:28] + rotated_list[-8:])
        cols = 4
        rows = (len(sample) + cols - 1) // cols
        cell_w, cell_h = 460, 360
        sheet = Image.new("RGB", (cols * cell_w, rows * cell_h), (240, 240, 240))
        draw = ImageDraw.Draw(sheet)
        for idx, pg in enumerate(sample):
            r, c = divmod(idx, cols)
            x0, y0 = c * cell_w, r * cell_h
            im = Image.open(pages_dir / f"p{pg:03d}.jpg")
            im.thumbnail((cell_w - 16, cell_h - 36))
            ox = x0 + (cell_w - im.width) // 2
            oy = y0 + 28 + (cell_h - 32 - im.height) // 2
            sheet.paste(im, (ox, oy))
            draw.rectangle([x0, y0, x0 + cell_w - 1, y0 + 24], fill=(20, 90, 40))
            draw.text((x0 + 8, y0 + 5), f"P{pg:03d} (rot={rot_map.get(pg, 0)})", fill=(255, 255, 255))
            draw.rectangle([x0, y0, x0 + cell_w - 1, y0 + cell_h - 1], outline=(160, 160, 160))
        verify_path = out_dir / "verify_rotations.jpg"
        sheet.save(verify_path, quality=85)
        print(f"Saved rotation verification sheet ({len(sample)} rotated pages): {verify_path}")

    print(f"Done! Images saved to: {pages_dir}")


def parse_page_list(spec: str | None) -> list[int] | None:
    if not spec:
        return None
    out: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return sorted(set(out))


def main() -> None:
    parser = argparse.ArgumentParser(description="Render upright preprocessed table page images from manifest.json.")
    parser.add_argument("--manifest", required=True, help="Path to manifest.json")
    parser.add_argument("--out-dir", required=True, help="Working directory (writes pages_upright/ & verify_rotations.jpg)")
    parser.add_argument("--long-edge", type=int, default=2400, help="Target long-edge pixels (default: 2400)")
    parser.add_argument("--quality", type=int, default=92, help="JPEG quality 1-100 (default: 92)")
    parser.add_argument("--only-pages", help="Optional subset of pages to render, e.g. '4,5,48-49'")
    parser.add_argument("--split-halves", help="Optional dense 2-side pages to split left/right, e.g. '68,69'")
    args = parser.parse_args()

    preprocess_from_manifest(
        Path(args.manifest),
        Path(args.out_dir),
        target_long_edge=args.long_edge,
        jpeg_quality=args.quality,
        split_pages=parse_page_list(args.split_halves),
        only_pages=parse_page_list(args.only_pages),
    )


if __name__ == "__main__":
    main()
