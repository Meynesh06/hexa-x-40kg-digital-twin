#!/usr/bin/env python3
"""
Deterministic Antigravity Conversation Checkpoint Exporter (Pure Python 3 Stdlib).

Converts an Antigravity `transcript_full.jsonl` (or `transcript.jsonl`) log into a
chronological Markdown engineering checkpoint matching `checkpoints/checkpoint_01..03`:
  - Metadata header (Conversation ID, Transcript Source, Created TS, Workspace, Deliverables)
  - ## Quick Index of User Queries
  - ## Full Chronological Log (Prompts, Tool Calls, Results & Responses)
  - ## Current Workspace Artifact Snapshot

Zero third-party dependencies. 100% deterministic formatting and auto-numbering.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

PRIORITY_DIRS = ("research", "model", "cad", "sim", "outputs", "checkpoints")
SKIP_DIR_NAMES = {".git", ".venv", "venv", "node_modules", "__pycache__", ".DS_Store"}
CHECKPOINT_NUM_RE = re.compile(r"^checkpoint_(\d+)_.*\.md$")


def make_tz(offset_hours: float) -> timezone:
    return timezone(timedelta(hours=offset_hours))


def format_ts(ts: str | None, tz: timezone, tz_label: str) -> str:
    if not ts:
        return f"unknown {tz_label}"
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(tz)
    return dt.strftime(f"%Y-%m-%d %H:%M:%S {tz_label}")


def sanitize_slug(raw: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", raw.strip().lower()).strip("_")
    if not slug:
        raise ValueError(f"Slug resolves to empty string: {raw!r}")
    return slug


def next_checkpoint_number(checkpoints_dir: Path) -> int:
    highest = 0
    if checkpoints_dir.exists():
        for fp in checkpoints_dir.iterdir():
            if not fp.is_file():
                continue
            m = CHECKPOINT_NUM_RE.match(fp.name)
            if m:
                highest = max(highest, int(m.group(1)))
    return highest + 1


def unwrap_user_request(text: str) -> str:
    m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", text, flags=re.S)
    body = m.group(1) if m else text
    return body.replace("\r\n", "\n").replace("\r", "\n").strip()


def preview_user_query(body: str) -> str:
    if "# Role & Mission" in body and "8 verified defects" in body:
        return "Role & Mission: Fix 8 verified defects (P0 -> P3) strictly one item at a time using ReAct protocol (Items 1-8 + End-to-End Regression Gate)"
    first_heading = None
    for ln in body.splitlines():
        s = ln.strip()
        if not s:
            continue
        if s.startswith("#"):
            first_heading = s.lstrip("#").strip()
            break
    if first_heading and len(body) > 300:
        return (first_heading[:140] + "...") if len(first_heading) > 140 else first_heading
    one_line = " ".join(ln.strip() for ln in body.splitlines() if ln.strip())
    return (one_line[:140] + "...") if len(one_line) > 140 else one_line


def format_tool_call(tc: dict[str, Any]) -> str:
    name = tc.get("name", "unknown")
    args = tc.get("args") or {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except Exception:
            return f"- **`{name}`**: {args[:240]}"
    if name == "run_command":
        summary = args.get("toolSummary", "")
        cmd = (args.get("CommandLine") or "").replace("\r\n", "\n").strip()
        bypass = " [BypassSandbox=True]" if args.get("BypassSandbox") else ""
        if "\n" in cmd:
            first_lines = cmd.splitlines()
            cmd_fmt = " / ".join(ln.strip() for ln in first_lines[:3])
            if len(first_lines) > 3:
                cmd_fmt += f" ... ({len(first_lines)} lines)"
            return f"- **`run_command`**{bypass}: [{summary}] `{cmd_fmt}`"
        return f"- **`run_command`**{bypass}: [{summary}] `{cmd}`"
    if name == "read_file":
        p = args.get("Path", "")
        s, e = args.get("StartLine"), args.get("EndLine")
        rng = f" (L{s or 1}–L{e or 'end'})" if (s is not None or e is not None) else ""
        return f"- **`read_file`**: `{p}`{rng}"
    if name == "edit_file":
        p = args.get("Path", "")
        edits = args.get("Edits")
        if isinstance(edits, list):
            return f"- **`edit_file`**: `{p}` ({len(edits)} edits)"
        return f"- **`edit_file`**: `{p}` (1 edit)"
    if name == "write_file":
        p = args.get("Path", "")
        c = args.get("Content") or ""
        return f"- **`write_file`**: `{p}` ({len(c)} chars)"
    if name in ("exit_plan_mode", "enter_plan_mode"):
        payload = args.get("plan") or args.get("reason") or ""
        return f"- **`{name}`**: ({len(payload)} chars)"
    if name == "update_steps":
        steps = args.get("steps") or []
        done = sum(1 for st in steps if st.get("status") == "done")
        in_prog = [st.get("title", "") for st in steps if st.get("status") == "in_progress"]
        label = ", ".join(in_prog) if in_prog else "all done"
        return f"- **`update_steps`**: {done}/{len(steps)} done (active: {label})"
    return f"- **`{name}`**: {json.dumps(args, ensure_ascii=False)[:240]}"


def choose_fence(text: str) -> tuple[str, str]:
    max_run = 0
    for m in re.finditer(r"`+", text):
        max_run = max(max_run, len(m.group(0)))
    ticks = "`" * max(3, max_run + 1)
    return f"{ticks}text", ticks


def truncate_text(text: str, max_chars: int) -> str:
    if max_chars <= 0 or len(text) <= max_chars:
        return text
    head = int(max_chars * 0.60)
    tail = max_chars - head
    dropped = len(text) - max_chars
    return text[:head] + f"\n\n... [truncated {dropped:,} chars] ...\n\n" + text[-tail:]


def collect_artifact_paths(workspace: Path, exclude_paths: set[Path]) -> list[Path]:
    resolved_excludes = {p.resolve() for p in exclude_paths}
    seen: set[Path] = set()
    ordered: list[Path] = []

    def add_file(fp: Path) -> None:
        rp = fp.resolve()
        if rp in seen or rp in resolved_excludes:
            return
        seen.add(rp)
        ordered.append(fp)

    for root_file in sorted(p for p in workspace.iterdir() if p.is_file()):
        if root_file.name.startswith(".") or root_file.name == "spooles.out":
            continue
        add_file(root_file)

    priority_existing = [workspace / d for d in PRIORITY_DIRS if (workspace / d).is_dir()]
    other_dirs = sorted(
        p for p in workspace.iterdir()
        if p.is_dir() and p.name not in PRIORITY_DIRS and p.name not in SKIP_DIR_NAMES and not p.name.startswith(".")
    )

    for sub in priority_existing + other_dirs:
        for fp in sorted(sub.rglob("*")):
            if not fp.is_file():
                continue
            rel_parts = fp.relative_to(workspace).parts
            if any(part.startswith(".") or part in SKIP_DIR_NAMES for part in rel_parts):
                continue
            add_file(fp)
    return ordered


def resolve_transcript(app_data_dir: Path, conv_id: str | None, explicit: str | None) -> Path:
    if explicit:
        p = Path(explicit).expanduser().resolve()
        if not p.exists():
            raise FileNotFoundError(f"Transcript not found: {p}")
        return p
    if not conv_id:
        raise ValueError("Either --conversation-id or --transcript must be provided.")
    logs_dir = app_data_dir.expanduser() / "brain" / conv_id / ".system_generated" / "logs"
    full = logs_dir / "transcript_full.jsonl"
    compact = logs_dir / "transcript.jsonl"
    if full.exists():
        return full
    if compact.exists():
        return compact
    raise FileNotFoundError(f"No transcript found under {logs_dir}")


def export_checkpoint(args: argparse.Namespace) -> dict[str, Any]:
    workspace = Path(args.workspace).expanduser().resolve()
    checkpoints_dir = Path(args.checkpoints_dir).expanduser().resolve() if args.checkpoints_dir else (workspace / "checkpoints")
    checkpoints_dir.mkdir(parents=True, exist_ok=True)
    app_data_dir = Path(args.app_data_dir).expanduser()

    transcript_path = resolve_transcript(app_data_dir, args.conversation_id, args.transcript)
    conv_id = args.conversation_id or transcript_path.parents[2].name
    slug = sanitize_slug(args.slug)
    cp_num = args.number if args.number is not None else next_checkpoint_number(checkpoints_dir)
    out_path = checkpoints_dir / f"checkpoint_{cp_num:02d}_{slug}_log.md"

    tz = make_tz(args.tz_offset)
    now_str = datetime.now(tz).strftime(f"%Y-%m-%d %H:%M:%S {args.tz_label}")

    events = [
        json.loads(ln)
        for ln in transcript_path.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    ]

    # Quick Index of User Queries
    user_index: list[tuple[int, str, str]] = []
    q_num = 0
    for ev in events:
        if ev.get("source") == "USER_EXPLICIT" and ev.get("type") == "USER_INPUT":
            q_num += 1
            body = unwrap_user_request(ev.get("content") or "")
            user_index.append((q_num, format_ts(ev.get("created_at"), tz, args.tz_label), preview_user_query(body)))

    lines: list[str] = [
        f"# Conversation & Engineering Checkpoint Log — {args.title}",
        "",
        f"- **Conversation ID:** `{conv_id}`",
        f"- **Transcript Source:** `{transcript_path.name}` ({len(events)} events)",
        f"- **Checkpoint Created:** {now_str}",
        f"- **Workspace:** `{workspace.as_posix()}/`",
    ]
    if args.deliverables:
        lines.append(f"- **Key Deliverables Produced:** {args.deliverables}")
    lines.extend([
        "",
        "---",
        "",
        "## Quick Index of User Queries",
        "",
    ])
    for num, ts, prev in user_index:
        lines.append(f"{num}. **[{ts}]** {prev}")

    lines.extend([
        "",
        "---",
        "",
        "## Full Chronological Log (Prompts, Tool Calls, Results & Responses)",
        "",
    ])

    q_counter = 0
    a_counter = 0
    tc_events = 0
    res_events = 0
    for ev in events:
        src = ev.get("source")
        etype = ev.get("type")
        step = ev.get("step_index")
        ts = format_ts(ev.get("created_at"), tz, args.tz_label)

        if src == "SYSTEM" and etype == "SYSTEM_MESSAGE":
            continue

        if src == "USER_EXPLICIT" and etype == "USER_INPUT":
            q_counter += 1
            body = unwrap_user_request(ev.get("content") or "")
            lines.extend([
                f"### [Step {step} | {ts}] USER QUERY #{q_counter}",
                "",
                body,
                "",
                "---",
                "",
            ])
        elif src == "MODEL" and etype == "PLANNER_RESPONSE":
            text_content = (ev.get("content") or "").replace("\r\n", "\n").replace("\r", "\n").strip()
            tcs = ev.get("tool_calls") or []
            if text_content:
                a_counter += 1
                lines.extend([
                    f"### [Step {step} | {ts}] ASSISTANT RESPONSE",
                    "",
                    text_content,
                    "",
                    "---",
                    "",
                ])
            if tcs:
                tc_events += len(tcs)
                lines.append(f"#### [Step {step} | {ts}] Tool Calls ({len(tcs)})")
                for tc in tcs:
                    lines.append(format_tool_call(tc))
                lines.append("")
        elif src == "MODEL" and etype == "GENERIC":
            res_events += 1
            raw_content = (ev.get("content") or "").replace("\r\n", "\n").replace("\r", "\n").strip()
            err = (ev.get("error") or "").replace("\r\n", "\n").replace("\r", "\n").strip()
            media = ev.get("media")
            parts: list[str] = []
            if raw_content:
                parts.append(raw_content)
            if err:
                parts.append(f"ERROR: {err}")
            if media and not raw_content:
                parts.append(f"[media attached: {len(media)} item(s)]")
            content = "\n\n".join(parts) if parts else "[empty output]"

            if "exit_code" in ev:
                hdr = f"#### [Step {step} | {ts}] Result (exit={ev['exit_code']})"
            elif err:
                hdr = f"#### [Step {step} | {ts}] Result (error)"
            else:
                hdr = f"#### [Step {step} | {ts}] Result (output)"

            content = truncate_text(content, args.max_output_chars)
            open_f, close_f = choose_fence(content)
            lines.extend([hdr, open_f, content, close_f, ""])

    # Current Workspace Artifact Snapshot
    lines.extend([
        "## Current Workspace Artifact Snapshot",
        "",
        f"| Directory / File | Size (bytes) | Modified ({args.tz_label}) |",
        "| :--- | ---: | :--- |",
    ])
    for fp in collect_artifact_paths(workspace, exclude_paths={out_path}):
        st = fp.stat()
        rel = fp.relative_to(workspace).as_posix()
        mtime = datetime.fromtimestamp(st.st_mtime, tz=tz).strftime("%Y-%m-%d %H:%M:%S")
        lines.append(f"| `{rel}` | {st.st_size:,} | {mtime} |")

    lines.append("")
    out_path.write_text("\n".join(lines), encoding="utf-8")
    size_bytes = out_path.stat().st_size

    summary = {
        "output_path": str(out_path),
        "filename": out_path.name,
        "checkpoint_number": cp_num,
        "conversation_id": conv_id,
        "transcript_source": str(transcript_path),
        "events": len(events),
        "user_queries": q_counter,
        "assistant_responses": a_counter,
        "tool_calls": tc_events,
        "tool_results": res_events,
        "lines": len(lines),
        "size_bytes": size_bytes,
        "size_kb": round(size_bytes / 1024.0, 1),
    }
    return summary


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Export an Antigravity conversation transcript into a deterministic Markdown engineering checkpoint."
    )
    p.add_argument("--conversation-id", default=None, help="Conversation UUID (looks up transcript_full.jsonl under --app-data-dir).")
    p.add_argument("--transcript", default=None, help="Explicit path to transcript_full.jsonl or transcript.jsonl.")
    p.add_argument("--workspace", default=str(Path.cwd()), help="Workspace root path (default: CWD).")
    p.add_argument("--checkpoints-dir", default=None, help="Output directory (default: <workspace>/checkpoints).")
    p.add_argument("--number", type=int, default=None, help="Explicit checkpoint number (default: auto max+1).")
    p.add_argument("--slug", required=True, help="Short lowercase snake_case slug for filename checkpoint_NN_<slug>_log.md.")
    p.add_argument("--title", required=True, help="Human-readable checkpoint title.")
    p.add_argument("--deliverables", default="", help="Optional summary of key deliverables produced.")
    p.add_argument("--app-data-dir", default=str(Path.home() / ".gemini" / "antigravity-cli"), help="Antigravity app data dir.")
    p.add_argument("--max-output-chars", type=int, default=6000, help="Truncate long tool outputs past this length (0 = no truncation).")
    p.add_argument("--tz-offset", type=float, default=5.5, help="Timezone UTC offset in hours (default: 5.5 for IST).")
    p.add_argument("--tz-label", default="IST", help="Timezone label (default: IST).")
    p.add_argument("--print-json", action="store_true", help="Print structured JSON summary to stdout.")
    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    summary = export_checkpoint(args)
    if args.print_json:
        print(json.dumps(summary, indent=2))
    else:
        print(f"Wrote {summary['output_path']} ({summary['size_bytes']:,} bytes, {summary['size_kb']:.1f} KB)")
        print(
            f"Events={summary['events']}, UserQueries={summary['user_queries']}, "
            f"AssistantResponses={summary['assistant_responses']}, ToolCalls={summary['tool_calls']}, "
            f"Results={summary['tool_results']}, Lines={summary['lines']}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
