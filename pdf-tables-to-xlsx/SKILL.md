---
name: pdf-tables-to-xlsx
description: >-
  Convert complex, multi-page, scanned, rotated, or mixed digital/image PDF tables into clean,
  formula-driven, multi-sheet Excel (.xlsx) workbooks using visual orientation audit, image
  preprocessing (90°/180°/270° rotation + HSV red-stamp filtering), parallel vision subagents
  (compatible with Gemini/Antigravity, Claude Code/Claude, and GPT/Codex), automated mathematical
  QA checksums (VAT, % change, STT continuity), and Excel formula recalculation verification.
  Use this skill whenever the user asks to convert tables from a PDF to Excel/XLSX—especially
  multi-page scanned PDFs, Vietnamese construction price bulletins (Thông báo giá VLXD, Phụ lục
  báo giá), supplier catalogs, financial/engineering schedules, BOQs, or any PDF with rotated
  pages, red stamps, dense 2-column side-by-side tables, or low-DPI scans—even if the user simply
  says "chuyển bảng trong PDF này sang Excel/xlsx", "bóc tách bảng giá PDF ra xlsx", or "extract
  all tables from this PDF to spreadsheet".
---

# PDF Tables to XLSX — Multi-Agent Vision Pipeline

Convert any digital, scanned, or mixed PDF containing tabular data (from 1 page to 200+ pages) into an executive-grade, filterable, multi-sheet `.xlsx` workbook with mathematically verified numbers and live Excel formulas.

Designed to work identically across **Gemini / Antigravity**, **Claude Code / Claude**, and **OpenAI GPT / Codex**, leveraging parallel vision subagents for speed and accuracy.

## Prerequisites

Python 3.10+ with:
```bash
pip install pymupdf opencv-python pillow numpy openpyxl
```
*(Optional on Windows for live formula verification & PNG previews: `pip install pywin32` with Microsoft Excel, or LibreOffice `soffice` on macOS/Linux.)*

---

## Core 7-Step Pipeline

### Step 1 — Inspect the PDF & Build Visual Contact Sheets

Never feed a multi-page PDF blindly into OCR. Scanned government bulletins and supplier packets frequently mix portrait/landscape orientations, embed 90°/180°/270° rotated scans inside upright pages, and include non-table pages (cover letters, signatures, certificates).

Run [scripts/inspect_pdf.py](./scripts/inspect_pdf.py):
```bash
python "<SKILL_DIR>/scripts/inspect_pdf.py" --pdf "<input.pdf>" --out-dir "./work"
```

This produces:
- `./work/pdf_inspection.json`: per-page text length, embedded image dimensions/native DPI, `/Rotate` flag, and preliminary `digital` vs `scanned` classification.
- `./work/contact_sheets/sheet_001_016.jpg`, ...: 4×4 numbered thumbnail grids of every page.

**Inspect the contact sheets visually** (read them with your image/file reader) to build `./work/manifest.json` (schema in [references/json-schemas.md](./references/json-schemas.md)):
1. Identify every **section / supplier / table group** and its page numbers. Skip non-table pages (cover pages, letters, signature-only pages).
2. Classify each table page as `digital` (real searchable Unicode text — NOT garbled legacy OCR text!) or `vision` (scanned image or garbled OCR layer).
3. Record exact **clockwise visual rotation needed** (`0`, `90`, `180`, `270`) for every rotated/upside-down page.
4. Flag pages where red stamps overlap text (`red_stamp_pages`) vs colorful catalog tables (`color_catalog_pages`, where red filtering must stay OFF so colored backgrounds/text stay intact).

---

### Step 2 — Render Upright Preprocessed Page Images

Run [scripts/preprocess_pages.py](./scripts/preprocess_pages.py):
```bash
python "<SKILL_DIR>/scripts/preprocess_pages.py" --manifest "./work/manifest.json" --out-dir "./work"
```

This script:
- Renders every `vision` page cleanly (~2200–2600 px long edge, JPEG Q92) and applies exact `0°/90°/180°/270°` rotation.
- Applies **selective HSV red-stamp suppression** on `red_stamp_pages` (erasing red stamp ink while darkening overlapping black text so digits under stamps become sharp) and mild Unsharp Mask sharpening on grayscale/standard scans.
- Generates `./work/verify_rotations.jpg` containing thumbnails of all rotated pages.

**Always inspect `./work/verify_rotations.jpg` before extraction** to confirm 100% of rotated pages are upright. Fixing one wrong rotation here prevents wasting an entire extraction batch.

---

### Step 3 — Extract Digital Pages Directly & Pilot-Test Vision Pages

1. **Digital pages (zero OCR error):** Run [scripts/extract_digital_tables.py](./scripts/extract_digital_tables.py) for pages marked `mode: "digital"` in `manifest.json`. It uses PyMuPDF `find_tables()`, stitches rows split across page breaks, normalizes Unicode NFC, and writes `./work/extracted/pXXX.json`.
2. **Pilot test (for PDFs > 10 scanned pages):** Before fanning out across dozens of pages, run **1 small pilot wave (2–4 hardest pages)**: the lowest-DPI scan, a 2-column side-by-side table, a red-stamped page, and a rowspan-heavy page. Verify the pilot JSON against the source images and adjust section hints (exact column counts, unstacking rules, model tier for blurry ≤ 80 DPI scans) before launching full extraction.

---

### Step 4 — Parallel Subagent Vision Extraction (Checkpointed)

Use [scripts/plan_batches.py](./scripts/plan_batches.py) to partition all `vision` pages into density-aware subagent batches:
```bash
python "<SKILL_DIR>/scripts/plan_batches.py" --manifest "./work/manifest.json" --out-dir "./work" --wave-size 8
```

Why batch sizing matters:
- **Ultra-dense 2-column side-by-side tables (60–120 rows/page):** assign **1 page per subagent** so the model never hits output token limits or truncates rows.
- **Medium tables (25–45 rows/page):** assign **2 pages per subagent**.
- **Light tables (10–15 rows/page):** assign **4 pages per subagent**.
- **Blurry low-DPI scans (≤ 80 DPI):** assign a higher-tier vision model (`inherit`/`pro` on Gemini, `sonnet`/`opus` on Claude, flagship vision model on GPT); use fast tier (`flash` / `haiku` / `mini`) on crisp ≥ 100 DPI pages for 3–5× higher throughput.

Execute the batches using the adapter matching your current platform — read **[references/subagent-orchestration.md](./references/subagent-orchestration.md)** and pass **[agents/table-extractor-subagent.md](./agents/table-extractor-subagent.md)** as the worker prompt contract:
- **Gemini / Antigravity:** Execute the generated `./work/run_extraction_workflow.py` via `run_workflow` (runs waves of 8–10 parallel agents with 1-retry error isolation and immediate per-page checkpointing to `./work/extracted/pXXX.json`).
- **Claude Code / Claude:** Dispatch 5–8 parallel `Agent` (or `Task`) subagent calls per wave using `./work/batches/batch_XXX.json`; each subagent reads its page JPGs and writes `./work/extracted/pXXX.json` directly so the coordinator context stays clean.
- **OpenAI GPT / Codex:** Dispatch parallel subagent workers with `agents/table-extractor-subagent.md` + each batch file, or run waves sequentially in single-agent environments.

Because every page saves immediately to `./work/extracted/pXXX.json`, re-running after any interruption automatically skips all completed pages.

---

### Step 5 — Automated Mathematical & Continuity QA Audit

Never skip quantitative QA. Run [scripts/audit_tables.py](./scripts/audit_tables.py):
```bash
python "<SKILL_DIR>/scripts/audit_tables.py" --manifest "./work/manifest.json" --extracted-dir "./work/extracted" --report "./work/qa_report.json"
```

The auditor automatically checks (details in [references/qa-and-formatting.md](./references/qa-and-formatting.md)):
1. **Coverage & empty pages:** flags missing JSONs, 0-row pages, or pages with suspiciously low row counts compared to sibling pages in the same section.
2. **Column-width consistency:** catches any row whose column count differs from its table's header length.
3. **Mathematical checksums (when configured in `manifest.json` or auto-detected):**
   - **VAT check:** `incl_vat ≈ round(excl_vat × (1 + vat_rate))` (supports 5%, 8%, 10% rates).
   - **Percentage change check:** `pct ≈ (new_price - old_price) / old_price`.
   - **Multi-column price equality check** (for tables duplicating prices across delivery tiers).
4. **Sequential STT continuity:** flags skipped/jumping row numbers across multi-page tables.

**Recovery loop for flagged pages:**
- If an ultra-dense 2-side page returns 0 or truncated rows, split the image vertically into left/right halves using `preprocess_pages.py --split-halves <page>` and dispatch 2 focused subagents (left half + right half), then re-run `audit_tables.py`.
- If a single cell fails a checksum, inspect the source JPG visually and patch that exact value in `./work/extracted/pXXX.json` (or in `workbook_config.json` overrides).

---

### Step 6 — Build Formatted Multi-Sheet `.xlsx` Workbook

Create `./work/workbook_config.json` mapping sections (or sub-tables with uniform column schemas) to clean worksheet definitions (schema in [references/json-schemas.md](./references/json-schemas.md)), then run [scripts/build_workbook.py](./scripts/build_workbook.py):
```bash
python "<SKILL_DIR>/scripts/build_workbook.py" --config "./work/workbook_config.json" --extracted-dir "./work/extracted" --out "<output.xlsx>"
```

Workbook standards enforced automatically:
- **Uniform columns per sheet:** Split multi-schema suppliers into dedicated schema-uniform sheets (e.g., `16a-BM-OngPVCU`, `16b-BM-PhuTungPVCU`) so Excel AutoFilter works on every sheet.
- **Real Excel data types:** Parse Vietnamese/English price strings (`1.021.818`, `4.489.815 đ`, `1,250,000`) into real numeric values (`#,##0`) and percentages into real ratios (`0.0%`), while preserving dimension/spec strings (`1/2`, `12-1`, `21 x 1,0mm`) as text so Excel never corrupts them into dates.
- **Navigation & Live Formulas:** Generates `00-DanhMuc` (master index with clickable hyperlinks to every sheet + live `=ROWS(...)`, `=COUNT(...)`, `=SUM(...)` formulas), `← Về Danh mục` back-links on every sheet, live summary footer rows (`COUNT`, `ROWS`, guarded `IF(COUNT>0, AVERAGE(...), 0)`), and `98-Metadata`.
- **Professional styling:** Palette X1 (`#2C3E50` dark navy headers, `#FFF2CC` yellow section rows, subtle zebra stripes, explicit wrap-aware row heights, Freeze Panes, Landscape fit-to-1-page-wide print setup).

---

### Step 7 — Live Formula Recalculation & Visual Verification

Run [scripts/verify_workbook.py](./scripts/verify_workbook.py):
```bash
python "<SKILL_DIR>/scripts/verify_workbook.py" --xlsx "<output.xlsx>" --preview-dir "./work/previews" --preview-sheets "00-DanhMuc"
```

This script verifies:
1. All formula strings have valid syntax and existing sheet references.
2. Zero right-aligned price cells remained unparsed as strings.
3. Recalculates every formula via **Microsoft Excel COM** (Windows) or **LibreOffice** (cross-platform), confirms **0 Excel errors** (`#REF!`, `#DIV/0!`, `#VALUE!`, `#NAME?`, `#N/A`, `#NUM!`), and writes verified cached values back into the `.xlsx`.
4. Renders preview PNGs of sample sheets so you can inspect them visually for zero `###` overflow or text clipping before delivering the file.

---

## Reference Index

- [agents/table-extractor-subagent.md](./agents/table-extractor-subagent.md) — Exact worker prompt template and JSON extraction contract for all vision subagents.
- [references/subagent-orchestration.md](./references/subagent-orchestration.md) — Platform adapters for Gemini/Antigravity, Claude Code/Claude, OpenAI GPT/Codex, and single-agent fallback.
- [references/json-schemas.md](./references/json-schemas.md) — Full schemas and examples for `manifest.json`, `pXXX.json`, and `workbook_config.json`.
- [references/qa-and-formatting.md](./references/qa-and-formatting.md) — Mathematical checksum rules, OCR normalization rules, and Excel palette specifications.
