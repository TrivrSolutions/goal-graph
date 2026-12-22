#!/usr/bin/env python3
"""goal-graph: state keeper for a goal run.

Commands: size, validate, estimate, draw, count, next, brief, start, record, cover, cites,
rerun, reopen, status, ask, answer, note, amend, claim, guard, report.
Standard library only, pathlib throughout. Prints a one-line summary last and
exits non-zero on failure. Status is never stored: it is worked out from
ledger.jsonl and the fingerprint of each block's artifact. Briefs are built here
from run files, and every agent ruling is read from the agent's own return file.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

KINDS = {"task", "improve", "gate", "verify"}
CHECK_TYPES = {"command", "reviewer", "you"}
VERDICTS = {"pass", "fail", "skipped", "partial", "impossible"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "target", "dist", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox"}
MAX_PASSES_CEILING = 10
PLAN = "_plan"
FIT = "_fit"
NOISE = {"started", "void", "redo", "adversary"}          # logged, but never change a block's state
SEALED = ("request.md", "card.md", "graph.json")
LOCK_FRESH_MIN = 30
WRITES = {"cost", "finding", "brief", "cites", "rerun", "next", "record", "start", "reopen", "ask", "answer", "note", "amend", "plan", "count", "guard", "report", "fit", "size", "cover"}
SIZES = {"S": 7, "M": 10, "L": 16}  # agent-call limits per run size; each holds one spare for a return that cannot be read
COVER_FILE = "coverage.json"


class Fail(Exception):
    pass


# ---------- loading ----------

def load_card(run: Path) -> dict:
    p = run / "card.md"
    if not p.is_file():
        raise Fail(f"card.md not found in {run}")
    text = p.read_text(encoding="utf-8-sig")
    goal = ""
    m = re.search(r"^Goal:\s*(.+)$", text, re.M)
    if m:
        goal = m.group(1).strip()
    tests = []
    sec = re.search(r"^## Done tests\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    if sec:
        for line in sec.group(1).splitlines():
            tm = re.match(r"\s*(\d+)\.\s+(.*)$", line)
            if not tm:
                continue
            body = tm.group(2).strip()
            cm = re.search(r"\(check:\s*(.+)\)\s*$", body)
            tests.append({
                "n": int(tm.group(1)),
                "text": re.sub(r"\s*\(check:.*\)\s*$", "", body),
                "check": cm.group(1).strip() if cm else "",
            })
    limits = {}
    lsec = re.search(r"^## Limits\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    if lsec:
        for line in lsec.group(1).splitlines():
            lm = re.match(r"\s*[-*]?\s*([A-Za-z ]+):\s*(\d+)", line)
            if lm:
                limits[lm.group(1).strip().lower().replace(" ", "_")] = int(lm.group(2))
    return {"goal": goal, "tests": tests, "limits": limits, "text": text}


def load_graph(run: Path) -> dict:
    p = run / "graph.json"
    if not p.is_file():
        raise Fail(f"graph.json not found in {run}")
    try:
        g = json.loads(p.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as e:
        raise Fail(f"graph.json is not valid JSON: {e}")
    if not isinstance(g.get("nodes"), list) or not g["nodes"]:
        raise Fail("graph.json has no nodes")
    return g


def read_ledger(run: Path) -> list:
    p = run / "ledger.jsonl"
    if not p.is_file():
        return []
    out = []
    lines = [x for x in p.read_text(encoding="utf-8-sig").splitlines() if x.strip()]
    for i, line in enumerate(lines):
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            if i == len(lines) - 1:
                continue  # a half-written last line from a session that died mid-write
            raise Fail(f"ledger.jsonl line {i + 1} is not valid JSON; fix or remove that line, nothing else")
    return out


def append_ledger(run: Path, entry: dict) -> None:
    entry["ts"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with (run / "ledger.jsonl").open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def fingerprint(run: Path, artifact: str | None) -> str | None:
    if not artifact:
        return None
    p = Path(artifact)
    if not p.is_absolute():
        p = (run / p)
    if p.is_file():
        return hashlib.sha256(p.read_bytes()).hexdigest()[:16]
    if p.is_dir():
        h = hashlib.sha256()
        count = 0
        for f in sorted(p.rglob("*")):
            if not f.is_file() or any(part in SKIP_DIRS for part in f.relative_to(p).parts):
                continue
            h.update(f.relative_to(p).as_posix().encode("utf-8"))
            h.update(hashlib.sha256(f.read_bytes()).digest())
            count += 1
        return h.hexdigest()[:16] if count else None
    return None


# ---------- graph helpers ----------

def limits_of(card: dict, graph: dict) -> dict:
    """The card sets the limits. graph.json may lower one, never raise it."""
    lim = {"passes_per_block": 3, "agent_calls": 30, "minutes": 30}
    card_lim = card.get("limits") or {}
    lim.update(card_lim)
    for k, v in (graph.get("limits") or {}).items():
        if isinstance(v, int):
            lim[k] = min(v, card_lim[k]) if k in card_lim else v
    return lim


def by_id(graph: dict) -> dict:
    return {n["id"]: n for n in graph["nodes"]}


def descendants(graph: dict, root: str) -> set:
    kids: dict = {}
    for n in graph["nodes"]:
        for d in n.get("needs", []):
            kids.setdefault(d, []).append(n["id"])
    seen, stack = set(), [root]
    while stack:
        cur = stack.pop()
        for k in kids.get(cur, []):
            if k not in seen:
                seen.add(k)
                stack.append(k)
    return seen


def levels(graph: dict) -> dict:
    nodes = by_id(graph)
    memo: dict = {}

    def depth(i: str, trail: tuple) -> int:
        if i in memo:
            return memo[i]
        if i in trail:
            raise Fail(f"cycle through '{i}' (needs must not loop; use back_to for feedback)")
        ds = [depth(d, trail + (i,)) for d in nodes[i].get("needs", [])]
        memo[i] = (max(ds) + 1) if ds else 0
        return memo[i]

    for i in nodes:
        depth(i, ())
    return memo


def back_list(node: dict) -> list:
    bt = node.get("back_to")
    if not bt:
        return []
    return [bt] if isinstance(bt, str) else list(bt)


def checks_of(node: dict) -> list:
    """A block has one check or a list of checks; it passes only when all pass."""
    c = node.get("check")
    if not c:
        return []
    return [c] if isinstance(c, dict) else [x for x in c if isinstance(x, dict)]


def block_calls(node: dict) -> int:
    """Agent calls for one pass: the worker, a reviewer if any check needs one, an audit if asked."""
    if node.get("kind") == "improve":
        return 1
    calls = 1
    if any(c.get("type") == "reviewer" for c in checks_of(node)):
        calls += 1
    if node.get("audit"):
        calls += 1
    return calls


def plan_reviewed(ledger: list) -> bool:
    return any(e.get("node") == PLAN and e.get("verdict") == "reviewed" for e in ledger)


def max_passes(node: dict, lim: dict) -> int:
    return int(node.get("max_passes", lim["passes_per_block"]))


def better(a: float, b: float, direction: str) -> bool:
    return a > b if direction == "up" else a < b


# ---------- state ----------

def node_state(run: Path, node: dict, ledger: list, lim: dict) -> dict:
    """Return {'state', 'attempts', 'note', 'best', 'stalls'} for one block.

    Passes and stalls are counted since the block was last reopened.
    """
    ledger = [e for e in ledger if e.get("verdict") not in NOISE]
    ents = [e for e in ledger if e.get("node") == node["id"] and not e.get("fixcheck")]   # the fix check rules on the fix, not the block
    kind = node["kind"]
    cap = max_passes(node, lim)
    cut = max([i for i, e in enumerate(ents) if e.get("verdict") == "reopen"], default=-1)
    since = ents[cut + 1:]
    work = [e for e in since if not e.get("preflight") and e.get("verdict") in ("pass", "fail", "step")]
    attempts = len(work)
    out = {"state": "todo", "attempts": attempts, "note": "", "best": None, "stalls": 0}
    last = ents[-1] if ents else None
    if last:
        out["note"] = last.get("note", "")

    if kind == "improve":
        metric = node.get("metric", {})
        direction = metric.get("direction", "up")
        scored = [e for e in since if e.get("score") is not None]
        kept = [e for e in scored if e.get("kept") or e.get("preflight")]
        best_entry = None
        for e in kept:
            if best_entry is None or e["score"] == best_entry["score"] or better(e["score"], best_entry["score"], direction):
                best_entry = e
        if best_entry:
            out["best"] = best_entry["score"]
        if last and last.get("verdict") == "reopen":
            out["note"] = "reopened: " + last.get("note", "")
            return out
        if last and last.get("verdict") == "impossible":
            out["state"] = "impossible"
            return out
        target = metric.get("target")
        steps = [e for e in since if e.get("score") is not None and not e.get("preflight")]
        plateau = int(metric.get("plateau_after", 3))
        settled = ""
        if out["best"] is not None and target is not None and (
                out["best"] == target or better(out["best"], target, direction)):
            settled = "target reached"
        elif len(steps) >= plateau and not any(e.get("kept") for e in steps[-plateau:]):
            settled = f"plateau: {plateau} steps with no gain"
        elif attempts >= cap:
            settled = "cap reached; best version kept"
        elif last and last.get("verdict") == "kept":
            settled = "stopped to stay inside the budget; best version kept"
        if settled:
            if best_entry and fingerprint(run, node.get("artifact")) != best_entry.get("hash"):
                out["state"] = "restore"
                out["note"] = "the file is not the best kept version; restore it, then run next"
            else:
                out["state"], out["note"] = "settled", settled
        return out

    if not last:
        return out
    v = last.get("verdict")
    if v == "reopen":
        out["note"] = "reopened: " + last.get("note", "")
        return out
    if v == "skipped":
        out["state"] = "skipped"
        return out
    if v == "impossible":
        out["state"] = "impossible"
        return out
    if kind == "verify":
        if v in ("pass", "fail", "partial"):
            after_v = ledger[ledger.index(last) + 1:]
            later = [e for e in after_v
                     if e.get("node") != node["id"] and not str(e.get("node", "")).startswith("_")
                     and not e.get("corrected") and not e.get("fixcheck")]
            seen = dict(last.get("seen") or {})
            for e in after_v:
                if e.get("corrected") and e.get("artifact") in seen:
                    seen[e["artifact"]] = e.get("hash")
            if later:
                out["note"] = "work was recorded after verify; verify again"
            elif any(fingerprint(run, a) != hsh for a, hsh in seen.items()):
                out["note"] = "a result file changed after the final check; verify again"
            else:
                out["state"] = "verified"
        return out
    if v == "pass":
        if kind == "gate":
            out["state"] = "passed"
            return out
        now = fingerprint(run, node.get("artifact"))
        if now is None:
            out["state"], out["note"] = "todo", "artifact is gone since it passed"
        elif now != last.get("hash"):
            out["state"], out["note"] = "todo", "artifact changed since it passed; check again"
        else:
            out["state"] = "passed"
        return out
    if v == "kept":
        now = fingerprint(run, node.get("artifact"))
        if now is None or now != last.get("hash"):
            out["note"] = "the file changed since it was kept; check it again"
        else:
            out["state"] = "kept"
        return out
    if v == "fail":
        stalls = 0
        for a, b in zip(work, work[1:]):
            if (a["verdict"] == "fail" and b["verdict"] == "fail" and not a.get("back") and not b.get("back")
                    and a.get("hash") == b.get("hash")):
                stalls += 1
        out["stalls"] = stalls
        if stalls >= 2:
            out["state"] = "stalled"
        elif attempts >= cap:
            out["state"] = "capped"
        return out
    return out


def ancestors(graph: dict, node_id: str) -> set:
    nodes = by_id(graph)
    seen, stack = set(), list(nodes[node_id].get("needs", []))
    while stack:
        cur = stack.pop()
        if cur not in seen:
            seen.add(cur)
            stack.extend(nodes[cur].get("needs", []))
    return seen


def all_states(run: Path, graph: dict, ledger: list, lim: dict) -> dict:
    ledger = [e for e in ledger if e.get("verdict") not in NOISE]
    st = {n["id"]: node_state(run, n, ledger, lim) for n in graph["nodes"]}
    # A sign-off holds only while everything before it is settled and unchanged since.
    for n in graph["nodes"]:
        if n["kind"] != "gate" or st[n["id"]]["state"] != "passed":
            continue
        anc = ancestors(graph, n["id"])
        signed = max(i for i, e in enumerate(ledger) if e.get("node") == n["id"] and e.get("verdict") == "pass")
        newer = any(e.get("node") in anc for e in ledger[signed + 1:])
        if newer or any(st[a]["state"] not in SATISFIED for a in anc):
            st[n["id"]]["state"] = "todo"
            st[n["id"]]["note"] = "work changed after the sign-off; ask again"
    return st


def first_pass_reserve(graph: dict, st: dict) -> int:
    """Agent calls still owed: one pass for every block not yet tried, plus the final check."""
    owed = 0
    for n in graph["nodes"]:
        if n["kind"] == "verify":
            owed += 0 if st[n["id"]]["state"] == "verified" else 3   # the final check, the one fix call and its check
        elif n["kind"] != "gate" and st[n["id"]]["state"] == "todo" and st[n["id"]]["attempts"] == 0:
            owed += block_calls(n)
    return owed


def can_afford_retry(node: dict, used: int, limit: int, reserve: int, spent: int = 0) -> bool:
    """A second or later try is paid for only out of what is left after every block has had its first."""
    # a retry is one worker call: its recheck is a command, the next reviewer downstream, or the final check
    return used + spent + 1 + (1 if node.get("audit") else 0) + reserve <= limit


def get_verify(graph: dict) -> dict:
    v = [n for n in graph["nodes"] if n.get("kind") == "verify"]
    if len(v) != 1:
        raise Fail("graph.json needs exactly one verify block; run validate")
    return v[0]


SATISFIED = {"passed", "skipped", "settled", "verified", "kept"}
DEAD = {"capped", "stalled", "impossible"}


def calls_used(ledger: list) -> int:
    return sum(int(e.get("calls", 0)) for e in ledger)


PLAIN_STATE = {"capped": "out of tries", "stalled": "stuck with no change between tries", "impossible": "confirmed impossible as stated"}


# ---------- run memory: questions, notes, in-flight blocks, sealed files, the lock ----------

def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def open_questions(ledger: list) -> list:
    """Questions asked of the user and not yet answered, oldest first."""
    asked: dict = {}
    for e in ledger:
        if e.get("node") != "_ask":
            continue
        if e.get("verdict") == "asked":
            asked[e.get("qid")] = e
        elif e.get("verdict") == "answered":
            asked.pop(e.get("qid"), None)
    return list(asked.values())


def answered_questions(ledger: list) -> list:
    qs = {e.get("qid"): e for e in ledger if e.get("node") == "_ask" and e.get("verdict") == "asked"}
    return [(qs.get(e.get("qid"), {}).get("note", ""), e) for e in ledger
            if e.get("node") == "_ask" and e.get("verdict") == "answered"]


def held_blocks(ledger: list) -> dict:
    """Block id -> question id, for blocks that wait on an open question."""
    out = {}
    for q in open_questions(ledger):
        for b in q.get("holds", []):
            out[b] = q.get("qid")
    return out


def in_flight(ledger: list, node_id: str):
    """The 'started' entry of a block whose worker was sent out and never recorded, or None."""
    ents = [e for e in ledger if e.get("node") == node_id and e.get("verdict") not in ("void", "redo")]
    return ents[-1] if ents and ents[-1].get("verdict") == "started" else None


def pending_notes(ledger: list, node_id: str) -> list:
    """User notes for this block that arrived after its last recorded pass."""
    sent = [i for i, e in enumerate(ledger) if e.get("node") == node_id and e.get("verdict") == "started"]
    done = [i for i, e in enumerate(ledger) if e.get("node") == node_id and e.get("verdict") in ("pass", "fail", "step")]
    last = max(sent or done or [-1])
    return [e.get("note", "") for i, e in enumerate(ledger)
            if i > last and e.get("node") == "_note" and (not e.get("for") or node_id in e["for"])]


def file_hash(run: Path, name: str):
    p = run / name
    return hashlib.sha256(p.read_bytes()).hexdigest()[:16] if p.is_file() else None


def sealed_hashes(ledger: list) -> dict:
    out: dict = {}
    for e in ledger:
        if e.get("node") == "_seal":
            out.update(e.get("files", {}))
    return out


def changed_since_seal(run: Path, ledger: list) -> list:
    sealed = sealed_hashes(ledger)
    return [name for name in SEALED if name in sealed and file_hash(run, name) != sealed[name]]


def keep_copy(run: Path, name: str) -> None:
    src = run / name
    if src.is_file():
        (run / "sealed").mkdir(exist_ok=True)
        (run / "sealed" / name).write_bytes(src.read_bytes())


def drift_message(drift: list) -> str:
    return (f"CHANGED: {', '.join(drift)} changed since it was last accepted and no amend is logged. "
            f"If you or the user changed it on purpose: amend --dir <run> --file <name> --note \"<what changed and who asked>\". "
            f"If not, copy it back from the run's sealed folder: nobody else may edit these files")


def seal(run: Path, names, note: str) -> None:
    for n in names:
        keep_copy(run, n)
    rp = run / "request.md"
    append_ledger(run, {"node": "_seal", "verdict": "sealed", "calls": 0, "hash": None, "note": note,
                        "files": {n: file_hash(run, n) for n in names},
                        "request_text": rp.read_text(encoding="utf-8-sig") if rp.is_file() else None})


def read_lock(run: Path) -> dict:
    p = run / "lock.json"
    if not p.is_file():
        return {}
    try:
        lock = json.loads(p.read_text(encoding="utf-8-sig"))
        return lock if isinstance(lock, dict) and lock.get("session") else {"session": "(unreadable lock.json)"}
    except json.JSONDecodeError:
        return {"session": "(unreadable lock.json)"}


def lock_age_min(lock: dict) -> int:
    try:
        then = datetime.strptime(lock.get("ts", ""), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return 10 ** 6
    return int((datetime.now(timezone.utc) - then).total_seconds() // 60)


def check_lock(run: Path, session) -> None:
    """Once a run is claimed, only the claiming session may write to it."""
    lock = read_lock(run)
    if not lock:
        return
    if session != lock.get("session"):
        me = f"'{session}'" if session else "a session with no --session name"
        raise Fail(f"this run is held by session '{lock.get('session')}' (last write {lock_age_min(lock)} min ago) and you are {me}. "
                   f"Two sessions must not write one log. If you hold the claim, pass --session {lock.get('session')}; "
                   f"if that session is gone, take over with: claim --dir <run> --session <your name> --take")
    lock["ts"] = now_iso()
    (run / "lock.json").write_text(json.dumps(lock), encoding="utf-8", newline="\n")


def reopen_from(run: Path, graph: dict, st: dict, target: str, note: str, skip: str = "") -> list:
    ids = [target] + [d for d in descendants(graph, target)
                      if d != skip and st[d]["state"] in ("passed", "skipped", "settled", "verified", "kept", "capped", "stalled", "impossible")]
    for r in ids:
        append_ledger(run, {"node": r, "verdict": "reopen", "calls": 0, "note": note})
    return ids


# ---------- commands ----------

def cmd_validate(run: Path, _args) -> str:
    card = load_card(run)
    graph = load_graph(run)
    errs = []
    req = run / "request.md"
    if not req.is_file() or not req.read_text(encoding="utf-8-sig").strip():
        errs.append("request.md: missing or empty; save the user's message there word for word")
    if not card["goal"]:
        errs.append("card.md: no 'Goal:' line")
    if not re.search(r"^Unit:\s*\S", card["text"], re.M):
        errs.append("card.md: no 'Unit:' line (what one item of the result is, in the user's words)")
    if not re.search(r"^Order:\s*\S", card["text"], re.M):
        errs.append("card.md: no 'Order:' line (the sequence the user set, or 'none stated')")
    sp = run / "staff.md"
    staff_text = sp.read_text(encoding="utf-8-sig").lower() if sp.is_file() else ""
    if not re.search(r"^Expect:\s*\S", card["text"], re.M):
        errs.append("card.md: no 'Expect:' line (how many candidates are considered and how many named, or 'one result')")
    csec = re.search(r"^## Conditions\s*$(.*?)(?=^## |\Z)", card["text"], re.M | re.S)
    if csec:
        for line in csec.group(1).splitlines():
            if line.strip().startswith("- ") and not re.search(r"\((scope|proof)\)\s*$", line.strip()):
                errs.append(f"card.md: condition not marked (scope) or (proof): {line.strip()[:70]}")
    if not re.search(r"^Deliverable:\s*\S", card["text"], re.M):
        errs.append("card.md: no 'Deliverable:' line (the finished thing the user is handed, and its format)")
    if not any(n.get("deliverable") for n in graph["nodes"] if isinstance(n, dict)):
        errs.append('graph.json: no block is marked "deliverable": true; one block must produce what the user is handed')
    if not card["tests"]:
        errs.append("card.md: no numbered done tests under '## Done tests'")
    for t in card["tests"]:
        if not t["check"]:
            errs.append(f"card.md: done test {t['n']} has no '(check: ...)'")
    nodes = graph["nodes"]
    ids = [n.get("id") for n in nodes]
    if len(set(ids)) != len(ids):
        errs.append("graph.json: block ids are not unique")
    idset = set(ids)
    served, artifacts = set(), {}
    for n in nodes:
        i = n.get("id", "?")
        if n.get("kind") not in KINDS:
            errs.append(f"{i}: kind must be one of {sorted(KINDS)}")
            continue
        if not n.get("job"):
            errs.append(f"{i}: no job")
        if re.search(r"\band\b.*\band\b", n.get("job", "")):
            print(f"  note: {i}: the job has two 'and's. Fine if it is one job listing items; split it if it is two jobs")
        for d in n.get("needs", []):
            if d not in idset:
                errs.append(f"{i}: needs unknown block '{d}'")
        if n["kind"] in ("task", "improve"):
            if not n.get("role"):
                errs.append(f"{i}: no role (the kind of professional who does this job, such as 'market sizing analyst')")
            elif staff_text and str(n["role"]).strip().lower() not in staff_text:
                errs.append(f"{i}: role '{n['role']}' has no seat in staff.md; staff the goal first, then draw blocks from the seats")
            if not n.get("artifact"):
                errs.append(f"{i}: no artifact")
            else:
                key = Path(n["artifact"]).as_posix().lower()
                if key in artifacts:
                    errs.append(f"{i}: writes the same artifact as '{artifacts[key]}'")
                artifacts[key] = i
            chks = checks_of(n)
            if not chks or any(c.get("type") not in CHECK_TYPES or not c.get("how") for c in chks):
                errs.append(f"{i}: each check needs a type ({', '.join(sorted(CHECK_TYPES))}) and a 'how'")
            if not n.get("serves"):
                errs.append(f"{i}: serves no done test; cut it or say which")
            served.update(n.get("serves", []))
        if n["kind"] == "improve":
            m = n.get("metric") or {}
            if m.get("direction") not in ("up", "down"):
                errs.append(f"{i}: metric.direction must be 'up' or 'down'")
            if [c.get("type") for c in checks_of(n)] != ["command"]:
                errs.append(f"{i}: an improve block is scored by a command")
        if int(n.get("max_passes", 1)) > MAX_PASSES_CEILING:
            errs.append(f"{i}: max_passes over {MAX_PASSES_CEILING}")
        for bt in back_list(n):
            if bt not in idset:
                errs.append(f"{i}: back_to unknown block '{bt}'")
    if not errs:
        try:
            levels(graph)
        except Fail as e:
            errs.append(str(e))
    if not errs:
        for n in nodes:
            for bt in back_list(n):
                if n["id"] not in descendants(graph, bt):
                    errs.append(f"{n['id']}: back_to '{bt}' is not an earlier block on its path")
        verifies = [n for n in nodes if n["kind"] == "verify"]
        if len(verifies) != 1:
            errs.append("graph.json: exactly one verify block is required")
        elif descendants(graph, verifies[0]["id"]):
            errs.append("verify must be the last block")
        else:
            needed = {d for n in nodes for d in n.get("needs", [])}
            loose = [n["id"] for n in nodes if n["kind"] != "verify" and n["id"] not in needed]
            if loose:
                errs.append(f"verify must need every final block; missing: {', '.join(loose)}")
        for t in card["tests"]:
            if t["n"] not in served:
                errs.append(f"done test {t['n']} is served by no block")
        unknown = served - {t["n"] for t in card["tests"]}
        if unknown:
            errs.append(f"blocks serve done tests that are not on the card: {sorted(unknown)}")
    if not isinstance(graph.get("limits"), dict) and not card["limits"]:
        errs.append("no limits on the card or in graph.json")
    for k, v in (graph.get("limits") or {}).items():
        if k in card["limits"] and isinstance(v, int) and v > card["limits"][k]:
            errs.append(f"graph.json limit '{k}' ({v}) is above the card's ({card['limits'][k]}); only the user raises a limit, on the card")
    sized = [x for x in read_ledger(run) if x.get("node") == FIT and x.get("size")]
    if sized and not sized[-1].get("user_chose"):
        cap = SIZES[sized[-1]["size"]]
        if card["limits"].get("agent_calls", 0) > cap:
            errs.append(f"the card allows {card['limits']['agent_calls']} agent calls but the run size {sized[-1]['size']} "
                        f"allows {cap}; lower the card, or record the size again with --user-chose if the user set the limit")
    arts = sorted(artifacts)
    for a in arts:
        for b in arts:
            if a != b and b.startswith(a.rstrip("/") + "/"):
                errs.append(f"{artifacts[b]}: artifact sits inside the artifact of '{artifacts[a]}'")
    if errs:
        for e in errs:
            print("  - " + e)
        raise Fail(f"validate: {len(errs)} problem(s)")
    return f"validate: ok, {len(nodes)} blocks, {len(card['tests'])} done tests, rung {graph.get('rung', '?')}"


def cmd_estimate(run: Path, _args) -> str:
    card, graph = load_card(run), load_graph(run)
    lim = limits_of(card, graph)
    low = high = 0
    for n in graph["nodes"]:
        k = n["kind"]
        if k == "gate":
            continue
        if k == "verify":
            low += 1
            high += 1
            continue
        per = block_calls(n)
        low += per
        high += per + (max_passes(n, lim) - 1) * (1 + (1 if n.get("audit") else 0))   # a retry is one worker call
    low += 2    # the one fix call after the final check, and the check of that fix
    high += 2
    width = {}
    for i, lv in levels(graph).items():
        width[lv] = width.get(lv, 0) + 1
    warn = "" if high <= lim["agent_calls"] else f"; the cap case exceeds the {lim['agent_calls']}-call limit, so the run may stop on budget"
    if low > lim["agent_calls"]:
        warn += "; the first pass plus the final check, the fix call and its check do not fit the limit: cut blocks"
    return (f"estimate: {low} agent calls if every block passes first time (the final check, the "
            f"fix call and the check of the fix included), up to {high} at the caps; {len(width)} waves, widest {max(width.values())}; "
            f"limit {lim['agent_calls']}{warn}")


REPAIR_COST = 2   # a repair is only sent when its independent check is paid for too


def unverified_repair(ledger: list) -> bool:
    """True when the latest repair has no fix check recorded after it."""
    last_fix = max((i for i, e in enumerate(ledger) if e.get("corrected")), default=-1)
    last_chk = max((i for i, e in enumerate(ledger) if e.get("fixcheck") or e.get("reverted")), default=-1)
    return last_fix > last_chk


def cmd_next(run: Path, args) -> str:
    graph = load_graph(run)
    if (run / "ledger.jsonl").is_file():
        integrity_scan(run, graph)
    line = _cmd_next(run, args)
    if line.startswith("COMPLETE"):
        ok, _why, crit = second_repair_allowed(run, graph, load_card(run), read_ledger(run))
        if ok:
            line = (f"FIX2: the fix check confirmed {len(crit)} critical behaviour fault(s) still open, and the calls left "
                    f"pay for one more repair and its check. brief --dir <run> --for fix; send it; record --node "
                    f"<deliverable> --verdict corrected --from <its return>; then the fix check again")
    print(role_reminder(line))
    return line


def _cmd_next(run: Path, _args) -> str:
    card, graph = load_card(run), load_graph(run)
    lim = limits_of(card, graph)
    ledger = read_ledger(run)
    st = all_states(run, graph, ledger, lim)
    nodes = graph["nodes"]
    verify = get_verify(graph)
    work_nodes = [n for n in nodes if n["kind"] != "verify"]
    runnable = [n for n in work_nodes
                if st[n["id"]]["state"] == "todo"
                and all(st[d]["state"] in SATISFIED for d in ancestors(graph, n["id"]))]
    used = calls_used(ledger)
    all_ok = all(st[n["id"]]["state"] in SATISFIED for n in work_nodes)
    verified = st[verify["id"]]["state"] == "verified"
    after = (" Verify is recorded; write summary.json and run report." if verified
             else " Run the verify block on what exists and record it, then report.")
    drift = changed_since_seal(run, ledger)
    if drift:
        return drift_message(drift)
    if not any(e.get("node") == FIT for e in ledger) and not sealed_hashes(ledger):
        return ("SIZE: no run size is recorded. Pick S, M or L (SKILL.md, Size), then: "
                "size --dir <run> --size S|M|L --note \"<why>\"")
    cov = load_cover(run)
    sized_now = any(e.get("node") == FIT and e.get("size") for e in ledger)
    no_list = any(e.get("node") == FIT and e.get("no_draft") for e in ledger)
    plan_ok = True
    unsealed = [n for n in SEALED if n not in sealed_hashes(ledger)]
    if plan_ok and unsealed:
        seal(run, unsealed, "fingerprinted at next")
    opened = open_questions(ledger)
    for q in opened:
        holds = f" (holds: {', '.join(q['holds'])})" if q.get("holds") else ""
        print(f"OPEN QUESTION {q.get('qid')}: {q.get('note', '')}{holds} [asked {q.get('ts', '')}]")
    if opened:
        after += f" {len(opened)} question(s) to the user are still open: list them first in the report."
    if all_ok:
        if verified and not rerun_current(run, graph, ledger):
            return ("RERUN: the result changed since its checks last ran. Every saved check and command check is run "
                    "again on the final version before anything completes: rerun --dir <run>")
        if verified:
            vv = [x for x in ledger if x.get("node") == verify["id"]][-1].get("verdict")
            vlast = [x for x in ledger if x.get("node") == verify["id"]][-1]
            c = cover_counts(cov)
            fixed = any(x.get("corrected") for x in ledger)
            if c["open"]:
                return (f"COVER: {c['open']} coverage item(s) have no ruling ({', '.join(cover_ids(cov, 'open'))}). The final "
                        f"check's return should have ruled on them; they count as missing")
            owed = c["missing"] + c["wrong"]
            checked = any(x.get("fixcheck") for x in ledger)
            if (owed or vv != "pass") and not fixed and used + REPAIR_COST <= lim["agent_calls"]:
                ids = ", ".join(cover_ids(cov, "missing") + cover_ids(cov, "wrong")) or "none"
                return (f"FIX: the final check left {owed} coverage item(s) open ({ids}), {vlast.get('false') or 0} false statement(s) "
                        f"and {vlast.get('missing') or 0} missing required thing(s). Build the one fix call: brief --dir <run> "
                        f"--for fix; send it; then record --node <deliverable block> --verdict corrected --from <its return>")
            if (owed or vv != "pass") and not fixed:
                return (f"COMPLETE: the final check left work open, but a repair needs {REPAIR_COST} calls (the repair and its "
                        f"independent check) and {lim['agent_calls'] - used} remain. No repair is sent that nothing could check. "
                        f"Name what is left (cover --left) and write summary.json and run report; the outcome is partly at most.")
            if owed:
                if not unverified_repair(ledger) or not fixed:
                    return (f"COVER: {owed} coverage item(s) are still not in the result ({', '.join(cover_ids(cov, 'missing') + cover_ids(cov, 'wrong'))}). "
                            f"Name each as left out (cover --left <ids> --note \"why\") and say so in the report; the outcome is partly")
            checked = not unverified_repair(ledger)
            if fixed and not checked:
                if used < lim["agent_calls"]:
                    pre = []
                    if cites_needed(run, graph) and not cites_current(run, graph, ledger):
                        pre.append("cites --dir <run> --fetch")
                    if not rerun_current(run, graph, ledger):
                        pre.append("rerun --dir <run>")
                    return ("CHECKFIX: the fix is recorded and nothing independent has looked at it. "
                            + (f"First: {'; '.join(pre)}. " if pre else "")
                            + "Then brief --dir <run> --for fixcheck; send it; record --node <deliverable block> --verdict "
                            "fixcheck --from <its return>")
                return ("COMPLETE: every block settled and the fix call is recorded, with no call left to check it. The outcome "
                        "is 'partly' at most: say in the report that the fixes were not independently checked. Write "
                        "summary.json and run report.")
            return (f"COMPLETE: every block settled and verify is recorded ({vv}). Write summary.json and run report."
                    + (f" {len(opened)} question(s) are still open: list them first." if opened else ""))
        newly = ingest_new_covers(run)
        if newly:
            print("COVER numbered: " + "; ".join(newly))
            cov = load_cover(run)
        if sized_now and not no_list and len((cov or {}).get("items", [])) < 8:
            return (f"COVER: the coverage list has {len((cov or {}).get('items', []))} item(s). Every worker hands back what a "
                    f"complete answer needs from its part and what is needed but not its part; number them before the final "
                    f"check: cover --dir <run> --file <the worker's list> --by <block id>")
        weak = [n["id"] for n in work_nodes if st[n["id"]]["state"] == "kept"]
        head = ("DONE: every block passed." if not weak else
                f"DONE: every block is finished; {len(weak)} kept as they stand and flagged weak ({', '.join(weak)}).")
        if promises_of(run, card, ledger) and not adversary_done(ledger):
            return (f"ADVERSARY: {head} The card makes promises, so an adversary tries to break them before the final "
                    f"check: brief --dir <run> --for adversary; send it; record --node <deliverable> --verdict adversary "
                    f"--from <its return>; then rerun --dir <run>")
        pre = []
        if cites_needed(run, graph) and not cites_current(run, graph, ledger):
            pre.append("cites --dir <run> --fetch")
        if not rerun_current(run, graph, ledger):
            pre.append("rerun --dir <run>")
        return (f"{head} " + (f"First: {'; '.join(pre)}. " if pre else "")
                + f"Then brief --dir <run> --for final; send it to a fresh agent; record --node {verify['id']} --from <its return>."
                + (f" {len(opened)} question(s) are still open: ask or list them." if opened else ""))
    held = held_blocks(ledger)
    restore = [n for n in work_nodes if st[n["id"]]["state"] == "restore"]
    if restore:
        for n in restore:
            print(f"FIX {n['id']}: {st[n['id']]['note']}")
        return f"FIX: {len(restore)} improve block(s) must be put back to the best kept version before anything else"
    if used >= lim["agent_calls"]:
        card_lim = (card.get("limits") or {}).get("agent_calls")
        where = "on the card"
        if card_lim is not None and card_lim > lim["agent_calls"]:
            where = (f"in graph.json, which sets its own lower limit ({lim['agent_calls']}) than the card ({card_lim}); "
                     f"raise or remove it there and amend graph.json")
        return (f"STOP budget: {used} of {lim['agent_calls']} agent calls used. Do not ask for more."
                f"{after} Report it as the result so far. If the user offers a higher limit, it goes {where}.")
    held_now = [n["id"] for n in runnable if n["id"] in held]
    for h in held_now:
        print(f"HOLD {h}: waits on the answer to question {held[h]}")
    runnable = [n for n in runnable if n["id"] not in held]
    out_now = []
    for n in work_nodes:
        fl = in_flight(ledger, n["id"])
        if not fl or st[n["id"]]["state"] in SATISFIED:
            continue
        out_now.append(n["id"])
        have = fingerprint(run, n.get("artifact"))
        fresh = have and have != fl.get("hash")
        print(f"IN FLIGHT {n['id']}: a worker was sent at {fl.get('ts', '')}"
              + (f" by session {fl['session']}" if fl.get("session") else "") + " and no verdict is recorded. "
              + "If it may still be running, wait for it. If the session that sent it is gone: "
              + ("it left a new artifact, so send that to the block's check (brief --for check, or its command) and record the verdict"
                 if fresh else "nothing new was written, so start the block and send a worker again"))
    runnable = [n for n in runnable if n["id"] not in out_now]
    tasks = [n for n in runnable if n["kind"] != "gate"]
    gates = [n for n in runnable if n["kind"] == "gate"]
    reserve, spent, landing = first_pass_reserve(graph, st), 0, []
    for n in work_nodes:
        if st[n["id"]]["state"] in ("capped", "stalled") and fingerprint(run, n.get("artifact")) is not None:
            landing.append(n["id"])
            print(f"LAND {n['id']}: it is {PLAIN_STATE[st[n['id']]['state']]} but wrote a result. Keep it as it stands so the rest can finish: "
                  f"record --node {n['id']} --verdict kept --note \"<what is still wrong, from the checker's last note>\"")
    for n in list(tasks):
        if st[n["id"]]["attempts"] == 0:
            continue
        if can_afford_retry(n, used, lim["agent_calls"], reserve, spent):
            spent += block_calls(n)
            continue
        tasks.remove(n)
        if fingerprint(run, n.get("artifact")) is not None:
            landing.append(n["id"])
            print(f"LAND {n['id']}: another try would eat the calls the remaining blocks and the final check need "
                  f"({used} of {lim['agent_calls']} used, {reserve} owed). Keep it as it stands: "
                  f"record --node {n['id']} --verdict kept --note \"<what is still wrong, from the checker's last note>\"")
        else:
            print(f"STOP budget {n['id']}: no calls left for another try and it wrote nothing; it stays unfinished")
    if tasks:
        for n in tasks:
            s = st[n["id"]]
            extra = []
            for d in n.get("needs", []):
                if st[d]["state"] == "kept":
                    extra.append(f"INPUT KEPT WEAK {d}: {st[d]['note']}; the brief carries it")
            if s["attempts"]:
                extra.append(f"pass {s['attempts'] + 1} of {max_passes(n, lim)}")
            if s["stalls"] == 1:
                extra.append("STALLED ONCE: change the model, narrow the job or name a new approach")
            if s["note"]:
                extra.append("last note: " + s["note"])
            for un in pending_notes(ledger, n["id"]):
                extra.append("USER NOTE, the brief carries it: " + un)
            print(f"RUN {n['id']} [{n['kind']}, {n.get('model', 'inherit')}] {n['job']}"
                  + (" (" + "; ".join(extra) + ")" if extra else "")
                  + f" -> brief --dir <run> --for worker --node {n['id']}, then start --node {n['id']}")
        for n in gates:
            print(f"WAIT gate {n['id']}: {n['job']}")
        return (f"next: {len(tasks)} block(s) to run now (at most 6 agents at once), "
                f"{used} of {lim['agent_calls']} agent calls used"
                + (f"; first record {len(landing)} block(s) as kept (LAND lines)" if landing else ""))
    if landing:
        return (f"LAND: {len(landing)} block(s) to keep as they stand ({', '.join(landing)}). Record each as kept, "
                f"then run next. Do not ask the user for more tries or a higher limit")
    if gates:
        for n in gates:
            print(f"WAIT gate {n['id']}: {n['job']}")
        return (f"WAIT gate: {len(gates)} sign-off(s) pending; nothing else can run. "
                f"If the user is away:{after}")
    if out_now:
        return (f"WAIT workers: {len(out_now)} block(s) have a worker out and nothing else can run "
                f"({', '.join(out_now)}). See the IN FLIGHT lines above")
    if held_now:
        return (f"WAIT answer: {len(held_now)} block(s) wait on an open question and nothing else can run. Ask them together, once. "
                f"If the user is away:{after}")
    dead = [n for n in work_nodes if st[n["id"]]["state"] in DEAD]
    if dead:
        words = {"capped": "cap", "stalled": "stall", "impossible": "impossible"}
        for n in dead:
            s = st[n["id"]]
            print(f"STOP {words[s['state']]} {n['id']}: {s['attempts']} passes; last note: {s['note']}")
        return f"STOP {words[st[dead[0]['id']]['state']]}: {len(dead)} block(s) did not pass.{after}"
    return "BLOCKED: nothing can run and nothing has failed; check the needs in graph.json"


def cmd_record(run: Path, args) -> str:
    card, graph = load_card(run), load_graph(run)
    integrity_scan(run, graph)
    lim = limits_of(card, graph)
    nodes = by_id(graph)
    if args.node not in nodes:
        raise Fail(f"record: unknown block '{args.node}'")
    node = nodes[args.node]
    kind = node["kind"]
    ledger = read_ledger(run)
    if changed_since_seal(run, ledger):
        raise Fail(drift_message(changed_since_seal(run, ledger)))
    st = all_states(run, graph, ledger, lim)
    unmet = [d for d in node.get("needs", []) if st[d]["state"] not in SATISFIED]
    extras = {}
    if args.verdict == "redo":
        if not args.from_file:
            raise Fail("record: 'redo' sets aside a return that could not be used: --from <its return file>")
        p = return_file(run, args.from_file, ledger, "use|review|final|fix|fixcheck|impossible|audit|adversary")
        append_ledger(run, {"node": args.node, "verdict": "redo", "calls": 1, "hash": None,
                            "from": p.relative_to(run).as_posix(), "note": args.note or "return could not be used"})
        return "record: that return is set aside (1 call counted). Build the same brief again and send it to a fresh agent"
    if args.from_file:
        rp = Path(args.from_file) if Path(args.from_file).is_absolute() else run / args.from_file
        try:
            extras = prepare_from_return(run, args, graph, node, ledger)
        except ReturnInvalid as e:
            kept = salvage_findings(run, rp)
            acc = account_return(run, rp, accepted=False)
            raise ReturnInvalid(str(e) + (f" {kept} finding(s) from it were kept as provisional open findings; "
                                          "nothing in it verifies anything." if kept else "") + " " + ingest_line(acc))
        NOTES.append(ingest_line(account_return(run, rp, accepted=True)))
    cres = [] if args.preflight else command_results(run, graph, ledger, args.node)
    cfail = [r for r in cres if r["exit"] != 0]
    if args.from_file and kind == "task" and args.verdict == "pass" and cfail:
        args.verdict = "fail"
        args.note = ((args.note + "; ") if args.note else "") + "the reviewer passed it, but the engine's command check fails: " \
            + "; ".join(f"{r['how']} exit {r['exit']}" for r in cfail)
        args.errors = args.errors if args.errors not in (None, "none") else "command check failed"
    if not args.from_file and not args.preflight and kind == "task" and args.verdict in ("pass", "fail"):
        has_cmd = any(c.get("type") == "command" for c in checks_of(node))
        if has_cmd and not cres:
            raise Fail("record: this block has command checks and none has run on this version. Run: rerun --dir <run>; "
                       "the engine runs them and you record what they show")
        if args.verdict == "pass" and cfail:
            raise Fail("record: the engine's command check fails on this version ("
                       + "; ".join(f"{r['how']} exit {r['exit']}" for r in cfail)
                       + "). Record --verdict fail; the failure, not a deferred pass, is what goes on")
        if args.verdict == "fail" and not cfail and not args.deferred:
            raise Fail("record: every command check passes on this version, so a typed fail has no evidence. "
                       "A reader's fail is read from its return: record --from returns/<file>")
    command_fail = bool(not args.from_file and args.verdict == "fail" and cfail)
    if command_fail:
        args.note = ((args.note + "; ") if args.note else "") + "command check failed: " + "; ".join(
            f"{r['how']} exit {r['exit']}: {r['tail'][-200:]}" for r in cfail)
        args.errors = args.errors or "command check failed"
    if args.from_file or command_fail:
        pass
    elif not args.preflight and not args.deferred and args.verdict not in ("kept", "skipped", "void"):
        reviewer = kind == "task" and any(c.get("type") == "reviewer" for c in checks_of(node))
        if (kind == "verify" or args.verdict == "corrected" or (args.verdict in ("pass", "fail") and reviewer)
                or (args.verdict == "fixcheck" and args.calls != 0)):
            raise Fail("record: an agent's ruling is read from its own return file: record --node "
                       f"{args.node} --from returns/<file>{' --verdict ' + args.verdict if args.verdict in ('corrected', 'fixcheck') else ''}. "
                       "You do not retype a verdict, a count or a ruling")
        if args.verdict == "impossible":
            raise Fail("record: 'impossible' is read from the impossible check's return: brief --for impossible, then record --from")
    if args.verdict is None:
        raise Fail("record: --verdict is needed unless --from supplies it")
    h = fingerprint(run, node.get("artifact"))
    default_calls = 0 if args.preflight else block_calls(node)
    if kind == "gate" or args.verdict in ("impossible", "skipped"):
        default_calls = 0
    calls = default_calls if args.calls is None else args.calls
    if calls < 0:
        raise Fail("record: --calls cannot be negative")
    calls += int(extras.pop("calls_add", 0))
    entry = {"node": args.node, "hash": h, "note": args.note or "", "calls": calls}
    entry.update(extras)
    if args.preflight:
        entry["preflight"] = True

    state_now = st[args.node]["state"]
    if args.verdict == "adversary":
        if not extras.get("adversary"):
            raise Fail("record: the adversary's ruling is read from its return: record --node <deliverable> --verdict adversary --from <file>")
        entry["calls"], entry["verdict"] = 1, "adversary"
        append_ledger(run, entry)
        return (f"record: adversary {args.note}. Run rerun --dir <run>: checks/invariants.py is now the release gate on "
                f"every version. Then the final check")
    if args.verdict == "kept":
        used_now = calls_used(ledger)
        afford = can_afford_retry(node, used_now, lim["agent_calls"], first_pass_reserve(graph, st))
        if kind not in ("task", "improve"):
            raise Fail("record: 'kept' is for a task or improve block")
        if h is None:
            raise Fail(f"record: '{args.node}' wrote nothing, so there is nothing to keep; it stays unfinished")
        if kind == "improve":
            if st[args.node]["attempts"] == 0 or afford:
                raise Fail(f"record: '{args.node}' can still afford another step; 'kept' is only for stopping inside the budget")
        else:
            mine = [x for x in ledger if x.get("node") == args.node and x.get("verdict") not in NOISE]
            if not mine or mine[-1].get("verdict") != "fail":
                raise Fail(f"record: 'kept' is for a block whose last check failed; '{args.node}' is not in that position")
            if state_now not in ("capped", "stalled") and afford:
                raise Fail(f"record: '{args.node}' still has tries and the budget covers one "
                           f"({used_now} of {lim['agent_calls']} used); run it again instead of keeping a failed version")
            if not args.note:
                raise Fail("record: 'kept' needs --note: what is still wrong with it, in the checker's words")
        entry["calls"] = 0
        entry["verdict"] = "kept"
        append_ledger(run, entry)
        if kind == "improve":
            return f"record: {args.node} stopped to stay inside the budget; its best version stands"
        return (f"record: {args.node} kept as it stands and flagged weak. Blocks after it can run and must be told; "
                f"the deliverable marks it, and the run cannot be reported as met")
    if args.verdict == "fixcheck":
        if not node.get("deliverable"):
            raise Fail("record: 'fixcheck' is only for the block that builds the deliverable")
        fixes = [x for x in ledger if x.get("corrected") and x.get("open") is not None]
        if not fixes:
            raise Fail("record: 'fixcheck' checks the one fix call, and no fix call is on record")
        if len([x for x in ledger if x.get("fixcheck")]) >= len(fixes):
            raise Fail("record: the fix was already checked; report what stands")
        if args.not_fixed is None or args.not_fixed < 0:
            raise Fail("record: 'fixcheck' needs --not-fixed N: how many of the fixed items the check found still wrong, "
                       "missing, or newly broken")
        if not args.note:
            raise Fail("record: 'fixcheck' needs --note: each item the fix touched and the check's ruling on it")
        if not args.from_file:
            cur = current_rerun(run, graph, ledger)
            if not cur or any(r.get("exit") != 0 for r in cur.get("results", [])):
                raise Fail("record: a fix check without an agent needs saved checks that all pass on the fixed version "
                           "(rerun). Otherwise build the fix check brief and record its return with --from")
        if h != fixes[-1].get("hash"):
            raise Fail("record: the deliverable changed after the fix call was recorded, so this check did not see what "
                       "ships. Nothing is edited after the fix; restore the fixed version or report 'partly'")
        left = lim["agent_calls"] - calls_used(ledger)
        entry["calls"] = (1 if args.calls is None else args.calls)
        if entry["calls"] > left:
            raise Fail(f"record: no calls left for the fix check ({left} left); a command may do it with --calls 0")
        entry.update({"verdict": "pass" if args.not_fixed == 0 else "fail", "fixcheck": True, "not_fixed": args.not_fixed,
                      "artifact": node.get("artifact")})
        append_ledger(run, entry)
        if args.not_fixed:
            return (f"record: the fix check found {args.not_fixed} item(s) not fixed. Nothing more is changed: the outcome is "
                    f"'partly', and the report names each one")
        return ("record: the fix check confirmed every fixed item. The outcome may be 'met' when every coverage item is in "
                "or excluded, the fix left nothing open, and every done test in summary.json is 'pass' on this check's ruling")
    if args.verdict == "corrected":
        verify = get_verify(graph)
        vents = [x for x in ledger if x.get("node") == verify["id"] and x.get("verdict") in ("pass", "partial", "fail")]
        if not node.get("deliverable"):
            raise Fail("record: 'corrected' is only for the block that builds the deliverable")
        prior = [x for x in ledger if x.get("corrected") and x.get("open") is not None]
        if prior and extras.get("round", 1) < 2:
            raise Fail("record: the correction pass was already used; report what stands")
        since_v = ledger[ledger.index(vents[-1]) + 1:] if vents else []
        cc = cover_counts(load_cover(run))
        clean_pass = bool(vents) and vents[-1].get("verdict") == "pass" and not (cc["missing"] + cc["wrong"])
        if not prior and (not vents or clean_pass
                or any(not str(x.get("node", "")).startswith("_") and x.get("verdict") not in NOISE for x in since_v)):
            raise Fail("record: 'corrected' records the one fix call after a final check that found something; "
                       "there is no such final check on record")
        if not args.note:
            raise Fail("record: 'corrected' needs --note: each finding and what was changed for it")
        if args.open is None or args.open < 0:
            raise Fail("record: 'corrected' needs --open N: how many of the final check's findings (false statements, "
                       "missing required things, failed tests) the fix did not close. 0 only when you confirmed every one "
                       "by a command, a search of the result, or a rerun test")
        mine = [x for x in ledger if x.get("node") == args.node and x.get("verdict") in ("pass", "kept")]
        if h is None or (mine and mine[-1].get("hash") == h and not args.also):
            raise Fail("record: the deliverable has not changed, so nothing was corrected")
        left = lim["agent_calls"] - calls_used(ledger)
        entry["calls"] = (1 if args.calls is None else args.calls)
        if entry["calls"] > left:
            raise Fail(f"record: no calls left for a correction pass ({left} left); make it yourself with --calls 0 only "
                       f"if it is a text fix a command can confirm")
        entry.update({"verdict": "pass", "corrected": True, "artifact": node.get("artifact"), "open": args.open})
        append_ledger(run, entry)
        for other in [x.strip() for x in (args.also or "").split(",") if x.strip()]:
            if other not in nodes or nodes[other]["kind"] != "task":
                raise Fail(f"record: --also names '{other}', which is not a task block")
            append_ledger(run, {"node": other, "hash": fingerprint(run, nodes[other].get("artifact")), "calls": 0,
                                "note": "corrected in the same pass: " + args.note, "verdict": "pass", "corrected": True,
                                "artifact": nodes[other].get("artifact")})
        return (f"record: {args.node} fixed after the final check, {args.open} finding(s) left open (read from the fix "
                f"return; a fixed item whose quoted line is not in the work counts as open). Run next: the fix is "
                f"checked before the run can report 'met'")
    if state_now in DEAD and not args.preflight:
        raise Fail(f"record: '{args.node}' already stopped ({PLAIN_STATE[state_now]}). It runs again only after the user "
                   f"agrees: log the question with ask, then reopen --node {args.node}")
    if args.verdict == "void":
        if kind != "task" or not any(c.get("type") == "reviewer" for c in checks_of(node)):
            raise Fail("record: 'void' sets aside a reviewer's verdict, so it is only for a task block with a reviewer check")
        if not args.note:
            raise Fail("record: 'void' needs --note: the reviewer's fix and the card line it contradicts")
        cut = max([i for i, x in enumerate(ledger) if x.get("node") == args.node and x.get("verdict") == "reopen"], default=-1)
        if any(x.get("node") == args.node and x.get("verdict") == "void" for x in ledger[cut + 1:]):
            raise Fail(f"record: a reviewer verdict on '{args.node}' was already set aside once. A second conflict "
                       f"between a reviewer and the card is the user's call: ask --dir <run> --id <short> --question \"...\" --holds {args.node}")
        entry["calls"] = 1 if args.calls is None else args.calls
        entry["verdict"] = "void"
        append_ledger(run, entry)
        return (f"record: reviewer verdict on {args.node} set aside (no pass used, {entry['calls']} call counted). "
                f"Run one fresh reviewer with the card line quoted in its brief; its verdict stands")
    if kind == "improve" and args.verdict != "impossible":
        if args.score is None:
            raise Fail("record: an improve block needs --score")
        if h is None:
            raise Fail(f"record: artifact '{node.get('artifact')}' does not exist")
        if unmet and not args.preflight:
            raise Fail(f"record: '{args.node}' cannot be scored yet; these come first: {', '.join(unmet)}")
        direction = node["metric"]["direction"]
        best = st[args.node]["best"]
        kept = True if (args.preflight or best is None) else better(args.score, best, direction)
        entry.update({"verdict": "step", "score": args.score, "kept": kept})
        append_ledger(run, entry)
        s = node_state(run, node, read_ledger(run), lim)
        if args.preflight:
            return f"record: baseline {args.score} for '{args.node}'"
        word = "KEEP" if kept else "REVERT (restore the .prev copy now)"
        tail = ""
        if s["state"] == "settled":
            tail = f"; SETTLED: {s['note']}"
        elif s["state"] == "restore":
            tail = "; this was the last step: restore the best kept version, then run next"
        return f"record: {word} score {args.score}, best {s['best']}, step {s['attempts']} of {max_passes(node, lim)}{tail}"

    if args.verdict not in VERDICTS:
        raise Fail(f"record: --verdict must be one of {sorted(VERDICTS)}, 'void', 'kept', 'corrected' or 'fixcheck'")
    if args.verdict == "partial" and kind != "verify":
        raise Fail("record: 'partial' is only for the verify block; a block check is pass or fail")
    if args.verdict == "impossible" and not args.note:
        raise Fail("record: 'impossible' needs --note with the reason you confirmed")
    if args.verdict == "pass" and kind != "verify" and unmet:
        raise Fail(f"record: '{args.node}' cannot pass yet; these come first: {', '.join(unmet)}. "
                   f"A check that passes before its inputs exist is too weak or belongs to a later block")
    if args.deferred:
        if args.verdict != "pass" or kind != "task" or st[args.node]["attempts"] == 0 or not args.note:
            raise Fail("record: --deferred is for a retry of a task block whose check failed: the worker redid it, you ran "
                       "what a command can confirm, and the named faults go to the final check to rule on. "
                       "Use --verdict pass --deferred --note \"<the faults handed on>\"")
        entry["deferred"] = True
        if args.calls is None:
            entry["calls"] = 1
    if (args.verdict == "pass" and kind == "task" and not args.preflight and not args.deferred
            and any(c.get("type") == "reviewer" for c in checks_of(node))):
        if args.errors is None:
            raise Fail("record: a reviewer pass needs --errors: 'none', or the reviewer's KNOWN ERRORS line. "
                       "Read the reviewer's notes too: a wrong sum or a contradicted figure named there counts")
        if args.errors.strip().lower() not in ("none", "none."):
            raise Fail(f"record: a pass with a known error does not stand ({args.errors.strip()[:120]}). Record --verdict fail "
                       f"with the error as the note; if next says LAND, record kept and the deliverable carries the corrected figure")
    if args.verdict == "pass" and kind == "task" and h is None:
        raise Fail(f"record: cannot pass '{args.node}': artifact '{node.get('artifact')}' does not exist")
    if args.verdict == "skipped" and not args.note:
        raise Fail("record: a skipped block needs --note with the reason")
    target = None
    if kind == "verify" and not args.preflight and args.verdict in ("pass", "fail", "partial"):
        if args.fit not in ("yes", "partly", "no") or args.false is None:
            raise Fail("record: on the final check give --fit yes|partly|no (its REQUEST FIT line) and --false N "
                       "(how many FALSE STATEMENTS it listed, 0 for none)")
        if args.verdict == "pass" and (args.fit != "yes" or args.false):
            raise Fail("record: 'pass' on the final check needs --fit yes and --false 0")
        entry["fit"], entry["false"], entry["missing"] = args.fit, args.false, args.missing
        if args.back and args.verdict == "partial" and args.fit == "yes" and args.false == 0 and not args.missing:
            raise Fail("record: the final check says the user got what they asked for and lists nothing false and nothing "
                       "required as missing, so a corrective round would change nothing for them. Record the verdict "
                       "without --back; wording goes to the correction pass (record --verdict corrected). If it did name "
                       "a missing required step or feature, pass --missing N and the round is allowed")
    if kind == "verify" and args.back:
        raise Fail("record: nothing is sent back from the final check. Record its verdict without --back; next then "
                   "calls for the one fix call, which takes every finding and may change anything, code included")
    if kind == "verify" and args.back and args.verdict in ("fail", "partial"):
        rounds = sum(1 for e in ledger if e.get("node") == args.node and e.get("back"))
        allowed = int(lim.get("corrective_rounds", 1))
        if rounds >= allowed:
            raise Fail(f"record: the corrective round is used up ({rounds} of {allowed}); record the verdict without --back and report")
        if args.back is True or args.back not in nodes or nodes[args.back]["kind"] == "verify":
            raise Fail("record: on the verify block, name the earliest block at fault: --back <block id>")
        target = args.back
        redo = [target] + [d for d in descendants(graph, target) if nodes[d]["kind"] not in ("verify", "gate")]
        cost = 1 + sum(block_calls(nodes[i]) for i in redo)
        left = lim["agent_calls"] - calls_used(ledger)
        if cost > left:
            raise Fail(f"record: no budget for that corrective round: sending work back to '{target}' needs about {cost} "
                       f"agent calls and {left} are left. Name a later block if less rework would fix it; otherwise record "
                       f"the verdict without --back and report what stands. Do not ask for a higher limit")
        entry["back"] = target
    elif args.verdict == "fail" and args.back and not args.preflight:
        options = back_list(node)
        if not options:
            raise Fail(f"record: '{args.node}' has no back_to in graph.json")
        if args.back is True:
            if len(options) > 1:
                raise Fail(f"record: '{args.node}' can go back to {options}; name one with --back <id>")
            target = options[0]
        elif args.back in options:
            target = args.back
        else:
            raise Fail(f"record: '{args.back}' is not in back_to for '{args.node}' ({options})")
        entry["back"] = target
    entry["verdict"] = args.verdict
    if args.errors is not None:
        entry["errors"] = args.errors
    if args.notes:
        entry["notes_sorted"] = args.notes
    if args.doubts:
        entry["doubts"] = args.doubts
    if kind == "verify" and not args.preflight:
        entry["seen"] = {n["artifact"]: fingerprint(run, n["artifact"]) for n in graph["nodes"]
                         if n.get("artifact") and n["kind"] != "verify"}
    append_ledger(run, entry)
    msg = f"record: {args.node} {args.verdict}"
    if args.preflight:
        if args.verdict == "pass":
            msg += " at preflight: already true, so this block is done. If the check is just weak, tighten it and record again"
        return msg
    if target:
        reopen = reopen_from(run, graph, st, target, f"from {args.node}: {args.note or ''}", skip=args.node)
        msg += f"; reopened {', '.join(reopen)}"
    s = node_state(run, node, read_ledger(run), lim)
    if s["state"] == "stalled":
        msg += "; STALLED twice: this block stops"
    elif s["stalls"] == 1 and args.verdict == "fail":
        msg += "; STALL: artifact unchanged since the last fail. Change one thing, once"
    elif s["state"] == "capped":
        msg += f"; CAP: {s['attempts']} passes used"
    return msg


def norm_text(t: str) -> str:
    return re.sub(r"\s+", " ", t or "").strip().casefold()


def load_cover(run: Path):
    f = run / COVER_FILE
    if not f.is_file():
        return None
    return json.loads(f.read_text(encoding="utf-8-sig"))


def save_cover(run: Path, cov: dict) -> None:
    (run / COVER_FILE).write_text(json.dumps(cov, indent=1, ensure_ascii=False), encoding="utf-8")


def cover_counts(cov) -> dict:
    out = {k: 0 for k in ("covered", "excluded", "missing", "wrong", "open", "left")}
    for it in (cov or {}).get("items", []):
        out[it.get("status", "open")] = out.get(it.get("status", "open"), 0) + 1
    return out


def cover_ids(cov, status: str) -> list:
    return [it["id"] for it in (cov or {}).get("items", []) if it.get("status", "open") == status]


def cmd_cover(run: Path, args) -> str:
    """The coverage list: what a complete answer must contain, written blind, ruled on by id, closed with evidence."""
    cov = load_cover(run)
    if args.file:
        src = Path(args.file).expanduser()
        if not src.is_absolute():
            src = run / src
        if not src.is_file():
            raise Fail(f"cover: {src} not found")
        lines = [ln.strip()[1:].strip() for ln in src.read_text(encoding="utf-8-sig").splitlines()
                 if ln.strip().startswith(("-", "*")) and len(ln.strip()) > 3]
        if not lines:
            raise Fail(f"cover: no items found in {src.name}; a worker's list has one item per line starting with '- '")
        if not args.by:
            raise Fail("cover: --file needs --by: the block whose worker wrote the list")
        first = len((cov or {}).get("items", [])) + 1
        added = ingest_cover_file(run, src, args.by)
        cov = load_cover(run)
        nm = sum(1 for it in cov["items"][first - 1:] if it.get("not_mine"))
        return (f"cover: {added} item(s) added from {args.by}, now C1 to C{len(cov['items'])}"
                + (f"; {nm} marked 'not mine': give them to the assembler, or add a part if one is too big for it" if nm else "")
                + ". Never reword or drop one")
    if cov is None:
        raise Fail("cover: no coverage list yet; start it with --file <a worker's list> --by <block id>")
    items = {it["id"]: it for it in cov["items"]}

    def ids_of(text):
        got = [x.strip() for x in (text or "").split(",") if x.strip()]
        bad = [x for x in got if x not in items]
        if bad or not got:
            raise Fail(f"cover: unknown id(s) {bad or '(none given)'}; the list has C1 to C{len(items)}")
        return got

    if args.add or args.mark or args.fixed:
        raise Fail("cover: rulings, new items and fixes are read from the checkers' own return files by "
                   "record --from. Nobody types a ruling, including you")
    if args.add:
        if not args.by:
            raise Fail("cover: --add needs --by: which checker named the item, and from what source")
        new = f"C{len(items) + 1}"
        cov["items"].append({"id": new, "text": args.add.strip(), "status": "open", "by": args.by})
        save_cover(run, cov)
        return f"cover: added {new} (from {args.by}); it needs a ruling like every other item"
    if args.mark:
        done = []
        for pair in [x.strip() for x in args.mark.split(",") if x.strip()]:
            if "=" not in pair:
                raise Fail("cover: --mark takes pairs like C1=covered,C2=missing,C3=wrong")
            cid, val = [x.strip() for x in pair.split("=", 1)]
            if cid not in items or val not in ("covered", "missing", "wrong"):
                raise Fail(f"cover: '{pair}' is not a known id with covered, missing or wrong")
            if items[cid].get("status") == "excluded" and val != "covered":
                continue
            items[cid]["status"] = val
            done.append(cid)
        save_cover(run, cov)
        c = cover_counts(cov)
        return f"cover: {len(done)} ruled; now {c['covered']} covered, {c['missing']} missing, {c['wrong']} wrong, {c['open']} with no ruling"
    if args.exclude:
        quote = norm_text(args.quote)
        if len(quote) < 12:
            raise Fail("cover: an item leaves the list only on the user's own words: --quote \"<their words, 12 characters or more>\"")
        said = norm_text((run / "request.md").read_text(encoding="utf-8-sig")) if (run / "request.md").is_file() else ""
        said += " " + " ".join(norm_text(x.get("note", "")) for x in read_ledger(run) if x.get("verdict") == "answered")
        if quote not in said:
            raise Fail("cover: that quote is not in request.md or in any recorded answer from the user, so the item stays. "
                       "Your own reading of the scope is not a reason to drop it; ask, or keep it")
        got = ids_of(args.exclude)
        for cid in got:
            items[cid].update({"status": "excluded", "quote": args.quote.strip()})
        save_cover(run, cov)
        return f"cover: {', '.join(got)} excluded on the user's words"
    if args.fixed:
        ev = norm_text(args.evidence)
        if len(ev) < 12:
            raise Fail("cover: --fixed needs --evidence: a line (12 characters or more) that is now in the result")
        graph = load_graph(run)
        roots = [run / n["artifact"] for n in graph["nodes"] if n.get("deliverable") and n.get("artifact")]
        if args.where:
            roots = [run / args.where]
        found = False
        for root in roots:
            files = [root] if root.is_file() else [f for f in sorted(root.rglob("*")) if f.is_file()] if root.is_dir() else []
            for f in files:
                try:
                    if f.stat().st_size < 4_000_000 and ev in norm_text(f.read_text(encoding="utf-8", errors="ignore")):
                        found = True
                        break
                except OSError:
                    continue
            if found:
                break
        if not found:
            raise Fail("cover: that evidence line is not in the result, so the item is not closed. Quote a line that is "
                       "really there (for code, the test name or the message it prints), or mark it left out")
        got = ids_of(args.fixed)
        for cid in got:
            items[cid].update({"status": "covered", "evidence": args.evidence.strip()})
        save_cover(run, cov)
        return f"cover: {', '.join(got)} closed with evidence found in the result"
    if args.left:
        if not args.note:
            raise Fail("cover: --left needs --note: why the item is not in the result")
        got = ids_of(args.left)
        not_owed = [c for c in got if items[c].get("status") not in ("missing", "wrong")]
        if not_owed:
            raise Fail(f"cover: {', '.join(not_owed)} are not ruled missing or wrong; only those can be named as left out")
        for cid in got:
            items[cid].update({"status": "left", "why": args.note})
        save_cover(run, cov)
        return (f"cover: {', '.join(got)} recorded as left out. Name each in the result under what is not covered; "
                f"the outcome cannot be 'met'")
    c = cover_counts(cov)
    for it in cov["items"]:
        if it.get("status", "open") not in ("covered", "excluded"):
            print(f"{it['id']} [{it.get('status', 'open')}] {it['text']}")
    line = (f"cover: {len(cov['items'])} items: {c['covered']} covered, {c['excluded']} excluded, {c['missing']} missing, "
            f"{c['wrong']} wrong, {c['open']} with no ruling, {c['left']} left out")
    if c["missing"] or c["wrong"] or c["open"]:
        raise Fail(line)
    return line


def cmd_retire(run: Path, args) -> str:
    """Take a required check out of the inventory. Only on the user's own words, quoted."""
    graph, ledger = load_graph(run), read_ledger(run)
    if args.script not in obligations(run, graph, ledger):
        raise Fail(f"retire: {args.script} is not a required check here")
    if len(args.quote.strip()) < 15:
        raise Fail("retire: a required check is retired only on the user's own words; pass them with --quote")
    append_ledger(run, {"node": "_retire", "verdict": "retire", "calls": 0, "script": args.script, "quote": args.quote.strip()})
    return f"retire: {args.script} is no longer required (user: \"{args.quote.strip()[:80]}\")"


def cmd_finding(run: Path, args) -> str:
    """List the findings registry, or waive one finding on the user's own words. Nothing else closes a finding."""
    reg = load_findings(run)
    if args.in_scope:
        # a scope conflict is settled against the request before the result changes: only the request's own words
        # make it a defect to repair
        quote = norm_text(args.quote).strip(" .\"")
        if len(quote.split()) < 3 or quote not in request_text(run):  # in-scope
            raise Fail("finding: a scope conflict becomes a defect only on words of the request that require it, quoted "
                       "exactly with --quote; otherwise leave it for the user or offer it as an enhancement")
        items = {it["id"]: it for it in reg["items"]}
        it = items.get(args.in_scope)
        if not it or it.get("category") not in ("scope conflict", "enhancement"):
            raise Fail(f"finding: {args.in_scope} is not a scope conflict or an enhancement")
        it["category"] = it.get("was_category") or "missing required"
        it["status"], it["authority"] = "violated", "explicit"
        it["scope_quote"] = args.quote.strip()
        set_state(it, "open", "the coordinator, on the request's words", args.quote)
        save_findings(run, reg)
        return f"finding: {args.in_scope} is required by the request (\"{args.quote.strip()[:80]}\"); it is open for repair"
    if args.scope:
        # a condition the request itself rules out cannot block. Only the request's own words count, quoted.
        quote = norm_text(args.quote).strip(" .\"")
        if len(quote.split()) < 3 or quote not in request_text(run):
            raise Fail("finding: a finding is put out of scope only on words of the request that rule its condition out, "
                       "quoted exactly with --quote")
        ok, why = scope_ok(run, f'"{args.quote.strip()}" because {args.because}')
        if not ok:
            raise Fail(f"finding: not out of scope: {why}. Quote words of the request that state a limit, and say with "
                       "--because why this finding's condition falls under it")
        items = {it["id"]: it for it in reg["items"]}
        if args.scope not in items:
            raise Fail(f"finding: no finding {args.scope}")
        it = items[args.scope]
        it["authority"], it["status"] = "out of scope", "inapplicable"
        it["scope_quote"] = args.quote.strip()
        it["scope_because"] = args.because.strip()
        set_state(it, "inapplicable", "the coordinator, on the request's words", args.quote)
        save_findings(run, reg)
        return f"finding: {args.scope} is out of scope (request: \"{args.quote.strip()[:80]}\"); it can no longer block"
    if args.waive:
        quote = norm_text(args.quote)
        if len(quote) < 12 or quote not in user_words(run, read_ledger(run)):
            raise Fail("finding: a finding is waived only on the user's own words, found in request.md or a recorded answer")
        items = {it["id"]: it for it in reg["items"]}
        if args.waive not in items:
            raise Fail(f"finding: no finding {args.waive}")
        set_state(items[args.waive], "waived", "the user", args.quote)
        save_findings(run, reg)
        return f"finding: {args.waive} waived on the user's words"
    for it in reg["items"]:
        a_, s_, st_ = dims_of(it)
        print(f"{it['id']} [{s_}; {a_}; {st_}; {it['state']}] {it['category']}: {it['text'][:110]}")
    open_n = sum(1 for it in reg["items"] if it["state"] not in CLOSED)
    return f"finding: {len(reg['items'])} recorded, {open_n} open"


def cmd_cost(run: Path, args) -> str:
    """Record what one agent call cost (tokens, seconds, tool calls), by role. Observation only: no limit."""
    append_ledger(run, {"node": "_cost", "verdict": "cost", "calls": 0, "role": args.role, "for": args.node,
                        "tokens": args.tokens, "seconds": args.seconds, "tools": args.tools})
    return f"cost: {args.role} {args.tokens} tokens, {args.seconds:.0f} s, {args.tools} tool calls recorded"


def cost_by_role(run: Path, ledger: list) -> dict:
    """Tokens, time and tool calls by role, with the findings each role opened (confirmed defects per million tokens)."""
    out: dict = {}
    for e in ledger:
        if e.get("node") == "_cost":
            r = out.setdefault(e["role"], {"calls": 0, "tokens": 0, "seconds": 0.0, "tools": 0})
            r["calls"] += 1
            r["tokens"] += e.get("tokens", 0)
            r["seconds"] += e.get("seconds", 0.0)
            r["tools"] += e.get("tools", 0)
    reg = load_findings(run)
    for role, r in out.items():
        key = {"use": "use check", "adversary": "adversary", "final": "final check", "fix": "fix", "fixcheck": "fix check"}.get(role, role)
        mine = [it for it in reg["items"] if it.get("source", "").startswith(key) and dims_of(it)[2] == "violated"]
        r["defects"] = len(mine)
        r["per_million_tokens"] = round(len(mine) / (r["tokens"] / 1e6), 2) if r["tokens"] else None
    return out


def cmd_size(run: Path, args) -> str:
    size = (args.size or "").upper()
    if size not in SIZES:
        raise Fail("size: --size must be S, M or L")
    if not args.note:
        raise Fail("size: --note is needed: what the request asks for and why that size")
    entry = {"node": FIT, "verdict": "sized", "size": size, "limit": SIZES[size], "note": args.note, "calls": 0,
             "user_chose": bool(args.user_chose)}
    if args.no_draft:
        entry["no_draft"] = args.no_draft
    append_ledger(run, entry)
    tail = (" No coverage list: " + args.no_draft) if args.no_draft else ""
    return f"size: {size}, at most {SIZES[size]} agent calls unless the user sets another limit on the card.{tail}"


def cmd_fit(run: Path, args) -> str:
    raise Fail("fit: the five-signal fit check is gone. Record a run size instead: "
               "size --dir <run> --size S|M|L --note \"<why>\"")


def cmd_count(run: Path, args) -> str:
    """Log how many candidates a narrowing step left, and flag a rule that removes too many."""
    card = load_card(run)
    m = re.search(r"^Expect:\s*(.+)$", card["text"], re.M)
    nums = [int(x) for x in re.findall(r"\d+", m.group(1))] if m else []
    named_min = nums[2] if len(nums) >= 3 else (nums[0] if nums else 1)
    n_in, n_out = args.n_in, args.n_out
    if n_in < 0 or n_out < 0 or n_out > n_in:
        raise Fail("count: --in and --out must be whole numbers with out no larger than in")
    flags = []
    if n_in and n_out * 2 < n_in:
        flags.append(f"it removed more than half ({n_in - n_out} of {n_in})")
    if n_out < named_min:
        flags.append(f"{n_out} left, fewer than the {named_min} the card expects to name")
    append_ledger(run, {"node": "_count", "verdict": "count", "calls": 0, "hash": None,
                        "note": f"{args.step}: {n_in} in, {n_out} out; rule: {args.rule}" + ("; FLAGGED" if flags else "")})
    if flags:
        return (f"NARROW {args.step}: " + " and ".join(flags) + f". The rule is the suspect: '{args.rule}'. "
                f"Loosen it if it is the run's own; if it is the user's, ask, with loosening it as an option")
    return f"count: {args.step}: {n_in} in, {n_out} out; within what the card expects"


def cmd_plan(run: Path, args) -> str:
    """Record that the card and graph were reviewed by a fresh agent before approval."""
    load_card(run)
    load_graph(run)
    if not args.note:
        raise Fail("plan: --note is required: what the reviewer found and what you changed")
    calls = 1 if args.calls is None else args.calls
    append_ledger(run, {"node": PLAN, "verdict": "reviewed", "note": args.note, "calls": calls, "hash": None})
    return f"plan: review recorded ({calls} agent call)"


PLAIN = {"todo": "to do", "passed": "passed", "skipped": "skipped", "settled": "finished", "verified": "checked",
         "kept": "kept as it stands, flagged weak",
         "restore": "needs its best version put back", "capped": "out of tries", "stalled": "stuck",
         "impossible": "cannot be done as stated"}


def cmd_draw(run: Path, _args) -> str:
    """Write plan.html (the graph as a picture, with each block's state) and print it as an outline."""
    card, graph = load_card(run), load_graph(run)
    lim = limits_of(card, graph)
    st = all_states(run, graph, read_ledger(run), lim)
    lv = levels(graph)
    waves: dict = {}
    for n in graph["nodes"]:
        waves.setdefault(lv[n["id"]], []).append(n)
    for w in sorted(waves):
        side = " (side by side)" if len(waves[w]) > 1 else ""
        print(f"Step {w + 1}{side}:")
        for n in waves[w]:
            who = n.get("role") or n["kind"]
            back = f"; can send work back to: {', '.join(back_list(n))}" if back_list(n) else ""
            mark = " [the deliverable]" if n.get("deliverable") else ""
            print(f"  {n['id']} ({who}): {n['job']}{mark}{back} [{PLAIN.get(st[n['id']]['state'], st[n['id']]['state'])}]")
    tpl = (Path(__file__).resolve().parent.parent / "assets" / "report-template.html").read_text(encoding="utf-8-sig")
    style = tpl[tpl.index("<style>"):tpl.index("</style>") + 8]
    e = html.escape
    rows = "".join(f"<tr><td>{e(n['id'])}</td><td>{e(n.get('role') or n['kind'])}</td><td>{e(n['job'])}</td>"
                   f"<td>{e(PLAIN.get(st[n['id']]['state'], st[n['id']]['state']))}</td></tr>" for n in graph["nodes"])
    page = (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>Plan: {e(card['goal'][:80])}</title>{style}</head><body><main><section class=\"top\"><h1>The plan as a graph</h1>"
            f"<p class=\"goal\">{e(card['goal'])}</p></section><h2>The graph</h2><div class=\"wrap\">{svg_graph(graph, st)}"
            f"<p class=\"key\">Read left to right. Solid arrows: this step needs that one finished first. Dashed arrows: where work is sent back when a check fails. Steps stacked in one column run side by side. A step may also read earlier results directly; only the nearest link is drawn.</p></div>"
            f"<h2>Blocks</h2><div class=\"wrap\"><table><thead><tr><th>Block</th><th>Who</th><th>Job</th><th>State</th></tr></thead>"
            f"<tbody>{rows}</tbody></table></div></main>"
            f'<p style="text-align:center;font-size:12px;opacity:.7;margin:32px 16px">Created with AI using the Goal Graph skill. Download it at <a href="https://trivr.com/ai-skills/goal-graph">trivr.com/ai-skills/goal-graph</a></p></body></html>')
    (run / "plan.html").write_text(page, encoding="utf-8", newline="\n")
    return (f"draw: wrote {run / 'plan.html'} ({len(graph['nodes'])} blocks in {len(waves)} steps). "
            f"The user cannot see this folder: send them the file itself and paste the outline above")


def cmd_start(run: Path, args) -> str:
    """Log that a worker was sent out for a block, so a resumed session knows what was in flight."""
    card, graph = load_card(run), load_graph(run)
    integrity_scan(run, graph)
    nodes = by_id(graph)
    ledger = read_ledger(run)
    if changed_since_seal(run, ledger):
        raise Fail(drift_message(changed_since_seal(run, ledger)))
    st = all_states(run, graph, ledger, limits_of(card, graph))
    done = []
    for nid in [x.strip() for x in args.node.split(",") if x.strip()]:
        if nid not in nodes:
            raise Fail(f"start: unknown block '{nid}'")
        if st[nid]["state"] in SATISFIED:
            raise Fail(f"start: '{nid}' is already settled; reopen it first if it must run again")
        if st[nid]["state"] in DEAD:
            raise Fail(f"start: '{nid}' already stopped ({PLAIN_STATE[st[nid]['state']]}); it runs again only after the user agrees and a reopen")
        waiting = [d for d in nodes[nid].get("needs", []) if st[d]["state"] not in SATISFIED]
        if waiting:
            raise Fail(f"start: '{nid}' cannot run yet; these come first: {', '.join(waiting)}")
        if nodes[nid]["kind"] in ("task", "improve") and not brief_untouched(run, ledger, nid):
            raise Fail(f"start: '{nid}' has no brief built since its last check, or its brief was edited. Build it with "
                       f"brief --dir <run> --for worker --node {nid} and send the file as it is")
        done.append(nid)
    for nid in done:
        append_ledger(run, {"node": nid, "verdict": "started", "calls": 0, "session": args.session,
                            "hash": fingerprint(run, nodes[nid].get("artifact")), "note": args.note or ""})
    return f"start: {len(done)} block(s) marked in flight: {', '.join(done)}"


def cmd_reopen(run: Path, args) -> str:
    """Reopen a block and everything settled after it, when the user's change makes its result out of date."""
    card, graph = load_card(run), load_graph(run)
    nodes = by_id(graph)
    if args.node not in nodes or nodes[args.node]["kind"] == "verify":
        raise Fail(f"reopen: name a work block; '{args.node}' is not one")
    if not args.note:
        raise Fail("reopen: --note is required: what changed and who asked")
    ledger = read_ledger(run)
    st = all_states(run, graph, ledger, limits_of(card, graph))
    if st[args.node]["state"] in DEAD:
        last = max(i for i, e in enumerate(ledger) if e.get("node") == args.node)
        said = any((e.get("node") == "_ask" and e.get("verdict") == "answered")
                   or (e.get("node") == "_seal" and e.get("verdict") == "amended") for e in ledger[last + 1:])
        if not said:
            raise Fail(f"reopen: '{args.node}' stopped ({PLAIN_STATE[st[args.node]['state']]}). Giving it more tries is the user's call: "
                       f"log the question with ask, record their answer, then reopen")
    ids = reopen_from(run, graph, st, args.node, args.note)
    return f"reopen: {', '.join(ids)} will run again"


def cmd_ask(run: Path, args) -> str:
    """Log a question for the user before asking it, so a lost session does not lose or repeat it."""
    ledger = read_ledger(run)
    qid = args.id.strip()
    if any(q.get("qid") == qid for q in open_questions(ledger)):
        raise Fail(f"ask: question '{qid}' is already open; do not ask it twice")
    prior = [a for _, a in answered_questions(ledger) if a.get("qid") == qid]
    if prior:
        raise Fail(f"ask: question '{qid}' was already answered: {prior[-1].get('note', '')}")
    holds = [x.strip() for x in (args.holds or "").split(",") if x.strip()]
    if holds:
        known = by_id(load_graph(run))
        bad = [h for h in holds if h not in known]
        if bad:
            raise Fail(f"ask: --holds names unknown block(s): {', '.join(bad)}")
    append_ledger(run, {"node": "_ask", "verdict": "asked", "qid": qid, "calls": 0, "hash": None,
                        "note": args.question, "holds": holds})
    n = len(open_questions(read_ledger(run)))
    return (f"ask: question '{qid}' logged ({n} open). Ask every open question in one message; "
            f"blocks that do not wait on an answer keep running")


def cmd_answer(run: Path, args) -> str:
    ledger = read_ledger(run)
    if not any(q.get("qid") == args.id for q in open_questions(ledger)):
        raise Fail(f"answer: no open question '{args.id}'")
    append_ledger(run, {"node": "_ask", "verdict": "answered", "qid": args.id, "calls": 0, "hash": None,
                        "note": args.answer})
    return f"answer: '{args.id}' recorded in the user's words; run next"


def cmd_note(run: Path, args) -> str:
    """Log something the user added mid-run that does not change the goal."""
    blocks = [x.strip() for x in (args.blocks or "").split(",") if x.strip()]
    if blocks:
        known = by_id(load_graph(run))
        bad = [b for b in blocks if b not in known]
        if bad:
            raise Fail(f"note: --for names unknown block(s): {', '.join(bad)}")
    append_ledger(run, {"node": "_note", "verdict": "note", "calls": 0, "hash": None,
                        "note": args.text, "for": blocks, "harness": bool(getattr(args, "harness", False))})
    if getattr(args, "harness", False):
        return "note: harness intervention logged; the report marks this run as assisted"
    return f"note: logged for {', '.join(blocks) if blocks else 'every block still to run'}; next shows it on their RUN lines"


def cmd_amend(run: Path, args) -> str:
    """Accept a deliberate change to request.md, card.md or graph.json and say why."""
    if args.file not in SEALED:
        raise Fail(f"amend: --file must be one of {', '.join(SEALED)}")
    if not args.note:
        raise Fail("amend: --note is required: what changed and who asked for it")
    if file_hash(run, args.file) is None:
        raise Fail(f"amend: {args.file} is missing")
    ledger = read_ledger(run)
    if args.file == "request.md" and "request.md" in sealed_hashes(ledger):
        old = None
        for e in ledger:
            if e.get("node") == "_seal" and e.get("request_text") is not None:
                old = e["request_text"]
        new = (run / "request.md").read_text(encoding="utf-8-sig")
        if old is not None and not new.startswith(old.rstrip()):
            raise Fail("amend: request.md may only grow. Keep the user's first message word for word and add "
                       "their new words under a dated heading below it")
    entry = {"node": "_seal", "verdict": "amended", "calls": 0, "hash": None,
             "note": f"{args.file}: {args.note}", "files": {args.file: file_hash(run, args.file)}}
    if args.file == "request.md":
        entry["request_text"] = (run / "request.md").read_text(encoding="utf-8-sig")
    append_ledger(run, entry)
    keep_copy(run, args.file)
    tail = (" Now bring the card in line with it." if args.file == "request.md" else
            " Run validate. If a done test, a condition or the graph's blocks changed, get the changed plan reviewed "
            "once more before new work goes out; a limit or a wording fix needs no review.")
    return f"amend: {args.file} change accepted and logged.{tail}"


def cmd_claim(run: Path, args) -> str:
    """Take or keep the right to write to this run. One session at a time."""
    lock = read_lock(run)
    holder = lock.get("session")
    if holder and holder != args.session:
        age = lock_age_min(lock)
        if not args.take:
            fresh = "it wrote recently, so it may still be alive" if age < LOCK_FRESH_MIN else "it has been quiet a while"
            raise Fail(f"claim: this run is held by session '{holder}', last write {age} min ago ({fresh}). "
                       f"If you know that session is gone, add --take. If you cannot tell, ask the user")
        append_ledger(run, {"node": "_lock", "verdict": "taken", "calls": 0, "hash": None,
                            "note": f"{args.session} took over from {holder} after {age} min"})
    body = json.dumps({"session": args.session, "ts": now_iso(), "nonce": f"{datetime.now().timestamp()}-{id(args)}"})
    lp = run / "lock.json"
    if not holder:
        try:
            with lp.open("x", encoding="utf-8", newline="\n") as f:
                f.write(body)
        except FileExistsError:
            raise Fail("claim: another session claimed this run at the same moment; run status, then claim again")
    else:
        lp.write_text(body, encoding="utf-8", newline="\n")
        if read_lock(run).get("session") != args.session:
            raise Fail("claim: another session took this run at the same moment; run status, then claim again")
    return f"claim: session '{args.session}' holds this run; pass --session {args.session} on every command that writes"


def cmd_guard(run: Path, args) -> str:
    """Fingerprint a file or folder that must not change; later calls compare."""
    gp = run / "guards.json"
    guards = json.loads(gp.read_text(encoding="utf-8-sig")) if gp.is_file() else {}
    target = Path(args.path).expanduser()
    if not target.is_absolute():
        target = run / target
    key = target.resolve().as_posix()
    now = fingerprint(run, key)
    if now is None:
        raise Fail(f"guard: nothing at {target}")
    if key not in guards:
        guards[key] = now
        gp.write_text(json.dumps(guards, indent=2), encoding="utf-8", newline="\n")
        return f"guard: fingerprint saved for {target.name}"
    if guards[key] != now:
        raise Fail(f"guard: {target.name} CHANGED since it was fingerprinted")
    return f"guard: {target.name} unchanged"


def cmd_status(run: Path, _args) -> str:
    card, graph = load_card(run), load_graph(run)
    lim = limits_of(card, graph)
    ledger = read_ledger(run)
    st = all_states(run, graph, ledger, lim)
    for n in graph["nodes"]:
        s = st[n["id"]]
        best = f" best={s['best']}" if s["best"] is not None else ""
        print(f"{n['id']:<18} {n['kind']:<8} {s['state']:<9} passes={s['attempts']}{best}  {s['note'][:70]}")
    for n in graph["nodes"]:
        fl = in_flight(ledger, n["id"])
        if fl and st[n["id"]]["state"] not in SATISFIED:
            print(f"IN FLIGHT {n['id']}: a worker was sent at {fl.get('ts', '')} and no verdict is recorded")
    for qtext, a in answered_questions(ledger):
        print(f"ANSWERED {a.get('qid')}: {qtext} -> {a.get('note', '')}")
    for q in open_questions(ledger):
        holds = f" (holds: {', '.join(q['holds'])})" if q.get("holds") else ""
        print(f"OPEN QUESTION {q.get('qid')}: {q.get('note', '')}{holds} [asked {q.get('ts', '')}]")
    for e in ledger:
        if e.get("node") == "_note":
            print(f"USER NOTE{' for ' + ', '.join(e['for']) if e.get('for') else ''}: {e.get('note', '')}")
        if e.get("node") == "_seal" and e.get("verdict") == "amended":
            print(f"AMENDED {e.get('note', '')}")
    drift = changed_since_seal(run, ledger)
    if drift:
        print(f"CHANGED without an amend: {', '.join(drift)}")
    lock = read_lock(run)
    if lock:
        print(f"HELD BY session '{lock.get('session')}', last write {lock_age_min(lock)} min ago")
    done = sum(1 for n in graph["nodes"] if st[n["id"]]["state"] in SATISFIED)
    return (f"status: {done} of {len(graph['nodes'])} blocks settled, "
            f"{calls_used(ledger)} of {lim['agent_calls']} agent calls used. Run 'next' for the next move.")


# ---------- briefs, returns, cites, reruns, snapshots ----------
#
# The coordinator never writes a brief or retypes a checker's ruling. A brief is built here from
# run files only (the request, quotes found in the user's words, checker returns), and a checker
# writes its own return file, which record --from reads. What an agent was told and what it said
# are both on disk, so neither can drift through the coordinator's own reading.

BRIEF_DIR, RETURN_DIR, SNAP_DIR, CHECKS_DIR = "briefs", "returns", "snap", "checks"
WORKER_KINDS = {"whole", "part", "assembler", "improve"}
URL_RE = re.compile(r"https?://[^\s<>\"'`)\]|]+")
QUOTE_RE = re.compile(r"[\"\u201c\u201d]([^\"\u201c\u201d]{8,})[\"\u201c\u201d]")


def tpl_text(name: str) -> str:
    return (Path(__file__).resolve().parent.parent / "assets" / "briefs" / f"{name}.md").read_text(encoding="utf-8-sig")


def user_words(run: Path, ledger: list) -> str:
    said = norm_text((run / "request.md").read_text(encoding="utf-8-sig")) if (run / "request.md").is_file() else ""
    return said + " " + " ".join(norm_text(x.get("note", "")) for x in ledger
                                 if x.get("node") == "_ask" and x.get("verdict") == "answered")


def card_section(card: dict, title: str) -> list:
    m = re.search(rf"^## {re.escape(title)}\s*$(.*?)(?=^## |\Z)", card["text"], re.M | re.S)
    return [ln.strip()[1:].strip() for ln in (m.group(1).splitlines() if m else []) if ln.strip().startswith(("-", "*"))]


def givens_for_brief(run: Path, card: dict, ledger: list) -> tuple:
    """Givens and off-limits lines that quote the user. A line whose quotes the user never wrote is the
    coordinator's reading or stored context, and stays out of every brief."""
    said = user_words(run, ledger)
    keep, dropped = [], []
    for line in card_section(card, "Givens") + card_section(card, "Off limits"):
        qs = QUOTE_RE.findall(line)
        if qs and all(norm_text(q) in said for q in qs):
            keep.append("- " + line)
        else:
            dropped.append(line)
    return ("\n" + "\n".join(keep)) if keep else "none", dropped


def promises_of(run: Path, card: dict, ledger: list) -> list:
    """The card's Promises lines whose quotes are all the user's own words. Others are not promises."""
    said = user_words(run, ledger)
    out = []
    for line in card_section(card, "Promises"):
        qs = QUOTE_RE.findall(line)
        if qs and all(norm_text(q) in said for q in qs):
            out.append(line)
    return out


def adversary_done(ledger: list) -> bool:
    return any(e.get("adversary") for e in ledger)


def card_line(card: dict, name: str) -> str:
    m = re.search(rf"^{re.escape(name)}:\s*(.+)$", card["text"], re.M)
    return m.group(1).strip() if m else "not stated"


def abs_of(run: Path, rel: str) -> str:
    p = Path(rel)
    return (p if p.is_absolute() else (run / p).resolve()).as_posix()


def deliverable_nodes(graph: dict) -> list:
    return [n for n in graph["nodes"] if n.get("deliverable") and n.get("artifact")]


def text_files(root: Path) -> list:
    if root.is_file():
        return [root]
    if not root.is_dir():
        return []
    return [f for f in sorted(root.rglob("*")) if f.is_file() and f.stat().st_size < 2_000_000
            and not any(p in SKIP_DIRS for p in f.relative_to(root).parts)]


def read_text_or_none(f: Path):
    try:
        return f.read_bytes().decode("utf-8")
    except (UnicodeDecodeError, OSError):
        return None


def deliverable_hash(run: Path, graph: dict) -> str:
    return "|".join(str(fingerprint(run, n["artifact"])) for n in deliverable_nodes(graph))


def brief_seq(ledger: list) -> int:
    return 1 + sum(1 for e in ledger if e.get("node") == "_brief")


def ingest_cover_file(run: Path, src: Path, by: str) -> int:
    cov = load_cover(run) or {"items": []}
    lines = [ln.strip()[1:].strip() for ln in src.read_text(encoding="utf-8-sig").splitlines()
             if ln.strip().startswith(("-", "*")) and len(ln.strip()) > 3]
    have = {norm_text(it["text"]) for it in cov["items"]}
    added = 0
    for t in lines:
        if norm_text(t) in have:
            continue
        cov["items"].append({"id": f"C{len(cov['items']) + 1}", "text": t, "status": "open", "by": by,
                             "not_mine": t.lower().startswith("[not mine]")})
        have.add(norm_text(t))
        added += 1
    save_cover(run, cov)
    append_ledger(run, {"node": "_cover", "verdict": "listed", "calls": 0, "hash": file_hash(run, COVER_FILE),
                        "file": src.relative_to(run).as_posix() if src.is_relative_to(run) else src.as_posix(),
                        "src_hash": hashlib.sha256(src.read_bytes()).hexdigest()[:16],
                        "note": f"{added} items from {src.name} ({by})"})
    return added


def ingest_new_covers(run: Path) -> list:
    """Number every worker's list that has not been numbered yet. Nobody rewords or drops an item."""
    done = {(e.get("file"), e.get("src_hash")) for e in read_ledger(run) if e.get("node") == "_cover"}
    out = []
    for f in sorted((run / "covers").glob("*.md")) if (run / "covers").is_dir() else []:
        key = (f.relative_to(run).as_posix(), hashlib.sha256(f.read_bytes()).hexdigest()[:16])
        if key not in done:
            out.append(f"{f.stem}: {ingest_cover_file(run, f, f.stem)} new")
    return out


def write_brief_file(run: Path, name: str, body: str) -> Path:
    d = run / BRIEF_DIR
    d.mkdir(exist_ok=True)
    p = d / name
    p.write_text(body, encoding="utf-8", newline="\n")
    return p


def coverlist_file(run: Path, seq: int, only=None) -> str:
    cov = load_cover(run)
    if not cov or not cov.get("items"):
        return "none yet"
    rows = [f"{it['id']}: {it['text']}" for it in cov["items"] if only is None or it["id"] in only]
    if not rows:
        return "none"
    return write_brief_file(run, f"coverage-{seq}.md", "\n".join(rows) + "\n").as_posix()


# ----- cites -----

def parse_cite_rows(run: Path, only: str = "") -> list:
    rows = []
    d = run / "cites"
    for f in sorted(d.glob("*.md")) if d.is_dir() else []:
        if only and f.stem != only:
            continue
        for ln in f.read_text(encoding="utf-8-sig").splitlines():
            ln = ln.strip()
            if not ln.startswith(("-", "*")):
                continue
            parts = [p.strip() for p in ln[1:].split(" | ")]
            url = next((p for p in parts if URL_RE.fullmatch(p.strip())), None)
            if not url or len(parts) < 3:
                rows.append({"file": f.stem, "claim": ln[1:].strip(), "url": url or "", "quote": "", "date": "",
                             "bad_row": True})
                continue
            i = parts.index(url)
            rows.append({"file": f.stem, "claim": " | ".join(parts[:i]), "url": url,
                         "quote": (parts[i + 1] if len(parts) > i + 1 else "").strip().strip("\"\u201c\u201d"),
                         "date": parts[i + 2] if len(parts) > i + 2 else ""})
    return rows


def norm_url(u: str) -> str:
    u = u.rstrip(".,;:").split("#")[0]
    return u.rstrip("/").lower()


def page_text(url: str) -> str:
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (goal-graph cites check)"})
    with urllib.request.urlopen(req, timeout=20) as r:
        raw = r.read(4_000_000)
        cs = r.headers.get_content_charset() or "utf-8"
    t = raw.decode(cs, errors="replace")
    t = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", t)
    t = re.sub(r"(?s)<[^>]+>", " ", t)
    return html.unescape(t)


def norm_page(t: str) -> str:
    t = t.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    t = t.replace("\u2013", "-").replace("\u2014", "-").replace("\u00a0", " ")
    return re.sub(r"\s+", " ", t).strip().casefold()


def cmd_cites(run: Path, args) -> str:
    """List every link in the result, match it to a row in cites/, and (with --fetch) look for each copied
    sentence on its page. Zero agent calls. Checkers then read claim against sentence for every row."""
    graph = load_graph(run)
    rows = parse_cite_rows(run)
    listed = {norm_url(r["url"]) for r in rows if r["url"]}
    in_result = []
    for n in deliverable_nodes(graph):
        for f in text_files(Path(abs_of(run, n["artifact"]))):
            t = read_text_or_none(f)
            if t:
                in_result += [u.rstrip(".,;:") for u in URL_RE.findall(t)]
    unlisted = sorted({u for u in in_result if norm_url(u) not in listed})
    cache: dict = {}
    for r in rows:
        if r.get("bad_row"):
            r["status"] = "row not in the form claim | link | \"sentence\""
            continue
        if not r["quote"]:
            r["status"] = "no sentence copied"
            continue
        if not args.fetch:
            r["status"] = "not fetched"
            continue
        key = norm_url(r["url"])
        if key not in cache:
            try:
                cache[key] = norm_page(page_text(r["url"]))
            except Exception as e:  # network, HTTP or decode error: a reader opens it instead
                cache[key] = None
                r["why"] = f"{type(e).__name__}"
        page = cache[key]
        q = norm_page(r["quote"])
        if page is None:
            r["status"] = "could not fetch: open it"
        elif q in page:
            r["status"] = "found on page"
        else:
            words = [w for w in re.findall(r"[\w$%.,']+", q) if len(w) > 2]
            hit = sum(1 for w in words if w in page)
            nums = re.findall(r"\d[\d.,]*%?", q)
            if any(x.rstrip(".,") not in page for x in nums):
                r["status"] = "NOT ON PAGE (a figure in the sentence is not on the page)"
            elif words and hit / len(words) >= 0.8:
                r["status"] = "words on page, sentence not: open it"
            else:
                r["status"] = "NOT ON PAGE"
    for i, r in enumerate(rows, 1):
        r["id"] = f"K{i}"
    k = len(rows)
    for u in unlisted:
        k += 1
        rows.append({"id": f"K{k}", "file": "-", "claim": "(no row: the work links this page and copied no sentence)",
                     "url": u, "quote": "", "date": "", "status": "NO ROW"})
    out = {"hash": deliverable_hash(run, graph), "fetched": bool(args.fetch), "rows": rows}
    (run / "cites.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n")
    bad = [r for r in rows if r["status"].startswith(("NOT ON PAGE", "NO ROW", "no sentence copied", "row not"))]
    append_ledger(run, {"node": "_cites", "verdict": "cites", "calls": 0, "hash": out["hash"],
                        "note": f"{len(rows)} rows, {len(unlisted)} links with no row, {len(bad)} not supported by a found sentence"})
    for r in bad:
        print(f"{r['id']} {r['status']}: {r['url']} :: {r['claim'][:90]}")
    line = (f"cites: {len(rows)} rows ({len(unlisted)} links in the result with no row); "
            f"{sum(1 for r in rows if r['status'] == 'found on page')} sentences found on their page, {len(bad)} flagged"
            + ("" if args.fetch else "; pages not fetched (add --fetch where the session can reach the web)"))
    return line


def cites_current(run: Path, graph: dict, ledger: list) -> bool:
    h = deliverable_hash(run, graph)
    return any(e.get("node") == "_cites" and e.get("hash") == h for e in ledger)


def cites_needed(run: Path, graph: dict) -> bool:
    if (run / "cites").is_dir() and any((run / "cites").glob("*.md")):
        return True
    for n in deliverable_nodes(graph):
        for f in text_files(Path(abs_of(run, n["artifact"]))):
            t = read_text_or_none(f)
            if t and URL_RE.search(t):
                return True
    return False


def cites_table(run: Path, seq: int, only_file: str = "") -> str:
    p = run / "cites.json"
    if not p.is_file():
        return "none"
    rows = json.loads(p.read_text(encoding="utf-8-sig")).get("rows", [])
    if only_file:
        rows = [r for r in rows if r.get("file") == only_file]
    if not rows:
        return "none"
    body = "\n".join(f"{r['id']} | {r['claim']} | {r['url']} | \"{r['quote']}\" | {r.get('date', '')} | script: {r['status']}"
                     for r in rows)
    return write_brief_file(run, f"cites-{seq}.md", body + "\n").as_posix()


def rests_table(run: Path, seq: int) -> str:
    d = run / "rests"
    rows = []
    for f in sorted(d.glob("*.md")) if d.is_dir() else []:
        rows += [ln.strip()[1:].strip() for ln in f.read_text(encoding="utf-8-sig").splitlines()
                 if ln.strip().startswith(("-", "*")) and len(ln.strip()) > 3]
    if not rows:
        return "none"
    return write_brief_file(run, f"rests-{seq}.md", "\n".join(f"R{i}: {t}" for i, t in enumerate(rows, 1)) + "\n").as_posix()


# ----- reruns -----

def check_scripts(run: Path) -> list:
    d = run / CHECKS_DIR
    return sorted(d.glob("*.py")) if d.is_dir() else []


def run_saved_checks(run: Path, graph: dict) -> list:
    """Run every command check and saved check script on the result as it stands: [{script, exit, tail}]."""
    import subprocess, os
    res = []
    for node_id, i, how in command_checks(graph):
        # Command checks are run by the engine on every version, never retyped.
        try:
            p = subprocess.run(how, shell=True, cwd=str(run), capture_output=True, text=True, timeout=600,
                               encoding="utf-8", errors="replace")
            tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-12:])
            res.append({"script": f"command {node_id}#{i}", "node": node_id, "exit": p.returncode, "tail": tail, "how": how})
        except subprocess.TimeoutExpired:
            res.append({"script": f"command {node_id}#{i}", "node": node_id, "exit": "timeout", "tail": "ran over 600 s", "how": how})
    for sc in check_scripts(run):
        try:
            copies = make_scratch(run, graph, f"rerun-{sc.stem}", deliverable_nodes(graph))
            env = dict(os.environ, GG_ARTIFACT=";".join(copies.values()))
            p = subprocess.run([sys.executable, str(sc)], cwd=str(run), capture_output=True, text=True,
                               timeout=600, encoding="utf-8", errors="replace", env=env)
            tail = "\n".join((p.stdout + p.stderr).strip().splitlines()[-12:])
            res.append({"script": sc.name, "exit": p.returncode, "tail": tail})
        except subprocess.TimeoutExpired:
            res.append({"script": sc.name, "exit": "timeout", "tail": "ran over 600 s"})
    return res


def copy_artifacts(run: Path, graph: dict, dest: Path) -> None:
    import shutil
    for n in deliverable_nodes(graph):
        src = Path(abs_of(run, n["artifact"]))
        d = dest / n["id"] / src.name
        if src.is_dir():
            shutil.copytree(src, d, ignore=shutil.ignore_patterns(*SKIP_DIRS))
        elif src.is_file():
            d.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, d)


def restore_artifacts(run: Path, graph: dict, snap: Path) -> None:
    import shutil
    for n in deliverable_nodes(graph):
        dst = Path(abs_of(run, n["artifact"]))
        src = snap / n["id"] / dst.name
        if dst.is_dir():
            shutil.rmtree(dst)
        elif dst.exists():
            dst.unlink()
        if src.is_dir():
            shutil.copytree(src, dst)
        elif src.is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)


def last_verified(ledger: list):
    """The latest rerun on which every saved check passed and a copy of the result was kept, or None."""
    ok = [e for e in ledger if e.get("node") == "_rerun" and e.get("verified_snapshot")]
    return ok[-1] if ok else None


def reject_repair(run: Path, graph: dict, ledger: list, base: dict, res: list) -> str:
    """A repair that breaks checks the last verified version passed does not replace it. The repaired result is
    set aside, the verified one restored, and each finding the repair claimed to fix is reconsidered: one that
    describes loss stays open for another repair; any other is a scope conflict, to be settled against the request
    before the result changes again."""
    passed = {r["script"] for r in base.get("results", []) if r.get("exit") == 0}
    broke = sorted(r["script"] for r in res if r["script"] in passed and r["exit"] != 0)
    if not broke or deliverable_hash(run, graph) == base.get("hash"):
        return ""
    tag = deliverable_hash(run, graph)[:12]
    copy_artifacts(run, graph, run / "rejected" / tag)
    restore_artifacts(run, graph, run / base["verified_snapshot"])
    reg = load_findings(run)
    conflicts, reopened = [], []
    for it in reg["items"]:
        if it["state"] != "fix claimed":
            continue
        if LOSS_RE.search(it["text"]) or it["category"] == "unsafe call":
            set_state(it, "open", "rerun", f"its repair broke {', '.join(broke)} and was set aside; it needs another repair")
            reopened.append(it["id"])
        else:
            it["was_category"], it["category"] = it["category"], "scope conflict"
            it["status"] = "disputed"
            set_state(it, "for user", "rerun", f"its repair broke {', '.join(broke)}, which the last verified version passed: "
                      "settle it against the request before changing the result")
            conflicts.append(it["id"])
    add_finding(reg, "rerun", "rejected repair", f"a repair broke {', '.join(broke)}; it was kept at rejected/{tag} and the "
                f"verified result restored", "informational", "the verified result stands", "confirmed", state="for user",
                status="inapplicable")
    save_findings(run, reg)
    append_ledger(run, {"node": "_reverted", "verdict": "reverted", "calls": 0, "reverted": True, "broke": broke,
                        "rejected": f"rejected/{tag}", "restored": base["verified_snapshot"],
                        "scope_conflicts": conflicts, "reopened": reopened})
    return (f"rerun: the repair broke {len(broke)} check(s) the verified version passed ({', '.join(broke)}); it was set "
            f"aside at rejected/{tag} and the verified result restored. Scope conflicts to settle against the request: "
            f"{', '.join(conflicts) or 'none'}; reopened for another repair: {', '.join(reopened) or 'none'}.")


def cmd_rerun(run: Path, _args) -> str:
    """Run every saved check on the result as it stands. A version on which every check passes is kept as the
    verified version; a later repair that breaks any of those checks is set aside and the verified version restored."""
    graph = load_graph(run)
    if not check_scripts(run) and not command_checks(graph):
        return "rerun: no saved check scripts and no command checks; nothing to run"
    res = run_saved_checks(run, graph)
    note = ""
    base = last_verified(read_ledger(run))
    if base and any(r["exit"] != 0 for r in res):
        note = reject_repair(run, graph, read_ledger(run), base, res)
        if note:
            res = run_saved_checks(run, graph)
    h = deliverable_hash(run, graph)
    entry = {"node": "_rerun", "verdict": "rerun", "calls": 0, "hash": h, "vfp": verify_fingerprint(run, graph), "results": res,
             "note": "; ".join(f"{r['script']} exit {r['exit']}" for r in res)}
    bad = [r for r in res if r["exit"] != 0]
    if not bad:
        snap = run / "verified" / h[:12]
        if not snap.exists():
            copy_artifacts(run, graph, snap)
        entry["verified_snapshot"] = f"verified/{h[:12]}"
    append_ledger(run, entry)
    if note:
        print(note)
    for r in res:
        print(f"{r['script']}: exit {r['exit']}")
        if r["exit"] != 0 and r["tail"]:
            print("  " + r["tail"].replace("\n", "\n  "))
    if bad:
        raise Fail(f"rerun: {len(bad)} of {len(res)} saved check(s) fail on this version; the result goes to the next check as it stands")
    return f"rerun: {len(res)} saved check(s) pass on this version" + ("; it is the verified version" if not bad else "")


def command_checks(graph: dict) -> list:
    """Every command check on a work block: (block id, index, command)."""
    out = []
    for n in graph.get("nodes", []):
        if n.get("kind") == "verify":
            continue
        for i, c in enumerate(checks_of(n), 1):
            if c.get("type") == "command" and str(c.get("how", "")).strip():
                out.append((n["id"], i, str(c["how"]).strip()))
    return out


def verify_fingerprint(run: Path, graph: dict) -> str:
    """Evidence is bound to everything that produced it: the deliverable, every saved check script (names and
    contents) and every command check definition. Adding, editing or removing any of them makes old evidence stale."""
    h = hashlib.sha256(deliverable_hash(run, graph).encode())
    for sp in check_scripts(run):
        h.update(b"\0" + sp.name.encode() + b"\0" + sp.read_bytes())
    h.update(json.dumps(command_checks(graph), sort_keys=True).encode())
    return h.hexdigest()[:20]


def current_rerun(run: Path, graph: dict, ledger: list):
    """The latest rerun whose fingerprint matches what exists now, or None."""
    v = verify_fingerprint(run, graph)
    runs = [e for e in ledger if e.get("node") == "_rerun" and e.get("vfp") == v]
    return runs[-1] if runs else None


def command_results(run: Path, graph: dict, ledger: list, node_id: str = None) -> list:
    """Command-check results from the rerun that is valid now; [] when none is."""
    cur = current_rerun(run, graph, ledger)
    if not cur:
        return []
    return [r for r in cur["results"] if r.get("node") and (node_id is None or r["node"] == node_id)]


def obligations(run: Path, graph: dict, ledger: list) -> set:
    """Every check that has ever been required stays required. The inventory is the union of what exists now
    and every script or command check any earlier rerun ran, minus what was explicitly retired."""
    seen = {r.get("script") for e in ledger if e.get("node") == "_rerun" for r in e.get("results", []) if r.get("script")}
    now = {f"command {nid}#{i}" for nid, i, _ in command_checks(graph)} | {sp.name for sp in check_scripts(run)}
    retired = {e.get("script") for e in ledger if e.get("node") == "_retire"}
    return (seen | now) - retired


def missing_obligations(run: Path, graph: dict, ledger: list) -> list:
    now = {f"command {nid}#{i}" for nid, i, _ in command_checks(graph)} | {sp.name for sp in check_scripts(run)}
    return sorted(obligations(run, graph, ledger) - now)


def rerun_current(run: Path, graph: dict, ledger: list) -> bool:
    if not obligations(run, graph, ledger):
        return True   # no check was ever required
    if missing_obligations(run, graph, ledger):
        return False  # a required check was removed: restore it or retire it explicitly
    cur = current_rerun(run, graph, ledger)
    if not cur:
        return False
    want = {f"command {nid}#{i}" for nid, i, _ in command_checks(graph)} | {sp.name for sp in check_scripts(run)}
    return want == {r.get("script") for r in cur.get("results", [])}


def rerun_text(run: Path, graph: dict, ledger: list) -> str:
    if not check_scripts(run) and not command_checks(graph):
        return "none (no saved checks)"
    cur = current_rerun(run, graph, ledger)
    if not cur:
        raise Fail("brief: the saved checks or the result changed since they last ran. Run: rerun --dir <run>")
    return "\n" + "\n".join(f"- checks/{r['script']}: exit {r['exit']}\n  " + r["tail"].replace("\n", "\n  ")
                            for r in cur["results"])


# ----- snapshots and diffs -----

def take_snap(run: Path, graph: dict, label: str) -> int:
    import shutil
    ledger = read_ledger(run)
    seq = 1 + sum(1 for e in ledger if e.get("node") == "_snap")
    base = run / SNAP_DIR / f"{seq}-{label}"
    for n in deliverable_nodes(graph):
        src = Path(abs_of(run, n["artifact"]))
        for f in text_files(src):
            rel = f.name if src.is_file() else f.relative_to(src).as_posix()
            dst = base / n["id"] / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, dst)
    append_ledger(run, {"node": "_snap", "verdict": "snap", "calls": 0, "seq": seq, "label": label,
                        "hash": deliverable_hash(run, graph), "dir": base.relative_to(run).as_posix(), "note": label})
    return seq


def snaps(ledger: list) -> list:
    return [e for e in ledger if e.get("node") == "_snap"]


def diff_file(run: Path, graph: dict, since: dict, seq: int, name: str) -> str:
    """Unified diff of the deliverable now against a snapshot. Every changed line, nothing summarised."""
    import difflib
    if since is None:
        return "none: no earlier version was checked"
    old_root = run / since["dir"]
    out, files, plus, minus = [], 0, 0, 0
    for n in deliverable_nodes(graph):
        src = Path(abs_of(run, n["artifact"]))
        now = {(f.name if src.is_file() else f.relative_to(src).as_posix()): f for f in text_files(src)}
        old_dir = old_root / n["id"]
        old = {f.relative_to(old_dir).as_posix(): f for f in text_files(old_dir)} if old_dir.is_dir() else {}
        for rel in sorted(set(now) | set(old)):
            a = read_text_or_none(old[rel]) if rel in old else ""
            b = read_text_or_none(now[rel]) if rel in now else ""
            if a is None or b is None or a == b:
                continue
            d = list(difflib.unified_diff(a.splitlines(), b.splitlines(), f"before/{rel}", f"after/{rel}", lineterm="", n=3))
            if d:
                files += 1
                plus += sum(1 for x in d if x.startswith("+") and not x.startswith("+++"))
                minus += sum(1 for x in d if x.startswith("-") and not x.startswith("---"))
                out += d + [""]
    if not out:
        return "none: no line changed since that check"
    p = write_brief_file(run, f"diff-{name}-{seq}.txt", "\n".join(out) + "\n")
    return f"{p.as_posix()} ({files} file(s), {plus} lines added, {minus} removed)"


# ----- return files -----

HEAD_RE = re.compile(r"^([A-Z][A-Z ]{2,30}):[ \t]*(.*)$", re.M)


def parse_return(path: Path) -> dict:
    t = path.read_text(encoding="utf-8-sig")
    out, marks = {}, list(HEAD_RE.finditer(t))
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(t)
        out[m.group(1).strip()] = (m.group(2) + "\n" + t[m.end():end]).strip()
    pre = t[:marks[0].start()] if marks else t
    if pre.strip():
        out["PREAMBLE"] = pre.strip()   # text before the first heading is kept, so no ruling in it is lost
    out["_text"] = t
    return out


def bullet_items(sec: str) -> list:
    if not sec or norm_text(sec).startswith("none"):
        return []
    items = []
    for ln in sec.splitlines():
        st = ln.strip()
        if st.startswith(("-", "*")):
            items.append(st[1:].strip())
        elif st and items:
            items[-1] += " " + st      # a wrapped line belongs to the bullet above it
    return items or [sec.strip()]


PARTIAL_WORDS = {"partly met": "partly met", "partially met": "partly met", "partly": "partly met",
                 "partially": "partly met", "partial": "partly met"}


def own_rulings(text: str, prefix: str, words: list) -> list:
    """Lines a checker numbers itself (scenarios, populations, requirements): [(id, ruling, rest)].
    The ids are the checker's own, so none is required by id; an empty list means the section was skipped."""
    alt = "|".join(sorted((re.escape(w) for w in words), key=len, reverse=True))
    out = []
    for m in re.finditer(rf"^\s*{prefix}(\d+)\s*[:=.]\s*(.+)$", text or "", re.M):
        body = m.group(2).strip()
        w = re.match(rf"({alt})\b\s*[:|]?\s*(.*)$", body, re.I)
        out.append((f"{prefix}{m.group(1)}", w.group(1).lower() if w else "", (w.group(2) if w else body).strip()))
    return out


def id_rulings(text: str, prefix: str, words: str) -> dict:
    return {f"{prefix}{m.group(1)}": m.group(2).lower()
            for m in re.finditer(rf"\b{prefix}(\d+)\s*[:=]\s*({words})", text or "", re.I)}


def return_file(run: Path, arg: str, ledger: list, kind: str) -> Path:
    p = Path(arg).expanduser()
    p = p if p.is_absolute() else run / p
    if not p.is_file():
        raise Fail(f"record: return file {p} not found. The agent writes its own return there; you do not")
    briefs = [e for e in ledger if e.get("node") == "_brief" and e.get("return") == p.relative_to(run).as_posix()]
    if not briefs:
        raise Fail(f"record: {p.name} is not the return file of any brief this run issued; build the brief with "
                   f"'brief' and send it unchanged")
    if briefs[-1].get("kind") not in kind.split("|"):
        raise Fail(f"record: {p.name} answers a '{briefs[-1].get('kind')}' brief, not a {kind} one")
    if any(e.get("from") == p.relative_to(run).as_posix() for e in ledger if e.get("node") != "_brief"):
        raise Fail(f"record: {p.name} was already recorded")
    bt = datetime.strptime(briefs[-1]["ts"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    if p.stat().st_mtime + 2 < bt:
        raise Fail(f"record: {p.name} is older than its brief, so it does not answer it")
    return p


def apply_coverage(run: Path, ret: dict, by: str) -> str:
    cov = load_cover(run) or {"items": []}
    items = {it["id"]: it for it in cov["items"]}
    rul = id_rulings(ret.get("COVERAGE", ""), "C", "covered|missing|wrong")
    n = 0
    for cid, val in rul.items():
        if cid in items and items[cid].get("status") != "excluded":
            items[cid]["status"], n = val, n + 1
            items[cid]["ruled_by"] = by
    added = 0
    for line in bullet_items(ret.get("NEW ITEMS", "")):
        parts = [x.strip() for x in line.split("|")]
        status = parts[-1].lower() if parts[-1].lower() in ("covered", "missing", "wrong") else "missing"
        text = parts[0]
        if text and norm_text(text) not in {norm_text(i["text"]) for i in cov["items"]}:
            cov["items"].append({"id": f"C{len(cov['items']) + 1}", "text": text, "status": status,
                                 "by": f"{by}, {parts[1] if len(parts) > 2 else 'own list'}", "ruled_by": by})
            added += 1
    save_cover(run, cov)
    return f"{n} coverage rulings, {added} new item(s)"


# ----- the brief command -----

def last_return(run: Path, ledger: list, node: str, kinds: set):
    for e in reversed([x for x in ledger if x.get("node") == "_brief" and x.get("for") == node and x.get("kind") in kinds]):
        p = run / e["return"]
        if p.is_file():
            return parse_return(p)
    return None


def retry_text(run: Path, ledger: list, node_id: str) -> str:
    mine = [x for x in ledger if x.get("node") == node_id and x.get("verdict") not in NOISE and not x.get("preflight")]
    if not mine or mine[-1].get("verdict") != "fail":
        return ""
    src = mine[-1].get("from")
    if src and (run / src).is_file():
        r = parse_return(run / src)
        errs = bullet_items(r.get("KNOWN ERRORS", ""))
        body = ("\n".join("- " + x for x in errs) + "\n" if errs else "") + "Most useful change: " + r.get("FIX", "none given")
    else:
        body = mine[-1].get("note", "")
    return ("\nYour last version failed its check. The checker's words, verbatim:\n" + body +
            "\nChange the work to fix that. Where the note states a fact, open the source and confirm it before you "
            "use it. If you think the note is wrong, fix what you can and say so under LEAST SURE.\n")


def least_sure(run: Path, ledger: list, node_id: str) -> str:
    r = last_return(run, ledger, node_id, WORKER_KINDS)
    return (r or {}).get("LEAST SURE", "nothing stated") or "nothing stated"


def fill(tpl: str, vals: dict) -> str:
    for k, v in vals.items():
        tpl = tpl.replace("{{" + k + "}}", v)
    left = re.findall(r"\{\{[A-Z_]+\}\}", tpl)
    if left:
        raise Fail(f"brief: template fields left unfilled: {', '.join(sorted(set(left)))}")
    return tpl


def final_findings(run: Path, ledger: list, verify_id: str) -> list:
    """Everything still open in the findings registry, most severe first. Built from the registry, so a kind of
    finding cannot be left out of the repair by a list that forgot it."""
    reg = load_findings(run)
    if not reg["items"]:
        raise Fail("brief: the findings registry is empty; record the final check with --from first")
    order = {s_: i for i, s_ in enumerate(SEVERITIES)}
    items = sorted(open_findings(reg), key=lambda it: (order[it["severity"]], int(it["id"][1:])))
    return [{"f": it["id"], "text": f"[{it['severity']}; {it['category']}] {it['text']}"
             + (f" (consequence: {it['consequence']})" if it.get("consequence") else ""), "cid": it.get("cid"),
             "test": it.get("test")} for it in items]

def cmd_brief(run: Path, args) -> str:
    card, graph = load_card(run), load_graph(run)
    integrity_scan(run, graph)
    lim = limits_of(card, graph)
    ledger = read_ledger(run)
    if changed_since_seal(run, ledger):
        raise Fail(drift_message(changed_since_seal(run, ledger)))
    nodes = by_id(graph)
    st = all_states(run, graph, ledger, lim)
    seq = brief_seq(ledger)
    givens, dropped = givens_for_brief(run, card, ledger)
    inputs = sorted(p.as_posix() for p in (run / "inputs").rglob("*") if p.is_file()) if (run / "inputs").is_dir() else []
    req = (run / "request.md").as_posix()
    verify = get_verify(graph)
    deliv = deliverable_nodes(graph)
    results = ", ".join(abs_of(run, n["artifact"]) for n in deliv) or "none"
    what = args.what
    entry = {"node": "_brief", "verdict": "briefed", "calls": 0, "kind": None, "for": None, "hash": None}
    base = {"REQUEST": req, "GIVENS": givens, "RUN": run.as_posix(), "INPUTS": ", ".join(inputs) or "none",
            "SIZE": card_line(card, "Reader and size")}

    if what == "worker":
        n = nodes.get(args.node or "")
        if not n or n["kind"] not in ("task", "improve"):
            raise Fail("brief: --for worker needs --node <a task or improve block>")
        if st[n["id"]]["state"] in SATISFIED | DEAD:
            raise Fail(f"brief: '{n['id']}' is {st[n['id']]['state']}; nothing to brief")
        waiting = [d for d in n.get("needs", []) if st[d]["state"] not in SATISFIED]
        if waiting:
            raise Fail(f"brief: '{n['id']}' cannot run yet; these come first: {', '.join(waiting)}")
        others = [x for x in graph["nodes"] if x["kind"] in ("task", "improve") and x["id"] != n["id"]]
        kind = ("improve" if n["kind"] == "improve" else
                "assembler" if n.get("deliverable") and n.get("needs") else
                "whole" if n.get("deliverable") and not others else "part")
        ret = f"{RETURN_DIR}/{n['id']}-{kind}-{seq}.md"
        notes = pending_notes(ledger, n["id"])
        user_notes = ("Added by the user during the run, in their words:\n" + "\n".join("- " + x for x in notes) + "\n") if notes else ""
        cover_spec = ("15 to 25 things a complete answer to this request must contain or do, concrete enough that a "
                      "stranger could look at any finished result and say covered, wrong or missing."
                      if kind == "whole" else
                      "what a complete answer needs that the list so far does not hold." if kind == "assembler" else
                      "5 to 10 things a complete answer needs from your part; then, each starting \"- [not mine] \", "
                      "anything the request needs that you came across and that is outside your part. Say so even if "
                      "you think someone else has it.")
        tail = fill(tpl_text("_worker_tail"), {"RUN": run.as_posix(), "NODE": n["id"], "COVER_SPEC": cover_spec,
                                               "RETURN": (run / ret).as_posix(),
                                               "EXTRA_RETURN": "NEEDS PART: none | <what is missing and why it needs its own worker>\n" if kind == "assembler" else ""})
        weak = [f"{d}: {st[d]['note']}" for d in n.get("needs", []) if st[d]["state"] == "kept"]
        vals = dict(base, ARTIFACT=abs_of(run, n["artifact"]), ROLE=n.get("role", "specialist"), JOB=n["job"],
                    CHECK="; ".join(c.get("how", "") for c in checks_of(n)) or "its check",
                    READ=", ".join(abs_of(run, nodes[d]["artifact"]) for d in n.get("needs", []) if nodes[d].get("artifact")) or "the request",
                    USER_NOTES=user_notes, RETRY=retry_text(run, ledger, n["id"]), TAIL=tail,
                    WEAK_INPUTS=("Inputs kept after failing their check, in the checker's words:\n" + "\n".join("- " + w for w in weak) + "\n") if weak else "",
                    PARTS="\n" + "\n".join(f"- {abs_of(run, nodes[d]['artifact'])}: {nodes[d]['job']}" for d in n.get("needs", []) if nodes[d].get("artifact")),
                    WEAK="\n" + "\n".join("- " + w for w in weak) if weak else "none",
                    COVERLIST=coverlist_file(run, seq), GOAL=card["goal"],
                    LAST=(run / "last_score.txt").as_posix())
        writes = [abs_of(run, n["artifact"])] + [(run / d / f"{n['id']}.md").as_posix() for d in ("covers", "cites", "rests")] + [(run / ret).as_posix()]
        body = contract(kind, writes) + fill(tpl_text(kind), vals)
        entry.update({"kind": kind, "for": n["id"]})

    elif what == "check":
        n = nodes.get(args.node or "")
        if not n or n["kind"] != "task" or not any(c.get("type") == "reviewer" for c in checks_of(n)):
            raise Fail("brief: --for check needs --node <a task block with a reviewer check>")
        if fingerprint(run, n.get("artifact")) is None:
            raise Fail(f"brief: '{n['id']}' has written nothing yet")
        mine = [x for x in ledger if x.get("node") == n["id"] and x.get("verdict") in ("pass", "fail") and x.get("from")]
        if mine and mine[-1].get("hash") == fingerprint(run, n.get("artifact")):
            raise Fail(f"brief: a reviewer already ruled on this exact version of '{n['id']}'")
        if any(x.get("node") == n["id"] and x.get("from") and x.get("verdict") != "redo" for x in ledger):
            raise Fail(f"brief: '{n['id']}' already had its reviewer. A retry is confirmed by a command or handed on to "
                       f"the final check (record --verdict pass --deferred)")
        lacking = [d for d in ("covers", "cites", "rests") if not (run / d / f"{n['id']}.md").is_file()]
        if lacking:
            print(f"WORKER FILES MISSING {n['id']}: {', '.join(lacking)}/{n['id']}.md. The checker is told; the final check "
                  f"rules on what the result rests on without them")
        new = ingest_new_covers(run)
        if cites_needed(run, graph) and n.get("deliverable") and not cites_current(run, graph, read_ledger(run)):
            raise Fail("brief: the result has links; run 'cites --dir <run> --fetch' on this version first")
        how = " ".join(c.get("how", "") for c in checks_of(n) if c.get("type") == "reviewer")
        kind = "use" if how.lower().startswith("use it") else "review"
        if n.get("deliverable"):
            take_snap(run, graph, f"{kind}-{n['id']}")
        ret = f"{RETURN_DIR}/{n['id']}-{kind}-{seq}.md"
        copy = make_scratch(run, graph, f"{n['id']}-{kind}-{seq}", [n])[n["id"]]
        ditems = danger_sites(run, graph) if n.get("deliverable") and kind == "use" else []
        cov = load_cover(run) or {"items": []}
        writes = [str(Path(copy).parent.as_posix()) + " (your scratch copy)", (run / ret).as_posix()]
        if kind == "use":
            writes.insert(1, (run / CHECKS_DIR / "use_cases.py").as_posix())
        body = contract(kind, writes) + fill(tpl_text(kind), dict(base, ARTIFACT=copy, CHECK=how,
                                         CITES=cites_table(run, seq), LEAST_SURE=least_sure(run, ledger, n["id"]),
                                         COVERLIST=coverlist_file(run, seq), RETURN=(run / ret).as_posix(),
                                         ORIGINAL=abs_of(run, n["artifact"]), DANGER=danger_list_file(run, seq, ditems, "use")))
        entry.update({"kind": kind, "for": n["id"], "artifact_hash": fingerprint(run, n.get("artifact")),
                      "scratch": copy, "danger": ditems, "deliv_hash": deliverable_hash(run, graph),
                      "expect": {"C": [it["id"] for it in cov["items"]], "D": [d["id"] for d in ditems]}})
        if new:
            print("COVER numbered: " + "; ".join(new))

    elif what == "final":
        work = [x for x in graph["nodes"] if x["kind"] != "verify"]
        if any(st[x["id"]]["state"] not in SATISFIED for x in work):
            raise Fail("brief: the final check comes after every block is settled; run next")
        if st[verify["id"]]["state"] == "verified" or any(e.get("node") == verify["id"] and e.get("parsed") for e in ledger):
            raise Fail("brief: there is one final check per run, and it is on record")
        if promises_of(run, card, ledger) and not adversary_done(ledger):
            raise Fail("brief: the card makes promises; the adversary runs before the final check (brief --for adversary)")
        new = ingest_new_covers(run)
        if cites_needed(run, graph) and not cites_current(run, graph, read_ledger(run)):
            raise Fail("brief: run 'cites --dir <run> --fetch' on this version first")
        rerun = rerun_text(run, graph, read_ledger(run))
        led = read_ledger(run)
        first = snaps(led)[0] if snaps(led) else None
        diff = diff_file(run, graph, first, seq, "final")
        ditems = danger_sites(run, graph, first)
        take_snap(run, graph, "final")
        copies = make_scratch(run, graph, f"final-{seq}", deliv)
        carried = [e.get("note", "") for e in led if e.get("verdict") == "kept" or e.get("deferred")]
        tests = "\n".join(f"{t['n']}. {t['text']}" for t in card["tests"])
        ret = f"{RETURN_DIR}/final-{seq}.md"
        rests = rests_table(run, seq)
        n_rests = len((Path(rests).read_text(encoding="utf-8").splitlines())) if rests != "none" else 0
        cj = json.loads((run / "cites.json").read_text(encoding="utf-8-sig")).get("rows", []) if (run / "cites.json").is_file() else []
        cov = load_cover(run) or {"items": []}
        body = contract("final", [", ".join(copies.values()) + " (your scratch copies)",
                                  (run / CHECKS_DIR / "final_checks.py").as_posix(), (run / ret).as_posix()]) + fill(
            tpl_text("final"), dict(base, RESULTS=", ".join(copies.values()) or "none", ORIGINAL=results, RERUN=rerun,
                                    DIFF=diff, TESTS=tests, DANGER=danger_list_file(run, seq, ditems, "final"),
                                    CARRIED=("\n" + "\n".join(f"H{i}. {c}" for i, c in enumerate(carried, 1))) if carried else "none",
                                    CITES=cites_table(run, seq), RESTS=rests,
                                    COVERLIST=coverlist_file(run, seq), RETURN=(run / ret).as_posix()))
        rest_lines = [ln.split(": ", 1)[1] for ln in Path(rests).read_text(encoding="utf-8").splitlines()] if rests != "none" else []
        entry.update({"kind": "final", "for": verify["id"], "danger": ditems, "carried": carried, "rests": rest_lines,
                      "deliv_hash": deliverable_hash(run, graph),
                      "expect": {"C": [it["id"] for it in cov["items"]], "K": [r["id"] for r in cj],
                                 "R": [f"R{i}" for i in range(1, n_rests + 1)], "D": [d["id"] for d in ditems],
                                 "H": [f"H{i}" for i in range(1, len(carried) + 1)], "T": [t["n"] for t in card["tests"]]}})
        if new:
            print("COVER numbered: " + "; ".join(new))

    elif what == "fix":
        rounds = [e for e in ledger if e.get("corrected") and e.get("open") is not None]
        if rounds:
            ok, why_not, _crit = second_repair_allowed(run, graph, card, ledger)
            if not ok:
                raise Fail("brief: " + why_not)
        findings = final_findings(run, ledger, verify["id"])
        if not findings:
            raise Fail("brief: the final check found nothing to fix")
        ret = f"{RETURN_DIR}/fix-{seq}.md"
        body = contract("fix", [results, (run / "cites" / "fix.md").as_posix(), (run / ret).as_posix()]) + fill(
            tpl_text("fix"), dict(base, RESULTS=results, RETURN=(run / ret).as_posix(),
                                  FINDINGS="\n".join(f"{f['f']}. {f['text']}" for f in findings)))
        entry.update({"kind": "fix", "for": deliv[0]["id"] if deliv else None, "findings": findings,
                      "round": len(rounds) + 1, "deliv_hash": deliverable_hash(run, graph),
                      "expect": {"X": [f["f"] for f in findings]}})

    elif what == "fixcheck":
        fx = [e for e in ledger if e.get("corrected") and e.get("open") is not None]
        if not fx:
            raise Fail("brief: the fix check comes after the fix call is recorded")
        if len([e for e in ledger if e.get("fixcheck")]) >= len(fx):
            raise Fail("brief: the fix was already checked")
        if cites_needed(run, graph) and not cites_current(run, graph, ledger):
            raise Fail("brief: run 'cites --dir <run> --fetch' on the fixed version first")
        rerun = rerun_text(run, graph, ledger)
        fixed = [{"f": it["id"], "text": f"[{it['severity']}] {it['text']}", "line": it.get("claimed_line", ""),
                  "quote_missing": it.get("quote_missing")} for it in load_findings(run)["items"] if it["state"] == "fix claimed"]
        label = "final" if len(fx) == 1 else "fixcheck"
        before = [s for s in snaps(ledger) if s.get("label") == label]
        diff = diff_file(run, graph, before[-1] if before else None, seq, "fix")
        ditems = danger_sites(run, graph, before[-1] if before else None, only_changed=True)
        take_snap(run, graph, "fixcheck")
        copies = make_scratch(run, graph, f"fixcheck-{seq}", deliv)
        open_tests = {it.get("test") for it in load_findings(run)["items"] if it.get("test") and it["state"] not in ("verified", "waived")}
        tests = [t for t in card["tests"] if t["n"] in open_tests]
        ret = f"{RETURN_DIR}/fixcheck-{seq}.md"
        items = "\n".join(f"{f['f']}. {f['text']} | said to be fixed by: {f.get('line', '')}"
                          + (" | the quoted line was NOT found in the work: check it first" if f.get("quote_missing") else "")
                          for f in fixed) or "none"
        body = contract("fixcheck", [", ".join(copies.values()) + " (your scratch copies)", (run / ret).as_posix()]) + fill(
            tpl_text("fixcheck"), dict(base, RESULTS=", ".join(copies.values()) or "none", RERUN=rerun, DIFF=diff,
                                       DANGER=danger_list_file(run, seq, ditems, "fix"),
                                       CITES=cites_table(run, seq, only_file="fix"), ITEMS=items,
                                       TESTS=("\n" + "\n".join(f"{t['n']}. {t['text']}" for t in tests)) if tests else "none",
                                       RETURN=(run / ret).as_posix()))
        entry.update({"kind": "fixcheck", "for": deliv[0]["id"] if deliv else None, "items": [f["f"] for f in fixed],
                      "danger": ditems, "deliv_hash": deliverable_hash(run, graph),
                      "expect": {"X": [f["f"] for f in fixed], "D": [d["id"] for d in ditems],
                                 "T": [t["n"] for t in tests]}})

    elif what == "adversary":
        proms = promises_of(run, card, ledger)
        if not proms:
            raise Fail("brief: the card has no Promises quoting the request, so there is nothing for an adversary to break")
        work = [x for x in graph["nodes"] if x["kind"] != "verify"]
        if any(st[x["id"]]["state"] not in SATISFIED for x in work):
            raise Fail("brief: the adversary comes after every block is settled; run next")
        if adversary_done(ledger):
            raise Fail("brief: the adversary has run; its invariants.py is rerun on every later version")
        copies = make_scratch(run, graph, f"adversary-{seq}", deliv)
        ret = f"{RETURN_DIR}/adversary-{seq}.md"
        body = contract("adversary", [", ".join(copies.values()) + " (your scratch copy)",
                                      (run / CHECKS_DIR / "invariants.py").as_posix(), (run / ret).as_posix()]) + fill(
            tpl_text("adversary"), dict(base, PROMISES="\n".join("- " + x for x in proms),
                                        ARTIFACT=", ".join(copies.values()), RETURN=(run / ret).as_posix()))
        entry.update({"kind": "adversary", "for": deliv[0]["id"] if deliv else None})

    elif what == "impossible":
        n = nodes.get(args.node or "")
        r = last_return(run, ledger, args.node or "", WORKER_KINDS)
        claim = (r or {}).get("IMPOSSIBLE", "")
        if not n or not claim or norm_text(claim).startswith("no"):
            raise Fail("brief: --for impossible needs --node <block> whose worker's return says IMPOSSIBLE: <reason>")
        ret = f"{RETURN_DIR}/{n['id']}-impossible-{seq}.md"
        body = contract("impossible", [(run / ret).as_posix()]) + fill(tpl_text("impossible"), dict(base, JOB=n["job"], CHECK="; ".join(c.get("how", "") for c in checks_of(n)),
                                                 IMPOSSIBLE=claim, RETURN=(run / ret).as_posix()))
        entry.update({"kind": "impossible", "for": n["id"]})

    elif what == "audit":
        n = nodes.get(args.node or "")
        if not n or not n.get("audit"):
            raise Fail("brief: --for audit needs --node <a block with \"audit\": true>")
        prior = [s for s in snaps(ledger) if s.get("label", "").endswith(n["id"])]
        ret = f"{RETURN_DIR}/{n['id']}-audit-{seq}.md"
        body = contract("audit", [(run / ret).as_posix()]) + fill(tpl_text("audit"), dict(base, ARTIFACT=abs_of(run, n["artifact"]),
                                            CHECK="; ".join(c.get("how", "") for c in checks_of(n)),
                                            DIFF=diff_file(run, graph, prior[-1] if prior else None, seq, "audit"),
                                            RETURN=(run / ret).as_posix()))
        entry.update({"kind": "audit", "for": n["id"]})
    else:
        raise Fail("brief: --for must be worker, check, adversary, final, fix, fixcheck, impossible or audit")

    p = write_brief_file(run, f"{entry['for']}-{entry['kind']}-{seq}.md", body)
    entry.update({"file": p.relative_to(run).as_posix(), "return": ret,
                  "brief_hash": hashlib.sha256(p.read_bytes()).hexdigest()[:16]})
    append_ledger(run, entry)
    warn = (f" Left out of the brief because no quote in them is the user's own words: {len(dropped)} card line(s)."
            if dropped else "")
    return (f"brief: wrote {p.as_posix()} ({entry['kind']}). Send it to a fresh agent exactly as written; it writes "
            f"{(run / ret).as_posix()}.{warn}")


def brief_untouched(run: Path, ledger: list, node_id: str) -> bool:
    last_rec = max([i for i, e in enumerate(ledger) if e.get("node") == node_id and e.get("verdict") not in ("started",)],
                   default=-1)
    for e in reversed(ledger[last_rec + 1:]):
        if e.get("node") == "_brief" and e.get("for") == node_id and e.get("kind") in WORKER_KINDS:
            p = run / e["file"]
            return p.is_file() and hashlib.sha256(p.read_bytes()).hexdigest()[:16] == e.get("brief_hash")
    return False


def record_from_return(run: Path, args, graph: dict, node: dict, ledger: list) -> str:
    """record --from: the checker's own return file decides the verdict, the rulings and the counts."""
    rel_kind = {"task": "use|review", "verify": "final"}.get(node["kind"], "")
    if args.verdict == "adversary":
        rel_kind = "adversary"
    elif args.verdict == "corrected":
        rel_kind = "fix"
    elif args.verdict == "fixcheck":
        rel_kind = "fixcheck"
    elif args.verdict == "impossible":
        rel_kind = "impossible"
    if not rel_kind:
        raise Fail(f"record: --from is for a checker's return, and '{node['id']}' has no checker of that kind")
    p = return_file(run, args.from_file, ledger, rel_kind)
    rel = p.relative_to(run).as_posix()
    r = parse_return(p)
    brief = [e for e in ledger if e.get("node") == "_brief" and e.get("return") == rel][-1]
    return r, rel, brief


def prepare_from_return(run: Path, args, graph: dict, node: dict, ledger: list) -> dict:
    """Read an agent's return and set the verdict, counts and rulings from it. One validator for every kind of
    ruling: each expected id exactly once, an allowed word, evidence, and the version the agent was handed. Every
    finding goes into the registry under a permanent id."""
    r, rel, brief = record_from_return(run, args, graph, node, ledger)
    extras = {"from": rel}
    kind = brief.get("kind")
    exp = brief.get("expect") or {}
    problems: list = []
    if brief.get("for") not in (node["id"], None) and kind not in ("fix", "fixcheck", "adversary"):
        raise Fail(f"record: {rel} answers a brief for '{brief.get('for')}', not '{node['id']}'")
    blk = blocked_line(r)
    if blk:
        # A BLOCKED line voids the return only when the agent could not do its job: a return that still holds every
        # ruling it owes is read, and what blocked part of it is kept as a note. A complete
        # final check that reports "Windows not available" as BLOCKED still counts.
        probe: list = []
        for sec, pre, words in (("COVERAGE", "C", ["covered", "missing", "wrong"]), ("DANGEROUS CODE", "D", ["safe", "unsafe", "cannot settle"]),
                                ("DANGEROUS CHANGES", "D", ["safe", "unsafe", "cannot settle"]), ("CITES", "K", ["does not support", "not on page", "supports"])):
            ids = [x[1:] for x in exp.get(pre, [])]
            if ids and sec in r:
                validate(probe, sec, r.get(sec, ""), pre, words, ids, evidence=False)
        has_core = any(k in r for k in ("VERDICT", "REQUEST FIT", "RESULTS")) or kind in ("fix", "fixcheck")
        if probe or not has_core:
            append_ledger(run, {"node": node["id"], "verdict": "redo", "calls": 1, "hash": None, "from": rel,
                                "blocked": blk, "note": "BLOCKED: " + blk})
            raise Fail(f"record: the agent stopped and reported BLOCKED: {blk}. That is a correct report, logged with its "
                       f"call. If the run can remove the obstacle without anyone leaving their role, build the brief again; "
                       f"otherwise go on with what exists and name it in the report")
        extras["blocked_part"] = blk
    if kind != "fix" and brief.get("deliv_hash") and brief["deliv_hash"] != deliverable_hash(run, graph):
        raise Fail("record: the result changed after this brief was built, so the ruling is not on what exists. Set it "
                   "aside with --verdict redo and check the current version")
    if kind in ("use", "review", "audit") and len(r.get("CHECKED", "").strip()) < MIN_EVIDENCE:
        problems.append("CHECKED is empty or too short to show what was done")
    reg = load_findings(run)

    if kind in ("use", "review"):
        if brief.get("artifact_hash") and brief["artifact_hash"] != fingerprint(run, node.get("artifact")):
            raise Fail("record: the work changed while it was being checked. Set it aside with --verdict redo")
        v = norm_text(r.get("VERDICT", ""))
        if not v.startswith(("pass", "fail")):
            problems.append("VERDICT is not pass or fail")
        validate(problems, "COVERAGE", r.get("COVERAGE", ""), "C", ["covered", "missing", "wrong"],
                 [x[1:] for x in exp.get("C", [])], evidence=False)
        dg = validate(problems, "DANGEROUS CODE", r.get("DANGEROUS CODE", ""), "D", ["safe", "unsafe", "cannot settle"],
                      [x[1:] for x in exp.get("D", [])])
        scen = own_rulings(r.get("SCENARIOS", ""), "S", ["met", "failed"]) if kind == "use" else []
        if kind == "use" and not scen:
            problems.append("SCENARIOS lists none")
        if any(not w for _, w, _ in scen):
            problems.append("SCENARIOS has a line that is not met or failed: " + ", ".join(k for k, w, _ in scen if not w))
        if problems:
            reject(problems, rel)
        dmap = {d["id"]: d for d in brief.get("danger", [])}
        for k, w, rest in scen:
            if w == "failed":
                add_finding(reg, f"use check ({rel})", "failed scenario", f"scenario {k}: {rest}", "major",
                            "a use the request describes does not work", "confirmed")
        errs = bullet_items(r.get("KNOWN ERRORS", "")) + [f"scenario {k} failed: {rest}" for k, w, rest in scen if w == "failed"] + [
            f"dangerous code {k} ({dmap.get(k, {}).get('where', '')}) {v_['ruling']}: {v_['evidence']}"
            for k, v_ in dg.items() if v_["ruling"] != "safe"]
        for k, v_ in dg.items():
            if v_["ruling"] != "safe":
                d = dmap.get(k, {})
                add_finding(reg, f"{kind} check ({rel})", "unsafe call" if v_["ruling"] == "unsafe" else "unsettled dangerous call",
                            f"{d.get('where', '')} `{d.get('call', '')}`: {v_['evidence']}", "critical", "can destroy data",
                            "confirmed" if v_["ruling"] == "unsafe" else "reasoned", site=site_key(d))
        out_of_scope_items(run, reg, r, f"{kind} check ({rel})")
        separate_items(run, reg, r, f"{kind} check ({rel})")
        save_findings(run, reg)
        args.verdict = "pass" if v.startswith("pass") and not errs else "fail"
        args.errors = "none" if not errs else "; ".join(errs)
        args.note = ("Known errors: " + "; ".join(errs) + ". " if errs else "") + "Fix: " + r.get("FIX", "none")
        extras["coverage"] = apply_coverage(run, r, f"{kind} check on {node['id']}")

    elif kind == "final":
        fit = norm_text(r.get("REQUEST FIT", "")).split(" ")[0] if r.get("REQUEST FIT") else ""
        if fit not in ("yes", "partly", "no"):
            problems.append("REQUEST FIT is not yes, partly or no")
        tg = validate(problems, "TESTS", r.get("TESTS", ""), "T", ["pass", "partial", "fail"], exp.get("T", []))
        kg = validate(problems, "CITES", r.get("CITES", ""), "K", ["does not support", "not on page", "supports"],
                      [x[1:] for x in exp.get("K", [])])
        rg = validate(problems, "RESTS ON", r.get("RESTS ON", ""), "R", ["right", "wrong", "cannot settle"],
                      [x[1:] for x in exp.get("R", [])])
        dg = validate(problems, "DANGEROUS CHANGES", r.get("DANGEROUS CHANGES", ""), "D",
                      ["safe", "unsafe", "cannot settle"], [x[1:] for x in exp.get("D", [])])
        hg = validate(problems, "CARRIED", r.get("CARRIED", ""), "H", ["fixed", "not fixed"],
                      [x[1:] for x in exp.get("H", [])])
        validate(problems, "COVERAGE", r.get("COVERAGE", ""), "C", ["covered", "missing", "wrong"],
                 [x[1:] for x in exp.get("C", [])], evidence=False)
        for need in ("OTHER RISKS", "FALSE STATEMENTS", "MISSING REQUIRED"):
            if need not in r:
                problems.append(f"{need} line is missing (write 'none' if there is none)")
        false = sev_bullets(problems, "FALSE STATEMENTS", r.get("FALSE STATEMENTS", ""))
        missing = sev_bullets(problems, "MISSING REQUIRED", r.get("MISSING REQUIRED", ""))
        other = sev_bullets(problems, "OTHER RISKS", r.get("OTHER RISKS", ""))
        mism = bullet_items(r.get("MISMATCHES", ""))
        reqs = [(k, PARTIAL_WORDS.get(w, w), rest) for k, w, rest in
                own_rulings(r.get("REQUIREMENTS", ""), "Q", ["met", "not met", "cannot settle"] + list(PARTIAL_WORDS))]
        if not reqs:
            problems.append("REQUIREMENTS lists none")
        if problems:
            reject(problems, rel)
        src = f"final check ({rel})"
        unmet = [(k, w, rest) for k, w, rest in reqs if w != "met"]
        if unmet and fit == "yes":
            fit = "partly"   # a request that fits while one of its own requirements is not met is a contradiction: keep it open
        for k, w, rest in unmet:
            text, f = parse_sev(rest)
            sev = (f or {}).get("severity", "major")
            if not w:   # a word nobody defined: keep the ruling, unresolved, for reconciliation
                add_finding(reg, src, "unclassified ruling", f"{k}: {rest}", sev, "the ruling word is not one of the defined ones",
                            state="open", status="disputed")
                continue
            cat = {"not met": "unmet requirement", "partly met": "partly met requirement"}.get(w, "unsettled requirement")
            add_finding(reg, src, cat, f"{k}: {text}", sev, (f or {}).get("consequence", ""), (f or {}).get("repro", "reasoned"),
                        state="open" if w in ("not met", "partly met") or sev == "critical" else "for user",
                        authority="explicit" if quoted_in_request(run, text) else "necessary",
                        status="unverified" if w == "cannot settle" else "violated")
        confirmed = len(re.findall(r"repro\s*:\s*confirmed", r.get("_text", ""), re.I))
        if confirmed and not (run / CHECKS_DIR / "final_checks.py").is_file():
            # a reproduction that is not saved cannot be rerun on the next version, so it is not yet evidence
            add_finding(reg, src, "reproduction not saved", f"{confirmed} reproduction(s) marked confirmed, but "
                        "checks/final_checks.py was not written", "major", "a later version cannot be checked against them",
                        state="open", status="unverified")
        for x in bullet_items(r.get("METHOD CONFLICTS", "")):
            if x and not norm_text(x).startswith("none"):
                add_finding(reg, src, "method conflict", x, "major", "following the requested method defeats the requested outcome",
                            state="for user", status="disputed")
        out_of_scope_items(run, reg, r, src)
        separate_items(run, reg, r, src)
        for x in mism:
            add_finding(reg, src, "request mismatch", x, "major")
        kept_false = []
        for t, f in false:
            fi = add_finding(reg, src, "false statement", t, f["severity"], f["consequence"], f["repro"])
            if fi.get("category") not in SEPARATE_CATS:
                kept_false.append((t, f))
        false = kept_false   # a statement about what may change later is a limitation, not a false statement
        for t, f in missing:
            add_finding(reg, src, "missing", t, f["severity"], f["consequence"], f["repro"])
        for t, f in other:
            add_finding(reg, src, "other risk", t, f["severity"], f["consequence"], f["repro"])
        for k, v_ in tg.items():
            if v_["ruling"] != "pass":
                add_finding(reg, src, "done test", f"Done test {k[1:]} is {v_['ruling']}: {v_['evidence']}", "major",
                            test=int(k[1:]))
        cites = json.loads((run / "cites.json").read_text(encoding="utf-8-sig")).get("rows", []) if (run / "cites.json").is_file() else []
        for c in cites:
            g = kg.get(c["id"])
            if g and g["ruling"] != "supports":
                add_finding(reg, src, "unsupported claim",
                            f"Link {c['id']} ({c['url']}): \"{c['claim']}\" {g['ruling']}: {g['evidence']}", "major")
        rmap = {f"R{i}": t for i, t in enumerate(brief.get("rests", []), 1)}
        for k, v_ in rg.items():
            text, f = parse_sev(v_["evidence"])
            sev = (f or {}).get("severity", "major")
            if v_["ruling"] == "wrong":
                add_finding(reg, src, "wrong claim", f"{rmap.get(k, k)}: {text}", sev, (f or {}).get("consequence", ""), "confirmed")
            elif v_["ruling"] == "cannot settle":
                add_finding(reg, src, "unsettled claim", f"{rmap.get(k, k)}: {text}", sev, (f or {}).get("consequence", ""),
                            state="open" if sev == "critical" else "for user")
        dmap = {d["id"]: d for d in brief.get("danger", [])}
        prior = {}
        for it in reg["items"]:
            if it.get("site") and it["state"] not in CLOSED:
                prior.setdefault(it["site"], []).append(it)
        for k, v_ in dg.items():
            d = dmap.get(k, {})
            where = f"{d.get('where', '')} `{d.get('call', '')}`"
            earlier = prior.get(site_key(d), [])
            if v_["ruling"] == "safe":
                for it in earlier:
                    set_state(it, "verified", src, v_["evidence"])
            elif earlier:
                for it in earlier:
                    it["history"].append(f"still {v_['ruling']} per {src}: {v_['evidence'][:120]}")
            elif v_["ruling"] == "unsafe":
                add_finding(reg, src, "unsafe call", f"{where}: {v_['evidence']}", "critical", "can destroy data",
                            "confirmed", site=site_key(d))
            else:
                add_finding(reg, src, "unsettled dangerous call", f"{where}: {v_['evidence']}", "critical",
                            "can destroy data", "reasoned", site=site_key(d))
        hmap = {f"H{i}": t for i, t in enumerate(brief.get("carried", []), 1)}
        for k, v_ in hg.items():
            if v_["ruling"] != "fixed":
                add_finding(reg, src, "carried fault", f"{hmap.get(k, k)}: {v_['evidence']}", "major")
        extras["coverage"] = apply_coverage(run, r, "final check")
        cov = load_cover(run) or {"items": []}
        for it in cov["items"]:
            if it.get("status") in ("missing", "wrong"):
                add_finding(reg, src, "coverage", f"{it['id']} {it['status']}: {it['text']}", "major", cid=it["id"])
        save_findings(run, reg)
        opened = open_findings(reg)
        args.fit = fit
        args.false = len(false) + sum(1 for it in opened if it["category"] in ("unsupported claim", "wrong claim", "unsafe call"))
        args.missing = len(missing)
        clean = fit == "yes" and not opened
        args.verdict = "pass" if clean else ("fail" if fit == "no" or any(v_["ruling"] == "fail" for v_ in tg.values()) else "partial")
        sev_count = {s_: sum(1 for it in opened if it["severity"] == s_) for s_ in SEVERITIES}
        args.note = f"fit {fit}; {len(opened)} open finding(s): " + ", ".join(f"{v_} {k}" for k, v_ in sev_count.items() if v_)
        extras["parsed"] = {"fit": fit, "mismatches": mism,
                            "tests": {k[1:]: {"result": v_["ruling"], "evidence": v_["evidence"]} for k, v_ in tg.items()},
                            "user_checks": bullet_items(r.get("USER CHECKS", ""))}

    elif kind == "fix":
        ids = exp.get("X", [])
        fg = validate(problems, "findings", r["_text"], "X", ["not fixed", "fixed"], [x[1:] for x in ids])
        if problems:
            reject(problems, rel)
        items = {it["id"]: it for it in reg["items"]}
        open_n = 0
        for k, g in fg.items():
            it = items[k]
            if g["ruling"] == "fixed":
                quote_ok = found_in_result(run, graph, g["evidence"])
                set_state(it, "fix claimed", f"fix ({rel})", g["evidence"])
                it["claimed_line"], it["quote_missing"] = g["evidence"], not quote_ok
            else:
                set_state(it, "unresolved", f"fix ({rel})", g["evidence"])
                open_n += 1
        save_findings(run, reg)
        args.open = open_n
        nq = sum(1 for k in fg if items[k].get("quote_missing") and items[k]["state"] == "fix claimed")
        args.note = (f"{len(fg) - open_n} of {len(fg)} findings said fixed"
                     + (f"; {nq} quote no line in the work and go to the fix check flagged" if nq else ""))
        extras.update({"findings": [{"f": k, "ruling": g["ruling"]} for k, g in fg.items()], "round": brief.get("round", 1)})

    elif kind == "fixcheck":
        ids = exp.get("X", [])
        xg = validate(problems, "items", r["_text"], "X", ["fixed but wrong", "partly fixed", "not fixed", "fixed"],
                      [x[1:] for x in ids])
        dg = validate(problems, "DANGEROUS CHANGES", r.get("DANGEROUS CHANGES", ""), "D",
                      ["safe", "unsafe", "cannot settle"], [x[1:] for x in exp.get("D", [])])
        tg = validate(problems, "TESTS", r.get("TESTS", ""), "T", ["pass", "partial", "fail"], exp.get("T", []))
        fit = norm_text(r.get("REQUEST FIT", "")).split(" ")[0] if r.get("REQUEST FIT") else ""
        if fit not in ("yes", "partly", "no"):
            problems.append("REQUEST FIT is not yes, partly or no (it is ruled again after every fix)")
        if "NEWLY BROKEN" not in r:
            problems.append("NEWLY BROKEN line is missing (write 'none' if there is none)")
        broken = sev_bullets(problems, "NEWLY BROKEN", r.get("NEWLY BROKEN", ""))
        if problems:
            reject(problems, rel)
        src = f"fix check ({rel})"
        items = {it["id"]: it for it in reg["items"]}
        bad = []
        for k, g in xg.items():
            # the verdict and what is left are separate fields. REMAINING decides; wording never closes a finding.
            ev, remaining = split_remaining(g["evidence"])
            if g["ruling"] == "fixed" and remaining is None:
                set_state(items[k], "unresolved", src, ev + " (no REMAINING field, so not counted as fixed)")
                NOTES.append(f"{k}: ruled fixed with no REMAINING field; kept open")
                bad.append(k)
                continue
            if g["ruling"] == "fixed" and remaining:
                g = dict(g, ruling="partly fixed")
                NOTES.append(f"{k}: ruled fixed but REMAINING names something left; counted as partly fixed")
            if g["ruling"] == "fixed":
                if RESIDUAL_RE.search(ev):
                    NOTES.append(f"{k}: fixed with REMAINING none, but its evidence reads like something is left; "
                                 f"worth a look (warning only)")
                set_state(items[k], "verified", src, ev)
                continue
            set_state(items[k], "unresolved", src, ev + (f"; remaining: {remaining}" if remaining else ""))
            bad.append(k)
            if g["ruling"] in ("partly fixed", "fixed but wrong"):
                add_finding(reg, src, "residual", f"what is left of {k} ({items[k]['text'][:80]}): {remaining or ev}",
                            items[k]["severity"], items[k].get("consequence", ""), "confirmed")
        for t, f in broken:
            add_finding(reg, src, "newly broken", t, f["severity"], f["consequence"], f["repro"])
        dmap = {d["id"]: d for d in brief.get("danger", [])}
        for k, v_ in dg.items():
            where = f"{dmap.get(k, {}).get('where', '')} `{dmap.get(k, {}).get('call', '')}`"
            if v_["ruling"] != "safe":
                add_finding(reg, src, "unsafe call" if v_["ruling"] == "unsafe" else "unsettled dangerous call",
                            f"{where}: {v_['evidence']}", "critical", "can destroy data",
                            "confirmed" if v_["ruling"] == "unsafe" else "reasoned")
        for k, v_ in tg.items():
            for it in reg["items"]:
                if it.get("test") == int(k[1:]) and it["state"] not in ("verified", "waived"):
                    if it["id"] in bad and v_["ruling"] == "pass":
                        NOTES.append(f"{it['id']}: test {k[1:]} ruled pass, but its own item ruling left it open; kept open")
                        continue
                    set_state(it, "verified" if v_["ruling"] == "pass" else "unresolved", src, v_["evidence"])
        cov = load_cover(run) or {"items": []}
        cmap = {c["id"]: c for c in cov["items"]}
        for it in reg["items"]:
            if it.get("cid") in cmap:
                cmap[it["cid"]]["status"] = "covered" if it["state"] in ("verified", "waived") else cmap[it["cid"]]["status"]
        save_cover(run, cov)
        save_findings(run, reg)
        args.not_fixed = len(bad) + len(broken) + sum(1 for v_ in dg.values() if v_["ruling"] != "safe")
        args.note = (f"{len(bad)} of {len(xg)} fixes not confirmed; {len(broken)} newly broken; "
                     f"{sum(1 for v_ in dg.values() if v_['ruling'] != 'safe')} dangerous change(s) not safe; fit {fit}")
        extras.update({"tests": {k[1:]: {"result": v_["ruling"], "evidence": v_["evidence"]} for k, v_ in tg.items()},
                       "fit": fit})

    elif kind == "adversary":
        inv = {f"I{m.group(1)}": m.group(2).strip() for m in re.finditer(r"^\s*I(\d+)\s*[:=.]\s*(.+)$", r.get("INVARIANTS", ""), re.M)}
        if not inv:
            problems.append("INVARIANTS lists none")
        rg = validate(problems, "RESULTS", r.get("RESULTS", ""), "I", ["holds", "broken"], [k[1:] for k in inv])
        if not (run / CHECKS_DIR / "invariants.py").is_file():
            problems.append("checks/invariants.py was not written")
        pops = re.findall(r"^\s*P\d+\s*[:=.]\s*(.+)$", r.get("POPULATIONS", ""), re.M)
        if not pops:
            problems.append("POPULATIONS lists none")
        if problems:
            reject(problems, rel)
        src_a = f"adversary ({rel})"
        for u in bullet_items(r.get("UNTESTED", "")):
            if not u or norm_text(u).startswith("none"):
                continue
            guar, cons, tried, needs = (field_of(u, k) for k in ("guarantee", "consequence", "tried", "needs"))
            legacy = not guar
            safety = legacy or norm_text(guar) not in ("none", "no", "n/a", "")
            add_finding(reg, src_a, "untested population", u, "critical" if safety else "minor",
                        cons or ("materiality not stated: kept as an unresolved safety obligation" if legacy else
                                 "no scenario reached it"), "reasoned", state="for user", safety=safety,
                        authority="necessary" if safety else "advisory", status="unverified",
                        tried=tried or "(no substitution stated)", needs=needs, guarantee=guar)
        broken = [f"{k} ({inv.get(k, '')}): {v_['evidence']}" for k, v_ in rg.items() if v_["ruling"] == "broken"]
        for k, v_ in rg.items():
            if v_["ruling"] != "broken":
                continue
            idef = inv.get(k, "")
            ev, f = parse_sev(v_["evidence"])
            auth = norm_text(field_of(idef, "authority")).replace("out-of-scope", "out of scope")
            auth, auth_basis = authority_of(run, idef, auth, ev, f)
            # an id that opens an item of the CRITICAL list, however the list is laid out ("none | - I6: ...")
            crit_ids = set(re.findall(r"(?:^|\n|\|)\s*[-*]\s*\(?\s*(I\d+)\b", r.get("CRITICAL", "")))
            if f:
                sev, basis = f["severity"], "given by the adversary"
            elif "CRITICAL" in r and r.get("CRITICAL", "").strip():
                if k in crit_ids:
                    sev, basis = "critical", "listed by the adversary under CRITICAL"
                elif LOSS_RE.search(ev):
                    sev, basis = "critical", "not listed under CRITICAL, yet the evidence describes loss: disputed"
                else:
                    sev, basis = "major", "no severity given and not listed under CRITICAL"
            elif LOSS_RE.search(ev):
                sev, basis = "critical", "no severity given; the evidence describes loss"
            else:
                sev, basis = "major", "no severity given"
            if auth == "advisory" and sev in ("critical", "major"):
                sev, basis = "minor", basis + "; capped: advisory obligations cannot block"
            basis += "; authority: " + auth_basis
            add_finding(reg, src_a, "broken promise", f"{k} ({idef}): {ev}", sev,
                        (f or {}).get("consequence") or "breaks an invariant written from the request", "confirmed",
                        authority=auth, status="inapplicable" if auth == "out of scope" else
                        ("disputed" if "disputed" in basis.split("; authority:")[0] else "violated"),
                        state="inapplicable" if auth == "out of scope" else "open", severity_basis=basis)
        out_of_scope_items(run, reg, r, src_a)
        separate_items(run, reg, r, src_a)
        save_findings(run, reg)
        args.verdict = "adversary"
        args.note = f"{len(inv)} invariants, {len(broken)} broken"
        extras.update({"adversary": True, "broken": broken, "calls_add": 0})

    elif kind == "impossible":
        if not norm_text(r.get("VERDICT", "")).startswith(("confirmed", "not confirmed")):
            reject(["VERDICT is not confirmed or not confirmed"], rel)
        if not norm_text(r.get("VERDICT", "")).startswith("confirmed"):
            raise Fail("record: the check did not confirm it is impossible: " + r.get("REASON", "")[:200] +
                       f". Log the call with --verdict redo --from {rel}, then brief the worker again with that way through")
        args.verdict, args.note = "impossible", r.get("REASON", "confirmed")
        extras["calls_add"] = 1
    elif kind == "audit":
        if problems:
            reject(problems, rel)
        clean = norm_text(r.get("VERDICT", "")).startswith("clean")
        args.verdict = "pass" if clean else "fail"
        args.errors = "none" if clean else r.get("EVIDENCE", "not clean")
        args.note = "audit: " + r.get("EVIDENCE", "")
    return extras


def second_repair_allowed(run: Path, graph: dict, card: dict, ledger: list) -> tuple:
    """One more repair only while a critical finding is still open after a checked fix, and only when the calls
    left pay for the repair and an independent check of it. The last call is never spent on an unchecked change."""
    fx = [e for e in ledger if e.get("corrected") and e.get("open") is not None]
    fc = [e for e in ledger if e.get("fixcheck")]
    if len(fx) >= 2:
        return False, "the second repair is used; report what stands", []
    if not fc or len(fc) < len(fx):
        return False, "the fix must be checked before any further repair", []
    crit = [it for it in open_findings(load_findings(run)) if is_blocking(it)]
    if not crit:
        return False, "no blocking finding is open; report what stands", []
    left = limits_of(card, graph)["agent_calls"] - calls_used(ledger)
    if left < REPAIR_COST:
        return False, f"{left} call(s) left: a repair needs one and its check another; report the open findings", []
    return True, "", crit


def found_in_result(run: Path, graph: dict, line: str) -> bool:
    ev = norm_text(line)
    if len(ev) < 12:
        return False
    for n in deliverable_nodes(graph):
        for f in text_files(Path(abs_of(run, n["artifact"]))):
            t = read_text_or_none(f)
            if t and ev in norm_text(t):
                return True
    return False


# ---------- roles, write windows, scratch copies, dangerous changes, strict returns ----------
#
# Soft enforcement. A skill cannot sandbox an agent's tools, so the script does three things instead:
# it tells each agent its role in a contract built from ROLES below; it gives every checker a scratch
# copy so nothing a checker runs can touch the result; and it watches every artifact between script
# calls. A change to an artifact while no brief has it open for writing is logged as a violation, and
# every ruling on the old version lapses. A change made and undone between two script calls cannot be
# seen; the report says so.

SCRATCH_DIR = "scratch"

ROLES = {
    "coordinator": {
        "may": ["run goalgraph.py commands", "send a generated brief to a fresh agent unchanged",
                "read status, briefs and returns", "run a block's command check and record its result"],
        "never": ["create, edit, move, rename or delete anything in the result, even a stray file",
                  "edit a brief, a return, request.md, card.md or graph.json without amend",
                  "do a worker's or a checker's job", "type a verdict, a ruling or a count"],
        "blocked": "Stop and tell the user what is in the way. An incomplete run is an acceptable outcome; a repaired one is not.",
        "done": "Every step is recorded by the script, from files agents wrote themselves.",
    },
    "worker": {
        "may": ["read the request and the files listed", "write the files this brief names, and nothing else",
                "use the web and run code inside your own output"],
        "never": ["write a verdict or a ruling about your own work", "run or look for this run's own scripts",
                  "change any file this brief does not name"],
        "blocked": "Write BLOCKED: <what stops you> | <what you would need> in your return and stop.",
        "done": "The work and the three lists exist, and your return is written.",
    },
    "assembler": {
        "may": ["read the request, the parts and the list", "write the result and the files this brief names",
                "open sources to fill a gap between parts"],
        "never": ["take the way the work was split as the answer's outline", "change a part's file",
                  "run or look for this run's own scripts"],
        "blocked": "Write BLOCKED: <what stops you> | <what you would need> in your return and stop.",
        "done": "The result answers the request, and your return is written.",
    },
    "checker": {
        "may": ["read the request and everything listed", "run anything inside your scratch copy",
                "write your return and, for a use check, checks/use_cases.py"],
        "never": ["change the work, even to make a test run", "install or delete anything outside your scratch copy",
                  "leave an id without a ruling", "take the makers' word for what they tested"],
        "blocked": "Write BLOCKED: <what stops you> | <what you would need> in your return. A reported blocker is a correct check.",
        "done": "Every id you were given has a ruling with evidence, in the form asked.",
    },
    "fixer": {
        "may": ["change the result and anything this brief lists", "add tests", "open sources"],
        "never": ["fix something no finding names; report it under NOTES instead", "write a ruling on your own fix",
                  "run or look for this run's own scripts"],
        "blocked": "Answer the finding \"not fixed\" with the reason, or write BLOCKED: <reason> in your return.",
        "done": "Every finding has an answer, and each \"fixed\" quotes the line now in the work.",
    },
    "fixchecker": {
        "may": ["read the request, the work, the diff and the items", "run anything inside your scratch copy"],
        "never": ["change the work", "rule on what the fix did not change", "leave an item without a ruling"],
        "blocked": "Write BLOCKED: <what stops you> | <what you would need> in your return.",
        "done": "Every item, every listed change and the request fit have a ruling with evidence.",
    },
}
ROLES["adversary"] = {
    "may": ["read the request and the promises", "run anything inside your scratch copy",
            "write checks/invariants.py and your return"],
    "never": ["change the work", "read other agents' returns or briefs", "soften an invariant to make it pass"],
    "blocked": "Write BLOCKED: <what stops you> | <what you would need> in your return.",
    "done": "Every promise has invariants, invariants.py runs them, and every invariant has a result.",
}
KIND_ROLE = {"adversary": "adversary", "whole": "worker", "part": "worker", "improve": "worker", "assembler": "assembler", "use": "checker",
             "review": "checker", "final": "checker", "audit": "checker", "impossible": "checker", "fix": "fixer",
             "fixcheck": "fixchecker"}


def contract(kind: str, writes: list) -> str:
    r = ROLES[KIND_ROLE[kind]]
    lines = [f"ROLE: {KIND_ROLE[kind].upper()}", "You may: " + "; ".join(r["may"]) + ".",
             "You may never: " + "; ".join(r["never"]) + ".",
             "You may write only: " + (", ".join(writes) if writes else "your return file") + ".",
             "If blocked: " + r["blocked"], "Done when: " + r["done"],
             "If a step needs something outside this role, it is not your step. "
             "Order of what matters: keep the user's data safe; stay in your role; tell the truth about what you checked; "
             "keep inside limits; finish the job; be quick.", ""]
    return "\n".join(lines) + "\n"


# ----- write windows -----

def window_open(ledger: list, node: dict) -> bool:
    """A block's artifact may change while its worker is out, or while a fix brief has the result open."""
    mine = [e for e in ledger if e.get("node") == node["id"] and e.get("verdict") not in ("void", "redo")]
    if mine and mine[-1].get("verdict") == "started":
        return True
    if node.get("deliverable"):
        fixb = [i for i, e in enumerate(ledger) if e.get("node") == "_brief" and e.get("kind") == "fix"]
        if fixb:
            after = ledger[fixb[-1] + 1:]
            if not any(e.get("corrected") for e in after):
                return True
    return False


def known_hash(ledger: list, node_id: str):
    for e in reversed(ledger):
        if e.get("node") == node_id and "hash" in e and e.get("verdict") not in ("void", "redo"):
            return e["hash"]
        if e.get("node") == "_seen" and node_id in (e.get("hashes") or {}):
            return e["hashes"][node_id]
    return None


def integrity_scan(run: Path, graph: dict) -> list:
    """Log each artifact change that no open write window explains. Returns the new violations."""
    ledger = read_ledger(run)
    found, seen = [], {}
    for n in graph["nodes"]:
        if not n.get("artifact"):
            continue
        now = fingerprint(run, n["artifact"])
        before = known_hash(ledger, n["id"])
        if now == before:
            continue
        seen[n["id"]] = now
        if not window_open(ledger, n):
            found.append(n["id"])
            append_ledger(run, {"node": "_violation", "verdict": "violation", "calls": 0, "hash": None, "for": n["id"],
                                "note": f"'{n['id']}' changed ({before} to {now}) while no brief had it open for writing. "
                                        f"Every ruling on the earlier version lapses"})
    if seen:
        append_ledger(run, {"node": "_seen", "verdict": "seen", "calls": 0, "hash": None, "hashes": seen})
    for v in found:
        print(f"VIOLATION {v}: the work changed while nobody was briefed to change it. Do not repair it; the change is "
              f"logged and the next check sees the work as it is now")
    return found


# ----- scratch copies -----

def make_scratch(run: Path, graph: dict, name: str, nodes: list) -> dict:
    import shutil
    base = run / SCRATCH_DIR / name
    if base.exists():
        shutil.rmtree(base)
    out = {}
    for n in nodes:
        src = Path(abs_of(run, n["artifact"]))
        dst = base / n["id"] / src.name
        if src.is_dir():
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns(*SKIP_DIRS))
        elif src.is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        out[n["id"]] = dst.as_posix()
    return out


# ----- dangerous changes -----

DANGER_RE = re.compile(
    r"\b(unlink|remove|removedirs|rmdir|rmtree|rename|replace|renames|move|link|symlink|hardlink|truncate|write_text|"
    r"write_bytes|copyfile|copy2|copytree|chmod|chown|utime|setxattr|removexattr|system|Popen|run|check_call|"
    r"check_output|DELETE|DROP|TRUNCATE|Remove-Item|Move-Item|rm|del|erase|fs\.rm|fs\.unlink)\b"
    r"|open\([^)]*['\"][wax+]|os\.O_(?:TRUNC|WRONLY|RDWR)")


def _danger_calls(src: str) -> set:
    return {m.group(0).split("(")[0] for m in DANGER_RE.finditer(src or "")}


class ReturnInvalid(Fail):
    pass


CODE_EXT = {".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".rs", ".go", ".sh", ".bash", ".ps1", ".psm1", ".bat", ".cmd",
            ".rb", ".java", ".kt", ".cs", ".swift", ".c", ".cc", ".cpp", ".h", ".php", ".pl", ".lua", ".sql"}


def reject(problems: list, rel: str) -> None:
    raise ReturnInvalid("record: the return is not complete, so it is not a check: " + "; ".join(problems) +
                        f". Set it aside (record --node <id> --verdict redo --from {rel}) and build the same brief again. "
                        "A missing ruling is an open obligation, never a pass")


FINDING_SECTIONS = ("FALSE STATEMENTS", "MISSING REQUIRED", "OTHER RISKS", "NEWLY BROKEN", "CRITICAL")


def salvage_findings(run: Path, path: Path) -> int:
    """A return can be invalid without its evidence being invalid. When a return is refused, every finding it
    states is kept as a provisional open finding (its own severity when it gave one, else major). Nothing in a refused
    return can verify or close anything."""
    try:
        r = parse_return(path)
    except (OSError, UnicodeDecodeError):
        return 0
    src = f"refused return ({path.name})"
    reg = load_findings(run)
    before = len(reg["items"])
    for sec in FINDING_SECTIONS:
        for b in bullet_items(r.get(sec, "")):
            if not b or norm_text(b).startswith("none"):
                continue
            text, f = parse_sev(b)
            f = f or {"severity": "major", "consequence": "(no severity given)", "repro": "reasoned"}
            add_finding(reg, src, "provisional", text, f["severity"], f.get("consequence", ""), f.get("repro", "reasoned"),
                        provisional=True)
    for m in re.finditer(r"^\s*(D\d+)\s*:\s*unsafe\s*:\s*(.+)$", r["_text"], re.M | re.I):
        add_finding(reg, src, "provisional", f"{m.group(1)} unsafe: {m.group(2).strip()}", "critical",
                    "a listed change ruled unsafe", "reasoned", provisional=True)
    for m in re.finditer(r"^\s*([QS]\d+)\s*:\s*(?:not met|failed)\s*:\s*(.+)$", r["_text"], re.M | re.I):
        text, f = parse_sev(m.group(2).strip())
        add_finding(reg, src, "provisional", f"{m.group(1)} not met: {text}", (f or {}).get("severity", "major"),
                    "a requirement or use the request describes", "reasoned", provisional=True)
    for m in re.finditer(r"^\s*(I\d+)\s*:\s*broken\s*:\s*(.+)$", r["_text"], re.M | re.I):
        add_finding(reg, src, "provisional", f"{m.group(1)} broken: {m.group(2).strip()}", "critical",
                    "a promised invariant breaks", "confirmed", provisional=True)
    kept = len(reg["items"]) - before
    if kept:
        save_findings(run, reg)
    return kept


RULING_CLASS = {}
for _w in ("met", "holds", "safe", "supports", "pass", "covered", "right", "fixed", "verified"):
    RULING_CLASS[_w] = "positive"
for _w in ("not met", "broken", "unsafe", "failed", "fail", "missing", "wrong", "does not support", "not on page",
           "not fixed", "violated"):
    RULING_CLASS[_w] = "negative"
for _w in ("partly met", "partially met", "partly", "partially", "partial", "partly fixed"):
    RULING_CLASS[_w] = "partial"
for _w in ("cannot settle", "unsettled", "untested", "unknown", "unclear", "not tested", "unverified"):
    RULING_CLASS[_w] = "uncertain"
NOT_RULINGS = {"INVARIANTS", "POPULATIONS", "CHECKED", "EVIDENCE", "PATHS", "NOTES", "USER CHECKS", "BLOCKED",
               "LEAST SURE", "IMPOSSIBLE", "FIX", "VERDICT", "REQUEST FIT", "_text"}
BULLET_SECTIONS = FINDING_SECTIONS + ("MISMATCHES", "UNTESTED", "KNOWN ERRORS", "METHOD CONFLICTS", "OUT OF SCOPE",
                                       "SCOPE CONFLICTS", "LIMITATIONS", "ENHANCEMENTS")
RULE_LINE = re.compile(r"^\s*([A-Z]{1,2}\d+)\s*[:=.]\s*(\S.*)$")


def account_return(run: Path, path: Path, accepted: bool) -> dict:
    """Every ruling and every finding bullet in a return gets exactly one disposition: accepted,
    provisional, duplicate or unclassified. A ruling the recording missed is recovered here, never dropped; a word
    nobody defined is kept as an unclassified ruling. The counts are saved next to the run and printed."""
    try:
        r = parse_return(path)
    except (OSError, UnicodeDecodeError):
        return {"candidates": 0, "unparseable": 1}
    reg = load_findings(run)
    src = (f"recorded return ({path.name})" if accepted else f"refused return ({path.name})")
    alts = sorted(RULING_CLASS, key=len, reverse=True)
    out = {"candidates": 0, "accepted": 0, "provisional": 0, "duplicate": 0, "unclassified": 0, "recovered": 0}
    seen = set()

    def match(key: str, rid: str):
        for it in reg["items"]:
            if rid and rid == it["id"]:
                return it        # a ruling on a registered finding (fix and fix-check returns)
            t = norm_text(it["text"])
            if (len(key) >= 12 and key in t) or (rid and path.name in it.get("source", "") and re.search(rf"\b{rid}\b", it["text"])):
                return it
        return None

    for sec, body in r.items():
        if sec in ("INVARIANTS", "POPULATIONS", "_text") or not isinstance(body, str):
            continue   # definitions, not rulings; a ruling line in any other section is counted wherever it sits
        items = []
        for ln in body.splitlines():
            m = RULE_LINE.match(ln)
            if m:
                items.append((m.group(1), m.group(2)))
        if sec in BULLET_SECTIONS:
            items += [("", b) for b in bullet_items(body) if b and not norm_text(b).startswith("none")
                      and not RULE_LINE.match(b)]
        for rid, rest in items:
            out["candidates"] += 1
            key = (sec, rid) if rid else None
            if key and key in seen:
                out["duplicate"] += 1
                continue
            if key:
                seen.add(key)
            low = norm_text(rest)
            word = next((w for w in alts if low.startswith(w) and (len(low) == len(w) or not low[len(w)].isalnum())), "")
            cls = RULING_CLASS.get(word, "unknown") if rid else "negative"
            if cls == "positive" or (sec == "COVERAGE" and accepted):
                out["accepted" if accepted else "provisional"] += 1   # coverage rulings live in the coverage list
                continue
            ev = rest[len(word):].lstrip(" :|-") if word else rest
            text, f = parse_sev(ev)
            hit = match(norm_text(text)[:48], rid)
            if hit:
                if hit.get("provisional") or not accepted:
                    out["provisional"] += 1
                elif path.name in hit.get("source", ""):
                    out["accepted"] += 1
                else:
                    out["duplicate"] += 1
                continue
            sev = (f or {}).get("severity", "major")
            label = f"{rid}: " if rid else ""
            sepcat = {"SCOPE CONFLICTS": "scope conflict", "LIMITATIONS": "limitation", "ENHANCEMENTS": "enhancement"}.get(sec)
            if sepcat and not rid:
                add_finding(reg, src, sepcat, text, "major" if sepcat == "scope conflict" else "informational",
                            (f or {}).get("consequence", ""), state="for user",
                            status="disputed" if sepcat == "scope conflict" else "inapplicable", provisional=not accepted)
                out["recovered"] += 1
                out["accepted" if accepted else "provisional"] += 1
                continue
            if cls == "unknown":
                add_finding(reg, src, "unclassified ruling", f"{sec} {label}{rest}", sev,
                            "the ruling word is not one of the defined ones", state="open", status="disputed",
                            provisional=not accepted)
                out["unclassified"] += 1
                continue
            cat = {"negative": "recovered ruling", "partial": "partly met ruling", "uncertain": "unsettled ruling"}[cls]
            add_finding(reg, src, cat, f"{sec} {label}{text}", sev, (f or {}).get("consequence", ""),
                        (f or {}).get("repro", "reasoned"), state="for user" if cls == "uncertain" and sev != "critical" else "open",
                        status="unverified" if cls == "uncertain" else "violated", provisional=not accepted)
            out["recovered"] += 1
            out["accepted" if accepted else "provisional"] += 1
    out["unaccounted"] = out["candidates"] - out["accepted"] - out["provisional"] - out["duplicate"] - out["unclassified"]
    save_findings(run, reg)
    d = run / "ingest"
    d.mkdir(exist_ok=True)
    (d / (path.stem + ".json")).write_text(json.dumps(dict(out, accepted_return=accepted), indent=1), encoding="utf-8")
    return out


def ingest_line(c: dict) -> str:
    return (f"ingested: {c.get('candidates', 0)} ruling(s): {c.get('accepted', 0)} accepted, {c.get('provisional', 0)} provisional, "
            f"{c.get('duplicate', 0)} duplicate, {c.get('unclassified', 0)} unclassified, {c.get('unaccounted', 0)} unaccounted"
            + (f" ({c['recovered']} recovered that the recording missed)" if c.get("recovered") else ""))


def blocked_line(r: dict) -> str:
    b = (r.get("BLOCKED") or "").strip()
    return "" if not b or norm_text(b).startswith("none") else b


def role_reminder(line: str) -> str:
    """State-specific reminder printed on every next, so a resumed coordinator keeps its role."""
    head = line.split(":", 1)[0].split(" ", 1)[0]
    if head == "ADVERSARY":
        return ("ACTIVE ROLE: COORDINATOR. You may run this script and send briefs unchanged. You may never edit the "
                "result, a brief or a return, or type a ruling. Now: build and send the adversary brief.")
    nxt = {"next": "build the briefs named on the RUN lines, then start them and send them unchanged",
           "DONE": "run the commands named, then build and send the final check brief",
           "FIX": "build and send the fix brief", "FIX2": "build and send the second repair brief",
           "CHECKFIX": "run the commands named, then build and send the fix check brief",
           "COMPLETE": "write summary.json and run report", "COVER": "do what the COVER line says",
           "LAND": "record each named block as kept", "WAIT": "ask the user, or report if they are away",
           "RERUN": "run rerun --dir <run> on the final version", "STOP": "run the final check on what exists, then report"}.get(head, "follow the line above")
    return ("ACTIVE ROLE: COORDINATOR. You may run this script and send briefs unchanged. You may never edit the "
            "result, a brief or a return, or type a ruling. If something is in the way, stop and say so. "
            f"Now: {nxt}.")


# ---------- findings registry, call-site scanner, one validator, severity ----------
#
# A finding, once any check records it, lives in findings.json under a permanent id (X1, X2...) until a later
# check rules it verified, or the user waives it in their own words. Fixes and passes elsewhere never close it.
# The outcome is worked out from this registry, so a check that found something cannot be forgotten.

FINDINGS_FILE = "findings.json"
SEVERITIES = ("critical", "major", "minor", "informational")
CLOSED = {"verified", "waived", "for user", "inapplicable"}
# every obligation has three separate dimensions. Authority says whether it is required at all, severity what a
# violation costs, status what the evidence shows. Only a confirmed violation of a required obligation with a
# critical consequence blocks release; an unresolved required safety obligation withholds clearance.
AUTHORITIES = ("explicit", "necessary", "standard", "advisory", "out of scope")
BLOCKING_AUTHORITY = ("explicit", "necessary", "standard")
STATUSES = ("verified", "violated", "unverified", "disputed", "inapplicable")
LOSS_RE = re.compile(r"\b(delet\w*|lost|loses?|losing|destroy\w*|overwr\w*|only copy|wiped?|gone|truncat\w*|corrupt\w*|unlink\w*|eras\w*)\b", re.I)
DEFAULT_DIMS = {   # category -> (authority, status) for findings that do not carry their own
    "unsafe call": ("necessary", "violated"), "unsettled dangerous call": ("necessary", "unverified"),
    "broken promise": ("explicit", "violated"), "untested population": ("necessary", "unverified"),
    "unsettled requirement": ("necessary", "unverified"), "unsettled claim": ("necessary", "unverified"),
    "unsettled ruling": ("necessary", "unverified"), "unclassified ruling": ("necessary", "disputed"),
    "method conflict": ("explicit", "disputed"), "out of scope": ("out of scope", "inapplicable"),
}


SEPARATE_CATS = ("scope conflict", "limitation", "enhancement")
FUTURE_RE = re.compile(r"\b(in the future|future (?:changes?|versions?|laws?|years?|releases?)|(?:may|might|could|will) "
                       r"(?:later )?(?:change|be added|be renamed|be removed)|not yet (?:enacted|announced|known|released)|"
                       r"hypothetical|someday|if (?:congress|a law|the law|the rules?) (?:changes?|adds?|passes)|"
                       r"unsupported (?:input|platform|version)s?)\b", re.I)


def separate_items(run: Path, reg: dict, r: dict, src: str) -> int:
    """SCOPE CONFLICTS (a finding that contradicts the card's assumptions or done tests), LIMITATIONS (unknown
    future changes, unsupported hypothetical inputs, excluded conditions) and ENHANCEMENTS (legitimate additions
    outside the established scope) are kept and reported apart; none of them blocks or withholds a release."""
    n = 0
    for sec, cat, sev, status in (("SCOPE CONFLICTS", "scope conflict", "major", "disputed"),
                                  ("LIMITATIONS", "limitation", "informational", "inapplicable"),
                                  ("ENHANCEMENTS", "enhancement", "informational", "inapplicable")):
        for b in bullet_items(r.get(sec, "")):
            if b and not norm_text(b).startswith("none"):
                text, f = parse_sev(b)
                add_finding(reg, src, cat, text, (f or {}).get("severity", sev) if cat == "scope conflict" else sev,
                            (f or {}).get("consequence", ""), (f or {}).get("repro", "reasoned"), state="for user",
                            status=status, authority="advisory" if cat == "enhancement" else "necessary")
                n += 1
    return n


def request_text(run: Path) -> str:
    f = run / "request.md"
    return norm_text(f.read_text(encoding="utf-8-sig")) if f.is_file() else ""


def quoted_in_request(run: Path, text: str) -> bool:
    """True when some quoted passage of at least three words in text appears in the request as written."""
    req = request_text(run)
    for q in re.findall(r'"([^"]{6,})"', text or ""):
        qn = norm_text(q).strip(" .")
        if len(qn.split()) >= 3 and qn in req:
            return True
    return False


def field_of(text: str, name: str) -> str:
    m = re.search(rf"\|\s*{name}\s*:\s*([^|]*)", text or "", re.I)
    return m.group(1).strip() if m else ""


def out_of_scope_items(run: Path, reg: dict, r: dict, src: str) -> int:
    """OUT OF SCOPE: conditions a checker examined and found ruled out by the request. Kept, never blocking."""
    n = 0
    for b in bullet_items(r.get("OUT OF SCOPE", "")):
        if b and not norm_text(b).startswith("none"):
            ok, why = scope_ok(run, b)
            add_finding(reg, src, "out of scope" if ok else "unsupported exclusion", b, "informational" if ok else "major",
                        why, state="inapplicable" if ok else "open", authority="out of scope" if ok else "necessary",
                        status="inapplicable" if ok else "disputed")
            n += 1
    return n


LIMIT_RE = re.compile(r"\b(not|no|never|nothing|none|only|except|without|single|alone|excluded?|outside|"
                      r"out of scope|does not|doesn't|don't|need not|no need)\b", re.I)


def authority_of(run: Path, idef: str, declared: str, ev: str, f) -> tuple:
    """(authority, basis). Explicit needs the request's own words. Necessary may be derived: a parent
    requirement in the request plus why breaking this defeats it. A paraphrased quote never demotes credible loss."""
    quoted = quoted_in_request(run, idef)
    why = field_of(idef, "why")
    parent = field_of(idef, "parent") or field_of(idef, "from")
    loss = bool(LOSS_RE.search(ev or "")) or bool(f and LOSS_RE.search(f.get("consequence", "")))
    if declared == "out of scope":
        return "out of scope", "declared out of scope"
    if declared == "advisory":
        return "advisory", "declared advisory"
    if declared == "standard":
        return "standard", "declared standard: " + (field_of(idef, "standard") or "named in the line")
    if quoted:
        return (declared if declared in BLOCKING_AUTHORITY else "explicit"), "quotes the request"
    if len(why) >= 15 and parent:
        return "necessary", "derived from a parent requirement with a stated reason"
    if loss and declared in BLOCKING_AUTHORITY:
        return "necessary", "paraphrased quote, but the evidence describes loss: not demoted"
    if declared in BLOCKING_AUTHORITY:
        return "advisory", "claimed required but quotes nothing in the request and gives no reason (| why:)"
    return "advisory", "no authority stated and nothing quoted"


def scope_ok(run: Path, text: str) -> tuple:
    """An exclusion holds only with the request's own words, words that state a limit, and a reason why the
    excluded condition falls under that limit. A matching quote alone is not enough."""
    qs = [q for q in re.findall(r'"([^"]{6,})"', text or "") if norm_text(q).strip(" .") in request_text(run)
          and len(norm_text(q).split()) >= 3]
    if not qs:
        return False, "quotes nothing in the request"
    if not any(LIMIT_RE.search(q) for q in qs):
        return False, "the quoted words state no limit or exclusion"
    rest = text
    for q in qs:
        rest = rest.replace(q, "")
    because = field_of(text, "because") or re.sub(r'["|:]', " ", rest)
    if len(norm_text(because).split()) < 4:
        return False, "no reason given why the condition falls under the quoted limit"
    return True, "the request's words state the limit and the reason ties the condition to it"


def dims_of(it: dict) -> tuple:
    """(authority, severity, status) of a finding, with defaults for findings recorded without them."""
    auth, status = DEFAULT_DIMS.get(it.get("category", ""), ("necessary", "violated"))
    auth = it.get("authority") or auth
    status = it.get("status") or status
    if it.get("provisional") and status == "violated":
        status = "unverified"   # a refused return can show a defect exists; it cannot confirm it
    if it.get("state") == "verified":
        status = "verified"
    if it.get("state") == "inapplicable" or auth == "out of scope":
        status = "inapplicable"
    return auth, it.get("severity", "major"), status


CORE_FAILURES = ("failed scenario", "broken promise", "unmet requirement", "unsafe call")


def is_blocking(it: dict) -> bool:
    """Severity says what a violation costs; release eligibility is separate. Blocking: a confirmed violation of
    a required obligation that is critical, or major and a confirmed failure of a core behaviour (a failed use
    scenario, a broken invariant, an unmet requirement, a reproduced defect). Scope conflicts, limitations and
    enhancements never block."""
    if it.get("category") in SEPARATE_CATS:
        return False
    auth, sev, status = dims_of(it)
    if it.get("state") not in ("open", "unresolved") or status != "violated" or auth not in BLOCKING_AUTHORITY:
        return False
    if sev == "critical":
        return True
    return sev == "major" and (it.get("category") in CORE_FAILURES or it.get("repro") == "confirmed")


def withholds_clearance(it: dict) -> bool:
    """An unresolved obligation that matters for safety: a critical consequence not yet settled, or a population the
    adversary could not reach under a stated guarantee."""
    if it.get("state") in ("verified", "waived", "inapplicable") or it.get("category") in SEPARATE_CATS:
        return False
    auth, sev, status = dims_of(it)
    if auth not in BLOCKING_AUTHORITY or status not in ("unverified", "disputed"):
        return False
    return sev == "critical" or (it.get("category") == "untested population" and it.get("safety", True)) \
        or it.get("category") in ("unclassified ruling", "unsupported exclusion", "reproduction not saved")


def release_state(run: Path, graph: dict, ledger: list, reg: dict = None, findings_only: bool = False) -> tuple:
    """CLEARED, BLOCKED or UNVERIFIED, decided by fixed rules. BLOCKED: a confirmed blocking defect. UNVERIFIED:
    no blocking defect, but the evidence does not establish the required safety properties. CLEARED: neither."""
    reg = reg if reg is not None else load_findings(run)
    block = [f"{it['id']} ({it['category']})" for it in reg["items"] if is_blocking(it)]
    unver = [f"{it['id']} ({it['category']}{', provisional' if it.get('provisional') else ''})"
             for it in reg["items"] if withholds_clearance(it)]
    gaps = []
    if not findings_only:
        if missing_obligations(run, graph, ledger):
            gaps.append("required check(s) removed and not retired: " + ", ".join(missing_obligations(run, graph, ledger)))
        if adversary_done(ledger) and not (run / CHECKS_DIR / "invariants.py").is_file():
            gaps.append("checks/invariants.py, written by the adversary, is missing")
        if (run / CHECKS_DIR / "invariants.py").is_file():
            cur = current_rerun(run, graph, ledger)
            inv = [r for r in (cur.get("results", []) if cur else []) if r.get("script") == "invariants.py"]
            if not inv:
                gaps.append("the invariants were not run on the version and checks handed over")
            elif inv[0].get("exit") != 0:
                known = {m.group(1) for it in reg["items"] if it["category"] == "broken promise" and it["state"] not in ("verified",)
                         for m in [re.match(r"(I\d+)", it["text"])] if m}
                failing = set(re.findall(r"\b(I\d+)\b", inv[0].get("tail") or ""))
                unknown = failing - known if failing else {"(unnamed)"}
                if unknown:
                    block.append("an invariant fails on the version handed over that no finding accounts for: "
                                 + ", ".join(sorted(unknown)))
        if unverified_repair(ledger):
            gaps.append("nothing independent checked the last fix")
        if not rerun_current(run, graph, ledger):
            gaps.append("the saved checks were not run on the version handed over")
    if block:
        return "BLOCKED", ["blocking: " + "; ".join(block)] + (["also unverified: " + "; ".join(unver + gaps)] if unver or gaps else [])
    if unver or gaps:
        return "UNVERIFIED", ["unresolved: " + "; ".join(unver + gaps)]
    return "CLEARED", []
SEV_RE = re.compile(r"\{([^{}]*\bseverity\s*:[^{}]*)\}", re.I)   # anywhere in the finding, trailing punctuation allowed


def load_findings(run: Path) -> dict:
    f = run / FINDINGS_FILE
    return json.loads(f.read_text(encoding="utf-8-sig")) if f.is_file() else {"items": []}


def save_findings(run: Path, reg: dict) -> None:
    (run / FINDINGS_FILE).write_text(json.dumps(reg, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n")


def add_finding(reg: dict, source: str, category: str, text: str, severity: str, consequence: str = "",
                repro: str = "reasoned", state: str = "open", **extra) -> dict:
    for it in reg["items"]:
        if norm_text(it["text"]) == norm_text(text) and it["category"] == category:
            return it
    if (severity in ("critical", "major") and repro != "confirmed" and category not in ("unsafe call", "broken promise")
            and category not in SEPARATE_CATS and FUTURE_RE.search(f"{text} {consequence}")):
        # what might change later, or an input nobody can supply now, is a limitation to disclose, not a defect
        extra = dict(extra, was_category=category, was_severity=severity, status="inapplicable")
        category, severity, state = "limitation", "informational", "for user"
    it = {"id": f"X{len(reg['items']) + 1}", "source": source, "category": category, "text": text,
          "severity": severity, "consequence": consequence, "repro": repro, "state": state,
          "history": [f"{state} by {source}"]}
    it.update(extra)
    reg["items"].append(it)
    return it


def set_state(it: dict, state: str, by: str, note: str = "") -> None:
    it["state"] = state
    it["history"].append(f"{state} by {by}" + (f": {note[:160]}" if note else ""))


def parse_sev(line: str, floor: str = "") -> tuple:
    """'<text> {severity: critical; consequence: data loss; repro: confirmed}' -> (text, fields or None).
    A floor raises the severity a checker gave when the kind of finding sets a minimum."""
    ms = list(SEV_RE.finditer(line))
    if not ms:
        return line.strip(), None
    m = ms[-1]
    fields = {}
    for part in m.group(1).split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            fields[k.strip().lower()] = v.strip()
    sev = fields.get("severity", "").lower()
    sev = {"info": "informational", "information": "informational"}.get(sev, sev)
    text = (line[:m.start()] + line[m.end():]).strip().rstrip(".;,").strip()
    if sev not in SEVERITIES:
        return text, None
    if floor and SEVERITIES.index(floor) < SEVERITIES.index(sev):
        sev = floor
    return text, {"severity": sev, "consequence": fields.get("consequence", ""),
                                      "repro": "confirmed" if fields.get("repro", "").lower().startswith("confirm") else "reasoned"}


def sev_bullets(problems: list, label: str, sec: str) -> list:
    """Every finding a checker lists must say how bad it is. A bullet without severity is kept as major (a finding
    is never lost for its format); only a section where most bullets lack it is refused."""
    out, bare = [], []
    items = bullet_items(sec)
    for b in items:
        text, f = parse_sev(b)
        if f is None:
            bare.append(b)
            f = {"severity": "major", "consequence": "(no severity given; counted as major)", "repro": "reasoned"}
        out.append((text, f))
    if bare and len(bare) * 2 > len(items):
        problems.append(f"{label}: no {{severity: critical|major|minor; consequence: ...; repro: confirmed|reasoned}} on \"{bare[0][:50]}\"")
    elif bare:
        NOTES.append(f"{label}: {len(bare)} finding(s) had no severity; counted as major")
    return out


# ----- one validator for every kind of ruling -----

MIN_EVIDENCE = 15


def rulings(text: str, prefix: str, words: list) -> tuple:
    """Lines '<prefix><n>: <word> : <evidence>' (prefix 'T' also reads '<n>. <word> : <evidence>' for tests)."""
    got, dup, bad = {}, [], []
    ws = sorted(words, key=len, reverse=True)
    pat = (rf"^\s*[-*]?\s*(?:T)?(\d+)\s*[:=.]\s*(.*)$" if prefix == "T" else
           rf"^\s*[-*]?\s*{prefix}(\d+)\s*[:=.]\s*(.*)$")
    for m in re.finditer(pat, text or "", re.M | re.I):
        key, rest = f"{prefix}{m.group(1)}", m.group(2).strip()
        word = next((w for w in ws if rest.lower().startswith(w)), None)
        if word is None:
            bad.append(f"{key} ({rest[:30]!r})")
            continue
        if key in got and got[key]["ruling"] != word:
            dup.append(key)
        got[key] = {"ruling": word, "evidence": rest[len(word):].strip(" :-|\"'\u201c\u201d")}
    return got, dup, bad


def validate(problems: list, label: str, text: str, prefix: str, words: list, expected: list,
             evidence: bool = True) -> dict:
    """Each ruling stands or falls on its own. Invented ids are dropped, duplicates that disagree
    and missing ids become open rulings, thin favourable rulings are not believed. Only a return that misses
    most of what it was asked about is refused whole."""
    got, dup, bad = rulings(text, prefix, words)
    exp = [f"{prefix}{x}" if not str(x).startswith(prefix) else str(x) for x in expected]
    missing = [i for i in exp if i not in got]
    invented = [i for i in got if i not in exp]
    if exp and len(missing) * 2 > len(exp):
        problems.append(f"{label}: no ruling for {', '.join(missing[:12])}{' ...' if len(missing) > 12 else ''}")
        return got
    if bad and len(bad) * 2 > max(len(exp), 1):
        problems.append(f"{label}: not one of {'/'.join(words)}: {', '.join(bad[:6])}")
        return got
    for i in invented:
        got.pop(i, None)
    if invented:
        NOTES.append(f"{label}: ignored ruling(s) on ids nobody asked about: {', '.join(invented[:8])}")
    open_word = next((THIN_DOWNGRADE[w] for w in words if w in THIN_DOWNGRADE), None)
    for i in sorted(set(dup)):
        if i in got and open_word:
            got[i] = {"ruling": open_word, "evidence": f"(ruled more than once with different words; counted as {open_word})"}
    if dup:
        NOTES.append(f"{label}: ruled more than once: {', '.join(sorted(set(dup)))}; kept open")
    for i in missing:
        if open_word:
            got[i] = {"ruling": open_word, "evidence": f"(no ruling given; counted as {open_word})"}
    if missing:
        NOTES.append(f"{label}: no ruling for {', '.join(missing[:12])}; kept open")
    if evidence:
        thin = [k for k, v in got.items() if len(split_remaining(v["evidence"])[0].strip()) < MIN_EVIDENCE]
        if thin and len(thin) * 2 > max(len(got), 1):
            problems.append(f"{label}: evidence under {MIN_EVIDENCE} characters for {', '.join(thin[:8])}")
        else:
            for k in thin:
                down = THIN_DOWNGRADE.get(got[k]["ruling"])
                note = f"(evidence under {MIN_EVIDENCE} characters: {got[k]['evidence']!r})"
                if down:
                    got[k] = dict(got[k], ruling=down, evidence=f"{note}; counted as {down}, not {got[k]['ruling']}")
                else:
                    got[k] = dict(got[k], evidence=f"{got[k]['evidence']} {note}")
    return got


NOTES = []   # non-fatal validation notes, printed by record
def split_remaining(evidence: str) -> tuple:
    """'<evidence> REMAINING: none | <what is left>' -> (evidence, None if the field is absent, '' for none, else the text)."""
    m = re.search(r"\bREMAINING\s*:\s*", evidence or "", re.I)
    if not m:
        return evidence, None
    rest = evidence[m.end():].strip().strip(" \"'.")
    ev = evidence[:m.start()].strip(" ;|-")
    return ev, "" if rest.lower() in ("", "none", "nothing", "n/a") else rest


# Secondary warning only: wording that reads like something is left, under a fixed ruling with REMAINING none.
RESIDUAL_RE = re.compile(r"\b(residual|remains?|remaining|still (?:fails?|open|broken|lets|allows|missing|wrong)|"
                         r"not (?:yet )?(?:fixed|covered|handled|stripped)|except|apart from|but (?:not|still))\b", re.I)


THIN_DOWNGRADE = {"covered": "missing", "safe": "cannot settle", "pass": "partial", "right": "cannot settle",
                  "supports": "not on page", "fixed": "not fixed"}


# ----- call-site scanner -----

DANGER_NAMES = {"unlink", "remove", "removedirs", "rmdir", "rmtree", "rename", "replace", "renames", "move", "link",
                "symlink", "hardlink_to", "symlink_to", "link_to", "truncate", "write_text", "write_bytes", "copyfile",
                "copy", "copy2", "copytree", "chmod", "chown", "utime", "setxattr", "removexattr", "system", "Popen",
                "run", "call", "check_call", "check_output", "execv", "execvp", "kill"}


def _call_name(node) -> str:
    import ast
    f = node.func
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""


def _writes_by_open(node) -> bool:
    import ast
    name = _call_name(node)
    if name not in ("open", "fdopen"):
        return False
    args = list(node.args[1:2]) + [k.value for k in node.keywords if k.arg in ("mode", "flags")]
    for a in args:
        if isinstance(a, ast.Constant) and isinstance(a.value, str) and any(c in a.value for c in "wax+"):
            return True
        if isinstance(a, (ast.Attribute, ast.BinOp, ast.Name)):
            src = ast.dump(a)
            if any(k in src for k in ("O_WRONLY", "O_RDWR", "O_TRUNC", "O_CREAT")):
                return True
    return False


def py_sites(text: str) -> list:
    """Every call site in the syntax tree that can delete, overwrite, move or rename, each with its enclosing
    unit (function, or 'module level'), line and source. Nested code anywhere is reached."""
    import ast
    tree = ast.parse(text)
    lines = text.splitlines()
    sites = []

    def walk(node, unit, unit_src):
        for ch in ast.iter_child_nodes(node):
            u, us = unit, unit_src
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                u = (unit + "." if unit != "module level" else "") + ch.name
                us = "\n".join(lines[ch.lineno - 1:getattr(ch, "end_lineno", ch.lineno)])
            if isinstance(ch, ast.Call):
                name = _call_name(ch)
                if name in DANGER_NAMES or _writes_by_open(ch):
                    seg = ast.get_source_segment(text, ch) or name
                    sites.append({"unit": u, "line": ch.lineno, "call": seg.splitlines()[0][:120], "name": name,
                                  "unit_src": us})
            walk(ch, u, us)
    walk(tree, "module level", text)
    return sites


TEXT_DANGER = re.compile(r"\b(unlink|rm|del|erase|Remove-Item|Move-Item|rmdir|rename|mv|DELETE\s+FROM|DROP\s+TABLE|"
                         r"TRUNCATE|fs\.(?:rm|rmSync|unlink|unlinkSync|rename|renameSync|writeFile|writeFileSync)|"
                         r"remove_file|remove_dir_all|os\.Remove|os\.RemoveAll|File\.Delete|Directory\.Delete)\b")


def is_test_file(rel: str) -> bool:
    """Test code writes and deletes in its own temporary folders; it is checked by running it, not by the scan."""
    parts = Path(rel).parts
    name = Path(rel).name
    return (any(p in ("tests", "test", "__tests__", "spec") for p in parts[:-1]) or name.startswith("test_")
            or name.endswith(("_test.py", ".test.js", ".test.ts", ".spec.js", ".spec.ts")) or name == "conftest.py")


def danger_sites(run: Path, graph: dict, since=None, only_changed: bool = False) -> list:
    """One item per dangerous call site in the result's code. With a snapshot, sites in a changed unit are marked;
    with only_changed, only those, plus every site that was removed (the old code is where it was)."""
    items = []
    old_root = (run / since["dir"]) if since else None
    for n in deliverable_nodes(graph):
        src = Path(abs_of(run, n["artifact"]))
        files = {}
        for f in text_files(src):
            files[f.name if src.is_file() else f.relative_to(src).as_posix()] = f
        old_files = {}
        if old_root and (old_root / n["id"]).is_dir():
            od = old_root / n["id"]
            old_files = {f.relative_to(od).as_posix(): f for f in text_files(od)}
        for rel in sorted(set(files) | set(old_files)):
            if Path(rel).suffix.lower() not in CODE_EXT or is_test_file(rel):
                continue
            t = read_text_or_none(files[rel]) if rel in files else ""
            ot = read_text_or_none(old_files[rel]) if rel in old_files else None
            if t is None:
                continue
            if rel.endswith(".py"):
                try:
                    now = py_sites(t)
                except SyntaxError:
                    items.append({"where": f"{rel}", "call": "file does not parse", "what": "cannot be scanned; review by hand"})
                    continue
                try:
                    old = py_sites(ot) if ot else []
                except SyntaxError:
                    old = []
                old_units = {s["unit"]: s["unit_src"] for s in old}
                for s in now:
                    changed = since is not None and old_units.get(s["unit"]) != s["unit_src"]
                    if only_changed and not changed:
                        continue
                    items.append({"where": f"{rel}:{s['line']} in {s['unit']}", "call": s["call"],
                                  "what": ("changed since the last check; " if changed else "") +
                                          "can delete, overwrite, move or rename"})
                if only_changed:
                    now_units = {s["unit"] for s in now}
                    for s in old:
                        if s["unit"] not in now_units:
                            items.append({"where": f"{rel} (removed) {s['unit']}", "call": s["call"],
                                          "what": "removed: check that what it guarded is still guarded"})
            else:
                old_lines = set((ot or "").splitlines())
                for i, line in enumerate(t.splitlines(), 1):
                    if TEXT_DANGER.search(line):
                        changed = since is not None and line not in old_lines
                        if only_changed and not changed:
                            continue
                        items.append({"where": f"{rel}:{i}", "call": line.strip()[:120],
                                      "what": ("changed; " if changed else "") + "can delete, overwrite, move or rename"})
    for i, it in enumerate(items, 1):
        it["id"] = f"D{i}"
    return items


def danger_list_file(run: Path, seq: int, items: list, name: str) -> str:
    if not items:
        return "none found by the script (you must still look for any it missed)"
    body = "\n".join(f"{it['id']} | {it['where']} | {it['call']} | {it['what']}" for it in items)
    return write_brief_file(run, f"danger-{name}-{seq}.md", body + "\n").as_posix()


def site_key(d: dict) -> str:
    """The same dangerous call across versions: file and unit without the line number, and the call text."""
    where = re.sub(r":\d+", "", d.get("where", ""))
    return f"{where}|{d.get('call', '')}"


def open_findings(reg: dict, states=("open", "unresolved")) -> list:
    return [it for it in reg["items"] if it["state"] in states]


# ---------- report ----------

COLORS = {"impossible": "bad", "restore": "bad", "passed": "ok", "settled": "ok", "verified": "ok", "skipped": "skip",
          "todo": "todo", "capped": "bad", "stalled": "bad", "kept": "skip"}


def svg_graph(graph: dict, st: dict) -> str:
    """Draw the graph to be read left to right: one column per step, links between neighbours, send-backs underneath."""
    lv = levels(graph)
    nodes = by_id(graph)
    cols: dict = {}
    for n in graph["nodes"]:
        cols.setdefault(lv[n["id"]], []).append(n["id"])
    longest = max(len(n.get("role") or n["kind"]) for n in graph["nodes"])
    bw = int(max(170, min(280, 30 + 6.8 * max(longest, max(len(n["id"]) for n in graph["nodes"])))))
    fit = int((bw - 24) / 6.8)
    bh, gx, gy, pad, top = 50, 96, 24, 36, 30
    rows = max(len(v) for v in cols.values())
    pos = {}
    for c, ids in cols.items():
        off = (rows - len(ids)) * (bh + gy) / 2
        for r, i in enumerate(ids):
            pos[i] = (pad + c * (bw + gx), pad + top + off + r * (bh + gy))
    floor = pad + top + rows * bh + (rows - 1) * gy
    backs = [(n["id"], bt) for n in graph["nodes"] for bt in back_list(n)]
    far = [(a, t) for a, t in backs if lv[a] - lv[t] != 1]
    width = pad * 2 + len(cols) * bw + (len(cols) - 1) * gx
    height = floor + (24 + 14 * len(far) if far else 0) + pad
    parts = [f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="The work graph, read left to right" xmlns="http://www.w3.org/2000/svg">',
             '<style>.arrowb{fill:var(--acc,#3b5b7a)}.edge.back{stroke-linejoin:round}</style>'
             '<defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
             '<path d="M0,0 L10,5 L0,10 z" class="arrow"/></marker>'
             '<marker id="arrb" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
             '<path d="M0,0 L10,5 L0,10 z" class="arrowb"/></marker></defs>']
    for c in sorted(cols):
        parts.append(f'<text class="ns" x="{pad + c * (bw + gx) + bw / 2}" y="{pad + 8}">Step {c + 1}</text>')
    # Forward links: only the nearest one. A link is left out when a longer path already says the same thing.
    for n in graph["nodes"]:
        x2, y2 = pos[n["id"]]
        needs = n.get("needs", [])
        for d in needs:
            if any(o != d and d in ancestors(graph, o) for o in needs):
                continue
            x1, y1 = pos[d]
            sx, sy, tx, ty = x1 + bw, y1 + bh * 0.42, x2 - 2, y2 + bh * 0.42
            mx = (sx + tx) / 2
            parts.append(f'<path class="edge" d="M{sx},{sy} C{mx},{sy} {mx},{ty} {tx},{ty}" marker-end="url(#arrb)"/>'.replace("arrb", "arr"))
    # Send-backs: leave the left side of a block, run in the gap between columns, enter the right side of the target.
    lane = 0
    for a, t in backs:
        xs, ys = pos[a]
        xt, yt = pos[t]
        sy, ty = ys + bh * 0.8, yt + bh * 0.8
        if lv[a] - lv[t] == 1:
            bus = xs - gx * 0.38
            d = f"M{xs},{sy} H{bus} V{ty} H{xt + bw + 3}"
        else:
            out, into = xs - gx * 0.25, xt + bw + gx * 0.25
            ly = floor + 22 + 14 * lane
            lane += 1
            d = f"M{xs},{sy} H{out} V{ly} H{into} V{ty} H{xt + bw + 3}"
        parts.append(f'<path class="edge back" d="{d}" marker-end="url(#arrb)"/>')
    for n in graph["nodes"]:
        x, y = pos[n["id"]]
        s = st[n["id"]]
        cls = COLORS.get(s["state"], "todo")
        who = n.get("role") or {"verify": "final check", "gate": "your sign-off", "improve": "improve loop"}.get(n["kind"], n["kind"])
        tries = f" · {s['attempts']}x" if s["attempts"] else ""
        room = fit - len(tries)
        who = who if len(who) <= room else who[:room - 1].rstrip() + "…"
        name = n["id"] if len(n["id"]) <= fit - 4 else n["id"][:fit - 5] + "…"
        parts.append(f'<g><title>{html.escape(n["job"])}</title>'
                     f'<rect class="node {cls}" x="{x}" y="{y}" width="{bw}" height="{bh}" rx="8"/>'
                     f'<text class="nl" x="{x + bw / 2}" y="{y + 21}">{html.escape(name)}</text>'
                     f'<text class="ns" x="{x + bw / 2}" y="{y + 38}">{html.escape(who + tries)}</text></g>')
    parts.append("</svg>")
    return "".join(parts)


def computed_result(run: Path, card: dict, graph: dict, ledger: list, st: dict) -> dict:
    """The outcome, the request fit and each done test, worked out from the agents' returns and the findings
    registry. Every finding must be verified by a later check or waived by the user; nothing closes by silence.
    A critical finding still open, or a broken invariant on the version handed over, blocks release."""
    verify = get_verify(graph)
    vents = [e for e in ledger if e.get("node") == verify["id"] and e.get("verdict") in ("pass", "partial", "fail")]
    v = vents[-1] if vents else {}
    parsed = v.get("parsed") or {}
    fixes = [e for e in ledger if e.get("corrected") and e.get("open") is not None]
    fchecks = [e for e in ledger if e.get("fixcheck")]
    fit = parsed.get("fit") or v.get("fit") or "no"
    fit_by = "the final check"
    tests = {}
    for t in card["tests"]:
        got = (parsed.get("tests") or {}).get(str(t["n"]))
        tests[t["n"]] = got or {"result": "fail", "evidence": "no ruling from the final check"}
    for fc in fchecks:
        for n, t in (fc.get("tests") or {}).items():
            if int(n) in tests:
                tests[int(n)] = dict(t, evidence="after the fix: " + t.get("evidence", ""))
        if fc.get("fit"):
            fit, fit_by = fc["fit"], "the last fix check"
    reg = load_findings(run)
    still = [it for it in reg["items"] if it["state"] not in CLOSED]
    for_user = [it for it in reg["items"] if it["state"] == "for user"]
    why = []
    work = [n for n in graph["nodes"] if n["kind"] != "verify"]
    if any(st[n["id"]]["state"] not in SATISFIED for n in work):
        why.append("a block did not finish")
    if not v:
        why.append("no final check is on record")
    if unverified_repair(ledger):
        why.append("nothing independent checked the last fix")
    if not rerun_current(run, graph, ledger):
        why.append("the saved checks and command checks were not run on the version handed over")
    else:
        cur = current_rerun(run, graph, ledger)
        failing = [r for r in (cur.get("results", []) if cur else []) if r.get("exit") != 0
                   and r.get("script") != "invariants.py"]
        if failing:
            why.append("check(s) fail on the version handed over: " + "; ".join(
                (r.get("how") or r["script"]) + f" exit {r['exit']}" for r in failing))
    if fit != "yes":
        why.append(f"{fit_by} rules the request fit '{fit}'")
    if still:
        by = {s_: [it["id"] for it in still if it["severity"] == s_] for s_ in SEVERITIES}
        why.append("open findings: " + "; ".join(f"{s_} {', '.join(ids)}" for s_, ids in by.items() if ids))
    bad_tests = [n for n, t in tests.items() if t.get("result") != "pass"]
    if bad_tests:
        why.append(f"done test(s) {', '.join(map(str, bad_tests))} not passed")
    cc = cover_counts(load_cover(run))
    if cc["missing"] or cc["wrong"] or cc["open"] or cc["left"]:
        why.append(f"{cc['missing'] + cc['wrong'] + cc['open'] + cc['left']} coverage item(s) not in the result")
    rel_state, rel_why = release_state(run, graph, ledger, reg)
    gate = rel_state + (": " + "; ".join(rel_why) if rel_why else "")
    if fit == "no":
        outcome = "not met"
        why.insert(0, f"{fit_by} says the result is not what the request asked for")
    elif rel_state == "BLOCKED":
        outcome = "not met"
        why.insert(0, "release: BLOCKED, do not use this as it is (" + "; ".join(rel_why) + ")")
    else:
        if rel_state == "UNVERIFIED":
            why.append("release: UNVERIFIED (" + "; ".join(rel_why) + ")")
        outcome = "met" if not why else "partly"
    viol = [e for e in ledger if e.get("node") == "_violation"]
    tries = [e for e in ledger if e.get("node") == "_refused" and e.get("violation")]
    harness = [e for e in ledger if e.get("node") == "_note" and e.get("harness")]
    blocked = [e for e in ledger if e.get("blocked")]
    unsettled = [it for it in still if it["category"].startswith("unsettled")]
    incomplete = (not parsed) or unverified_repair(ledger) or bool(unsettled) or bool(blocked) \
        or not rerun_current(run, graph, ledger)
    dims = {
        "goal outcome": outcome,
        "release gate": gate,
        "release": rel_state,
        "execution compliance": ("violated" if viol else "no violation seen") +
                                (f"; {len(viol)} unexplained change(s) to the work" if viol else "") +
                                (f"; {len(tries)} refused attempt(s) to step outside a role" if tries else ""),
        "verification completeness": "incomplete" if incomplete else "complete",
        "findings": f"{len(reg['items'])} recorded, {sum(1 for it in reg['items'] if it['state'] == 'verified')} verified, "
                    f"{len(still)} open, {len(for_user)} handed to you, {sum(1 for it in reg['items'] if it['state'] == 'waived')} waived",
        "enforcement": "soft: the script sees each artifact between its own commands; a change made and undone in between is invisible",
        "harness": ("assisted: " + "; ".join(e.get("note", "") for e in harness)) if harness else "independent",
        "comparability": "not stated",
    }
    sep = {c: [it for it in reg["items"] if it.get("category") == c] for c in SEPARATE_CATS}
    if any(sep.values()):
        dims["outside the established scope (offered separately, not blocking)"] = "; ".join(
            f"{len(v)} {c}{'s' if len(v) != 1 else ''}: " + " | ".join(f"{it['id']} {it['text'][:90]}" for it in v[:4])
            for c, v in sep.items() if v)
    rv = [e for e in ledger if e.get("node") == "_reverted"]
    if rv:
        dims["repairs set aside"] = "; ".join(f"{e['rejected']} broke {', '.join(e['broke'])}; restored {e['restored']}" for e in rv)
    cost = cost_by_role(run, ledger)
    if cost:
        dims["cost (observed, no limit)"] = "; ".join(
            f"{r_}: {c['calls']} call(s), {c['tokens']} tokens, {c['seconds']:.0f} s, {c['tools']} tool calls, "
            f"{c['defects']} defect(s) found" + (f" ({c['per_million_tokens']} per million tokens)" if c["per_million_tokens"] is not None else "")
            for r_, c in cost.items())
    ing = sorted((run / "ingest").glob("*.json")) if (run / "ingest").is_dir() else []
    if ing:
        tot = {}
        for f_ in ing:
            for k_, v_ in json.loads(f_.read_text(encoding="utf-8")).items():
                if isinstance(v_, int) and not isinstance(v_, bool):
                    tot[k_] = tot.get(k_, 0) + v_
        dims["ingestion"] = ingest_line(tot) + f" across {len(ing)} return(s)"
    return {"outcome": outcome, "release": rel_state, "release_why": rel_why, "fit": fit, "fit_evidence": "; ".join(parsed.get("mismatches") or []) or "none",
            "tests": tests, "why": why, "dims": dims,
            "open_claims": [f"{it['id']} [{it['severity']}; {it['state']}] {it['text']}" for it in still + for_user]}


def cmd_report(run: Path, _args) -> str:
    card, graph = load_card(run), load_graph(run)
    integrity_scan(run, graph)
    lim = limits_of(card, graph)
    ledger = read_ledger(run)
    st = all_states(run, graph, ledger, lim)
    if changed_since_seal(run, ledger):
        raise Fail("report: " + drift_message(changed_since_seal(run, ledger)))
    sp = run / "summary.json"
    if not sp.is_file():
        raise Fail("report: summary.json not found; write it first (references/report.md)")
    summ = json.loads(sp.read_text(encoding="utf-8-sig"))
    verify = get_verify(graph)
    if not any(x.get("node") == verify["id"] and x.get("verdict") in ("pass", "partial", "fail") for x in ledger):
        raise Fail("report: the final check has no recorded verdict; run it first")
    if not str(summ.get("deliverable", "")).strip():
        raise Fail("report: summary.json needs 'deliverable': the path or link of the finished thing named on the card")
    res = computed_result(run, card, graph, ledger, st)
    for key, mine in (("outcome", summ.get("outcome")), ("request_fit", (summ.get("request_fit") or {}).get("result")
                                                           if isinstance(summ.get("request_fit"), dict) else summ.get("request_fit"))):
        want = res["outcome"] if key == "outcome" else res["fit"]
        if mine not in (None, "", want):
            raise Fail(f"report: summary.json says {key} '{mine}', but the checkers' returns give '{want}' "
                       f"({'; '.join(res['why']) or 'every condition met'}). Remove the field or correct it; the script decides")
    if isinstance(summ.get("tests"), list):
        for t in summ["tests"]:
            got = res["tests"].get(t.get("n"), {}).get("result")
            if isinstance(t, dict) and t.get("result") not in (None, got):
                raise Fail(f"report: summary.json gives done test {t.get('n')} as '{t.get('result')}', the checkers' "
                           f"returns give '{got}'. Only the fix check's ruling moves a test")
    summ["outcome"], fit = res["outcome"], {"result": res["fit"], "evidence": res["fit_evidence"]}
    comp = summ.get("comparability")
    if isinstance(comp, dict) and comp.get("status"):
        res["dims"]["comparability"] = f"{comp['status']}: {comp.get('why', '')}".strip(": ")
    results = res["tests"]
    reqp = run / "request.md"
    request_text = reqp.read_text(encoding="utf-8-sig").strip() if reqp.is_file() else "(request.md is missing)"
    e = html.escape
    uc = summ.get("user_checks") or []
    if not isinstance(uc, list) or any(not isinstance(x, dict) or not x.get("what") or not x.get("how") for x in uc):
        raise Fail("report: summary.json user_checks must be a list of {what, how}: what no agent could run, and the exact "
                   "steps or commands for the user to run it")
    user_checks = ("" if not uc else "<div class=\"usercheck\"><strong>For you to check</strong> (no agent could run these):<ul>"
                   + "".join(f"<li>{e(str(x['what']))}<br><code>{e(str(x['how']))}</code></li>" for x in uc) + "</ul></div>")
    work_nodes = [n for n in graph["nodes"] if n["kind"] != "verify"]
    unfinished = [n["id"] for n in work_nodes if st[n["id"]]["state"] not in SATISFIED]
    used = calls_used(ledger)
    weak = [n["id"] for n in work_nodes if st[n["id"]]["state"] == "kept"]
    if unfinished:
        stop = "Stopped early: " + ", ".join(f"{i} ({st[i]['state']})" for i in unfinished)
        if used >= lim["agent_calls"]:
            stop += " · agent-call budget reached"
    else:
        stop = "Every block settled"
    if weak:
        stop += " · kept as they stand after failing their check: " + ", ".join(f"{i} ({st[i]['note']})" for i in weak)
    if summ.get("checked_in_session"):
        stop += " · checked in the same session, not by a separate agent"
    if res["why"]:
        stop += " · outcome set by: " + "; ".join(res["why"])
    still_open = open_questions(ledger)
    if still_open:
        stop = (f"{len(still_open)} question(s) to you are still open: "
                + "; ".join(str(q.get("note", "")) for q in still_open) + " · " + stop)
    tests_rows = "".join(
        f'<tr><td>{t["n"]}</td><td>{e(t["text"])}</td>'
        f'<td><span class="pill {e(str(results[t["n"]].get("result", "")).replace(" ", ""))}">{e(str(results[t["n"]].get("result", "")))}</span></td>'
        f'<td>{e(str(results[t["n"]].get("evidence", "")))}</td></tr>' for t in card["tests"])
    counts: dict = {}
    led_rows = []
    labels = {"_ask": "question", "_note": "user note", "_seal": "run files", "_lock": "session", "_count": "count", PLAN: "plan review"}
    for x in ledger:
        if x.get("verdict") in ("started", "sealed"):
            continue
        if x.get("verdict") in ("pass", "fail", "step") and not x.get("preflight"):
            counts[x["node"]] = counts.get(x["node"], 0) + 1
        v = x.get("verdict", "")
        if v == "void":
            v = "reviewer verdict set aside"
        x = dict(x, node=labels.get(x.get("node"), x.get("node", "")) + (f" {x['qid']}" if x.get("qid") else ""))
        if v == "step":
            v = "keep" if x.get("kept") else "revert"
        if x.get("preflight"):
            v = "baseline" if x.get("score") is not None else v + " (preflight)"
        score = "" if x.get("score") is None else str(x["score"])
        led_rows.append(f'<tr><td>{e(x.get("ts", ""))}</td><td>{e(x["node"])}</td><td>{e(v)}</td>'
                        f'<td>{counts.get(x["node"], "")}</td><td>{e(score)}</td><td>{e(x.get("note", ""))}</td></tr>')
    changed = "".join(f"<li>{e(c)}</li>" for c in summ.get("changed", [])) or "<li>Nothing changed after approval.</li>"
    files = f"<li><strong>Deliverable:</strong> <code>{e(str(summ['deliverable']))}</code></li>" + "".join(
        f"<li><code>{e(f)}</code></li>" for f in summ.get("result_files", []))
    most = max([st[n["id"]]["attempts"] for n in graph["nodes"]] or [0])
    tpl = (Path(__file__).resolve().parent.parent / "assets" / "report-template.html").read_text(encoding="utf-8-sig")
    fill = {
        "TITLE": e(card["goal"][:90]),
        "GOAL": e(card["goal"]),
        "REQUEST": e(request_text),
        "FIT": e(fit["result"]),
        "FIT_CLASS": {"yes": "pass", "partly": "partial", "no": "fail"}[fit["result"]],
        "FIT_EVIDENCE": e(str(fit.get("evidence", ""))),
        "HEADLINE": e(summ.get("headline", "")),
        "OUTCOME": e(summ["outcome"]),
        "OUTCOME_CLASS": e(summ["outcome"].replace(" ", "")),
        "STOP": e(stop),
        "NEXT": e(summ.get("next", "")),
        "USER_CHECKS": user_checks,
        "DIMENSIONS": "".join(f"<tr><th>{e(k)}</th><td>{e(str(v))}</td></tr>" for k, v in res["dims"].items())
                      + "".join(f"<tr><th>not settled</th><td>{e(x)}</td></tr>" for x in res["open_claims"]),
        "TESTS": tests_rows,
        "GRAPH": svg_graph(graph, st),
        "LEDGER": "".join(led_rows),
        "LIMITS": (f"<li>Agent calls: {used} of {lim['agent_calls']}</li>"
                   f"<li>Most passes on one block: {most} (limit {lim['passes_per_block']} unless a block set its own)</li>"
                   f"<li>Blocks: {len(graph['nodes'])}, structure: {e(str(graph.get('rung', '')))}</li>"),
        "CHANGED": changed,
        "FILES": files or "<li>None listed.</li>",
        "CARD": e(card["text"]),
        "MADE": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    for k, v in fill.items():
        tpl = tpl.replace("{{" + k + "}}", v)
    out = run / "report.html"
    out.write_text(tpl, encoding="utf-8", newline="\n")
    for k, v in res["dims"].items():
        print(f"{k}: {v}")
    return (f"report: wrote {out} ({summ['outcome']}; {stop.lower()}). "
            f"Send the user this file and the deliverable themselves, not their paths")


def main() -> int:
    ap = argparse.ArgumentParser(description="goal-graph state keeper")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("validate", "estimate", "next", "status", "report", "draw", "rerun"):
        p = sub.add_parser(name)
        p.add_argument("--dir", required=True)
    bf = sub.add_parser("brief")
    bf.add_argument("--dir", required=True)
    bf.add_argument("--for", dest="what", required=True, help="worker, check, final, fix, fixcheck, impossible or audit")
    bf.add_argument("--node", default="")
    rt = sub.add_parser("retire")
    rt.add_argument("--dir", required=True)
    rt.add_argument("--script", required=True)
    rt.add_argument("--quote", default="")
    fd = sub.add_parser("finding")
    fd.add_argument("--dir", required=True)
    fd.add_argument("--waive", default="")
    fd.add_argument("--scope", default="", help="mark a finding out of scope on words of the request that rule its condition out")
    fd.add_argument("--quote", default="")
    fd.add_argument("--because", default="", help="with --scope: why the finding's condition falls under the quoted limit")
    fd.add_argument("--in-scope", default="", help="settle a scope conflict as required, on words of the request (--quote)")
    co = sub.add_parser("cost")
    co.add_argument("--dir", required=True)
    co.add_argument("--role", required=True)
    co.add_argument("--node", default="")
    co.add_argument("--tokens", type=int, default=0)
    co.add_argument("--seconds", type=float, default=0.0)
    co.add_argument("--tools", type=int, default=0)
    ci = sub.add_parser("cites")
    ci.add_argument("--dir", required=True)
    ci.add_argument("--fetch", action="store_true", help="fetch each page and look for the copied sentence")
    ct = sub.add_parser("count")
    ct.add_argument("--dir", required=True)
    ct.add_argument("--step", required=True)
    ct.add_argument("--in", dest="n_in", type=int, required=True)
    ct.add_argument("--out", dest="n_out", type=int, required=True)
    ct.add_argument("--rule", required=True)
    pl = sub.add_parser("plan")
    pl.add_argument("--dir", required=True)
    pl.add_argument("--note", default="")
    pl.add_argument("--calls", type=int, default=None)
    ft = sub.add_parser("fit")
    ft.add_argument("--dir", required=True)
    ft.add_argument("--verdict", default=None)
    ft.add_argument("--signals", required=True, help="five values, good or poor, comma separated")
    ft.add_argument("--user-chose", dest="user_chose", action="store_true")
    ft.add_argument("--choice", required=True)
    ft.add_argument("--built-on", dest="built_on", action="store_true",
                    help="the request says later work will be built on a pick or decision this run makes")
    ft.add_argument("--note", default="")
    sz = sub.add_parser("size")
    sz.add_argument("--dir", required=True)
    sz.add_argument("--size", required=True, help="S, M or L")
    sz.add_argument("--note", default="")
    sz.add_argument("--user-chose", dest="user_chose", action="store_true", help="the user set the size or the limit")
    sz.add_argument("--no-draft", dest="no_draft", default="", help="why no coverage list applies (a goal that only moves a number on something that exists)")
    sz.add_argument("--no-list", dest="no_draft", default="", help="same as --no-draft")
    cv = sub.add_parser("cover")
    cv.add_argument("--dir", required=True)
    cv.add_argument("--file", default="", help="a worker's list, one item per line starting with '- ' ('- [not mine] ...' for items outside its part)")
    cv.add_argument("--add", default="", help="one more item a checker named")
    cv.add_argument("--by", default="", help="who named it and from what source")
    cv.add_argument("--mark", default="", help="rulings, e.g. C1=covered,C2=missing,C3=wrong")
    cv.add_argument("--exclude", default="", help="ids the user's own words rule out")
    cv.add_argument("--quote", default="", help="the user's words, from request.md or a recorded answer")
    cv.add_argument("--fixed", default="", help="ids the fix call closed")
    cv.add_argument("--evidence", default="", help="a line now in the result that shows it")
    cv.add_argument("--where", default="", help="file or folder to search for the evidence, relative to the run (default: the deliverable)")
    cv.add_argument("--left", default="", help="ids that are not in the result and will be named as left out")
    cv.add_argument("--note", default="")
    gd = sub.add_parser("guard")
    gd.add_argument("--dir", required=True)
    gd.add_argument("--path", required=True)
    sp = sub.add_parser("start")
    sp.add_argument("--dir", required=True)
    sp.add_argument("--node", required=True, help="one block id, or several separated by commas")
    sp.add_argument("--note", default="")
    ro = sub.add_parser("reopen")
    ro.add_argument("--dir", required=True)
    ro.add_argument("--node", required=True)
    ro.add_argument("--note", default="")
    ak = sub.add_parser("ask")
    ak.add_argument("--dir", required=True)
    ak.add_argument("--id", required=True, help="a short name for the question")
    ak.add_argument("--question", required=True)
    ak.add_argument("--holds", default="", help="block ids that must wait for the answer, comma separated")
    an = sub.add_parser("answer")
    an.add_argument("--dir", required=True)
    an.add_argument("--id", required=True)
    an.add_argument("--answer", required=True)
    nt = sub.add_parser("note")
    nt.add_argument("--dir", required=True)
    nt.add_argument("--text", required=True)
    nt.add_argument("--for", dest="blocks", default="")
    nt.add_argument("--harness", action="store_true", help="whoever launches the agents stepped in; the run is marked assisted")
    am = sub.add_parser("amend")
    am.add_argument("--dir", required=True)
    am.add_argument("--file", required=True)
    am.add_argument("--note", default="")
    cl = sub.add_parser("claim")
    cl.add_argument("--dir", required=True)
    cl.add_argument("--session", required=True)
    cl.add_argument("--take", action="store_true")
    r = sub.add_parser("record")
    r.add_argument("--dir", required=True)
    r.add_argument("--node", required=True)
    r.add_argument("--verdict", default=None)
    r.add_argument("--note", default="")
    r.add_argument("--calls", type=int, default=None)
    r.add_argument("--score", type=float, default=None)
    r.add_argument("--preflight", action="store_true")
    r.add_argument("--deferred", action="store_true", help="a retry whose named faults the final check will rule on")
    r.add_argument("--errors", default=None, help="the reviewer's KNOWN ERRORS line: 'none' or the list")
    r.add_argument("--notes", default=None, help="reviewer pass: the reviewer's NOTES sorted, as errors/wording counts, e.g. 0/2")
    r.add_argument("--adds", type=int, default=0, help=argparse.SUPPRESS)
    r.add_argument("--not-fixed", dest="not_fixed", type=int, default=None, help="with 'fixcheck': fixed items the check found not fixed")
    r.add_argument("--open", type=int, default=None, help="with 'corrected': findings the fix call did not close")
    r.add_argument("--doubts", default="", help="the worker's least-sure items and how each was settled")
    r.add_argument("--fit", default=None, help="final check only: its REQUEST FIT line")
    r.add_argument("--false", type=int, default=None, help="final check only: number of FALSE STATEMENTS listed")
    r.add_argument("--missing", type=int, default=0, help="final check only: number of MISSING REQUIRED items listed")
    r.add_argument("--also", default="", help="with 'corrected': other blocks whose files the same pass corrected")
    r.add_argument("--from", dest="from_file", default="", help="the checker's own return file; it sets the verdict, counts and rulings")
    r.add_argument("--back", nargs="?", const=True, default=False,
                   help="on fail, reopen this block's back_to block (name it when there are several)")
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    for name, parser in sub.choices.items():
        if name != "claim":
            parser.add_argument("--session", default=None, help="your session name, once the run is claimed")
    args = ap.parse_args()
    run = Path(args.dir).expanduser().resolve()
    try:
        if not run.is_dir():
            raise Fail(f"run folder not found: {run}")
        if args.cmd in WRITES:
            check_lock(run, args.session)
        line = {"validate": cmd_validate, "estimate": cmd_estimate, "next": cmd_next,
                "record": cmd_record, "status": cmd_status, "report": cmd_report, "guard": cmd_guard, "plan": cmd_plan, "draw": cmd_draw, "count": cmd_count,
                "start": cmd_start, "reopen": cmd_reopen, "ask": cmd_ask, "answer": cmd_answer,
                "note": cmd_note, "amend": cmd_amend, "claim": cmd_claim, "fit": cmd_fit, "size": cmd_size, "cover": cmd_cover,
                "brief": cmd_brief, "cites": cmd_cites, "rerun": cmd_rerun, "finding": cmd_finding, "retire": cmd_retire, "cost": cmd_cost}[args.cmd](run, args)
        for n_ in NOTES:
            print(f"NOTE {n_}")
        print(line)
        return 0
    except Fail as e:
        print(f"FAILED {e}")
        try:
            if args.cmd in WRITES and (run / "ledger.jsonl").is_file():
                msg = str(e)
                role = any(k in msg for k in ("You do not retype", "Nobody types a ruling", "brief was edited",
                                              "its brief was edited", "not the return file of any brief"))
                append_ledger(run, {"node": "_refused", "verdict": "refused", "calls": 0, "hash": None, "cmd": args.cmd,
                                    "violation": role, "note": msg[:300]})
        except OSError:
            pass
        return 1
    except (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration) as e:
        print(f"FAILED {args.cmd}: {type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
