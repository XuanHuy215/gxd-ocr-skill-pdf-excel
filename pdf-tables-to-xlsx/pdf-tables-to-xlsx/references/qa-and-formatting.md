# QA Checksums & Excel Formatting Standards

## 1. Automated Mathematical QA Checks (`audit_tables.py`)

When digitizing hundreds of financial or construction price rows from low-DPI scans, eye-balling misses single-digit slips. Leverage built-in mathematical invariants whenever a table has derived columns:

1. **VAT Cross-Check (`vat_check`):**
   - Applicable whenever a table lists both tax-exclusive (`Chưa thuế` / `Chưa VAT`) and tax-inclusive (`Thanh toán` / `Có VAT`) prices.
   - Formula: `abs(round(excl * (1 + r)) - incl) <= tolerance` (default `rates = [0.08, 0.10, 0.05]`, `tolerance = 2`).
   - Catches virtually 100% of single-digit OCR slips in either column AND catches dropped or shifted cells immediately.

2. **Period-over-Period `% Change` Check (`pct_check`):**
   - Applicable when a table lists Old Price, New Price, and `% tăng/giảm`.
   - Formula: `abs(((new - old) / old * 100) - reported_pct) <= 0.25`.
   - Also supports markup tables (`price_after = price_before * (1 + pct)` via `"mode": "markup"`).

3. **Sequential `STT` Continuity Check (`check_stt`):**
   - Walks integer values in column 0 across all pages of a section and flags any jump where `n_cur != n_prev + 1` and `n_cur != 1`.
   - Note: Some source PDFs contain genuine printed typos in STT (e.g., repeated `20, 20, 20`). Always inspect flagged jumps against `pages_upright/pXXX.jpg` before modifying.

4. **Multi-Column Price Consistency (`equal_price_cols`):**
   - For price bulletins where multiple delivery-tier columns hold identical prices per row, flags rows where one column differs by a single OCR digit.

5. **Density & Empty-Page Anomaly Check:**
   - Flags any `vision` page with `0` extracted rows or `< 25%` of its section's median row count (excluding the last page of a section, which is naturally shorter).

---

## 2. Numeric vs Text Type Protection in Excel

- **Parse as numeric ONLY in explicitly listed `price_cols`, `pct_cols`, and `num_cols`:**
  - Prices: strip currency symbols (`đ`, `₫`, `VNĐ`, `VND`, `đồng`), fix accidental double dots (`7..588` → `7.588`), interpret thousand separators (`1.021.818`, `1,021,818`, `4.854,545`) → integer formatted `#,##0` (or `#,##0.00` for decimals).
  - Percentages: `-13.3%` or `5%` → float ratio (`-0.133`, `0.05`) formatted `0.0%`.
  - Never auto-convert `Quy cách`, `Kích thước`, `Tiêu chuẩn`, or `Mã SP` columns — strings like `1/2`, `3/4`, `12-1` will be corrupted into dates if left unguarded.

---

## 3. Excel Styling Palettes (`build_workbook.py`)

Follows the `xu-ly-van-phong` visual hierarchy standard:

| Palette | Header Fill | Header Text | Section Row Fill | Best For |
|---|---|---|---|---|
| **X1 (Default — Professional Dark)** | `#2C3E50` | `#FFFFFF` bold | `#FFF2CC` | Technical price lists, BOQs, construction/engineering schedules |
| **X2 (Corporate Green)** | `#375623` | `#FFFFFF` bold | `#E2EFDA` | Planning, schedules, procurement tracking |
| **X3 (Blue Corporate)** | `#4472C4` | `#FFFFFF` bold | `#D9E2F3` | Executive summaries, surveys, general reports |

### Mandatory Workbook Structure
- **`00-DanhMuc`**: Master index with clickable hyperlinks (`#'SheetName'!A1`), live formulas (`=ROWS(...)`, `=COUNT(...)`, `=SUM(...)`), and Traffic Light QA badges (`#D5F5E3` ✅).
- **Data Sheets (`01-`, `02-`, ...)**:
  - Row 1: Title + `← Về Danh mục` back-link.
  - Row 2: Source subtitle (PDF pages, effective date, rotation/filter notes).
  - Row 4: Wrapped bold header (`height >= 32pt`, Freeze Panes at `A5`, AutoFilter on data range).
  - Data rows: Section rows highlighted (`#FFF2CC`, bold); regular rows zebra-striped (`#F9F9F9` / `#FFFFFF`); wrap-aware dynamic row heights.
  - Footer row: Double top border, live guarded formulas (`COUNT`, `ROWS`, `IF(COUNT(...)>0, AVERAGE(...), 0)`).
  - Footnotes: Original PDF notes preserved beneath the summary row.
- **`98-Metadata`**: Key-value audit sheet linking totals dynamically to `00-DanhMuc`.
- **Zero-Error Policy**: Verify every formula with `verify_workbook.py` (Excel COM or LibreOffice recalculation) — zero `#REF!`, `#DIV/0!`, `#VALUE!`, `#NAME?`, `#N/A`, `#NUM!`.
