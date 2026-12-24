#!/usr/bin/env python3
"""AMC: Agent Memory Checkpoints. Reference implementation of the AMC spec v3.0.

Incremental, verified memory checkpoints for AI agents. See SPEC.md (v3.0).

    python amc.py init    <memory_folder> [--token-budget 6000] [--mode trust|approval]
    python amc.py topic   <memory_folder> --topic T [--description TEXT]
    python amc.py decides <memory_folder> --who NAME --topic T [--off]
    python amc.py write   <memory_folder> --by WRITER [--sender NAME] --delta FILE
    python amc.py undo    <memory_folder> --note 0012 --by NAME
    python amc.py mode    <memory_folder> trust|approval
    python amc.py status  <memory_folder> [--max-files 10] [--max-tokens 8000]
    python amc.py verify  <memory_folder>
    python amc.py promote <memory_folder> --by NAME
    python amc.py render  <memory_folder>
    python amc.py view    <memory_folder> [--topic T ...] [--key K ...] [--version N]
                          [--all | --history | --as-of YYYY-MM-DD]
    python amc.py stamp   <memory_folder>
    python amc.py migrate <memory_folder> [--topic general]

The ledger in ledger/ is the source of truth: one JSONL file per topic plus
ledger/_manifest.json. checkpoint.md is generated from it.

Two modes. In "trust" mode (the default for new folders) nobody approves: a line that passes the
checks is stored at once, the sender's rank decides which fact is in force, conflicts are shown,
and any note can be undone. In "approval" mode (AMC 2.0) risky changes wait for a person.

A checkpoint is incremental. The checkpoint step (an LLM or a person) writes
only _checkpoint_draft/delta.jsonl: a short list of operations for the notes
since the last checkpoint. verify applies the delta in memory, checks it and
writes changes.md. promote applies it for real, after a human gives a name.

Commit files are named NNNN-short-name.md (four or more digits). Tokens are estimated as characters / 4.
Standard library only. Exit code 1 means a check failed.

Copyright (c) 2026 Solar 2 LLC. Author: Bruce Lanskiy. Licensed under the Apache License, Version 2.0.
See LICENSE and NOTICE.
"""
import argparse
import copy
import datetime
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except AttributeError:
    pass

AMC_VERSION = "3.0"
# A note is NNNN-short-name.md: four or more digits. 10000-x.md is a note too.
COMMIT_RE = re.compile(r"^(\d{4,})-.+\.md$")
NEAR_MISS_RE = re.compile(r"^\d{1,3}-.+\.md$")  # looks like a note, is not one
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
VERSION_DIR_RE = re.compile(r"^v(\d+)$")
SNAPSHOT_DIR = "snapshot"
SNAPSHOT_EVERY = 25  # default: a full ledger snapshot in the archive every 25 versions
TOPIC_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,79}$")
LEDGER = "ledger"
MANIFEST = "_manifest.json"
DRAFT = "_checkpoint_draft"
DELTA = "delta.jsonl"
HELD = "_held"              # fact lines that wait for a person, one file per write
STATUSES = ("active", "superseded", "dropped")
OPS = ("topic", "add", "update", "drop", "skip", "redact")
RISKY_OPS = ("update", "drop", "redact")
CHANGE_OPS = ("add", "update", "drop")
TRUST, APPROVAL = "trust", "approval"   # the two modes of a folder
SAID = "unconfirmed"        # the topic that keeps what weaker senders said against a fact
AGENT = "agent"             # the sender of the agent's own notes. Never give this name to a person.
SENDERS = "_senders.json"   # note name -> sender, for notes that are still open
DECIDES, CHECKED, ANYONE = 3, 2, 1   # ranks: decides about the topic, the agent's own work, everyone else
GATE_FIELDS = ("said_by", "weak", "restores")   # only the gate sets these on a fact line
REVIEW_AFTER_DAYS = 30    # an update to a fact that has stood this long waits for a person
MAX_VALUE_CHARS = 300     # a value states one fact; it is not a log
REDACTED = "[redacted]"
MIN_SCRUB = 3  # shortest extra string a redact may scrub


# ---------- small helpers ----------

def tokens(text):
    return len(text) // 4


def read_text(path):
    return path.read_text(encoding="utf-8") if path.exists() else ""


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def canon(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def fact_hash(f):
    """Content hash of a fact: topic, key, value and status."""
    core = {k: f.get(k) for k in ("topic", "key", "value", "status")}
    return hashlib.sha256(canon(core).encode("utf-8")).hexdigest()[:16]


def topic_hash(facts):
    joined = "".join(sorted(f["hash"] for f in facts))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


def ledger_hash(topics):
    joined = "".join(f"{t}:{topics[t]['hash']}" for t in sorted(topics))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


def read_jsonl(path):
    rows = []
    for n, line in enumerate(read_text(path).splitlines(), 1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as e:
                raise ValueError(f"{path.name} line {n} is not valid JSON: {e}")
    return rows


def write_jsonl(path, rows):
    write_text(path, "".join(canon(r) + "\n" for r in rows))


def commits(out, after):
    """Numbered commit files in out/ with a number above `after`, oldest first."""
    found = []
    for p in out.iterdir():
        m = COMMIT_RE.match(p.name)
        if p.is_file() and m and int(m.group(1)) > after:
            found.append((int(m.group(1)), p))
    return sorted(found)


def held(out):
    """Fact lines that wait for a person, oldest first: [{"name", "path", "ops", "notes"}]."""
    found = []
    folder = Path(out) / HELD
    if folder.is_dir():
        for p in folder.glob("*.jsonl"):
            ops = read_jsonl(p)
            notes = sorted({s for op in ops for s in _op_sources(op)}, key=note_num)
            found.append({"name": p.stem, "path": p, "ops": ops, "notes": notes})
    return sorted(found, key=lambda h: (_held_num(h["name"]), h["name"]))


def _held_num(name):
    """The number of a held change. Its name is a note name without the .md."""
    return note_num(str(name) + ".md")


def open_notes(out, after):
    """Notes a new write must cover: above `after` and not part of a held change."""
    waiting = {n for h in held(out) for n in h["notes"]}
    return [(n, p) for n, p in commits(out, after) if p.name not in waiting]


def fid_num(fid):
    return int(fid[1:])


# ---------- the ledger ----------

class Ledger:
    """The manifest plus every topic's facts, held in memory."""

    def __init__(self, manifest, facts):
        self.manifest = manifest          # dict
        self.facts = facts                # topic -> list of fact dicts
        self.scrub = []                   # text to remove from the archive (redact)
        self.review = []                  # why a person must look at the waiting delta
        self.approvals = 0                # how many people must approve it (0, 1 or 2)

    @classmethod
    def empty(cls, budget=6000, mode=TRUST):
        return cls({"amc": AMC_VERSION, "mode": mode, "decides": {}, "version": 0, "covers_through": 0, "next_id": 1,
                    "token_budget": budget, "snapshot_every": SNAPSHOT_EVERY,
                    "review_after_days": REVIEW_AFTER_DAYS, "max_value_chars": MAX_VALUE_CHARS,
                    "approved_by": "", "approved_on": "", "ledger_hash": "", "topics": {}}, {})

    @classmethod
    def load(cls, out):
        return cls.load_dir(out / LEDGER)

    @classmethod
    def load_dir(cls, ledger_dir):
        """Load a manifest and its topic files from one folder (ledger/ or an archive snapshot)."""
        mpath = ledger_dir / MANIFEST
        if not mpath.exists():
            return None
        try:
            manifest = json.loads(mpath.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            raise ValueError(f"{mpath.name} is not valid JSON: {e}")
        facts = {t: read_jsonl(ledger_dir / f"{t}.jsonl") for t in manifest.get("topics", {})}
        return cls(manifest, facts)

    def all_facts(self):
        return [f for t in sorted(self.facts) for f in self.facts[t]]

    def active(self, topic, key):
        for f in self.facts.get(topic, []):
            if f["key"] == key and f["status"] == "active":
                return f
        return None

    @property
    def mode(self):
        """A folder made before 3.0 has no mode. It keeps its approvals until the owner changes that."""
        return self.manifest.get("mode", APPROVAL)

    def refresh_hashes(self):
        for t, rows in self.facts.items():
            meta = self.manifest["topics"].setdefault(t, {"description": ""})
            meta["facts"] = len(rows)
            meta["active"] = sum(1 for f in rows if f["status"] == "active")
            meta["hash"] = topic_hash(rows)
        self.manifest["topics"] = dict(sorted(self.manifest["topics"].items()))
        self.manifest["ledger_hash"] = ledger_hash(self.manifest["topics"])

    def integrity_errors(self):
        """Recompute every hash. Catches hand edits to the ledger."""
        errors = []
        seen = set()
        for t, rows in self.facts.items():
            for f in rows:
                fid = f.get("id", "?")
                if fid in seen:
                    errors.append(f"Duplicate fact id {fid}")
                seen.add(fid)
                if f.get("topic") != t:
                    errors.append(f"{fid} is in {t}.jsonl but says topic {f.get('topic')}")
                if f.get("status") not in STATUSES:
                    errors.append(f"{fid}: status must be one of {list(STATUSES)}")
                if f.get("hash") != fact_hash(f):
                    errors.append(f"{fid}: hash does not match its content (edited by hand?)")
            meta = self.manifest["topics"].get(t, {})
            if rows and meta.get("hash") != topic_hash(rows):
                errors.append(f"Topic {t}: hash in the manifest does not match its facts")
            keys = [f["key"] for f in rows if f.get("status") == "active"]
            for k in sorted({k for k in keys if keys.count(k) > 1}):
                errors.append(f"Topic {t}: more than one active fact for key {k}")
        if self.facts and self.manifest.get("ledger_hash") != ledger_hash(self.manifest["topics"]):
            errors.append("ledger_hash in the manifest does not match the topics")
        return errors

    def save(self, out, topics=None):
        """Write the manifest and the given topics (default: all)."""
        self.refresh_hashes()
        for t in (topics if topics is not None else self.facts):
            write_jsonl(out / LEDGER / f"{t}.jsonl", self.facts[t])
        write_text(out / LEDGER / MANIFEST, json.dumps(self.manifest, indent=2, ensure_ascii=False) + "\n")


# ---------- who said it (trust mode) ----------

READ_RULE = (
    "How to read this memory: a fact is in force unless a mark says otherwise. ONLY SOURCE: a sender "
    "who does not decide said it and nothing speaks against it, so use it. DISPUTED: two people who "
    "decide disagree. The fact shown is the newest and is in force. Lines under \"" + SAID + "\" are "
    "claims against a fact by senders who do not decide. The fact stays in force, never the claim.")


class Trust:
    """Ranks and marks for one ledger. The sender comes from the caller, never from the model.

    manifest["decides"] is {sender: [topics]}, or ["*"] for every topic. While it is empty all
    senders are equal: the newest line wins and no marks are shown.
    """

    def __init__(self, ledger):
        self.table = ledger.manifest.get("decides") or {}
        self.on = ledger.mode == TRUST and bool(self.table)
        self.replaced = {f["superseded_by"]: f for f in ledger.all_facts() if f.get("superseded_by")}

    def rank_of(self, sender, topic):
        if not self.table:
            return DECIDES
        if sender == AGENT:
            return CHECKED
        topics = self.table.get(sender, [])
        return DECIDES if "*" in topics or topic in topics else ANYONE

    def rank(self, fact):
        """The rank of a fact. A fact from before 3.0 has no sender and ranks like the agent's work."""
        return ANYONE if fact.get("weak") else self.rank_of(fact.get("said_by", AGENT), fact["topic"])

    def before(self, fact):
        """The fact that this one replaced, or None. Text that was redacted never comes back."""
        old = self.replaced.get(fact.get("id"))
        return None if old is None or old.get("redacted") else old

    def mark(self, fact):
        """What a reader must know about a fact, or ''."""
        if not self.on:
            return ""
        who = fact.get("said_by", "unknown sender")
        if fact["topic"] == SAID:
            return f" said by {who}, not in force"
        if self.rank(fact) == ANYONE:
            return f" ONLY SOURCE: {who}"
        old = self.before(fact)
        if old and old.get("said_by") != fact.get("said_by") and self.rank(old) == self.rank(fact) == DECIDES:
            return f" DISPUTED: {who} decided last, after {old.get('said_by', 'unknown sender')}"
        return ""


# ---------- views ----------

def render(ledger, topics=None, include_all=False, title=True, keys=None):
    """Markdown view of the ledger. Generated, never hand-written."""
    m = ledger.manifest
    trust = Trust(ledger)
    lines = []
    if title:
        # The top lines never change. The version goes last, so a prompt cache keeps
        # every topic that did not change in this checkpoint.
        lines += ["# Memory checkpoint", "", "Generated by amc.py from ledger/. Do not edit.", ""]
    if trust.on:
        lines += [READ_RULE, ""]
    for t in sorted(ledger.facts):
        if topics and t not in topics:
            continue
        rows = [f for f in ledger.facts[t] if (include_all or f["status"] == "active")
                and (not keys or f["key"] in keys)]
        if keys and not rows:
            continue
        desc = m["topics"].get(t, {}).get("description", "")
        lines.append(f"## {t}" + (f": {desc}" if desc else ""))
        lines.append("")
        if not rows:
            lines.append("- none")
        for f in sorted(rows, key=lambda f: (f["key"], fid_num(f["id"]))):
            extra = "" if f["status"] == "active" else f" ({f['status']}: {f.get('reason', '')})"
            lines.append(f"- **{f['key']}**: {f['value']} [{f['id']}]{trust.mark(f)}{extra}")
        lines.append("")
    if title:
        lines += [f"Checkpoint v{m['version']}. Covers notes through {m['covers_through']:04d}. "
                  f"{'Applied' if ledger.mode == TRUST else 'Approved'} by {m.get('approved_by') or '-'} on {m.get('approved_on') or '-'}.", ""]
    return "\n".join(lines)


DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def note_num(name):
    """The number of a note file name, or -1 if it is not a note."""
    m = COMMIT_RE.match(name or "")
    return int(m.group(1)) if m else -1


def by_number(names):
    """Note names sorted by their number (so 10000 comes after 9999)."""
    return sorted(names, key=lambda n: (note_num(n), n))


def note_date(path):
    """The first YYYY-MM-DD date in a note's first line, or None."""
    m = DATE_RE.search(read_text(path).split("\n", 1)[0])
    return m.group(1) if m else None


def archived_notes(out):
    """Every archived note, name -> path, from the _archive/v*/ folders."""
    found = {}
    arch = out / "_archive"
    if not arch.exists():
        return found
    for d in arch.iterdir():
        if d.is_dir() and d.name.startswith("v"):
            for p in d.iterdir():
                if p.is_file() and COMMIT_RE.match(p.name):
                    found[p.name] = p
    return found


def note_dates(out):
    """Note file name -> date, for archived notes whose first line holds a YYYY-MM-DD date."""
    found = {}
    for name, path in archived_notes(out).items():
        d = note_date(path)
        if d:
            found[name] = d
    return found


def newest_source(f):
    src = by_number(f.get("source", []))
    return src[-1] if src else None


def oldest_source(f):
    src = by_number(f.get("source", []))
    return src[0] if src else None


class FactDates:
    """When each fact was valid, as dates.

    AMC 1.2 stamps valid_from and valid_to into facts at promote, so this reads no files.
    For an older fact without stamps it falls back to the dates in the first lines of the
    archived notes, read once, only when first needed.
    """

    def __init__(self, ledger, out):
        self.by_id = {f["id"]: f for f in ledger.all_facts()}
        self.out = out
        self._notes = None

    def note(self, name):
        if name is None:
            return None
        if self._notes is None:
            self._notes = note_dates(self.out) if self.out is not None else {}
        return self._notes.get(name)

    def start(self, f):
        if "valid_from" in f:
            return f["valid_from"]
        return self.note(oldest_source(f) if f["status"] == "dropped" else newest_source(f))

    def end(self, f):
        if f["status"] == "active":
            return None
        if "valid_to" in f:
            return f["valid_to"]
        if f["status"] == "superseded":
            nxt = self.by_id.get(f.get("superseded_by"))
            return self.start(nxt) if nxt else None
        return self.note(newest_source(f))


def _mark(name, date):
    num = name.split("-", 1)[0] if name else "?"
    return f"{num} ({date})" if date else num


def render_history(ledger, out, topics=None, keys=None):
    """Every fact the memory ever held, with when it was valid. Generated, never hand-written.

    A fact is valid from its newest source note. A superseded fact is valid until the note
    of the fact that replaced it. A dropped fact shows when it was open. Dates come from the
    fact itself (AMC 1.2) or from the first line of each archived note. Note numbers are
    always shown.
    """
    fd = FactDates(ledger, out)
    m = ledger.manifest
    lines = [f"# Memory history, checkpoint v{m['version']}", "",
             f"Generated by amc.py from ledger/ and _archive/. Do not edit. "
             f"Covers notes through {m['covers_through']:04d}. "
             f"Every fact, with the notes (and dates, when known) it was valid.", ""]
    for t in sorted(ledger.facts):
        if topics and t not in topics:
            continue
        rows = [f for f in ledger.facts[t] if not keys or f["key"] in keys]
        if keys and not rows:
            continue
        desc = m["topics"].get(t, {}).get("description", "")
        lines += [f"## {t}" + (f": {desc}" if desc else ""), ""]
        if not rows:
            lines.append("- none")
        for f in sorted(rows, key=lambda f: (f["key"], fid_num(f["id"]))):
            if f["status"] == "active":
                when = f"Valid from note {_mark(newest_source(f), fd.start(f))} until now."
            elif f["status"] == "superseded":
                nxt = fd.by_id.get(f.get("superseded_by"), {})
                when = (f"Valid from note {_mark(newest_source(f), fd.start(f))} until note "
                        f"{_mark(newest_source(nxt), fd.end(f))}, "
                        f"replaced by {f.get('superseded_by', '?')}. Why: {f.get('reason', '')}")
            else:
                when = (f"Open from note {_mark(oldest_source(f), fd.start(f))} until note "
                        f"{_mark(newest_source(f), fd.end(f))}, then dropped. "
                        f"Why: {f.get('reason', '')}")
            said = f"Said by {f['said_by']}. " if f.get("said_by") else ""
            lines.append(f"- **{f['key']}** [{f['id']}]: {f['value']} | {said}{when}")
        lines.append("")
    return "\n".join(lines)


def render_as_of(ledger, out, date, topics=None, keys=None):
    """The facts in force on one date. Generated, never hand-written.

    A fact is in force on a date when it became valid on or before that date and was not
    yet replaced or dropped. The script does the date logic, so the agent does not have to.
    Facts with no known date are listed apart, never hidden.
    """
    fd = FactDates(ledger, out)
    m = ledger.manifest
    lines = [f"# Memory as of {date}, checkpoint v{m['version']}", "",
             f"Generated by amc.py. Do not edit. The facts in force on {date}: valid on or "
             f"before that date and not yet replaced or dropped.", ""]
    trust = Trust(ledger)
    if trust.on:
        lines += [READ_RULE, ""]
    undated = []
    shown = 0
    for t in sorted(ledger.facts):
        if topics and t not in topics:
            continue
        rows = []
        for f in sorted(ledger.facts[t], key=lambda f: (f["key"], fid_num(f["id"]))):
            if keys and f["key"] not in keys:
                continue
            start, end = fd.start(f), fd.end(f)
            if end is not None and end <= date:
                continue
            if start is None:
                if f["status"] == "active" or end is not None:
                    undated.append(f)
                continue
            if start > date:
                continue
            span = f"since {start}" + (f", until {end}" if end else "")
            rows.append(f"- **{f['key']}**: {f['value']} [{f['id']}]{trust.mark(f)} ({span})")
        if rows:
            desc = m["topics"].get(t, {}).get("description", "")
            lines += [f"## {t}" + (f": {desc}" if desc else ""), ""] + rows + [""]
            shown += len(rows)
    if not shown:
        lines += ["- none", ""]
    if undated:
        lines += ["## Facts with no known date", "",
                  "These may or may not apply on that date. Their notes carry no date."] + \
                 [f"- **{f['topic']}/{f['key']}**: {f['value']} [{f['id']}]{trust.mark(f)} ({f['status']})"
                  for f in undated] + [""]
    return "\n".join(lines)


# ---------- applying a delta ----------

def apply_delta(ledger, ops, pending, version, dates=None):
    """Apply delta ops to a copy of the ledger.

    pending: [(number, path)] of the new notes. dates: note name -> YYYY-MM-DD from the
    note's first line (read from pending when not given). New and closed facts get
    valid_from / valid_to from those dates (AMC 1.2).
    Returns (new_ledger, errors, report, touched_topics). The input ledger is not changed.
    """
    if dates is None:
        dates = {p.name: note_date(p) for _, p in pending}

    def when(names):
        newest = by_number(names)
        return dates.get(newest[-1]) if newest else None

    new = Ledger(copy.deepcopy(ledger.manifest), copy.deepcopy(ledger.facts))
    errors = []
    report = {"topic": [], "add": [], "update": [], "drop": [], "skip": [], "redact": [], "scrubbed": []}
    pending_names = {p.name for _, p in pending}
    cited = set()
    touched = set()

    for n, op in enumerate(ops, 1):
        where = f"delta line {n}"
        kind = op.get("op")
        if kind not in OPS:
            errors.append(f"{where}: op must be one of {list(OPS)}")
            continue
        src = op.get("source", [])
        if isinstance(src, str):
            src = [src]
        if kind != "topic":
            if not src:
                errors.append(f"{where}: {kind} needs a source")
            for s in src:
                if s not in pending_names:
                    errors.append(f"{where}: source {s} is not a new note since the last checkpoint")
            cited.update(src)
        if kind in RISKY_OPS + ("skip",) and not str(op.get("reason", "")).strip():
            errors.append(f"{where}: {kind} needs a reason")

        if kind == "skip":
            report["skip"].append(op)
            continue

        if kind == "redact":
            fid = op.get("id", "")
            fact = next((f for f in new.all_facts() if f["id"] == fid), None)
            if fact is None:
                errors.append(f"{where}: redact needs the id of an existing fact, got '{fid}'")
                continue
            if fact.get("redacted"):
                errors.append(f"{where}: {fid} is already redacted")
                continue
            also = op.get("also", [])
            if isinstance(also, str):
                also = [also]
            if not isinstance(also, list) or any(
                    not isinstance(a, str) or len(a.strip()) < MIN_SCRUB for a in also):
                errors.append(f"{where}: also must be a list of strings, "
                              f"each at least {MIN_SCRUB} characters")
                continue
            if not str(op.get("reason", "")).strip():
                continue  # error already recorded above
            scrub = [fact["value"]] + [a.strip() for a in also]
            was = fact["status"]
            fact["value"] = REDACTED
            fact["redacted"] = True
            fact["redacted_in"] = version
            fact["redact_reason"] = op["reason"].strip()
            fact["source"] = fact["source"] + [s for s in src if s not in fact["source"]]
            if was == "active":
                fact["status"] = "dropped"
                fact["reason"] = fact["redact_reason"]
            fact["hash"] = fact_hash(fact)
            report["redact"].append({"id": fid, "topic": fact["topic"], "key": fact["key"],
                                     "was": was, "reason": fact["redact_reason"],
                                     "source": src, "scrub": scrub})
            touched.add(fact["topic"])
            continue

        topic = op.get("topic", "")
        if not TOPIC_RE.match(str(topic)):
            errors.append(f"{where}: bad topic '{topic}' (lowercase letters, digits, - and _)")
            continue

        if kind == "topic":
            if topic in new.facts:
                errors.append(f"{where}: topic {topic} already exists")
                continue
            new.facts[topic] = []
            new.manifest["topics"][topic] = {"description": str(op.get("description", "")).strip()}
            report["topic"].append(op)
            touched.add(topic)
            continue

        if topic not in new.facts:
            errors.append(f"{where}: unknown topic {topic}. Add a topic op first.")
            continue
        key = op.get("key", "")
        if not KEY_RE.match(str(key)):
            errors.append(f"{where}: bad key '{key}' (lowercase letters, digits, . - and _)")
            continue
        current = new.active(topic, key)

        if kind in ("add", "update"):
            value = str(op.get("value", "")).strip()
            if not value:
                errors.append(f"{where}: {kind} needs a value")
                continue
            if kind == "add" and current:
                errors.append(f"{where}: {topic}/{key} already has an active fact "
                              f"{current['id']}. Use update.")
                continue
            if kind == "update" and not current:
                errors.append(f"{where}: {topic}/{key} has no active fact to update. Use add.")
                continue
            if kind == "update" and current["value"] == value:
                errors.append(f"{where}: {topic}/{key} update has the same value as {current['id']}")
                continue
            fid = f"F{new.manifest['next_id']:04d}"
            new.manifest["next_id"] += 1
            fact = {"id": fid, "topic": topic, "key": key, "value": value, "status": "active",
                    "source": src, "version": version, "valid_from": when(src)}
            fact.update({k: op[k] for k in ("said_by", "weak") if op.get(k)})
            fact["hash"] = fact_hash(fact)
            if kind == "update":
                old_text = current["value"]
                current["status"] = "superseded"
                current["superseded_by"] = fid
                current["valid_to"] = fact["valid_from"]
                current["closed_in"] = version
                current["reason"] = op["reason"].strip()
                current["hash"] = fact_hash(current)
                report["update"].append(dict(fact, old_id=current["id"], old_value=old_text,
                                             reason=current["reason"]))
            else:
                report["add"].append(fact)
            new.facts[topic].append(fact)
            touched.add(topic)

        elif kind == "drop":
            if not current:
                errors.append(f"{where}: {topic}/{key} has no active fact to drop")
                continue
            current["status"] = "dropped"
            current["valid_to"] = when(src)
            current["closed_in"] = version
            current["reason"] = op["reason"].strip()
            current["source"] = current["source"] + [s for s in src if s not in current["source"]]
            current["hash"] = fact_hash(current)
            report["drop"].append(dict(current))
            touched.add(topic)

    scrub_ledger(new, report, touched)

    for name in sorted(pending_names - cited):
        errors.append(f"{name} is not the source of any op. Add a fact or a skip with a reason.")

    if pending:
        new.manifest["covers_through"] = max([n for n, _ in pending]
                                             + [int(ledger.manifest.get("covers_through", 0))])
    new.manifest["version"] = version
    new.manifest["amc"] = AMC_VERSION
    new.refresh_hashes()
    return new, errors, report, touched


def scrub_ledger(ledger, report, touched):
    """After redacts: remove the redacted text from every text field of every fact.

    A reason or another fact's value can quote the redacted text. Each fact changed
    this way is listed in the report, so the reviewer sees it.
    """
    strings = sorted({s for x in report["redact"] for s in x["scrub"] if s}, key=len, reverse=True)
    if not strings:
        return
    for f in ledger.all_facts():
        changed = False
        for field in ("value", "reason", "redact_reason"):
            text = f.get(field)
            if not isinstance(text, str):
                continue
            new = text
            for s in strings:
                new = new.replace(s, REDACTED)
            if new != text:
                f[field] = new
                changed = True
        if changed:
            f["hash"] = fact_hash(f)
            touched.add(f["topic"])
            report["scrubbed"].append(f["id"])
    ledger.refresh_hashes()



# ---------- the gate checks (AMC 2.0) ----------

_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")
_WORD_RE = re.compile(r"[a-z0-9_]+(?:\.[0-9]+)?")
_SMALL_NUMBERS = {"zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
                  "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
                  "eleven": "11", "twelve": "12"}


def plain(text):
    """Lowercase words and numbers only, so a quote matches whatever the spacing or marks."""
    return " ".join(_WORD_RE.findall(str(text).lower()))


def numbers_in(text):
    """The numbers in a text, plus small ones written as words. 7,000 and 7000 are the same."""
    found = {n.replace(",", "").rstrip(".") for n in _NUMBER_RE.findall(str(text))}
    return found | {_SMALL_NUMBERS[w] for w in plain(text).split() if w in _SMALL_NUMBERS}


def _op_sources(op):
    src = op.get("source") or []
    return [src] if isinstance(src, str) else list(src)


def evidence_errors(ledger, ops, notes, need_quote=False):
    """Check each change against its source notes. notes: note name -> text.

    1. A quote, when given (or always with need_quote), stands in a source note, word for word.
    2. With a quote: every number in a new value stands in a source note or in the value it replaces.
    3. A value has at most max_value_chars characters.
    """
    limit = int(ledger.manifest.get("max_value_chars") or 0)
    active = {(f["topic"], f["key"]): f for f in ledger.all_facts() if f.get("status") == "active"}
    by_id = {f["id"]: f for f in ledger.all_facts()}
    errors = []
    for n, op in enumerate(ops, 1):
        kind = op.get("op")
        if kind not in CHANGE_OPS:
            continue
        where = f"delta line {n}"
        text = "\n".join(notes.get(s, "") for s in _op_sources(op))
        quote = plain(op.get("quote", ""))
        if not quote:
            if need_quote:
                errors.append(f"{where}: {kind} needs a quote from its source note")
        elif quote not in plain(text):
            errors.append(f"{where}: the quote is not in the source note, word for word")
        if kind == "drop":
            continue
        value = str(op.get("value", ""))
        if limit and len(value) > limit:
            errors.append(f"{where}: the value has {len(value)} characters, the limit is {limit}. "
                          "State what is true now. Do not keep a log inside a fact.")
        if quote or need_quote:
            old = active.get((str(op.get("topic", "")), str(op.get("key", ""))))
            known = numbers_in(text) | (numbers_in(old["value"]) if old else set())
            if op.get("restores"):  # an undo: the value is that of an older fact, not of the note
                back = by_id.get(op["restores"])
                if back is None or back["value"] != value:
                    errors.append(f"{where}: the value is not that of {op['restores']}")
                    continue
                known |= numbers_in(value)
            missing = sorted(numbers_in(value) - known)
            if missing:
                errors.append(f"{where}: {', '.join(missing)} is not in the source note"
                              + (" or in the value it replaces" if old else ""))
    return errors


def review_reasons(ledger, ops, dates):
    """Why people must look at this delta: [(approvals, reason)]. Empty means it applies alone.

    Three layers. Automatic: skip, topic, a new fact, and an update to a fact younger than
    review_after_days (default 30). One person: an update to a fact that has stood that long or
    has no date, and a new fact in a protected topic. Two people: a drop, a redact, and an
    update inside a protected topic. dates: note name -> YYYY-MM-DD.

    In trust mode only two things wait: a change in a protected topic, as above, and a redact
    (one person), because it cannot be undone.
    """
    trust = ledger.mode == TRUST
    days = int(ledger.manifest.get("review_after_days", REVIEW_AFTER_DAYS) or 0)
    topics = ledger.manifest.get("topics", {})
    by_id = {f["id"]: f for f in ledger.all_facts()}
    active = {(f["topic"], f["key"]): f for f in ledger.all_facts() if f.get("status") == "active"}
    reasons = []
    for n, op in enumerate(ops, 1):
        kind, where = op.get("op"), f"delta line {n}"
        topic = str(op.get("topic", ""))
        name = f"{topic}/{op.get('key')}"
        guarded = bool(topics.get(topic, {}).get("protected"))
        if kind == "redact":
            reasons.append((1 if trust else 2, f"{where}: redact removes the text of {op.get('id')} for good"))
        elif trust and not guarded:
            continue
        elif kind == "drop":
            reasons.append((2, f"{where}: drop closes {name}"))
        elif kind == "add" and guarded:
            reasons.append((1, f"{where}: add creates {name} in the protected topic {topic}"))
        elif kind == "update" and guarded:
            reasons.append((2, f"{where}: update changes {name} in the protected topic {topic}"))
        elif kind == "update":
            old = active.get((topic, str(op.get("key", ""))))
            if not days:
                reasons.append((1, f"{where}: update changes {name}"))
                continue
            newest = by_number(_op_sources(op))
            when = dates.get(newest[-1]) if newest else None
            try:
                age = (datetime.date.fromisoformat(when) - datetime.date.fromisoformat(old["valid_from"])).days
            except (TypeError, ValueError, KeyError):
                age = None
            if old is not None and age is None:
                reasons.append((1, f"{where}: update changes {name}, which has no known date"))
            elif age is not None and age >= days:
                reasons.append((1, f"{where}: update changes {name}, which has stood for {age} days"))
    return reasons


def check_draft(out, need_quote=False, only=None):
    """Return (errors, changes_md, new_ledger, covered_files, touched_topics).

    only: note names. Check the delta against these notes alone (a held change being approved).
    """
    try:
        ledger = Ledger.load(out)
    except ValueError as e:
        return [f"Ledger: {e}"], "", None, [], set()
    if ledger is None:
        return [f"No {LEDGER}/{MANIFEST}. Run init (new folder) or migrate (v1.0 folder)."], "", None, [], set()
    errors = [f"Ledger: {e}" for e in ledger.integrity_errors()]
    delta_path = out / DRAFT / DELTA
    if not delta_path.exists():
        return errors + [f"Missing {DRAFT}/{DELTA}"], "", None, [], set()
    try:
        ops = read_jsonl(delta_path)
    except ValueError as e:
        return errors + [f"Delta: {e}"], "", None, [], set()
    bad = [n for n, op in enumerate(ops, 1) if not isinstance(op, dict)]
    if bad:
        return errors + [f"Delta line {n} is not a JSON object" for n in bad], "", None, [], set()
    if not need_quote:  # a roll-up draft. Lines from the gate always need a quote.
        errors += [f"delta line {n}: {k} is set by the gate, not by the writer"
                   for n, op in enumerate(ops, 1) for k in GATE_FIELDS if k in op]
    if only is None:
        pending = open_notes(out, int(ledger.manifest.get("covers_through", 0)))
    else:
        pending = [(n, p) for n, p in commits(out, 0) if p.name in only]
    if not pending:
        errors.append("No new notes since the last checkpoint. Nothing to roll up.")
    version = int(ledger.manifest.get("version", 0)) + 1
    new, op_errors, rep, touched = apply_delta(ledger, ops, pending, version)
    errors += op_errors
    errors += evidence_errors(ledger, ops, {p.name: read_text(p) for _, p in pending}, need_quote)

    md = render(new)
    budget = int(new.manifest.get("token_budget", 8000))
    md_tokens = tokens(md)
    if md_tokens > budget:
        errors.append(f"checkpoint.md would be about {md_tokens} tokens, budget is {budget}. "
                      f"Split a topic or drop facts that no longer matter.")

    leveled = review_reasons(ledger, ops, {p.name: note_date(p) for _, p in pending})
    reasons = [r for _, r in leveled]
    approvals = max([k for k, _ in leveled] or [0])
    risk = "review" if reasons else "low"
    lines = [f"# Changes in checkpoint v{version}", "",
             f"Risk: **{risk}**", ""] + (
        [f"Approvals needed: {approvals}", ""] + [f"- {r}" for r in reasons] + [""] if reasons else []) + [
             f"Rolls up {len(pending)} notes, through {new.manifest['covers_through']:04d}. "
             f"{len(ops)} ops. Topics touched: {', '.join(sorted(touched)) or 'none'}. "
             f"checkpoint.md is about {md_tokens} of {budget} tokens.", ""]

    def section(title, items, show):
        lines.append(f"## {title} ({len(items)})")
        lines.extend(show(x) for x in items) if items else lines.append("- none")
        lines.append("")

    src = lambda x: ", ".join(x.get("source", []))
    section("New topics", rep["topic"], lambda x: f"- {x['topic']}: {x.get('description', '')}")
    since = lambda f: f", from {f['valid_from']}" if f.get("valid_from") else ""  # noqa: E731
    section("Added", rep["add"],
            lambda f: f"- {f['id']} {f['topic']}/{f['key']}: {f['value']} ({src(f)}{since(f)})")
    section("Updated", rep["update"],
            lambda f: f"- {f['topic']}/{f['key']}: was '{f['old_value']}' [{f['old_id']}], "
                      f"now '{f['value']}' [{f['id']}]. Why: {f['reason']} ({src(f)}{since(f)})")
    section("Dropped", rep["drop"],
            lambda f: f"- {f['id']} {f['topic']}/{f['key']}: {f['value']}. Why: {f['reason']}")
    section("Skipped notes", rep["skip"], lambda x: f"- {src(x)}: {x.get('reason', '')}")
    section("Redacted", rep["redact"],
            lambda x: f"- {x['id']} {x['topic']}/{x['key']} (was {x['was']}): value removed here "
                      f"and in the archive. Why: {x['reason']} ({src(x)})")
    if rep["scrubbed"]:
        lines += ["Redacted text was also removed from these facts: "
                  + ", ".join(sorted(set(rep["scrubbed"]))) + ".", ""]
    if errors:
        lines += ["## Verify failed", ""] + [f"- {e}" for e in errors] + [""]
    new.scrub = [s for x in rep["redact"] for s in x["scrub"]]
    new.review = reasons
    new.approvals = approvals
    return errors, "\n".join(lines), new, [p for _, p in pending], touched


SCRUB_SUFFIXES = (".md", ".json", ".jsonl", ".txt")


def scrub_archive(out, strings):
    """Replace redacted text in every archived text file. Returns the files changed.

    This is the one place AMC overwrites old files. It never deletes a file.
    """
    forms = set()
    for s in strings:
        forms.add(s)
        forms.add(json.dumps(s, ensure_ascii=False)[1:-1])
        forms.add(json.dumps(s)[1:-1])
    forms = sorted((f for f in forms if f), key=len, reverse=True)
    changed = []
    arch = out / "_archive"
    if not arch.exists():
        return changed
    for p in sorted(arch.rglob("*")):
        if not (p.is_file() and p.suffix in SCRUB_SUFFIXES):
            continue
        text = read_text(p)
        new = text
        for f in forms:
            new = new.replace(f, REDACTED)
        if new != text:
            write_text(p, new)
            changed.append(p)
    return changed



# ---------- versions: snapshots and replay ----------

def snapshot_every(manifest):
    """Versions between full ledger snapshots in the archive. 0 = the 1.1 full-copy archive."""
    try:
        return max(0, int(manifest.get("snapshot_every", SNAPSHOT_EVERY)))
    except (TypeError, ValueError):
        return SNAPSHOT_EVERY


def archived_versions(out):
    """Sorted numbers of the _archive/vN/ folders."""
    arch = out / "_archive"
    if not arch.exists():
        return []
    return sorted(int(m.group(1)) for d in arch.iterdir()
                  if d.is_dir() and (m := VERSION_DIR_RE.match(d.name)))


def rebuild(folder, version):
    """The ledger as it was right after checkpoint `version` was promoted.

    Starts from the nearest full snapshot at or before that version (or from an empty
    ledger) and replays the archived deltas with their archived notes. Checks each step
    against the archived manifest hash when one exists. Reads only the archive.
    """
    out = Path(folder)
    cur = Ledger.load(out)
    if cur is None:
        raise ValueError("No ledger. Run init or migrate.")
    now = int(cur.manifest.get("version", 0))
    version = int(version)
    if version == now:
        return cur
    if not 0 <= version < now:
        raise ValueError(f"No version {version}. This folder has versions 0 to {now}.")
    arch = out / "_archive"
    snaps = [v for v in archived_versions(out)
             if v <= version and (arch / f"v{v}" / SNAPSHOT_DIR / MANIFEST).exists()]
    if snaps:
        base = max(snaps)
        ledger = Ledger.load_dir(arch / f"v{base}" / SNAPSHOT_DIR)
    else:
        if (arch / "v1.0").exists():
            raise ValueError("This folder was migrated from AMC 1.0 and has no snapshot at or "
                             f"before v{version}, so that version cannot be rebuilt.")
        base = 0
        ledger = Ledger.empty(int(cur.manifest.get("token_budget", 6000)))
        first = arch / "v1" / "previous-manifest.json"
        if first.exists():  # version 0 as init left it, maybe with empty topics
            m0 = json.loads(read_text(first))
            if any(meta.get("facts", 0) for meta in m0.get("topics", {}).values()):
                raise ValueError("Version 0 already held facts and there is no snapshot, "
                                 f"so v{version} cannot be rebuilt.")
            ledger = Ledger(m0, {t: [] for t in m0.get("topics", {})})
    if version == base:
        return ledger

    def adopt(led, meta):
        """Topics the owner made (amc.py topic) are in the manifest, not in a delta."""
        for t, info in (meta or {}).get("topics", {}).items():
            if t not in led.facts and not info.get("facts"):
                led.facts[t] = []
                led.manifest["topics"][t] = {"description": info.get("description", "")}
        led.refresh_hashes()

    after_base = arch / f"v{base + 1}" / "previous-manifest.json"
    adopt(ledger, json.loads(read_text(after_base)) if after_base.exists() else None)
    # A redact rewrites old text in the archive, so versions before it cannot match their old hash.
    redact_after = set()
    for v in range(base + 1, now + 1):
        d = arch / f"v{v}" / DELTA
        if d.exists() and '"redact"' in read_text(d):
            redact_after.add(v)
    for v in range(base + 1, version + 1):
        d = arch / f"v{v}"
        if not (d / DELTA).exists():
            raise ValueError(f"Cannot rebuild v{version}: _archive/v{v}/{DELTA} is missing.")
        ops = read_jsonl(d / DELTA)
        pending = sorted((note_num(p.name), p) for p in d.iterdir()
                         if p.is_file() and COMMIT_RE.match(p.name))
        new, errors, _, _ = apply_delta(ledger, ops, pending, v)
        if errors:
            raise ValueError(f"Cannot rebuild v{v}: {errors[0]}")
        nxt = arch / f"v{v + 1}" / "previous-manifest.json"
        meta = cur.manifest if v == now else (
            json.loads(nxt.read_text(encoding="utf-8")) if nxt.exists() else None)
        adopt(new, meta)
        if meta:
            for k in ("mode", "decides", "approved_by", "approved_on", "token_budget"):
                if k in meta:
                    new.manifest[k] = meta[k]
            if (meta.get("ledger_hash") and not any(r > v for r in redact_after)
                    and meta["ledger_hash"] != new.manifest["ledger_hash"]):
                raise ValueError(f"Rebuilt v{v} does not match its archived manifest "
                                 f"(ledger hash). The archive was changed.")
        ledger = new
    return ledger


def stamp(folder):
    """Save valid_from / valid_to dates into facts that do not have them yet (AMC 1.1 folders).

    Dates come from the first line of the archived notes, read once. Fact hashes do not
    cover dates, so the ledger hash stays the same. The old topic files are kept in
    _archive/stamp-vN/ first. Returns (count of facts changed, message).
    """
    out = Path(folder)
    ledger = Ledger.load(out)
    if ledger is None:
        raise ValueError("No ledger. Run init or migrate.")
    bad = ledger.integrity_errors()
    if bad:
        raise ValueError("Ledger integrity check failed. Fix it first: " + bad[0])
    fd = FactDates(ledger, out)
    plan = []
    for f in ledger.all_facts():
        add = {}
        if "valid_from" not in f:
            add["valid_from"] = fd.start(f)
        if f["status"] != "active" and "valid_to" not in f:
            add["valid_to"] = fd.end(f)
        if add:
            plan.append((f, add))
    if not plan:
        return 0, "Every fact already has its dates. Nothing to do."
    touched = sorted({f["topic"] for f, _ in plan})
    backup = out / "_archive" / f"stamp-v{ledger.manifest['version']}"
    if backup.exists():
        raise ValueError(f"{backup} already exists. Stopping so nothing is overwritten.")
    backup.mkdir(parents=True)
    for t in touched:
        shutil.copy2(out / LEDGER / f"{t}.jsonl", backup / f"previous-{t}.jsonl")
    for f, add in plan:
        f.update(add)
    ledger.save(out, topics=touched)
    known = sum(1 for _, add in plan if add.get("valid_from"))
    return len(plan), (f"Saved dates in {len(plan)} facts ({known} with a known start date). "
                       f"Old topic files are in {backup}.")


# ---------- Python API ----------
# Call these from code. They print nothing and return errors as a list.

def verify(folder):
    """Check the draft. Returns (ok, errors, changes_md). Writes changes.md into the draft."""
    out = Path(folder)
    if not (out / DRAFT / DELTA).exists():
        return False, [f"Missing {DRAFT}/{DELTA}"], ""
    errors, report, _, _, _ = check_draft(out)
    if report:
        write_text(out / DRAFT / "changes.md", report)
    return not errors, errors, report


def promote(folder, by, need_quote=False, only=None):
    """Apply the draft if it passes. Returns (ok, errors, message). Never prompts."""
    out = Path(folder)
    if not str(by).strip():
        return False, ["Give a name with by. Promote is the gate."], ""
    errors, report, new, covered, touched = check_draft(out, need_quote, only)
    if errors:
        return False, errors, report
    version = int(new.manifest["version"])
    arch = out / "_archive" / f"v{version}"
    if arch.exists():
        return False, [f"{arch} already exists. Stopping so nothing is overwritten."], ""
    arch.mkdir(parents=True)

    # Keep the old manifest, then move the covered notes. With snapshot_every = 0 (the 1.1
    # behaviour) also keep full copies of every touched topic file and of checkpoint.md.
    # Otherwise the archived deltas plus a full snapshot every N versions rebuild any version.
    every = snapshot_every(new.manifest)
    shutil.copy2(out / LEDGER / MANIFEST, arch / "previous-manifest.json")
    if every == 0:
        for t in touched:
            if (out / LEDGER / f"{t}.jsonl").exists():
                shutil.copy2(out / LEDGER / f"{t}.jsonl", arch / f"previous-{t}.jsonl")
        if (out / "checkpoint.md").exists():
            shutil.move(str(out / "checkpoint.md"), str(arch / "previous-checkpoint.md"))
    for p in covered:
        shutil.move(str(p), str(arch / p.name))

    today = datetime.date.today().isoformat()
    new.manifest["approved_by"] = str(by).strip()
    new.manifest["approved_on"] = today
    for f in new.all_facts():  # when the gate recorded each new or closed fact
        if f.get("version") == version and "recorded_on" not in f:
            f["recorded_on"] = today
        if f.get("closed_in") == version and "closed_on" not in f:
            f["closed_on"] = today
    new.save(out, topics=touched)  # incremental: only touched topics are rewritten
    write_text(out / "checkpoint.md", render(new))
    if every and version % every == 0:
        snap = arch / SNAPSHOT_DIR
        snap.mkdir()
        for p in sorted((out / LEDGER).iterdir()):
            if p.is_file():
                shutil.copy2(p, snap / p.name)
    write_text(arch / "changes.md", report)
    shutil.move(str(out / DRAFT / DELTA), str(arch / DELTA))
    if (out / DRAFT / "changes.md").exists():
        (out / DRAFT / "changes.md").unlink()   # a copy is saved in the archive
    _forget_senders(out)
    msg = (f"Checkpoint v{version} is live. {len(covered)} notes moved to {arch}. "
           f"Topics rewritten: {', '.join(sorted(touched)) or 'none'}.")
    if every and version % every == 0:
        msg += f" Full ledger snapshot saved in {arch / SNAPSHOT_DIR}."
    if new.scrub:
        scrubbed = scrub_archive(out, new.scrub)
        msg += f" Redacted text removed from {len(scrubbed)} archived file(s)."
    try:
        (out / DRAFT).rmdir()
    except OSError:
        msg += f" Note: {DRAFT}/ still holds other files. Left it in place."
    return True, [], msg


def view(folder, topics=None, include_all=False, history=False, as_of=None, keys=None,
         version=None):
    """Markdown of the given topics (all if None). Same input, same output.

    history=True gives every fact with the notes it was valid, for audits.
    as_of="YYYY-MM-DD" gives only the facts in force on that date, for past-date questions.
    keys limits any view to those fact keys (a key lookup).
    version=N shows the memory as it was after checkpoint N, rebuilt from the archive.
    """
    out = Path(folder)
    if sum(bool(x) for x in (include_all, history, as_of)) > 1:
        raise ValueError("Pick one of include_all, history and as_of.")
    if as_of is not None:
        as_of = str(as_of).strip()
        try:
            if not ISO_DATE_RE.match(as_of):
                raise ValueError
            datetime.date.fromisoformat(as_of)
        except ValueError:
            raise ValueError(f"as_of must be a date like 2026-08-01, got '{as_of}'")
    ledger = rebuild(out, version) if version is not None else Ledger.load(out)
    if ledger is None:
        raise ValueError("No ledger. Run init or migrate.")
    unknown = set(topics or []) - set(ledger.facts)
    if unknown:
        raise ValueError(f"Unknown topic(s): {', '.join(sorted(unknown))}")
    chosen = set(topics) if topics else None
    keyset = set(keys) if keys else None
    if keyset:
        have = {f["key"] for t, rows in ledger.facts.items() if not chosen or t in chosen for f in rows}
        missing = keyset - have
        if missing:
            raise ValueError(f"Unknown key(s): {', '.join(sorted(missing))}")
    if as_of:
        return render_as_of(ledger, out, as_of, topics=chosen, keys=keyset)
    if history:
        return render_history(ledger, out, topics=chosen, keys=keyset)
    return render(ledger, topics=chosen, include_all=include_all, keys=keyset)


# ---------- commands ----------

AUTO = "auto (gate, low risk)"
AUTO_TRUST = "auto (trust)"


def _answer(status, errors=(), reasons=(), message="", told=()):
    return {"status": status, "errors": list(errors), "reasons": list(reasons), "told": list(told),
            "message": message}


def _clear_draft(out):
    """Take away the delta this call wrote. Nothing else is touched."""
    for name in (DELTA, "changes.md"):
        if (out / DRAFT / name).exists():
            (out / DRAFT / name).unlink()
    try:
        (out / DRAFT).rmdir()
    except OSError:
        pass


def note_senders(out):
    """Who sent each open note: {note name: sender}."""
    return json.loads(read_text(Path(out) / SENDERS) or "{}")


def set_sender(folder, note, sender):
    """Record who sent an open note. Call it from the login or channel, never with a name the model gave."""
    out = Path(folder)
    if not str(sender).strip():
        raise ValueError("Give the sender's name.")
    if not (out / note).is_file():
        raise ValueError(f"No open note {note} in this folder.")
    known = note_senders(out)
    known[note] = str(sender).strip()
    write_text(out / SENDERS, json.dumps(known, indent=1, ensure_ascii=False, sort_keys=True) + "\n")


def _forget_senders(out):
    """Keep only the notes that are still in the folder. The facts carry the sender of the others."""
    known = note_senders(out)
    left = {n: who for n, who in known.items() if (out / n).is_file()}
    if left != known:
        write_text(out / SENDERS, json.dumps(left, indent=1, ensure_ascii=False, sort_keys=True) + "\n")


def _claim_key(topic, key):
    full = f"{topic}.{key}"
    if len(full) <= 80:
        return full
    return full[:63] + "-" + hashlib.sha256(full.encode("utf-8")).hexdigest()[:16]


def route(ledger, ops, senders):
    """Trust mode: turn the proposed lines into the lines their senders may write.

    senders: note name -> sender. Returns (lines, errors, told). told says in plain words what
    the ranks did, so nothing happens in silence.

    1. A line changes a fact only if its sender ranks at least as high as the fact. Newest wins.
    2. A weaker line is kept as a claim in the topic "unconfirmed". The fact stays in force.
    3. The agent's own weaker lines are left out. It repeats people, so it is not a second source.
       It cannot settle an open claim, and what it makes of a weak fact stays weak.
    4. undo puts back what the fact said before, or drops it if there was nothing before.
    """
    trust, limit = Trust(ledger), int(ledger.manifest.get("max_value_chars") or MAX_VALUE_CHARS)
    fixed, topics = trust.on, set(ledger.facts)
    out, errors, told = [], [], []
    now = {(f["topic"], f["key"]): f for f in ledger.all_facts() if f["status"] == "active"}

    def put(topic, key, value, op, me):
        """Add or update, whichever fits. The writer does not have to know which."""
        old = now.get((topic, key))
        line = {"topic": topic, "key": key, "value": value, "said_by": me}
        line.update({k: op[k] for k in ("quote", "source", "restores") if k in op})
        if old is not None and old["value"] == value:
            if topic == SAID or trust.rank(old) >= trust.rank_of(me, topic):
                return
            out.append({"op": "drop", **{k: v for k, v in line.items() if k not in ("value", "restores")},
                        "reason": "said again by a stronger sender"})
            old = None
        line["op"] = "update" if old else "add"
        if old:
            line["reason"] = str(op.get("reason") or "the note says so")
            if me == AGENT and trust.rank(old) == ANYONE:
                line["weak"] = True
        if topic not in topics and (topic == SAID or not fixed):
            topics.add(topic)
            out.append({"op": "topic", "topic": topic,
                        "description": "claims against a fact, not in force" if topic == SAID else ""})
        out.append(line)
        now[topic, key] = {k: v for k, v in line.items() if k in ("topic", "key", "value", "said_by", "weak")}

    for n, op in enumerate(ops, 1):
        kind, topic, key = op.get("op"), str(op.get("topic", "")), str(op.get("key", ""))
        if kind == "topic":
            if topic in topics:
                continue
            if fixed or topic == SAID:
                errors.append(f"delta line {n}: the owner sets the topics here. Use one of: "
                              + ", ".join(sorted(topics - {SAID})))
                continue
            topics.add(topic)
            out.append(op)
            continue
        # A line is as strong as its weakest source.
        who = [senders.get(s, AGENT) for s in _op_sources(op)] or [AGENT]
        me = min(who, key=lambda s: trust.rank_of(s, topic))
        if kind not in CHANGE_OPS + ("undo",):
            out.append({**op, "said_by": me} if kind in OPS else op)
            continue
        if topic == SAID or (fixed and topic not in topics):
            errors.append(f"delta line {n}: no topic {topic} to write to. Use one of: "
                          + ", ".join(sorted(topics - {SAID})))
            continue
        name = f"{topic}/{key}"
        old, claim = now.get((topic, key)), now.get((SAID, _claim_key(topic, key)))
        if kind in ("drop", "undo") and old is None:
            told.append(f"{name}: nothing to {kind}, it has no fact in force")
            continue
        if old is not None and (trust.rank_of(me, topic) < trust.rank(old) or (claim and me == AGENT and trust.on)):
            if me == AGENT:
                told.append(f"{name}: left out, the agent cannot change this fact")
            else:  # the sender's own words, so a reader sees what was said
                words = str(op.get("quote") or op.get("value") or "")[:limit]
                put(SAID, _claim_key(topic, key), words, {k: v for k, v in op.items() if k != "restores"}, me)
                told.append(f"{name}: kept as unconfirmed, {me} does not decide about {topic}")
            continue
        if kind == "undo" and "id" not in old:
            told.append(f"{name}: not undone, this same write has just changed it")
            continue
        if kind == "undo":
            if op.get("on") and op["on"] != old.get("valid_from"):
                told.append(f"{name}: not undone, the fact in force is not from {op['on']}")
                continue
            prev = trust.before(old)
            why = f"undo of {newest_source(old)}"
            if prev is None:
                kind, op = "drop", {**op, "reason": why + ", there was no value before"}
            else:
                op = {**op, "value": prev["value"], "restores": prev["id"], "reason": why}
        if kind == "drop":
            line = {k: v for k, v in op.items() if k not in ("on", "restores")}
            out.append({**line, "op": "drop", "said_by": me, "reason": str(op.get("reason") or "the note says so")})
            now.pop((topic, key))
        else:
            put(topic, key, str(op.get("value", "")).strip(), op, me)
        if claim:  # a sender who decides has spoken, so the claim is settled
            out.append({"op": "drop", "topic": SAID, "key": _claim_key(topic, key), "source": op.get("source"),
                        "quote": op.get("quote"), "said_by": me, "reason": "settled by a sender who decides"})
            now.pop((SAID, _claim_key(topic, key)))
    cited = {s for op in out for s in _op_sources(op)}
    for s in sorted({s for op in ops for s in _op_sources(op)} - cited):
        out.append({"op": "skip", "source": [s], "said_by": senders.get(s, AGENT), "reason": "nothing new"})
    return out, errors, told


def write(folder, ops, by, sender=None):
    """The gate in one call. Hand in fact lines for the open notes, get one answer.

    Returns {"status", "errors", "reasons", "told", "message"}:
      applied  the ledger changed and the notes moved to the archive. told lists what the ranks did.
      held     the lines wait in _held/ for a person (approve or reject). The writer can go on:
               later writes are not blocked. In trust mode only protected topics and redacts wait.
      refused  nothing changed. errors names each line and rule.
    by names the writer, the program or model that proposes the lines. sender names who sent the
    notes. Take it from a login or a channel, never from the model. A sender recorded with
    set_sender wins. Without a sender a note counts as the agent's own.
    A writer cannot approve.
    """
    ops = [{k: v for k, v in op.items() if k not in GATE_FIELDS} if isinstance(op, dict) else op
           for op in (ops or [])]
    return _gate(folder, ops, by, sender)


def _gate(folder, ops, by, sender=None):
    out = Path(folder)
    if not str(by).strip():
        return _answer("refused", ["Give a name with by."])
    if not ops:
        return _answer("refused", ["No fact lines given."])
    if (out / DRAFT / DELTA).exists():
        return _answer("refused", [f"A delta is waiting in {DRAFT}/ (a roll-up in progress). "
                                   "Run promote, or take it out, then write again."])
    try:
        ledger = Ledger.load(out)
    except ValueError as e:
        return _answer("refused", [f"Ledger: {e}"])
    told = []
    if ledger is not None and ledger.mode == TRUST:
        bad = [f"Delta line {n} is not a JSON object" for n, op in enumerate(ops, 1) if not isinstance(op, dict)]
        if bad:
            return _answer("refused", bad)
        given = str(sender or AGENT).strip() or AGENT
        senders = {s: given for op in ops for s in _op_sources(op)}
        senders.update(note_senders(out))
        ops, errors, told = route(ledger, ops, senders)
        if errors:
            return _answer("refused", errors)
    (out / DRAFT).mkdir(exist_ok=True)
    write_jsonl(out / DRAFT / DELTA, ops)
    errors, report, new, covered, _ = check_draft(out, need_quote=True)
    if errors:
        _clear_draft(out)
        return _answer("refused", errors, message=report)
    if new.review:
        (out / HELD).mkdir(exist_ok=True)
        name = covered[0].name[:-3]
        shutil.move(str(out / DRAFT / DELTA), str(out / HELD / f"{name}.jsonl"))
        write_text(out / HELD / f"{name}.md", report)
        write_text(out / HELD / f"{name}.approvals.json",
                   json.dumps({"needed": new.approvals, "by": []}) + "\n")
        _clear_draft(out)
        return _answer("held", reasons=new.review, message=report, told=told)
    if ledger.mode == TRUST:
        label = f"{AUTO_TRUST}, sender {', '.join(sorted({op['said_by'] for op in ops if op.get('said_by')}))}"
    else:
        label = AUTO
    ok, errors, msg = promote(out, f"{label}, writer {str(by).strip()}", need_quote=True)
    if not ok:
        _clear_draft(out)
    return _answer("applied" if ok else "refused", errors, message=msg, told=told if ok else ())


def undo(folder, note, by, date=None):
    """Put back what every fact said before one archived note. Returns like write().

    Writes a new note that records the undo, so nothing is deleted. The ranks count here too: by is
    the person who undoes it. A fact that changed again later stays as it is.
    """
    out = Path(folder)
    if not str(by).strip():
        return _answer("refused", ["Give your name with by."])
    ledger = Ledger.load(out)
    if ledger is None or ledger.mode != TRUST:
        return _answer("refused", ["undo needs a folder in trust mode."])
    want = str(note).strip()
    names = {newest_source(f) for f in ledger.all_facts() if f.get("source")}
    hit = [n for n in names if want in (n, n[:-3]) or (want.isdigit() and note_num(n) == int(want))]
    if not hit:
        return _answer("refused", [f"No fact comes from note {want}, so there is nothing to undo."])
    bad, trust, rows = hit[0], Trust(ledger), []
    mine = [f for f in ledger.all_facts() if newest_source(f) == bad and f["topic"] != SAID and not f.get("redacted")]
    dropped = {(f["topic"], f["key"]): f for f in mine if f["status"] == "dropped"}
    text = f"undo of {bad}"
    for f in mine:
        line = {"topic": f["topic"], "key": f["key"], "quote": text, "reason": text}
        older = dropped.get((f["topic"], f["key"]))
        if f["status"] == "active":
            rows.append({"op": "undo", **line})
            if older is not None and trust.before(f) is None:   # the note confirmed an older fact
                rows.append({"op": "add", **line, "value": older["value"], "restores": older["id"]})
        elif f["status"] == "dropped" and ledger.active(f["topic"], f["key"]) is None:
            rows.append({"op": "add", **line, "value": f["value"], "restores": f["id"]})
    if not rows:
        return _answer("refused", [f"Every fact from {bad} has changed since, so there is nothing to undo."])
    if open_notes(out, int(ledger.manifest.get("covers_through", 0))):
        return _answer("refused", ["There are open notes. Write their fact lines first, then undo."])
    nums = [int(ledger.manifest.get("covers_through", 0))] + [n for n, _ in commits(out, 0)]
    name = f"{max(nums) + 1:04d}-undo.md"
    write_text(out / name, f"# Undo, {date or datetime.date.today().isoformat()}\n\n{text}, by {str(by).strip()}\n")
    res = _gate(out, [{**row, "source": [name]} for row in rows], by, sender=by)
    if res["status"] == "refused":
        (out / name).unlink()   # this call wrote it, and nothing refers to it
    return res


def _owner_ledger(folder):
    ledger = Ledger.load(Path(folder))
    if ledger is None:
        raise ValueError("No ledger. Run init or migrate.")
    bad = ledger.integrity_errors()
    if bad:
        raise ValueError("Ledger integrity check failed. Fix it first: " + bad[0])
    return ledger


def add_topic(folder, topic, description=""):
    """The owner makes a topic. Needed once decides is set, because writers cannot add topics then."""
    ledger = _owner_ledger(folder)
    if not TOPIC_RE.match(topic) or topic == SAID:
        raise ValueError(f"Bad topic name {topic}")
    if topic in ledger.facts:
        raise ValueError(f"Topic {topic} already exists.")
    ledger.facts[topic] = []
    ledger.manifest["topics"][topic] = {"description": description}
    ledger.save(Path(folder), topics={topic})
    return f"Topic {topic} is ready."


def set_decides(folder, who, topic, on=True):
    """The owner says who decides about a topic ("*" for all). From the first entry on, ranks count."""
    ledger, who = _owner_ledger(folder), str(who).strip()
    if not who or who == AGENT:
        raise ValueError(f'Give a person\'s name. "{AGENT}" is kept for the agent\'s own notes.')
    if topic != "*" and (topic not in ledger.facts or topic == SAID):
        raise ValueError(f"No topic {topic} in this folder. Make it with the topic command first.")
    table = ledger.manifest.setdefault("decides", {})
    topics = set(table.get(who, [])) - {topic} | ({topic} if on else set())
    table[who] = sorted(topics)
    if not topics:
        del table[who]
    ledger.save(Path(folder), topics=set())
    write_text(Path(folder) / "checkpoint.md", render(ledger))
    note = "" if ledger.mode == TRUST else " This folder is in approval mode, so it has no effect yet."
    return f"{who} {'decides' if on else 'no longer decides'} about {topic}.{note}"


def set_mode(folder, mode):
    """The owner switches a folder between trust and approval."""
    if mode not in (TRUST, APPROVAL):
        raise ValueError(f"mode is {TRUST} or {APPROVAL}")
    ledger = _owner_ledger(folder)
    ledger.manifest["mode"] = mode
    ledger.manifest.setdefault("decides", {})
    ledger.save(Path(folder), topics=set())
    write_text(Path(folder) / "checkpoint.md", render(ledger))
    return f"This folder is in {mode} mode."


def protect(folder, topic, on=True):
    """Mark a topic as protected: a new fact there needs one person, a change needs two."""
    out = Path(folder)
    ledger = Ledger.load(out)
    if ledger is None or topic not in ledger.manifest.get("topics", {}):
        raise ValueError(f"No topic {topic} in this folder.")
    if on:
        ledger.manifest["topics"][topic]["protected"] = True
    else:
        ledger.manifest["topics"][topic].pop("protected", None)
    ledger.save(out, topics=set())
    return f"Topic {topic} is {'protected' if on else 'not protected'}."


def _pick_held(out, note):
    waiting = held(out)
    if not waiting:
        return None, "Nothing is held."
    if note is None:
        return waiting[0], ""
    for h in waiting:
        if str(note).strip() in (h["name"], h["name"] + ".md"):
            return h, ""
    for h in waiting:
        if re.fullmatch(r"\s*\d+\s*", str(note)) and _held_num(h["name"]) == int(note):
            return h, ""
    return None, f"No held change for note {note}. Held: {', '.join(h['name'] for h in waiting)}"


def approve(folder, by, note=None):
    """A person approves held lines (the oldest, or the one for `note`). Returns like write()."""
    out = Path(folder)
    if not str(by).strip():
        return _answer("refused", ["Give your name with by. Approval is the gate."])
    h, why = _pick_held(out, note)
    if h is None:
        return _answer("refused", [why])
    if (out / DRAFT / DELTA).exists():
        return _answer("refused", [f"A delta is waiting in {DRAFT}/. Promote it or take it out first."])
    ledger = Ledger.load(out)
    newest = max(note_num(n) for n in h["notes"])
    for op in h["ops"]:
        if op.get("op") in ("update", "drop"):
            for f in ledger.facts.get(str(op.get("topic")), []):
                if f.get("status") == "active" and f.get("key") == op.get("key") \
                        and max([note_num(x) for x in f.get("source", [])] or [0]) > newest:
                    return _answer("refused", [
                        f"{f['topic']}/{f['key']} was changed by a newer note after this was held. "
                        "Reject this one, or write the change again."])
    side = h["path"].with_name(h["name"] + ".approvals.json")
    state = json.loads(read_text(side)) if side.exists() else {"needed": 1, "by": []}
    who = str(by).strip()
    if who.lower() in [x.lower() for x in state["by"]]:
        return _answer("refused", [f"{who} has already approved this. It needs a second person."])
    state["by"].append(who)
    if len(state["by"]) < int(state["needed"]):
        write_text(side, json.dumps(state) + "\n")
        return _answer("held", reasons=[f"{len(state['by'])} of {state['needed']} approvals "
                                        f"({', '.join(state['by'])}). A second person must approve."])
    (out / DRAFT).mkdir(exist_ok=True)
    shutil.move(str(h["path"]), str(out / DRAFT / DELTA))
    ok, errors, msg = promote(out, ", ".join(state["by"]), need_quote=True, only=set(h["notes"]))
    if not ok:
        shutil.move(str(out / DRAFT / DELTA), str(h["path"]))      # back where it waited
        _clear_draft(out)
        return _answer("refused", errors, message=msg)
    report = h["path"].with_suffix(".md")
    for extra in (report, side):
        if extra.exists():
            extra.unlink()                                          # the archive holds the record
    return _answer("applied", message=msg)


def reject(folder, by, reason, note=None):
    """A person rejects held lines. The notes are archived as skipped, with the rejected lines
    and the reason kept beside them. Nothing in memory changes. Returns like write()."""
    out = Path(folder)
    if not str(by).strip() or not str(reason).strip():
        return _answer("refused", ["Give your name with by, and a reason."])
    h, why = _pick_held(out, note)
    if h is None:
        return _answer("refused", [why])
    if (out / DRAFT / DELTA).exists():
        return _answer("refused", [f"A delta is waiting in {DRAFT}/. Promote it or take it out first."])
    (out / DRAFT).mkdir(exist_ok=True)
    write_jsonl(out / DRAFT / DELTA, [{"op": "skip", "source": h["notes"],
                                       "reason": f"Rejected by {str(by).strip()}: {str(reason).strip()}"}])
    ok, errors, msg = promote(out, str(by).strip(), only=set(h["notes"]))
    if not ok:
        _clear_draft(out)
        return _answer("refused", errors, message=msg)
    arch = out / "_archive" / f"v{Ledger.load(out).manifest['version']}"
    shutil.move(str(h["path"]), str(arch / "rejected-delta.jsonl"))
    report = h["path"].with_suffix(".md")
    if report.exists():
        shutil.move(str(report), str(arch / "rejected-changes.md"))
    side = h["path"].with_name(h["name"] + ".approvals.json")
    if side.exists():
        shutil.move(str(side), str(arch / "rejected-approvals.json"))
    return _answer("applied", message=f"Rejected. {msg}")


def status(folder, max_files=10, max_tokens=8000):
    """Plain-text status: checkpoint version, topics, new notes, and whether a checkpoint is due."""
    out = Path(folder)
    lines = []
    ledger = Ledger.load(out)
    through = int(ledger.manifest.get("covers_through", 0)) if ledger else 0
    new = open_notes(out, through)
    new_tokens = sum(tokens(read_text(p)) for _, p in new)
    lines.append(f"Folder: {out}")
    if ledger:
        m = ledger.manifest
        lines.append(f"Checkpoint: v{m.get('version')}, covers through {through:04d}")
        for t, meta in sorted(m.get("topics", {}).items()):
            part = render(ledger, topics={t}, title=False)
            lines.append(f"  topic {t}: {meta.get('active', 0)} active of {meta.get('facts', 0)} facts, "
                         f"about {tokens(part)} tokens")
        lines.append("Mode: trust, nobody approves" if ledger.mode == TRUST else "Mode: approval")
        if ledger.mode == TRUST:
            trust = Trust(ledger)
            for who, about in sorted(trust.table.items()):
                lines.append(f"  {who} decides about: {', '.join(about)}")
            marks = [trust.mark(f) for f in ledger.all_facts() if f["status"] == "active"]
            for word, name in (("not in force", "unconfirmed claims"), ("DISPUTED", "disputed facts"),
                               ("ONLY SOURCE", "facts with a weak source only")):
                count = sum(word in x for x in marks)
                if count:
                    lines.append(f"  {name}: {count}")
        bad = ledger.integrity_errors()
        if bad:
            lines.append(f"WARNING: ledger integrity check failed ({len(bad)} problems). Run verify.")
        undated = sum(1 for f in ledger.all_facts() if "valid_from" not in f)
        if undated:
            lines.append(f"Dates: {undated} facts have no saved dates. Run stamp once for fast "
                         f"history and as-of views.")
    else:
        lines.append("Checkpoint: none yet (run init)")
    lines.append(f"New notes: {len(new)}, about {new_tokens} tokens")
    odd = sorted(p.name for p in out.iterdir() if p.is_file() and NEAR_MISS_RE.match(p.name))
    if odd:
        lines.append(f"WARNING: {len(odd)} file(s) look like notes but are not counted. A note "
                     f"name starts with four or more digits: " + ", ".join(odd[:5]))
    waiting = held(out)
    if waiting:
        lines.append(f"Held for a person: {len(waiting)} change(s), notes "
                     + ", ".join(n for h in waiting for n in h["notes"]) + ". Run approve or reject.")
    if (out / DRAFT).exists():
        lines.append(f"A draft is waiting in {DRAFT}/. Run verify, then promote.")
    reason = []
    if len(new) >= max_files:
        reason.append(f"{len(new)} notes >= {max_files}")
    if new_tokens >= max_tokens:
        reason.append(f"{new_tokens} tokens >= {max_tokens}")
    lines.append("Checkpoint: DUE (" + ", ".join(reason) + ")" if reason else "Checkpoint: not due")
    return "\n".join(lines)


def cmd_status(out, max_files, max_tokens):
    print(status(out, max_files, max_tokens))
    return 0


def cmd_verify(out):
    if not (out / DRAFT).exists():
        print(f"No draft. Run the checkpoint step first; it writes {DRAFT}/{DELTA}.")
        return 1
    ok, errors, report = verify(out)
    print(report or "\n".join(f"- {e}" for e in errors))
    if not ok:
        print(f"FAIL: {len(errors)} problem(s). Fix the draft and run verify again.")
        return 1
    print(f"PASS. Read {DRAFT}/changes.md, then run promote.")
    return 0


def cmd_promote(out, by):
    ok, errors, msg = promote(out, by)
    if not ok:
        print(msg or "\n".join(f"- {e}" for e in errors))
        print("FAIL: verify must pass before promote." if msg else "FAIL.")
        return 1
    print(msg)
    return 0


def _say(res):
    """Exit code 0 applied, 2 held for a person, 1 refused."""
    if res["status"] == "applied":
        print(f"APPLIED. {res['message']}")
        print("".join(f"- {t}\n" for t in res.get("told", [])), end="")
        return 0
    if res["status"] == "held":
        print("HELD for a person:")
        print("\n".join(f"- {r}" for r in res["reasons"]))
        print("A person who is not the writer runs: approve --by NAME, or reject --by NAME --reason WHY")
        return 2
    print("REFUSED. Nothing changed.")
    print("\n".join(f"- {e}" for e in res["errors"]))
    return 1


def cmd_write(out, by, delta_file, sender=None):
    text = sys.stdin.read() if delta_file == "-" else read_text(Path(delta_file))
    try:
        ops = [json.loads(ln) for ln in text.splitlines() if ln.strip()]
    except ValueError as e:
        print(f"REFUSED: the delta is not JSON lines: {e}")
        return 1
    return _say(write(out, ops, by, sender))


def cmd_render(out):
    ledger = Ledger.load(out)
    if ledger is None:
        print("No ledger. Run init or migrate.")
        return 1
    bad = ledger.integrity_errors()
    if bad:
        print("\n".join(f"- {e}" for e in bad))
        print("FAIL: fix the ledger before rendering.")
        return 1
    write_text(out / "checkpoint.md", render(ledger))
    print(f"Wrote {out / 'checkpoint.md'}")
    return 0


def cmd_view(out, topics, include_all, history=False, as_of=None, keys=None, version=None):
    try:
        print(view(out, topics, include_all, history, as_of=as_of, keys=keys, version=version))
    except ValueError as e:
        print(e)
        return 1
    return 0


def cmd_init(out, budget, mode=TRUST):
    if (out / LEDGER / MANIFEST).exists():
        print("A ledger already exists here.")
        return 1
    Ledger.empty(budget, mode).save(out)
    print(f"Created {out / LEDGER / MANIFEST} in {mode} mode. Write notes as NNNN-short-name.md.")
    return 0


def cmd_migrate(out, topic):
    """Turn a v1.0 checkpoint.json into a v1.1 ledger. Old files go to _archive/v1.0/."""
    old_path = out / "checkpoint.json"
    if not old_path.exists():
        print("No v1.0 checkpoint.json here.")
        return 1
    if (out / LEDGER / MANIFEST).exists():
        print("A ledger already exists here.")
        return 1
    if not TOPIC_RE.match(topic):
        print(f"Bad topic name {topic}")
        return 1
    old = json.loads(old_path.read_text(encoding="utf-8"))
    ledger = Ledger.empty(int(old.get("token_budget", 6000)), APPROVAL)
    m = ledger.manifest
    m.update(version=int(old.get("version", 0)), covers_through=int(old.get("covers_through", 0)),
             approved_by=old.get("approved_by", ""), approved_on=old.get("approved_on", ""))
    m["topics"][topic] = {"description": "Migrated from AMC 1.0"}
    rows = []
    for f in old.get("facts", []):
        fact = {"id": f"F{fid_num(f['id']):04d}", "topic": topic, "key": f["id"].lower(),
                "value": f["text"], "status": f["status"], "source": f.get("source", []),
                "version": m["version"]}
        if f.get("superseded_by"):
            fact["superseded_by"] = f"F{fid_num(f['superseded_by']):04d}"
        if f.get("reason"):
            fact["reason"] = f["reason"]
        fact["hash"] = fact_hash(fact)
        rows.append(fact)
    ledger.facts[topic] = rows
    m["next_id"] = max([fid_num(f["id"]) for f in rows] + [0]) + 1
    ledger.save(out)
    arch = out / "_archive" / "v1.0"
    arch.mkdir(parents=True, exist_ok=True)
    shutil.move(str(old_path), str(arch / "checkpoint.json"))
    if (out / "checkpoint.md").exists():
        shutil.move(str(out / "checkpoint.md"), str(arch / "checkpoint.md"))
    write_text(out / "checkpoint.md", render(ledger))
    print(f"Migrated {len(rows)} facts into topic '{topic}'. Old files are in {arch}. "
          f"Keys are the old ids; rename them later with drop + add if you like.")
    return 0


def main():
    ap = argparse.ArgumentParser(
        description="AMC: Agent Memory Checkpoints. Incremental, verified memory checkpoints for AI agents.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("status", help="say if a checkpoint is due")
    s.add_argument("memory_folder")
    s.add_argument("--max-files", type=int, default=10)
    s.add_argument("--max-tokens", type=int, default=8000)
    for name, text in (("verify", "check the draft delta, write changes.md"),
                       ("render", "regenerate checkpoint.md from the ledger")):
        sub.add_parser(name, help=text).add_argument("memory_folder")
    p = sub.add_parser("promote", help="human gate: apply the draft")
    p.add_argument("memory_folder")
    p.add_argument("--by", required=True)
    w = sub.add_parser("write", help="the gate in one call: check fact lines, then apply, hold or refuse")
    w.add_argument("memory_folder")
    w.add_argument("--by", required=True, help="the writer: the program or model that proposes the lines")
    w.add_argument("--sender", help="who sent the notes, from a login or channel. Default: the agent.")
    w.add_argument("--delta", metavar="FILE", required=True, help="JSON lines to write, or - for stdin")
    for name, text in (("approve", "a person approves held fact lines"),
                       ("reject", "a person rejects held fact lines")):
        h = sub.add_parser(name, help=text)
        h.add_argument("memory_folder")
        h.add_argument("--by", required=True, help="the person who decides")
        h.add_argument("--note", help="which held change, by note number. Default: the oldest.")
        if name == "reject":
            h.add_argument("--reason", required=True)
    pr = sub.add_parser("protect", help="mark a topic: new facts need one person, changes need two")
    pr.add_argument("memory_folder")
    pr.add_argument("--topic", required=True)
    pr.add_argument("--off", action="store_true", help="take the mark away")
    v = sub.add_parser("view", help="print the facts of some topics")
    v.add_argument("memory_folder")
    v.add_argument("--topic", action="append")
    shown = v.add_mutually_exclusive_group()
    shown.add_argument("--all", action="store_true", help="include superseded and dropped facts")
    shown.add_argument("--history", action="store_true",
                       help="every fact with the notes and dates it was valid, for audits")
    shown.add_argument("--as-of", metavar="YYYY-MM-DD",
                       help="only the facts in force on that date, for past-date questions")
    v.add_argument("--key", action="append", help="only facts with this key (repeat for more)")
    v.add_argument("--version", type=int, help="the memory as it was after checkpoint N")
    st = sub.add_parser("stamp", help="save dates into facts of a 1.1 folder (one time)")
    st.add_argument("memory_folder")
    i = sub.add_parser("init", help="start an empty ledger")
    i.add_argument("memory_folder")
    i.add_argument("--token-budget", type=int, default=6000)
    i.add_argument("--mode", choices=(TRUST, APPROVAL), default=TRUST)
    u = sub.add_parser("undo", help="put back what the facts said before one note (trust mode)")
    u.add_argument("memory_folder")
    u.add_argument("--note", required=True, help="the note number or name")
    u.add_argument("--by", required=True, help="the person who undoes it")
    tp = sub.add_parser("topic", help="the owner makes a topic")
    tp.add_argument("memory_folder")
    tp.add_argument("--topic", required=True)
    tp.add_argument("--description", default="")
    d = sub.add_parser("decides", help="the owner says who decides about a topic (trust mode)")
    d.add_argument("memory_folder")
    d.add_argument("--who", required=True)
    d.add_argument("--topic", required=True, help="a topic, or * for all")
    d.add_argument("--off", action="store_true", help="take the entry away")
    md = sub.add_parser("mode", help="switch a folder between trust and approval")
    md.add_argument("memory_folder")
    md.add_argument("mode", choices=(TRUST, APPROVAL))
    g = sub.add_parser("migrate", help="convert a v1.0 checkpoint.json")
    g.add_argument("memory_folder")
    g.add_argument("--topic", default="general")
    a = ap.parse_args()

    out = Path(a.memory_folder)
    if not out.is_dir():
        sys.exit(f"ERROR: {out} is not a folder")
    try:
        return run(a, out)
    except ValueError as e:
        print(f"ERROR: {e}")
        return 1


def run(a, out):
    if a.cmd == "status":
        return cmd_status(out, a.max_files, a.max_tokens)
    if a.cmd == "verify":
        return cmd_verify(out)
    if a.cmd == "promote":
        return cmd_promote(out, a.by)
    if a.cmd == "write":
        return cmd_write(out, a.by, a.delta, a.sender)
    if a.cmd == "undo":
        return _say(undo(out, a.note, a.by))
    if a.cmd in ("topic", "decides", "mode"):
        print(add_topic(out, a.topic, a.description) if a.cmd == "topic" else
              set_decides(out, a.who, a.topic, not a.off) if a.cmd == "decides" else set_mode(out, a.mode))
        return 0
    if a.cmd == "protect":
        print(protect(out, a.topic, not a.off))
        return 0
    if a.cmd == "approve":
        return _say(approve(out, a.by, a.note))
    if a.cmd == "reject":
        return _say(reject(out, a.by, a.reason, a.note))
    if a.cmd == "render":
        return cmd_render(out)
    if a.cmd == "view":
        return cmd_view(out, a.topic, a.all, a.history, a.as_of, a.key, a.version)
    if a.cmd == "stamp":
        count, msg = stamp(out)
        print(msg)
        return 0
    if a.cmd == "init":
        return cmd_init(out, a.token_budget, a.mode)
    return cmd_migrate(out, a.topic)


if __name__ == "__main__":
    sys.exit(main())
