---
name: checkpoint-export
description: >-
  Deterministically exports the current or specified Antigravity conversation
  transcript into checkpoints/checkpoint_NN_<slug>_log.md matching the exact
  engineering checkpoint schema (metadata header, Quick Index of User Queries,
  Full Chronological Log with tool calls/results/responses, and Current
  Workspace Artifact Snapshot), updates checkpoints/README.md, and validates
  the exported file. Use whenever the user asks to export, save, or archive a
  conversation as a checkpoint.
---

# Checkpoint Export (`checkpoint-export`)

Use the bundled pure-Python stdlib script [export_checkpoint.py](./scripts/export_checkpoint.py) so every conversation checkpoint uses the exact same deterministic schema, auto-incremented numbering, timezone formatting, truncation rules, and workspace artifact snapshot.

## Deterministic Procedure

1. **Collect inputs from session context:**
   - `<CONV_ID>`: current Conversation ID (from `<user_information>` metadata).
   - `<WORKSPACE>`: workspace root path (e.g., `/path/to/repo`).
   - `<SLUG>`: concise lowercase `snake_case` topic slug (e.g., `phase2_simp_rev3_cad`).
   - `<TITLE>`: concise human-readable summary title for the checkpoint header.
   - `<DELIVERABLES>`: comma-separated summary of key files/results produced.

2. **Run the deterministic exporter (auto-assigns next `NN`):**
   ```sh
   python3 ~/.gemini/antigravity-cli/skills/checkpoint-export/scripts/export_checkpoint.py \
     --conversation-id "<CONV_ID>" \
     --workspace "<WORKSPACE>" \
     --slug "<SLUG>" \
     --title "<TITLE>" \
     --deliverables "<DELIVERABLES>" \
     --print-json
   ```
   - Optional flags: `--number <INT>` (override auto-increment), `--transcript <PATH>` (explicit JSONL path), `--max-output-chars 0` (disable 6,000-char tool output truncation), `--tz-offset 5.5 --tz-label IST`.
   - Always prefer `transcript_full.jsonl` (selected automatically by the script with fallback to `transcript.jsonl`).

3. **Update `<WORKSPACE>/checkpoints/README.md`:**
   - Add a row for the newly generated `checkpoint_NN_<slug>_log.md` using the exact `events` count and `size_kb` printed by step 2.
   - If `checkpoints/README.md` does not exist yet in a new project, create a concise index table pointing to the exported checkpoint.

4. **Verify output integrity:**
   ```sh
   python3 -c "
   from pathlib import Path
   p = Path('<OUTPUT_PATH>')
   txt = p.read_text(encoding='utf-8')
   for h in ('# Conversation & Engineering Checkpoint Log —', '## Quick Index of User Queries', '## Full Chronological Log', '## Current Workspace Artifact Snapshot'):
       assert h in txt, f'Missing header: {h}'
   in_fence = None
   for ln in txt.splitlines():
       if ln.startswith('\`\`\`'):
           tok = ln[:len(ln)-len(ln.lstrip('\`'))]
           if in_fence is None: in_fence = tok
           elif tok == in_fence and ln.strip() == tok: in_fence = None
   assert in_fence is None, f'Unclosed code fence: {in_fence}'
   print('PASS:', p, len(txt), 'chars')
   "
   ```
   Confirm the command prints `PASS` and check that the filename and event count match the JSON output from step 2.

## Formatting Guarantees

- **Zero hand-editing of transcripts:** always generate via `scripts/export_checkpoint.py`.
- **No content silently dropped on mixed turns:** if a `PLANNER_RESPONSE` contains both text and `tool_calls`, both are emitted.
- **Safe fencing:** dynamically widens fence length (e.g., ```` ````text ````) when tool outputs contain triple backticks.
- **Self-excluding snapshot:** the artifact table excludes the checkpoint file being written so sizes stay reproducible on re-run.
