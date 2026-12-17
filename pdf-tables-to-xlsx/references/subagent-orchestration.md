# Subagent Orchestration Guide (Gemini / Claude / GPT)

This skill separates **deterministic engineering** (Python scripts in `scripts/`) from **visual table reading** (parallel vision subagents). Because every page checkpoints independently to `./work/extracted/pXXX.json`, any agent platform can orchestrate Step 4 identically.

First run `plan_batches.py` to generate:
- `./work/batches/plan.json` — full wave & batch plan with per-batch prompts
- `./work/batches/batch_XXX.json` — self-contained prompt payload per worker
- `./work/run_extraction_workflow.py` — ready-to-run workflow script for Antigravity/Gemini

---

## 1. Gemini / Antigravity (`run_workflow` & `invoke_subagent`)

### Large PDFs (≥ 8 scanned pages) — Recommended: `run_workflow`
Call `run_workflow` pointing at the auto-generated `./work/run_extraction_workflow.py`:
- Uses `parallel(wave, run_one_job)` across sequential waves of 8–10 agents.
- Wraps each `await agent(...)` inside `try/except` with **1 automatic retry** so a single transient error never cancels sibling agents in the wave.
- Uses `model="flash"` for crisp ≥ 100 DPI pages and `model="inherit"` (or `"pro"`) for blurry ≤ 80 DPI scans (configured per section via `"tier": "high"` in `manifest.json`).
- Saves every page to `./work/extracted/pXXX.json` immediately on completion and skips already-cached pages on rerun.

### Small PDFs (1–7 scanned pages) — `invoke_subagent`
Launch 1–3 parallel `invoke_subagent` calls (`TypeName="self"`, `Model="flash"` or `"inherit"`), giving each subagent the prompt from `./work/batches/batch_XXX.json` and asking it to save `./work/extracted/pXXX.json`.

---

## 2. Claude Code / Claude Agent SDK (`Agent` / `Task` Tool)

Claude Code natively supports spawning parallel subagents in a single assistant turn:

1. Read `./work/batches/plan.json` to inspect the waves (`wave_1`, `wave_2`, ...).
2. For each wave (5–8 batches at a time):
   - Emit **5–8 parallel `Agent` / `Task` tool calls in one message**.
   - Model selection: use `haiku` or `sonnet` for crisp scans (`tier: "fast"`), and `sonnet` or `opus` for blurry ≤ 80 DPI scans (`tier: "high"`).
   - Give each subagent:
     - The worker rules from `agents/table-extractor-subagent.md`
     - Its batch JSON (`pages`, `image_paths`, `company`, `hint`)
     - Instruction: *"Read the listed JPGs with the Read tool, extract 100% of rows following the contract, write each page to `<work>/extracted/pXXX.json` using the Write tool, and reply ONLY with a 1-line summary of page numbers and row counts."*
3. Keeping the subagent reply to 1 line prevents the main Claude coordinator context from filling up even on 200-page PDFs.
4. If any batch fails or hits a limit, re-run only the missing pages (check with `audit_tables.py`).

---

## 3. OpenAI GPT / Codex CLI / Agents SDK

### Codex / Multi-Agent GPT Environments
1. Register the skill via `SKILL.md` + `agents/openai.yaml` (in `.codex/skills/pdf-tables-to-xlsx/` or `.agents/skills/pdf-tables-to-xlsx/`).
2. Use the same wave pattern from `./work/batches/plan.json`:
   - Spawn 5–8 parallel subagent workers per wave (e.g., `gpt-5-mini` / `gpt-4.1-mini` for `tier: "fast"`, flagship vision model for `tier: "high"`).
   - Pass each worker `agents/table-extractor-subagent.md` + its batch prompt from `./work/batches/batch_XXX.json`.
   - Have each worker write `<work>/extracted/pXXX.json` and return a 1-line completion summary.

### Headless / Custom Python Runner (OpenAI-Compatible Vision API)
If running outside an agent UI with an OpenAI-compatible Vision API key (and user approves cloud API usage), iterate over `./work/batches/batch_XXX.json` with `concurrent.futures.ThreadPoolExecutor(max_workers=6)`, sending base64-encoded images from `pages_upright/pXXX.jpg` with `response_format={"type": "json_object"}` and writing `./work/extracted/pXXX.json`.

---

## 4. Single-Agent Environments (No Subagents — e.g., Claude.ai / ChatGPT Web)

If your runtime does not expose subagent tools:
1. Follow Steps 1–3 normally.
2. In Step 4, loop through `./work/batches/batch_XXX.json` **1 batch (2–3 pages) per turn**, reading the images directly and writing `./work/extracted/pXXX.json` via Python/file tools.
3. Because every page is checkpointed on disk, even if a conversation compacts or restarts, `audit_tables.py` immediately reports which pages remain.

---

## Density & Failure-Recovery Heuristics

| Table Density | Rows / Page | Recommended Pages / Worker | Notes |
|---|---|---|---|
| Light | 1–15 | 4 pages | Fast; low output token footprint |
| Medium | 16–45 | 2 pages | Safe margin for wide 10–17 column tables |
| Dense 2-side | 46–120+ | 1 page | Prevents JSON truncation |
| Ultra-dense (>110 rows) failing 1-page pass | 100+ | **0.5 page** (Left / Right split) | Run `preprocess_pages.py --split-halves <page>` and assign 2 workers (left + right), then merge |
