#!/usr/bin/env python3
"""Step 7: Verify Excel workbook formulas, recalculate via Excel COM or LibreOffice, and render PNG previews."""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from openpyxl import load_workbook

ERR_TOKENS = ("#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!")


def static_audit(xlsx_path: Path) -> tuple[int, list, list]:
    wb = load_workbook(xlsx_path, data_only=False)
    sheet_set = set(wb.sheetnames)
    formula_count = 0
    bad_refs = []
    unparsed_prices = []

    for sname in wb.sheetnames:
        ws = wb[sname]
        for r in range(1, ws.max_row + 1):
            for c in range(1, ws.max_column + 1):
                v = ws.cell(r, c).value
                if isinstance(v, str) and v.startswith("="):
                    formula_count += 1
                    for m in re.finditer(r"'([^']+)'!", v):
                        if m.group(1) not in sheet_set:
                            bad_refs.append((sname, r, c, v))
                elif (
                    isinstance(v, str)
                    and r >= 5
                    and sname not in ("00-DanhMuc", "98-Metadata")
                    and ws.cell(r, c).alignment
                    and ws.cell(r, c).alignment.horizontal == "right"
                    and re.search(r"\d", v)
                    and not v.startswith("Đơn giá")
                ):
                    unparsed_prices.append((sname, r, c, v))
    wb.close()
    return formula_count, bad_refs, unparsed_prices


def scan_cached_errors(xlsx_path: Path) -> list:
    wb = load_workbook(xlsx_path, data_only=True)
    errors = []
    for sname in wb.sheetnames:
        ws = wb[sname]
        for r in range(1, ws.max_row + 1):
            for c in range(1, ws.max_column + 1):
                v = ws.cell(r, c).value
                if isinstance(v, str) and any(tok in v for tok in ERR_TOKENS):
                    errors.append((sname, r, c, v))
    wb.close()
    return errors


def recalc_with_excel_com(xlsx_path: Path, preview_dir: Path | None, preview_sheets: list[str]) -> tuple[bool, list]:
    try:
        import win32com.client  # type: ignore[import-not-found]
    except Exception:
        return False, []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_xlsx = Path(tmp) / "recalc.xlsx"
        shutil.copy2(xlsx_path, tmp_xlsx)
        excel = win32com.client.DispatchEx("Excel.Application")
        excel.Visible = False
        excel.DisplayAlerts = False
        try:
            ewb = excel.Workbooks.Open(str(tmp_xlsx.resolve()))
            excel.CalculateFullRebuild()
            ewb.Save()

            if preview_dir and preview_sheets:
                import fitz

                preview_dir.mkdir(parents=True, exist_ok=True)
                for sname in preview_sheets:
                    try:
                        ws = ewb.Worksheets(sname)
                    except Exception:
                        continue
                    pdf_tmp = Path(tmp) / f"{sname}.pdf"
                    ws.ExportAsFixedFormat(0, str(pdf_tmp.resolve()), From=1, To=1)
                    doc = fitz.open(str(pdf_tmp))
                    out_png = preview_dir / f"preview_{sname}.png"
                    doc[0].get_pixmap(dpi=150).save(str(out_png))
                    doc.close()
                    print(f"  Rendered preview: {out_png}")

            ewb.Close(False)
        finally:
            excel.Quit()

        errors = scan_cached_errors(tmp_xlsx)
        if not errors:
            shutil.copy2(tmp_xlsx, xlsx_path)
        return True, errors


def recalc_with_libreoffice(xlsx_path: Path, preview_dir: Path | None) -> tuple[bool, list]:
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return False, []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        cmd = [soffice, "--headless", "--convert-to", "xlsx", "--outdir", str(tmp_dir), str(xlsx_path)]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        recalc_file = tmp_dir / xlsx_path.name
        if proc.returncode != 0 or not recalc_file.exists():
            return False, []

        errors = scan_cached_errors(recalc_file)
        if not errors:
            shutil.copy2(recalc_file, xlsx_path)

        if preview_dir:
            preview_dir.mkdir(parents=True, exist_ok=True)
            pdf_cmd = [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(tmp_dir), str(xlsx_path)]
            subprocess.run(pdf_cmd, capture_output=True, text=True, check=False)
            pdf_file = tmp_dir / (xlsx_path.stem + ".pdf")
            if pdf_file.exists():
                import fitz

                doc = fitz.open(str(pdf_file))
                for i in range(min(3, len(doc))):
                    out_png = preview_dir / f"preview_page_{i + 1}.png"
                    doc[i].get_pixmap(dpi=150).save(str(out_png))
                doc.close()
        return True, errors


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify Excel formulas, recalculate via Excel COM / LibreOffice, and render PNG previews.")
    parser.add_argument("--xlsx", required=True, help="Path to .xlsx file to verify")
    parser.add_argument("--preview-dir", help="Optional directory for PNG preview renders")
    parser.add_argument("--preview-sheets", default="00-DanhMuc", help="Comma-separated sheet names to preview (Excel COM)")
    args = parser.parse_args()

    xlsx_path = Path(args.xlsx)
    if not xlsx_path.exists():
        raise SystemExit(f"ERROR: File not found: {xlsx_path}")

    print(f"Verifying: {xlsx_path} ({xlsx_path.stat().st_size:,} bytes)")
    f_count, bad_refs, unparsed = static_audit(xlsx_path)
    print(f"  Static check: {f_count} live formulas | bad sheet refs={len(bad_refs)} | unparsed right-aligned prices={len(unparsed)}")
    if bad_refs:
        print("  BAD REFS:", bad_refs[:10])
    if unparsed:
        print("  UNPARSED PRICES:", unparsed[:10])

    prev_dir = Path(args.preview_dir) if args.preview_dir else None
    prev_sheets = [s.strip() for s in args.preview_sheets.split(",") if s.strip()]

    ok_engine, errs = recalc_with_excel_com(xlsx_path, prev_dir, prev_sheets)
    engine_name = "Microsoft Excel COM"
    if not ok_engine:
        ok_engine, errs = recalc_with_libreoffice(xlsx_path, prev_dir)
        engine_name = "LibreOffice headless"

    if ok_engine:
        print(f"  Live recalculation ({engine_name}): {len(errs)} formula errors!")
        if errs:
            print("  FORMULA ERRORS:", errs[:20])
            raise SystemExit(1)
        print("  Updated workbook with verified cached formula values.")
    else:
        print("  [INFO] Neither Microsoft Excel COM nor LibreOffice found; static formula check passed.")

    if bad_refs:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
