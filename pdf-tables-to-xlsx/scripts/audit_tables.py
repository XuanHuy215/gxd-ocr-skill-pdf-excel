#!/usr/bin/env python3
"""Step 5: Automated QA audit for extracted PDF tables (coverage, widths, VAT, % change, STT continuity)."""

from __future__ import annotations

import argparse
import json
import re
import statistics
from pathlib import Path


def parse_num(s: str | None) -> float | None:
    if not s:
        return None
    raw = re.sub(r"(?:đồng|VNĐ|VND|vnđ|vnd|đ|₫|\s)", "", str(s).strip(), flags=re.IGNORECASE)
    raw = raw.replace("..", ".")
    if not raw or raw in ("-", "—", "–") or raw.endswith("%"):
        return None
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", raw) or re.fullmatch(r"\d+[.,]\d{3}", raw):
        return float(re.sub(r"[.,]", "", raw))
    if re.fullmatch(r"\d+", raw):
        return float(raw)
    if re.fullmatch(r"\d+[.,]\d{1,2}", raw):
        return float(raw.replace(",", "."))
    return None


def parse_pct(s: str | None) -> float | None:
    if not s:
        return None
    m = re.search(r"([+-]?\d+(?:[.,]\d+)?)\s*%", str(s))
    return float(m.group(1).replace(",", ".")) if m else None


def audit_extracted(manifest_path: Path, extracted_dir: Path, report_path: Path | None = None) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    report: dict = {
        "sections": [],
        "missing_pages": [],
        "empty_pages": [],
        "low_density_outliers": [],
        "bad_row_lengths": [],
        "vat_mismatches": [],
        "pct_mismatches": [],
        "equal_price_diffs": [],
        "stt_jumps": [],
        "totals": {"tables": 0, "rows": 0, "vat_ok": 0, "pct_ok": 0},
    }

    print("=== 1. COVERAGE, WIDTHS & DENSITY AUDIT ===")
    for sec in manifest.get("sections", []):
        sid = sec["id"]
        mode = sec.get("mode", "vision")
        pages = [int(p) for p in sec.get("pages", [])]
        qa = sec.get("qa") or {}
        sec_rows = 0
        col_counts: dict[int, int] = {}
        per_page_counts: list[tuple[int, int]] = []
        stt_seq: list[tuple[int, int]] = []

        # For digital sections combined under first page, check pages[0]
        check_pages = [pages[0]] if (mode == "digital" and (extracted_dir / f"p{pages[0]:03d}.json").exists()) else pages

        for pg in check_pages:
            fp = extracted_dir / f"p{pg:03d}.json"
            if not fp.exists():
                report["missing_pages"].append({"section": sid, "page": pg})
                continue
            data = json.loads(fp.read_text(encoding="utf-8"))
            tables = data.get("tables", [])
            pg_rows = sum(len(t.get("rows", [])) for t in tables)
            per_page_counts.append((pg, pg_rows))
            if not tables or pg_rows == 0:
                report["empty_pages"].append({"section": sid, "page": pg})

            for ti, tbl in enumerate(tables):
                report["totals"]["tables"] += 1
                nh = len(tbl.get("headers", []))
                col_counts[nh] = col_counts.get(nh, 0) + 1
                rows = tbl.get("rows", [])
                sec_rows += len(rows)
                report["totals"]["rows"] += len(rows)

                for ri, r in enumerate(rows):
                    if len(r) != nh:
                        report["bad_row_lengths"].append(
                            {"section": sid, "page": pg, "table": ti, "row": ri + 1, "got": len(r), "expected": nh}
                        )
                    if qa.get("check_stt") and r and re.fullmatch(r"\d+", str(r[0]).strip()):
                        stt_seq.append((pg, int(str(r[0]).strip())))

                    # VAT checksum
                    vc = qa.get("vat_check")
                    if vc and len(r) >= 2:
                        ec, ic = int(vc.get("excl_col", -2)), int(vc.get("incl_col", -1))
                        rates = vc.get("rates", [0.08, 0.10, 0.05])
                        tol = float(vc.get("tolerance", 2))
                        try:
                            p1, p2 = parse_num(r[ec]), parse_num(r[ic])
                        except IndexError:
                            p1, p2 = None, None
                        if p1 is not None and p2 is not None and p1 >= 100:
                            if any(abs(round(p1 * (1.0 + rt)) - p2) <= tol for rt in rates):
                                report["totals"]["vat_ok"] += 1
                            else:
                                report["vat_mismatches"].append(
                                    {"section": sid, "page": pg, "row": ri + 1, "excl": r[ec], "incl": r[ic], "sample": r[:3]}
                                )

                    # Percentage change or markup checksum
                    pc = qa.get("pct_check")
                    if pc:
                        oc, nc, ptc = int(pc["old_col"]), int(pc["new_col"]), int(pc["pct_col"])
                        tol_pp = float(pc.get("tolerance_pp", 0.3))
                        pc_mode = pc.get("mode", "change")
                        if max(oc, nc, ptc) < len(r):
                            p_old, p_new, pct = parse_num(r[oc]), parse_num(r[nc]), parse_pct(r[ptc])
                            if p_old and p_new and pct is not None:
                                if pc_mode == "markup":
                                    ok = abs(round(p_old * (1.0 + pct / 100.0)) - p_new) <= max(5.0, p_old * 0.002)
                                else:
                                    exp = (p_new - p_old) / p_old * 100.0
                                    ok = abs(exp - pct) <= tol_pp
                                if ok:
                                    report["totals"]["pct_ok"] += 1
                                else:
                                    report["pct_mismatches"].append(
                                        {"section": sid, "page": pg, "row": ri + 1, "old": r[oc], "new": r[nc], "pct": r[ptc]}
                                    )

                    # Multi-column equal price consistency
                    eq_cols = qa.get("equal_price_cols")
                    if eq_cols:
                        vals = [parse_num(r[c]) for c in eq_cols if c < len(r)]
                        non_null = [v for v in vals if v is not None]
                        if len(non_null) >= 2 and len(set(non_null)) > 1:
                            report["equal_price_diffs"].append(
                                {"section": sid, "page": pg, "row": ri + 1, "vals": [r[c] for c in eq_cols if c < len(r)]}
                            )

        # Low-density outlier check (ignore first/last page of multi-page sections)
        if len(per_page_counts) >= 4:
            mid_counts = [cnt for _, cnt in per_page_counts[1:-1] if cnt > 0]
            if mid_counts:
                med = statistics.median(mid_counts)
                for pg, cnt in per_page_counts[:-1]:
                    if med >= 12 and cnt < med * 0.25:
                        report["low_density_outliers"].append(
                            {"section": sid, "page": pg, "rows": cnt, "section_median": med}
                        )

        # STT continuity check
        if qa.get("check_stt") and len(stt_seq) >= 2:
            for i in range(1, len(stt_seq)):
                pg_prev, n_prev = stt_seq[i - 1]
                pg_cur, n_cur = stt_seq[i]
                if n_cur != n_prev + 1 and n_cur != 1:
                    report["stt_jumps"].append(
                        {"section": sid, "from": [pg_prev, n_prev], "to": [pg_cur, n_cur]}
                    )

        report["sections"].append(
            {"id": sid, "pages": len(pages), "rows": sec_rows, "col_counts": col_counts}
        )
        print(f"  {sid:22s} | pages={len(pages):2d} | rows={sec_rows:4d} | cols={col_counts}")

    print("\n=== 2. QA SUMMARY ===")
    print(f"  Total tables: {report['totals']['tables']} | Total rows: {report['totals']['rows']}")
    print(f"  Missing pages:        {len(report['missing_pages'])} {report['missing_pages'][:10]}")
    print(f"  Empty pages:          {len(report['empty_pages'])} {report['empty_pages'][:10]}")
    print(f"  Low-density outliers: {len(report['low_density_outliers'])} {report['low_density_outliers'][:10]}")
    print(f"  Bad row lengths:      {len(report['bad_row_lengths'])} {report['bad_row_lengths'][:10]}")
    print(f"  VAT checksum:         {report['totals']['vat_ok']} OK, {len(report['vat_mismatches'])} mismatches")
    print(f"  % change checksum:    {report['totals']['pct_ok']} OK, {len(report['pct_mismatches'])} mismatches")
    print(f"  Equal-price diffs:    {len(report['equal_price_diffs'])}")
    print(f"  STT jumps:            {len(report['stt_jumps'])}")

    if report_path:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nFull QA report written to: {report_path}")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Run automated QA checksums and continuity audits on extracted tables.")
    parser.add_argument("--manifest", required=True, help="Path to manifest.json")
    parser.add_argument("--extracted-dir", required=True, help="Directory containing pXXX.json files")
    parser.add_argument("--report", help="Optional path to save qa_report.json")
    args = parser.parse_args()

    audit_extracted(Path(args.manifest), Path(args.extracted_dir), Path(args.report) if args.report else None)


if __name__ == "__main__":
    main()
