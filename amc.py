#!/usr/bin/env python3
"""AMC: Agent Memory Checkpoints. Reference implementation of the AMC spec v1.0.

Delta-style checkpoints for agent memory. See SPEC.md.

    python amc.py status  <memory_folder> [--max-files 10] [--max-tokens 8000]
    python amc.py verify  <memory_folder>
    python amc.py promote <memory_folder> --by NAME

status   Counts the commit files newer than the checkpoint and says if one is due.
verify   Checks the draft in <memory_folder>/_checkpoint_draft/ and writes changes.md there.
promote  Re-runs verify, then moves the draft into place and the covered files to
         _archive/v<N>/. It moves files. It never deletes them.

Commit files are named NNNN-short-name.md. Tokens are estimated as characters / 4.
Standard library only. Exit code 1 means a check failed.

Copyright (c) 2026 Bruce Lanskiy. MIT License.
"""
import argparse
import datetime
import json
import re
import shutil
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

COMMIT_RE = re.compile(r"^(\d{4})-.+\.md$")
TAG_RE = re.compile(r"\[(F\d+)\]")
DRAFT = "_checkpoint_draft"
STATUSES = {"active", "superseded", "dropped"}
AMC_VERSION = "1.0"


def tokens(text):
    return len(text) // 4


def read_text(path):
    return path.read_text(encoding="utf-8") if path.exists() else ""


def load_json(path):
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        sys.exit(f"ERROR: {path} is not valid JSON: {e}")


def commits(out, after):
    """Numbered commit files in out/ with a number above `after`, oldest first."""
    found = []
    for p in out.iterdir():
        m = COMMIT_RE.match(p.name)
        if p.is_file() and m and int(m.group(1)) > after:
            found.append((int(m.group(1)), p))
    return sorted(found)


def current(out):
    data = load_json(out / "checkpoint.json") or {}
    return data, int(data.get("covers_through", 0))


# ---------- status ----------

def cmd_status(out, max_files, max_tokens):
    data, through = current(out)
    new = commits(out, through)
    new_tokens = sum(tokens(read_text(p)) for _, p in new)
    ckpt_tokens = tokens(read_text(out / "checkpoint.md"))
    print(f"Folder: {out}")
    if data:
        print(f"Checkpoint: v{data.get('version', '?')}, covers through {through:04d}, "
              f"about {ckpt_tokens} tokens")
    else:
        print("Checkpoint: none yet")
    print(f"New files: {len(new)}, about {new_tokens} tokens")
    print(f"Agent reads about {ckpt_tokens + new_tokens} tokens in this folder")
    if (out / DRAFT).exists():
        print(f"A draft is waiting in {DRAFT}/. Run verify, then promote.")
    due = len(new) >= max_files or new_tokens >= max_tokens
    reason = []
    if len(new) >= max_files:
        reason.append(f"{len(new)} files >= {max_files}")
    if new_tokens >= max_tokens:
        reason.append(f"{new_tokens} tokens >= {max_tokens}")
    print("Checkpoint: DUE (" + ", ".join(reason) + ")" if due else "Checkpoint: not due")
    return 0


# ---------- verify ----------

def check_draft(out):
    """Return (errors, changes_md_text, draft_data, new_files)."""
    errors = []
    draft_dir = out / DRAFT
    old, old_through = current(out)
    new = load_json(draft_dir / "checkpoint.json")
    md = read_text(draft_dir / "checkpoint.md")
    if new is None:
        return [f"Missing {DRAFT}/checkpoint.json"], "", None, []
    if not md:
        errors.append(f"Missing or empty {DRAFT}/checkpoint.md")

    old_facts = {f["id"]: f for f in old.get("facts", [])}
    facts = new.get("facts", [])
    ids = [f.get("id") for f in facts]
    new_facts = {f.get("id"): f for f in facts}

    # header fields
    old_version = int(old.get("version", 0))
    if int(new.get("version", -1)) != old_version + 1:
        errors.append(f"version should be {old_version + 1}, found {new.get('version')}")
    through = int(new.get("covers_through", -1))
    pending = commits(out, old_through)
    pending_nums = [n for n, _ in pending]
    if pending_nums and through != max(pending_nums):
        errors.append(f"covers_through should be {max(pending_nums)}, found {through}")
    if not pending_nums:
        errors.append("No new files since the last checkpoint. Nothing to roll up.")
    covered = [p for n, p in pending if n <= through]

    # fact shape
    if len(ids) != len(set(ids)):
        errors.append("Duplicate fact ids")
    for f in facts:
        fid = f.get("id", "?")
        if not re.fullmatch(r"F\d+", str(fid)):
            errors.append(f"Bad fact id: {fid}")
        if not str(f.get("text", "")).strip():
            errors.append(f"{fid}: empty text")
        if f.get("status") not in STATUSES:
            errors.append(f"{fid}: status must be one of {sorted(STATUSES)}")
        if not f.get("source"):
            errors.append(f"{fid}: no source file")
        if f.get("status") in ("superseded", "dropped") and not str(f.get("reason", "")).strip():
            errors.append(f"{fid}: {f.get('status')} without a reason")
        if f.get("status") == "superseded":
            to = f.get("superseded_by")
            if to not in new_facts or new_facts[to].get("status") != "active":
                errors.append(f"{fid}: superseded_by must name an active fact")

    # nothing lost
    for fid in old_facts:
        if fid not in new_facts:
            errors.append(f"{fid} was in the last checkpoint and is now missing. Never remove a fact.")

    # every new file is used
    cited = {s for f in facts for s in f.get("source", [])}
    for p in covered:
        if p.name not in cited:
            errors.append(f"{p.name} is not the source of any fact")
    for s in sorted(cited):
        if COMMIT_RE.match(s) and not (out / s).exists() and not any(
                (out / "_archive").glob(f"*/{s}")):
            errors.append(f"Source {s} does not exist")

    # md and json agree
    tags = set(TAG_RE.findall(md))
    active = {fid for fid, f in new_facts.items() if f.get("status") == "active"}
    for fid in sorted(active - tags):
        errors.append(f"{fid} is active but not tagged in checkpoint.md")
    for fid in sorted(tags - set(new_facts)):
        errors.append(f"checkpoint.md tags {fid}, which is not in checkpoint.json")
    for fid in sorted(tags & (set(new_facts) - active)):
        errors.append(f"checkpoint.md tags {fid}, which is {new_facts[fid].get('status')}")

    budget = int(new.get("token_budget", 8000))
    md_tokens = tokens(md)
    if md_tokens > budget:
        errors.append(f"checkpoint.md is about {md_tokens} tokens, budget is {budget}")

    # change report, built from the two JSON files, not by the LLM
    added, changed, superseded, dropped = [], [], [], []
    for fid, f in new_facts.items():
        o = old_facts.get(fid)
        st = f.get("status")
        if o is None:
            (added if st == "active" else dropped if st == "dropped" else superseded).append(f)
        elif st != o.get("status"):
            (superseded if st == "superseded" else dropped if st == "dropped" else changed).append(f)
        elif f.get("text") != o.get("text"):
            changed.append(dict(f, old_text=o.get("text")))
    risk = "low" if not (changed or superseded or dropped) else "review"

    lines = [f"# Changes in checkpoint v{new.get('version')}", "",
             f"Risk: **{risk}**", "",
             f"Rolls up {len(covered)} files, through {through:04d}. "
             f"checkpoint.md is about {md_tokens} of {budget} tokens.", ""]

    def section(title, items, show):
        lines.append(f"## {title} ({len(items)})")
        lines.extend(show(f) for f in items) if items else lines.append("- none")
        lines.append("")

    src = lambda f: ", ".join(f.get("source", []))
    section("Added", added, lambda f: f"- {f['id']}: {f['text']} ({src(f)})")
    section("Changed", changed, lambda f: f"- {f['id']}: was '{f.get('old_text', '?')}', now '{f['text']}' ({src(f)})")
    section("Superseded", superseded,
            lambda f: f"- {f['id']}: {f['text']} Replaced by {f.get('superseded_by')}. Why: {f.get('reason')}")
    section("Dropped", dropped, lambda f: f"- {f['id']}: {f['text']}. Why: {f.get('reason')}")
    if errors:
        lines += ["## Verify failed", ""] + [f"- {e}" for e in errors] + [""]
    return errors, "\n".join(lines), new, covered


def cmd_verify(out):
    if not (out / DRAFT).exists():
        print(f"No draft. Run the checkpoint step first; it writes to {DRAFT}/.")
        return 1
    errors, report, _, _ = check_draft(out)
    if report:
        (out / DRAFT / "changes.md").write_text(report, encoding="utf-8")
        print(report)
    if errors:
        print(f"FAIL: {len(errors)} problem(s). Fix the draft and run verify again.")
        return 1
    print(f"PASS. Read {DRAFT}/changes.md, then run promote.")
    return 0


# ---------- promote ----------

def cmd_promote(out, by):
    if not by.strip():
        print("Give your name with --by. Promote is the human gate.")
        return 1
    errors, report, data, covered = check_draft(out)
    if errors:
        print(report)
        print("FAIL: verify must pass before promote.")
        return 1
    draft = out / DRAFT
    version = int(data["version"])
    arch = out / "_archive" / f"v{version}"
    if arch.exists():
        print(f"{arch} already exists. Stopping so nothing is overwritten.")
        return 1
    arch.mkdir(parents=True)

    for p in covered:
        shutil.move(str(p), str(arch / p.name))
    for name in ("checkpoint.md", "checkpoint.json"):
        if (out / name).exists():
            shutil.move(str(out / name), str(arch / f"previous-{name}"))

    data.setdefault("amc", AMC_VERSION)
    data["approved_by"] = by
    data["approved_on"] = datetime.date.today().isoformat()
    (out / "checkpoint.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                                         encoding="utf-8")
    shutil.move(str(draft / "checkpoint.md"), str(out / "checkpoint.md"))
    (arch / "changes.md").write_text(report, encoding="utf-8")
    # Both are now copied elsewhere: the JSON into output/, the report into the archive.
    (draft / "checkpoint.json").unlink()
    if (draft / "changes.md").exists():
        (draft / "changes.md").unlink()
    try:
        draft.rmdir()
    except OSError:
        print(f"Note: {DRAFT}/ still holds other files. Left it in place.")
    print(f"Checkpoint v{version} is live. {len(covered)} files moved to {arch}.")
    return 0


def main():
    ap = argparse.ArgumentParser(description="AMC: Agent Memory Checkpoints. Delta-style checkpoints for agent memory.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("status")
    s.add_argument("memory_folder")
    s.add_argument("--max-files", type=int, default=10)
    s.add_argument("--max-tokens", type=int, default=8000)
    v = sub.add_parser("verify")
    v.add_argument("memory_folder")
    p = sub.add_parser("promote")
    p.add_argument("memory_folder")
    p.add_argument("--by", required=True)
    a = ap.parse_args()

    out = Path(a.memory_folder)
    if not out.is_dir():
        sys.exit(f"ERROR: {out} is not a folder")
    if a.cmd == "status":
        return cmd_status(out, a.max_files, a.max_tokens)
    if a.cmd == "verify":
        return cmd_verify(out)
    return cmd_promote(out, a.by)


if __name__ == "__main__":
    sys.exit(main())
