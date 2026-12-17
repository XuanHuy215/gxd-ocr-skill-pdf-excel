#!/usr/bin/env python3
"""Step 3b/4: Generate density-aware parallel subagent batch plans and an Antigravity run_workflow script."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

DENSITY_PAGES_PER_BATCH = {
    "light": 4,
    "medium": 2,
    "dense": 1,
    "dense_2side": 1,
}


def build_worker_prompt(job: dict, out_dir: Path, write_direct: bool) -> str:
    img_lines = "\n".join(f"- Page {p}: {img}" for p, img in zip(job["pages"], job["image_paths"]))
    if write_direct:
        delivery = (
            f"Write one UTF-8 JSON file per page directly to `{out_dir.resolve()}/extracted/p{{page:03d}}.json` "
            f'with keys `page`, `company` ("{job["company"]}"), and `tables` (array of {{title, headers, rows, footnotes}}). '
            f"Then reply with ONLY a 1-line status summary listing page numbers and row counts."
        )
    else:
        delivery = "Return the complete JSON object matching the required schema via your structured finish tool."

    return f"""Extract 100% of tabular data accurately from the following upright page image(s) using your file/image reader (read all listed images in parallel; do not run shell commands):
{img_lines}

Mandatory extraction rules:
1. Transcribe every digit, unit price (preserving printed thousand/decimal separators), code, dimension, and Unicode NFC diacritic with 100% fidelity. Never summarize or omit rows.
2. Every row in `rows` MUST have the exact same column count as `headers` (use "" for empty cells).
3. Flatten multi-tier column headers into a single descriptive `headers` array; skip column-index rows such as `[1] [2]` or `(1) (2)`.
4. Expand vertical merges (`rowspan`) and ditto marks (`"`, `-`) down into every covered data row.
5. Keep section/group header rows (Roman numerals, A/B, category banners) as rows in `rows`.
6. If a page has 2+ distinct stacked tables, return multiple items in `tables`. If a page has only a repeated header and footnotes with no data rows, return `"rows": []` and capture `footnotes`.
7. Section-specific guidance ({job["company"]}): {job["hint"]}

Output instruction: {delivery}"""


def generate_workflow_py(plan: dict, out_dir: Path) -> str:
    plan_json_path = str((out_dir / "batches" / "plan.json").resolve())
    ext_dir_path = str((out_dir / "extracted").resolve())
    return f'''"""Auto-generated Antigravity/Gemini run_workflow script for parallel vision table extraction."""
import json
from pathlib import Path

PLAN = json.loads(Path(r"{plan_json_path}").read_text(encoding="utf-8"))
OUT_DIR = Path(r"{ext_dir_path}")
OUT_DIR.mkdir(parents=True, exist_ok=True)

SCHEMA = {{
    "type": "object",
    "properties": {{
        "pages": {{
            "type": "array",
            "items": {{
                "type": "object",
                "properties": {{
                    "page": {{"type": "integer"}},
                    "tables": {{
                        "type": "array",
                        "items": {{
                            "type": "object",
                            "properties": {{
                                "title": {{"type": "string"}},
                                "headers": {{"type": "array", "items": {{"type": "string"}}}},
                                "rows": {{
                                    "type": "array",
                                    "items": {{"type": "array", "items": {{"type": "string"}}}},
                                }},
                                "footnotes": {{"type": "array", "items": {{"type": "string"}}}},
                            }},
                            "required": ["title", "headers", "rows"],
                        }},
                    }},
                }},
                "required": ["page", "tables"],
            }},
        }}
    }},
    "required": ["pages"],
}}

TIER_TO_MODEL = {{"fast": "flash", "high": "inherit"}}

async def run_one_job(job):
    pending = [p for p in job["pages"] if not (OUT_DIR / f"p{{p:03d}}.json").exists()]
    if not pending:
        log(f"[SKIP] {{job['id']}} (cached)")
        return {{"id": job["id"], "status": "cached"}}

    model = TIER_TO_MODEL.get(job.get("tier", "fast"), "flash")
    last_err = None
    for attempt in range(2):
        try:
            res = await agent(
                job["prompt_structured"],
                schema=SCHEMA,
                role=job["id"] + (" (retry)" if attempt else ""),
                type_name="self",
                model=model,
            )
            saved = []
            for pdata in res.get("pages", []):
                pno = int(pdata["page"])
                rec = {{
                    "page": pno,
                    "company": job["company"],
                    "tables": pdata.get("tables", []),
                }}
                (OUT_DIR / f"p{{pno:03d}}.json").write_text(
                    json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                saved.append((pno, len(rec["tables"]), sum(len(t.get("rows", [])) for t in rec["tables"])))
            log(f"[OK] {{job['id']}}: {{saved}}")
            return {{"id": job["id"], "status": "ok", "saved": saved}}
        except Exception as exc:
            last_err = str(exc)
            log(f"[WARN] {{job['id']}} attempt {{attempt + 1}} failed: {{last_err[:180]}}")
    log(f"[FAIL] {{job['id']}}: {{last_err[:200]}}")
    return {{"id": job["id"], "status": "fail", "error": last_err}}

failed = []
for w_idx, wave in enumerate(PLAN["waves"], start=1):
    phase(f"Wave {{w_idx}}/{{len(PLAN['waves'])}} ({{wave[0]['id']}} .. {{wave[-1]['id']}})")
    results = await parallel(wave, run_one_job)
    for r in results:
        if r["status"] == "fail":
            failed.append(r["id"])

log(f"EXTRACTION COMPLETE. Total batches={{PLAN['total_batches']}}, failed={{len(failed)}}: {{failed}}")
'''


def plan_batches(manifest_path: Path, out_dir: Path, wave_size: int = 8) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    pages_dir = (out_dir / "pages_upright").resolve()
    ext_dir = (out_dir / "extracted").resolve()
    batches_dir = out_dir / "batches"
    batches_dir.mkdir(parents=True, exist_ok=True)

    jobs: list[dict] = []
    batch_num = 1
    for sec in manifest.get("sections", []):
        if sec.get("mode", "vision") != "vision":
            continue
        sec_pages = [int(p) for p in sec.get("pages", []) if not (ext_dir / f"p{int(p):03d}.json").exists()]
        if not sec_pages:
            continue
        density = sec.get("density", "medium")
        ppb = int(sec.get("pages_per_batch", DENSITY_PAGES_PER_BATCH.get(density, 2)))
        tier = sec.get("tier", "fast")
        hint = sec.get("hint", "Extract all rows and columns faithfully.")
        if sec.get("expected_cols"):
            hint = f"Expected exact column count: {sec['expected_cols']}. " + hint

        for i in range(0, len(sec_pages), ppb):
            chunk = sec_pages[i : i + ppb]
            job_id = f"B{batch_num:03d}_{sec['id']}_p{chunk[0]:03d}"
            job = {
                "id": job_id,
                "section_id": sec["id"],
                "company": sec.get("name", sec["id"]),
                "pages": chunk,
                "image_paths": [str(pages_dir / f"p{p:03d}.jpg") for p in chunk],
                "density": density,
                "tier": tier,
                "hint": hint,
            }
            job["prompt_structured"] = build_worker_prompt(job, out_dir, write_direct=False)
            job["prompt_file_writer"] = build_worker_prompt(job, out_dir, write_direct=True)
            (batches_dir / f"{job_id}.json").write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
            jobs.append(job)
            batch_num += 1

    waves = [jobs[i : i + wave_size] for i in range(0, len(jobs), wave_size)]
    plan = {
        "total_batches": len(jobs),
        "total_pending_pages": sum(len(j["pages"]) for j in jobs),
        "wave_size": wave_size,
        "total_waves": len(waves),
        "waves": waves,
    }
    plan_path = batches_dir / "plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    wf_path = out_dir / "run_extraction_workflow.py"
    wf_path.write_text(generate_workflow_py(plan, out_dir), encoding="utf-8")

    print(f"Planned {len(jobs)} batches across {len(waves)} wave(s) ({plan['total_pending_pages']} pending vision pages).")
    print(f"  Generic batch plan (Claude / GPT / Codex): {plan_path}")
    print(f"  Antigravity run_workflow script (Gemini):  {wf_path}")
    return plan


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate parallel subagent extraction batches and workflow script.")
    parser.add_argument("--manifest", required=True, help="Path to manifest.json")
    parser.add_argument("--out-dir", required=True, help="Working directory")
    parser.add_argument("--wave-size", type=int, default=8, help="Concurrent subagents per wave (default: 8)")
    args = parser.parse_args()

    plan_batches(Path(args.manifest), Path(args.out_dir), wave_size=args.wave_size)


if __name__ == "__main__":
    main()
