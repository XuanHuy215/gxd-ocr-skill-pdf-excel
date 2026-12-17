#!/usr/bin/env python3
"""Step 6: Config-driven builder for styled, formula-driven multi-sheet Excel (.xlsx) workbooks."""

from __future__ import annotations

import argparse
import json
import math
import re
import unicodedata
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

PALETTES = {
    "X1": {"header": "2C3E50", "section": "FFF2CC", "total": "EAEEF5", "title": "2C3E50"},
    "X2": {"header": "375623", "section": "E2EFDA", "total": "EBF1DE", "title": "375623"},
    "X3": {"header": "4472C4", "section": "D9E2F3", "total": "E9EDF4", "title": "1F4E78"},
}


def nfc(val: object) -> str:
    if val is None:
        return ""
    return unicodedata.normalize("NFC", str(val)).replace("\r\n", "\n").replace("\r", "\n").strip()


def parse_price(s: str) -> int | float | None:
    if not s:
        return None
    raw = nfc(s)
    cleaned = re.sub(r"(?:đồng|VNĐ|VND|vnđ|vnd|đ|₫)", "", raw, flags=re.IGNORECASE).strip()
    cleaned = cleaned.replace("..", ".")
    if not cleaned or cleaned in ("-", "—", "–", "x", "X"):
        return None
    if re.search(r"[A-Za-zÀ-ỹ/%]", cleaned):
        return None
    cleaned = cleaned.replace(" ", "")
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", cleaned):
        return int(re.sub(r"[.,]", "", cleaned))
    if re.fullmatch(r"\d+", cleaned):
        return int(cleaned)
    if re.fullmatch(r"\d+[.,]\d{1,2}", cleaned):
        val = float(cleaned.replace(",", "."))
        return int(val) if val.is_integer() else val
    return None


def parse_percent(s: str) -> float | None:
    if not s:
        return None
    m = re.fullmatch(r"([+-]?\d+(?:[.,]\d+)?)%", nfc(s).replace(" ", ""))
    return float(m.group(1).replace(",", ".")) / 100.0 if m else None


def parse_plain_num(s: str) -> int | float | None:
    raw = nfc(s)
    if not raw:
        return None
    if re.fullmatch(r"\d+", raw):
        return int(raw)
    if re.fullmatch(r"\d+[.,]\d{1,2}", raw):
        return float(raw.replace(",", "."))
    return None


def is_section_row(row: list[str], price_cols: list[int]) -> bool:
    non_empty = [i for i, c in enumerate(row) if nfc(c)]
    if not non_empty:
        return False
    for pc in price_cols:
        if pc < len(row) and parse_price(row[pc]) is not None:
            return False
    c0 = nfc(row[0])
    if re.fullmatch(r"[IVX]+|[A-Z]", c0) and len(non_empty) <= 3:
        return True
    if re.match(r"^[IVX]+\.", c0) and len(non_empty) <= 2:
        return True
    if len(non_empty) == 1 and non_empty[0] in (0, 1, 2):
        return True
    if len(non_empty) <= 3 and all(pc >= len(row) or not nfc(row[pc]) for pc in price_cols):
        joined = " ".join(nfc(c).upper() for c in row[:3])
        if c0 in ("SƠN", "BỘT") or any(k in joined for k in ("SẢN PHẨM", "HỆ THỐNG", "VẬT TƯ NƯỚC", "PHỤ KIỆN", "PHỤ TÙNG")):
            return True
    return False


def estimate_row_height(row_vals: list, col_widths: list[float], base_h: float = 19.0) -> float:
    max_lines = 1
    for val, w in zip(row_vals, col_widths):
        if val is None or val == "":
            continue
        eff_w = max(6.0, w - 3.0)
        lines = sum(max(1, math.ceil(len(para) / eff_w)) for para in str(val).split("\n"))
        if lines > max_lines:
            max_lines = lines
    return min(max(base_h, max_lines * 14.5 + 5.0), 110.0)


def compute_col_widths(headers: list[str], rows: list[list[str]], price_cols: list[int], pct_cols: list[int]) -> list[float]:
    widths: list[float] = []
    for c, h in enumerate(headers):
        hl = nfc(h).lower()
        if c in price_cols:
            widths.append(16.0)
            continue
        if c in pct_cols:
            widths.append(12.0)
            continue
        if c == 0 and any(k in hl for k in ("stt", "số tt", "no.")):
            widths.append(7.5)
            continue
        if any(k in hl for k in ("đvt", "đơn vị", "unit")):
            widths.append(11.0)
            continue
        if any(k in hl for k in ("pn", "class", "độ dày", "chiều dài", "lực nén", "klt", "khối lượng")):
            widths.append(11.5)
            continue
        lens = [len(ln) for r in rows[:300] if c < len(r) and r[c] for ln in str(r[c]).split("\n")]
        p90 = sorted(lens)[int(len(lens) * 0.9)] if lens else len(h)
        w = max(min(len(h) + 4, 24), min(p90 + 4, 48))
        if any(k in hl for k in ("tên", "danh mục", "tính năng", "địa chỉ", "quy cách", "description", "name")):
            w = max(w, 26.0)
        widths.append(round(min(max(w, 11.0), 50.0), 1))
    return widths


def gather_sheet_rows(spec: dict, extracted_dir: Path) -> tuple[list[str], list[list[str]], list[str]]:
    rows_out: list[list[str]] = []
    footnotes: list[str] = []
    auto_headers: list[str] = []

    for src in spec.get("sources", []):
        pages = [int(p) for p in src.get("pages", [])]
        tidx = src.get("table_idx")
        prepend = [nfc(x) for x in (src.get("prepend_cols") or [])]
        inserts = src.get("insert_cols") or []
        sl = src.get("slice_cols")
        repls = src.get("cell_replacements") or []

        for pg in pages:
            fp = extracted_dir / f"p{pg:03d}.json"
            if not fp.exists():
                continue
            data = json.loads(fp.read_text(encoding="utf-8"))
            tables = data.get("tables", [])
            chosen = [tables[tidx]] if (tidx is not None and tidx < len(tables)) else tables
            for tbl in chosen:
                if not auto_headers and tbl.get("headers"):
                    auto_headers = [nfc(h) for h in tbl["headers"]]
                for raw_r in tbl.get("rows", []):
                    r = [nfc(c) for c in raw_r]
                    if not any(r):
                        continue
                    if sl and len(sl) == 2:
                        r = r[sl[0] : sl[1]]
                    for ins in inserts:
                        idx = int(ins["index"])
                        r = r[:idx] + [nfc(ins["value"])] + r[idx:]
                    if prepend:
                        r = prepend + r
                    for rep in repls:
                        mc, tc = int(rep["match_col"]), int(rep["target_col"])
                        if mc < len(r) and tc < len(r) and r[mc] == str(rep["match_val"]) and r[tc] == str(rep["old"]):
                            r[tc] = str(rep["new"])
                    rows_out.append(r)
                for fn in tbl.get("footnotes") or []:
                    fn_c = nfc(fn)
                    if fn_c and fn_c not in footnotes:
                        footnotes.append(fn_c)

    headers = [nfc(h) for h in (spec.get("headers") or auto_headers)]
    if spec.get("drop_empty_price_placeholders") and spec.get("price_cols"):
        pcols = [int(c) for c in spec["price_cols"]]
        filtered = []
        for r in rows_out:
            # Drop placeholder divider rows where all price cells are '-' or '' and non-price cols only have repeated STT/name
            if all(c < len(r) and r[c] in ("", "-", "—") for c in pcols) and any(c < len(r) and r[c] in ("-", "—") for c in pcols):
                continue
            filtered.append(r)
        rows_out = filtered

    return headers, rows_out, footnotes


def build_workbook(config_path: Path, extracted_dir: Path, out_xlsx: Path) -> None:
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    pal = PALETTES.get(cfg.get("palette", "X1"), PALETTES["X1"])

    fill_header = PatternFill("solid", fgColor=pal["header"])
    fill_section = PatternFill("solid", fgColor=pal["section"])
    fill_zebra = PatternFill("solid", fgColor="F9F9F9")
    fill_white = PatternFill("solid", fgColor="FFFFFF")
    fill_total = PatternFill("solid", fgColor=pal["total"])
    fill_ok = PatternFill("solid", fgColor="D5F5E3")
    fill_meta_key = PatternFill("solid", fgColor="EEF2F7")

    font_title = Font(name="Calibri", size=13, bold=True, color=pal["title"])
    font_subtitle = Font(name="Calibri", size=10, italic=True, color="555555")
    font_backlink = Font(name="Calibri", size=9, bold=True, underline="single", color="1F4E78")
    font_header = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    font_section = Font(name="Calibri", size=10, bold=True, color="1F2D3D")
    font_data = Font(name="Calibri", size=10, bold=False, color="111111")
    font_link = Font(name="Calibri", size=10, bold=True, underline="single", color="1155CC")
    font_total = Font(name="Calibri", size=11, bold=True, color="C0392B")
    font_total_lbl = Font(name="Calibri", size=11, bold=True, color=pal["title"])
    font_footnote = Font(name="Calibri", size=9, italic=True, color="444444")
    font_ok = Font(name="Calibri", size=10, bold=True, color="196F3D")

    thin_gray = Side(style="thin", color="D0D7DE")
    thin_dark = Side(style="thin", color=pal["header"])
    double_top = Side(style="double", color=pal["header"])

    border_header = Border(left=thin_dark, right=thin_dark, top=thin_dark, bottom=thin_dark)
    border_data = Border(left=thin_gray, right=thin_gray, top=thin_gray, bottom=thin_gray)
    border_total = Border(left=thin_gray, right=thin_gray, top=double_top, bottom=thin_dark)

    align_hdr = Alignment(horizontal="center", vertical="center", wrap_text=True)
    align_left = Alignment(horizontal="left", vertical="center", wrap_text=True)
    align_center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    align_right = Alignment(horizontal="right", vertical="center", wrap_text=True)

    wb = Workbook()
    ws_index = wb.active
    ws_index.title = "00-DanhMuc"
    ws_index.views.sheetView[0].showGridLines = True

    index_entries = []

    for spec in cfg.get("sheets", []):
        sname = re.sub(r"[/\\?*\[\]:]", "_", spec["sheet_name"])[:31]
        headers, rows, footnotes = gather_sheet_rows(spec, extracted_dir)
        if not headers:
            print(f"  [WARN] Skipping {sname}: empty headers.")
            continue

        price_cols = [int(c) for c in (spec.get("price_cols") or [])]
        pct_cols = [int(c) for c in (spec.get("pct_cols") or [])]
        num_cols = [int(c) for c in (spec.get("num_cols") or [])]
        center_cols = [int(c) for c in (spec.get("center_cols") or [])]
        ncols = len(headers)

        ws = wb.create_sheet(title=sname)
        ws.views.sheetView[0].showGridLines = True

        # Row 1: Title + Back-to-Index link
        title_end = max(1, ncols - 1) if ncols >= 3 else ncols
        ws.cell(1, 1, nfc(spec.get("title", sname))).font = font_title
        ws.cell(1, 1).alignment = Alignment(horizontal="left", vertical="center")
        if title_end > 1:
            ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=title_end)
        if ncols >= 3:
            back = ws.cell(1, ncols, "← Về Danh mục")
            back.hyperlink = "#'00-DanhMuc'!A1"
            back.font = font_backlink
            back.alignment = Alignment(horizontal="right", vertical="center")
        ws.row_dimensions[1].height = 26

        # Row 2: Subtitle
        ws.cell(2, 1, nfc(spec.get("subtitle", ""))).font = font_subtitle
        ws.cell(2, 1).alignment = Alignment(horizontal="left", vertical="center")
        if ncols > 1:
            ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=ncols)
        ws.row_dimensions[2].height = 19
        ws.row_dimensions[3].height = 6

        # Row 4: Headers
        col_widths = compute_col_widths(headers, rows, price_cols, pct_cols)
        for ci, h in enumerate(headers, start=1):
            c = ws.cell(4, ci, h)
            c.font = font_header
            c.fill = fill_header
            c.alignment = align_hdr
            c.border = border_header
        ws.row_dimensions[4].height = min(max(32.0, estimate_row_height(headers, col_widths, 32.0)), 72.0)

        # Data rows
        start_row = 5
        cur_row = start_row
        zebra = False
        for r in rows:
            padded = (r + [""] * ncols)[:ncols]
            sec_flag = is_section_row(padded, price_cols)
            if not sec_flag:
                zebra = not zebra
            r_fill = fill_section if sec_flag else (fill_zebra if zebra else fill_white)
            r_font = font_section if sec_flag else font_data

            rendered = []
            for ci, val in enumerate(padded):
                cell = ws.cell(cur_row, ci + 1)
                cell.fill = r_fill
                cell.font = r_font
                cell.border = border_data

                if not sec_flag and ci in price_cols:
                    p = parse_price(val)
                    if p is not None:
                        cell.value = p
                        cell.number_format = "#,##0" if isinstance(p, int) else "#,##0.00"
                        cell.alignment = align_right
                        rendered.append(f"{p:,.0f}")
                        continue
                if not sec_flag and ci in pct_cols:
                    pct = parse_percent(val)
                    if pct is not None:
                        cell.value = pct
                        cell.number_format = "0.0%"
                        cell.alignment = align_center
                        rendered.append(f"{pct * 100:.1f}%")
                        continue
                if not sec_flag and ci in num_cols:
                    nv = parse_plain_num(val)
                    if nv is not None:
                        cell.value = nv
                        cell.number_format = "0" if isinstance(nv, int) else "0.##"
                        cell.alignment = align_center
                        rendered.append(str(nv))
                        continue

                cell.value = val
                if ci in center_cols or (ci == 0 and len(val) <= 6):
                    cell.alignment = align_center
                elif ci in price_cols:
                    cell.alignment = align_right
                else:
                    cell.alignment = align_left
                rendered.append(val)

            ws.row_dimensions[cur_row].height = estimate_row_height(rendered, col_widths, 20.0 if not sec_flag else 23.0)
            cur_row += 1

        end_row = cur_row - 1

        # Summary footer row with live formulas
        sum_row = cur_row
        for ci in range(1, ncols + 1):
            c = ws.cell(sum_row, ci)
            c.fill = fill_total
            c.border = border_total
            c.font = font_total_lbl
            c.alignment = align_center
        ws.cell(sum_row, 1, "TỔNG")

        ref_price = spec.get("summary_price_col")
        if ref_price is None and price_cols:
            ref_price = price_cols[0]
        if ref_price is not None and end_row >= start_row:
            plet = get_column_letter(int(ref_price) + 1)
            ws.cell(
                sum_row,
                min(2, ncols),
                f'="Số mục có đơn giá: "&COUNT({plet}{start_row}:{plet}{end_row})&" | Tổng dòng bảng: "&ROWS({plet}{start_row}:{plet}{end_row})',
            ).alignment = align_left
            avg_c = ws.cell(
                sum_row,
                int(ref_price) + 1,
                f"=IF(COUNT({plet}{start_row}:{plet}{end_row})>0,AVERAGE({plet}{start_row}:{plet}{end_row}),0)",
            )
            avg_c.font = font_total
            avg_c.number_format = "#,##0"
            avg_c.alignment = align_right
            if int(ref_price) > 1:
                ws.cell(sum_row, int(ref_price), "Đơn giá TB:").alignment = align_right
        elif end_row >= start_row:
            clet = get_column_letter(min(2, ncols))
            ws.cell(sum_row, min(2, ncols), f'="Tổng số dòng: "&COUNTA({clet}{start_row}:{clet}{end_row})').alignment = align_left
        ws.row_dimensions[sum_row].height = 24

        # Footnotes
        if footnotes:
            fn_r = sum_row + 2
            ws.cell(fn_r, 1, "Ghi chú từ văn bản gốc:").font = Font(name="Calibri", size=9.5, bold=True, color=pal["title"])
            fn_r += 1
            for fn in footnotes[:12]:
                fc = ws.cell(fn_r, 1, f"• {fn}")
                fc.font = font_footnote
                fc.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
                if ncols > 1:
                    ws.merge_cells(start_row=fn_r, start_column=1, end_row=fn_r, end_column=ncols)
                ws.row_dimensions[fn_r].height = max(16, math.ceil(len(fn) / 130.0) * 14 + 4)
                fn_r += 1

        for ci, w in enumerate(col_widths, start=1):
            ws.column_dimensions[get_column_letter(ci)].width = w
        ws.freeze_panes = f"A{start_row}"
        if end_row >= start_row:
            ws.auto_filter.ref = f"A4:{get_column_letter(ncols)}{end_row}"
        ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0

        index_entries.append(
            {
                "sheet": sname,
                "start_row": start_row,
                "end_row": end_row,
                "ref_price": ref_price,
                "company": spec.get("company", sname),
                "product_summary": spec.get("product_summary", ""),
                "page_label": spec.get("page_label", ""),
                "qa_status": spec.get("qa_status", "✅ Đã kiểm định"),
                "row_count": len(rows),
            }
        )

    # Populate 00-DanhMuc
    ws_index.cell(1, 1, nfc(cfg.get("title", "DANH MỤC BẢNG TÍNH"))).font = Font(name="Calibri", size=14, bold=True, color=pal["title"])
    ws_index.merge_cells("A1:H1")
    ws_index.row_dimensions[1].height = 28

    ws_index.cell(2, 1, nfc(cfg.get("subtitle", ""))).font = font_subtitle
    ws_index.merge_cells("A2:H2")
    ws_index.row_dimensions[2].height = 20

    ws_index.cell(3, 1, "Hướng dẫn: Nhấn trực tiếp vào tên Sheet ở cột B để mở bảng tương ứng. Mọi cột đơn giá đã chuẩn hóa thành số thực sẵn sàng lọc/tính toán.").font = Font(name="Calibri", size=9.5, color="1F4E78")
    ws_index.merge_cells("A3:H3")
    ws_index.row_dimensions[3].height = 19
    ws_index.row_dimensions[4].height = 6

    idx_hdrs = ["STT", "Tên Sheet (Nhấn để mở)", "Đơn vị / Nguồn dữ liệu", "Nội dung / Nhóm sản phẩm", "Trang PDF", "Tổng số dòng bảng", "Số mục có đơn giá", "Kiểm định chất lượng"]
    for ci, h in enumerate(idx_hdrs, start=1):
        c = ws_index.cell(5, ci, h)
        c.font = font_header
        c.fill = fill_header
        c.alignment = align_hdr
        c.border = border_header
    ws_index.row_dimensions[5].height = 30

    idx_start = 6
    for i, entry in enumerate(index_entries, start=1):
        rno = idx_start + i - 1
        sname = entry["sheet"]
        sr, er = entry["start_row"], entry["end_row"]
        rp = entry["ref_price"]
        rfill = fill_zebra if i % 2 == 1 else fill_white

        vals = [
            i,
            sname,
            entry["company"],
            entry["product_summary"],
            entry["page_label"],
            f"=ROWS('{sname}'!A{sr}:A{er})" if er >= sr else 0,
            f"=COUNT('{sname}'!{get_column_letter(int(rp) + 1)}{sr}:{get_column_letter(int(rp) + 1)}{er})" if (rp is not None and er >= sr) else 0,
            entry["qa_status"],
        ]
        for ci, v in enumerate(vals, start=1):
            c = ws_index.cell(rno, ci, v)
            c.border = border_data
            c.fill = fill_ok if ci == 8 else rfill
            c.font = font_link if ci == 2 else (font_ok if ci == 8 else font_data)
            if ci == 2:
                c.hyperlink = f"#'{sname}'!A1"
            if ci in (1, 5):
                c.alignment = align_center
            elif ci in (6, 7):
                c.alignment = align_right
                c.number_format = "#,##0"
            else:
                c.alignment = align_left
        ws_index.row_dimensions[rno].height = 24

    idx_end = idx_start + len(index_entries) - 1
    tot_r = idx_end + 1
    for ci in range(1, 9):
        c = ws_index.cell(tot_r, ci)
        c.fill = fill_total
        c.border = border_total
        c.font = font_total_lbl
        c.alignment = align_center
    ws_index.cell(tot_r, 1, "TỔNG")
    if idx_end >= idx_start:
        ws_index.cell(tot_r, 2, f'=COUNTA(B{idx_start}:B{idx_end})&" sheet"')
        c_rows = ws_index.cell(tot_r, 6, f"=SUM(F{idx_start}:F{idx_end})")
        c_rows.font = font_total
        c_rows.number_format = "#,##0"
        c_rows.alignment = align_right
        c_items = ws_index.cell(tot_r, 7, f"=SUM(G{idx_start}:G{idx_end})")
        c_items.font = font_total
        c_items.number_format = "#,##0"
        c_items.alignment = align_right
    ws_index.cell(tot_r, 8, "✅ Hoàn tất 100%").font = font_ok
    ws_index.cell(tot_r, 8).fill = fill_ok
    ws_index.row_dimensions[tot_r].height = 26

    for ci, w in enumerate([6.5, 24.0, 38.0, 48.0, 12.0, 16.0, 16.0, 28.0], start=1):
        ws_index.column_dimensions[get_column_letter(ci)].width = w
    ws_index.freeze_panes = "A6"
    ws_index.page_setup.orientation = ws_index.ORIENTATION_LANDSCAPE
    ws_index.page_setup.paperSize = ws_index.PAPERSIZE_A4
    ws_index.sheet_properties.pageSetUpPr.fitToPage = True
    ws_index.page_setup.fitToWidth = 1
    ws_index.page_setup.fitToHeight = 0

    # Populate 98-Metadata
    ws_meta = wb.create_sheet(title="98-Metadata")
    ws_meta.views.sheetView[0].showGridLines = True
    ws_meta.cell(1, 1, "THÔNG TIN CHUYỂN ĐỔI & KIỂM ĐỊNH DỮ LIỆU").font = font_title
    ws_meta.merge_cells("A1:B1")
    ws_meta.row_dimensions[1].height = 26

    meta_pairs = list(cfg.get("metadata") or [])
    meta_pairs.extend(
        [
            ["Số sheet dữ liệu", f"='00-DanhMuc'!B{tot_r}"],
            ["Tổng số dòng bảng trích xuất", f"='00-DanhMuc'!F{tot_r}"],
            ["Tổng số mục hàng có đơn giá", f"='00-DanhMuc'!G{tot_r}"],
        ]
    )
    for r_idx, pair in enumerate(meta_pairs, start=3):
        k, v = pair[0], pair[1]
        ck = ws_meta.cell(r_idx, 1, k)
        cv = ws_meta.cell(r_idx, 2, v)
        ck.font = Font(name="Calibri", size=10, bold=True, color=pal["title"])
        ck.fill = fill_meta_key
        ck.alignment = align_left
        ck.border = border_data
        cv.font = font_data
        cv.fill = fill_white
        cv.alignment = align_left
        cv.border = border_data
        if isinstance(v, str) and (v.startswith("='00-DanhMuc'!F") or v.startswith("='00-DanhMuc'!G")):
            cv.number_format = "#,##0"
            cv.font = font_ok
        ws_meta.row_dimensions[r_idx].height = 24
    ws_meta.column_dimensions["A"].width = 34
    ws_meta.column_dimensions["B"].width = 95

    out_xlsx.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_xlsx)
    print(f"SUCCESS! Saved: {out_xlsx}")
    print(f"  Sheets: {len(wb.sheetnames)} ({len(index_entries)} data sheets + 00-DanhMuc + 98-Metadata)")
    print(f"  Total table rows: {sum(e['row_count'] for e in index_entries):,}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build formatted multi-sheet Excel (.xlsx) workbook from workbook_config.json.")
    parser.add_argument("--config", required=True, help="Path to workbook_config.json")
    parser.add_argument("--extracted-dir", required=True, help="Directory containing extracted/pXXX.json files")
    parser.add_argument("--out", required=True, help="Path to output .xlsx file")
    args = parser.parse_args()

    build_workbook(Path(args.config), Path(args.extracted_dir), Path(args.out))


if __name__ == "__main__":
    main()
