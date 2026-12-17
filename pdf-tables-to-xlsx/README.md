# `pdf-tables-to-xlsx` — Multi-Agent PDF Table to Excel Skill

A portable, cross-model Agent Skill for converting complex multi-page PDF tables (digital, scanned, rotated 90°/180°/270°, red-stamped, 75–100 DPI, 2-column side-by-side) into verified, formula-driven multi-sheet `.xlsx` workbooks.

Works across **Gemini / Antigravity**, **Claude Code / Claude.ai**, and **OpenAI GPT / Codex**.

## Quick Installation

### 1. Python Dependencies
```bash
pip install pymupdf opencv-python pillow numpy openpyxl
# Optional on Windows for Excel COM live formula recalculation & PNG preview:
pip install pywin32
```

### 2. Install the Skill Folder
Unzip `pdf-tables-to-xlsx.zip` so `SKILL.md` sits directly at `<skills_root>/pdf-tables-to-xlsx/SKILL.md`:

| Platform / Model | Install Path |
|---|---|
| **Antigravity / Gemini** (global) | `~/.gemini/config/skills/pdf-tables-to-xlsx/` |
| **Claude Code** (global) | `~/.claude/skills/pdf-tables-to-xlsx/` |
| **Claude.ai** (Custom Skill) | Upload `pdf-tables-to-xlsx.zip` in Settings → Capabilities → Skills |
| **OpenAI Codex / GPT** (global) | `~/.codex/skills/pdf-tables-to-xlsx/` (or project `.agents/skills/pdf-tables-to-xlsx/`) |

## Included Scripts (`scripts/`)
1. `inspect_pdf.py` — Classifies every PDF page (digital vs scan, native DPI, `/Rotate`) and generates 4×4 numbered contact sheets.
2. `preprocess_pages.py` — Applies `0°/90°/180°/270°` rotations, selective HSV red-stamp filtering, sharpening, optional left/right half-splitting, and creates `verify_rotations.jpg`.
3. `extract_digital_tables.py` — Direct PyMuPDF table extraction for digital PDF pages with cross-page split-row stitching.
4. `plan_batches.py` — Generates density-aware parallel subagent batch plans (`batches/plan.json`, `batches/batch_XXX.json`) plus a ready-to-run Antigravity `run_extraction_workflow.py`.
5. `audit_tables.py` — Runs automated QA checks (coverage, column widths, VAT 5%/8%/10% checksum, `% change` checksum, STT continuity).
6. `build_workbook.py` — Builds a styled multi-sheet `.xlsx` with real numeric prices/percentages, AutoFilter, Freeze Panes, live formulas, two-way hyperlinks (`00-DanhMuc`), and `98-Metadata`.
7. `verify_workbook.py` — Validates formula references, runs Microsoft Excel COM or LibreOffice live recalculation (zero errors), updates cached values, and renders preview PNGs.
