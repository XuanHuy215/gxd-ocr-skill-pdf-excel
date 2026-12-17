# JSON Schemas Reference

## 1. `manifest.json` (Input to Steps 2, 3, 4, 5)

Created by the orchestrator after inspecting `./work/pdf_inspection.json` and `./work/contact_sheets/`.

```json
{
  "pdf_path": "C:/path/to/source.pdf",
  "document_title": "PHỤ LỤC 2.2 — BÁO GIÁ VLXD THÁNG 10/2026",
  "document_subtitle": "Kèm theo Thông báo số 723/TB-SXD ngày 05/11/2026",
  "rot_map": {
    "48": 90,
    "49": 90,
    "91": 180,
    "108": 270
  },
  "red_stamp_pages": [4, 5, 113, 114, 115],
  "color_catalog_pages": [39, 40, 41, 42],
  "sections": [
    {
      "id": "01_CompanyA",
      "name": "Công ty TNHH A",
      "pages": [4, 5],
      "mode": "vision",
      "density": "light",
      "tier": "fast",
      "expected_cols": 12,
      "hint": "12-column price table. Repeat merged group names and preserve footnotes.",
      "qa": {
        "check_stt": true,
        "vat_check": null,
        "pct_check": null
      }
    },
    {
      "id": "02_CompanyB_Digital",
      "name": "Công ty TNHH B",
      "pages": [14, 15, 16],
      "mode": "digital",
      "stitch_split_rows": true,
      "skip_index_row": false
    },
    {
      "id": "03_PipeSupplier",
      "name": "Công ty CP Ống Nhựa C",
      "pages": [60, 61, 62, 63],
      "mode": "vision",
      "density": "dense_2side",
      "tier": "fast",
      "hint": "2-column side-by-side table (5 cols/side). Unstack left half then right half into one 5-col table.",
      "qa": {
        "vat_check": {
          "excl_col": -2,
          "incl_col": -1,
          "rates": [0.08, 0.10, 0.05],
          "tolerance": 2
        }
      }
    },
    {
      "id": "04_PriceCompare",
      "name": "Công ty TNHH D",
      "pages": [90, 91, 92],
      "mode": "vision",
      "density": "medium",
      "tier": "fast",
      "expected_cols": 10,
      "hint": "Exact 10 columns...",
      "qa": {
        "check_stt": true,
        "pct_check": {
          "old_col": 5,
          "new_col": 6,
          "pct_col": 7,
          "tolerance_pp": 0.25
        }
      }
    }
  ]
}
```

### Field Notes
- `rot_map`: keys are 1-based page numbers (string or int); values are clockwise degrees (`0`, `90`, `180`, `270`) applied **after** PyMuPDF applies native PDF `/Rotate`.
- `density`: `"light"` (4 pages/batch), `"medium"` (2 pages/batch), `"dense"` or `"dense_2side"` (1 page/batch). You can also set `"pages_per_batch": N` explicitly on any section.
- `tier`: `"fast"` (`flash`/`haiku`/`mini`) or `"high"` (`inherit`/`pro`/`sonnet`/`opus` for blurry ≤ 80 DPI scans).

---

## 2. Per-Page Extracted JSON (`extracted/pXXX.json`)

Unified interchange format produced by BOTH `extract_digital_tables.py` and vision subagents:

```json
{
  "page": 4,
  "company": "Công ty TNHH Sơn Alex",
  "tables": [
    {
      "title": "BẢNG CÔNG BỐ GIÁ",
      "headers": ["STT", "Danh mục vật liệu", "Chất lượng", "ĐVT", "Đơn giá"],
      "rows": [
        ["1", "Sơn phủ nội thất (22,5kg/thùng)", "QCVN 16:2023/BXD", "Thùng", "1.021.818"]
      ],
      "footnotes": ["Áp dụng từ ngày 10/12/2025."]
    }
  ]
}
```

---

## 3. `workbook_config.json` (Input to Step 6 `build_workbook.py`)

```json
{
  "title": "PHỤ LỤC 2.2 — DANH MỤC THÔNG TIN BÁO GIÁ VLXD",
  "subtitle": "Ban hành kèm theo Thông báo số 723/TB-SXD ngày 05/11/2026 | Chuyển đổi từ PDF 192 trang",
  "palette": "X1",
  "metadata": [
    ["Tệp PDF gốc", "source.pdf"],
    ["Tổng số trang PDF", 192],
    ["Số trang có bảng tính", "174 trang"]
  ],
  "sheets": [
    {
      "sheet_name": "01-SonAlex",
      "title": "BẢNG CÔNG BỐ GIÁ — CÔNG TY TNHH SƠN ALEX",
      "subtitle": "Nguồn: Trang PDF 4–5 | Hiệu lực từ 10/12/2025",
      "company": "Công ty TNHH Sơn Alex",
      "product_summary": "Sơn phủ nội/ngoại thất, sơn lót, bột bả",
      "page_label": "4–5",
      "qa_status": "✅ Đã đối soát 11/11 dòng",
      "sources": [
        {"pages": [4, 5]}
      ],
      "headers": ["STT", "Danh mục vật liệu", "Chất lượng", "ĐVT", "Đơn giá chưa VAT"],
      "price_cols": [4],
      "pct_cols": [],
      "num_cols": [0],
      "center_cols": [0, 3],
      "summary_price_col": 4,
      "drop_empty_price_placeholders": true
    },
    {
      "sheet_name": "11-Mykolor",
      "title": "BẢNG CHÀO GIÁ SƠN MYKOLOR",
      "subtitle": "Nguồn: Trang PDF 43–46",
      "company": "Công ty 4 Oranges (Mykolor)",
      "product_summary": "Mykolor Touch, Nana, Grand, Passion",
      "page_label": "43–46",
      "qa_status": "✅ Đủ 160 dòng",
      "sources": [
        {"pages": [43], "prepend_cols": ["MYKOLOR TOUCH"]},
        {"pages": [44], "prepend_cols": ["MYKOLOR NANA"]},
        {"pages": [45], "prepend_cols": ["MYKOLOR GRAND"]},
        {"pages": [46], "prepend_cols": ["MYKOLOR PASSION"]}
      ],
      "headers": ["Dòng nhãn hiệu", "Nhóm sản phẩm", "Tên sản phẩm", "Quy cách", "ĐVT", "Đơn giá (VNĐ)"],
      "price_cols": [5],
      "center_cols": [0, 3, 4],
      "summary_price_col": 5
    }
  ]
}
```

### Advanced `sources[]` Options in `workbook_config.json`
Each source entry supports:
- `pages`: list of 1-based page numbers to pull from `extracted/pXXX.json`
- `table_idx`: optional 0-based table index (when a page has 2+ stacked tables)
- `prepend_cols`: optional list of constant strings prepended to every row (great for tagging product lines or standards across merged pages)
- `insert_cols`: optional list of `{"index": 4, "value": "đồng/mét"}` inserted at a specific column offset before `prepend_cols` (useful when combining pipes priced per meter and fittings priced per piece)
- `slice_cols`: optional `[start, end]` slice before prepending
- `cell_replacements`: optional list of `{"match_col": 0, "match_val": "1", "target_col": 5, "old": "1.021.816", "new": "1.021.818"}` for auditable deterministic QA fixes without hand-editing raw JSONs.
