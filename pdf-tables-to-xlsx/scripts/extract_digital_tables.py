#!/usr/bin/env python3
"""Step 3a: Extract tables directly from digital (vector text) PDF pages using PyMuPDF find_tables()."""

from __future__ import annotations

import argparse
import json
import re
import unicodedata
from pathlib import Path

import fitz


def clean_cell(val: str | None) -> str:
    if not val:
        return ""
    s = unicodedata.normalize("NFC", str(val))
    s = re.sub(r"\s+", " ", s).strip()
    return s


def is_index_row(row: list[str]) -> bool:
    non_empty = [c for c in row if c]
    if len(non_empty) < 3:
        return False
    return all(re.fullmatch(r"[\[(]?\d+[\])]?", c) for c in non_empty)


def extract_digital_sections(manifest_path: Path, out_dir: Path) -> None:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    pdf_path = Path(manifest["pdf_path"])
    ext_dir = out_dir / "extracted"
    ext_dir.mkdir(parents=True, exist_ok=True)

    digital_secs = [s for s in manifest.get("sections", []) if s.get("mode") == "digital"]
    if not digital_secs:
        print("No digital sections configured in manifest.json.")
        return

    doc = fitz.open(str(pdf_path))
    for sec in digital_secs:
        pages = [int(p) for p in sec.get("pages", [])]
        stitch = bool(sec.get("stitch_split_rows", True))
        skip_idx = bool(sec.get("skip_index_row", True))
        company = sec.get("name", sec.get("id", ""))

        combined_rows: list[list[str]] = []
        headers: list[str] | None = None
        first_page = pages[0]

        for pi, pg in enumerate(pages):
            page = doc[pg - 1]
            found = page.find_tables()
            if not found.tables:
                print(f"  [WARN] Page {pg}: PyMuPDF found 0 tables.")
                continue
            raw_rows = found.tables[0].extract()
            cleaned_rows = [[clean_cell(c) for c in r] for r in raw_rows]
            if not cleaned_rows:
                continue

            if pi == 0:
                headers = cleaned_rows[0]
                body = cleaned_rows[1:]
            else:
                # Drop repeated header if identical to page 1 header
                if headers and cleaned_rows[0] == headers:
                    body = cleaned_rows[1:]
                else:
                    body = cleaned_rows

            for row in body:
                if skip_idx and is_index_row(row):
                    continue
                if not any(row):
                    continue
                if stitch and row[0] == "" and combined_rows and len(row) == len(combined_rows[-1]):
                    prev = combined_rows[-1]
                    for ci in range(len(prev)):
                        if row[ci]:
                            prev[ci] = (prev[ci] + " " + row[ci]).strip()
                else:
                    combined_rows.append(row)

        record = {
            "page": first_page,
            "pages_covered": pages,
            "company": company,
            "tables": [
                {
                    "title": sec.get("title", company),
                    "headers": headers or [],
                    "rows": combined_rows,
                    "footnotes": sec.get("footnotes", []),
                }
            ],
        }
        out_fp = ext_dir / f"p{first_page:03d}.json"
        out_fp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Digital section {sec['id']} (pages {pages}): {len(combined_rows)} rows, {len(headers or [])} cols -> {out_fp.name}")

    doc.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract digital PDF table sections into unified extracted/pXXX.json files.")
    parser.add_argument("--manifest", required=True, help="Path to manifest.json")
    parser.add_argument("--out-dir", required=True, help="Working directory (writes extracted/pXXX.json)")
    args = parser.parse_args()

    extract_digital_sections(Path(args.manifest), Path(args.out_dir))


if __name__ == "__main__":
    main()
