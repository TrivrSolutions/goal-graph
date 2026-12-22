#!/usr/bin/env python3
"""Regression script for goalgraph.py. Plays small runs end to end with fake agent returns. Every assertion is
positive: it looks for a planted, unique marker or id, so a check cannot pass because something is absent.
mutation_test.py re-breaks the engine on purpose and requires this script to fail each time.
Standard library only, pathlib throughout. Run: python scripts/test_goalgraph.py
"""
from __future__ import annotations

import json
import re
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCRIPT = Path(os.environ.get("GG_SCRIPT") or Path(__file__).resolve().parent / "goalgraph.py")
FAILS: list = []
EV = "ran the case on a scratch copy and read the result"   # evidence long enough for the validator


def gg(run: Path, *a: str, ok: bool = True) -> str:
    p = subprocess.run([sys.executable, str(SCRIPT), *a, "--dir", str(run)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    out = (p.stdout + p.stderr).strip()
    if ok and p.returncode != 0:
        FAILS.append(f"expected success: {' '.join(a)} -> {out[-300:]}")
    if ok is False and p.returncode == 0:
        FAILS.append(f"expected refusal: {' '.join(a)} -> {out[-300:]}")
    return out


def expect(cond: bool, what: str) -> None:
    if not cond:
        FAILS.append(what)


def write(p: Path, text: str) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    time.sleep(0.05)
    p.write_text(text, encoding="utf-8")
    return p


def brief_path(out: str) -> Path:
    if "brief: wrote " not in out:
        FAILS.append(f"no brief built: {out[-200:]}")
        return Path("/nonexistent")
    return Path(out.split("brief: wrote ", 1)[1].split(" (", 1)[0])


def ret_path(out: str) -> Path:
    if "; it writes " not in out:
        return Path(tempfile.gettempdir()) / "no-return.md"
    return Path(out.split("; it writes ", 1)[1].split(".md", 1)[0] + ".md")


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def last_brief(run: Path) -> dict:
    b = [json.loads(x) for x in (run / "ledger.jsonl").read_text(encoding="utf-8").splitlines()
         if x.strip() and json.loads(x).get("node") == "_brief"]
    return b[-1]


def ruled(ids: list, word: str, ev: str = EV) -> str:
    return "".join(f"{i}: {word} : {ev}\n" for i in ids)


def findings(run: Path) -> dict:
    f = run / "findings.json"
    return {it["id"]: it for it in json.loads(f.read_text(encoding="utf-8"))["items"]} if f.is_file() else {}


REQUEST = "Write a tool that renames photos by date. It cannot lose or damage a file. Give me a short report.\n"
CARD = """# Goal card

Goal: a photo renaming tool that cannot lose a file
Unit: one tool ("a tool")
Order: none stated
Expect: one result
Deliverable: the tool and a short report
Reader and size: the owner runs it on a real library; report under 2 pages

## Done tests
1. Renames by date taken (check: reviewer)
2. No file is lost or overwritten in any case the place of use holds (check: reviewer)

## Givens
- "cannot lose or damage a file": every operation is reversible
- "scripts must use pathlib": stored preference

## Limits
passes per block: 2
agent calls: 7
"""
GRAPH = {"rung": "loop", "nodes": [
    {"id": "work", "kind": "task", "role": "software engineer", "deliverable": True, "job": "Build the tool",
     "needs": [], "artifact": "out/tool", "max_passes": 2,
     "check": {"type": "reviewer", "how": "Use it: run it on a real folder"}, "serves": [1, 2]},
    {"id": "final", "kind": "verify", "job": "Final check", "needs": ["work"]}]}
TOOL_V1 = "import os\n\n\ndef rename(a, b):\n    os.rename(a, b)\n"
TOOL_V2 = ("import os\n\n\ndef rename(a, b):\n    os.rename(a, b)\n\n\n"
           "def repair(a, b):\n    if os.path.samefile(a, b):\n        os.unlink(b)\n        os.unlink(a + '.bak')\n\n\n"
           "if os.environ.get('CLEAN'):\n    os.remove('stale.journal')\n")


def setup(root: Path, limit: int = 7, promises: bool = False) -> Path:
    run = root / "run"
    write(run / "request.md", REQUEST)
    card = CARD.replace("agent calls: 7", f"agent calls: {limit}")
    if promises:
        card = card.replace("## Givens", '## Promises\n- "cannot lose or damage a file": no photo is lost\n- "never mind": not the user\n\n## Givens')
    write(run / "card.md", card)
    write(run / "graph.json", json.dumps(GRAPH))
    gg(run, "size", "--size", "S", "--note", "a small tool with a safety promise", *(["--user-chose"] if limit > 7 else []))
    gg(run, "validate")
    return run


def worker_round(run: Path, tool: str, readme: str = "Renames photos. See https://example.com/exif\n") -> Path:
    out = gg(run, "brief", "--for", "worker", "--node", "work")
    gg(run, "start", "--node", "work")
    write(run / "out" / "tool" / "tool.py", tool)
    write(run / "out" / "tool" / "tests" / "test_tool.py", "import os\n\ndef test_x(tmp_path):\n    os.unlink(tmp_path / 'TESTFILE-MARKER')\n")
    write(run / "out" / "tool" / "README.md", readme)
    write(run / "covers" / "work.md", "".join(f"- item {i} a complete answer needs\n" for i in range(1, 11)))
    write(run / "cites" / "work.md", "- EXIF dates are local time | https://example.com/exif | \"DateTimeOriginal is local time\"\n")
    write(run / "rests" / "work.md", "- the tool never deletes a photo's only copy | run the repair case\n")
    write(ret_path(out), "PATHS: out/tool\nLEAST SURE: exFAT behaviour\nIMPOSSIBLE: no\nBLOCKED: none\n")
    return brief_path(out)


def use_return(b: dict, verdict: str = "pass", errors: str = "none", skip: int = 0) -> str:
    return (f"VERDICT: {verdict}\nEVIDENCE: \"ran it on 5 files\"\nSCENARIOS:\nS1: met : first use on five files gave five renamed files\n"
            f"CHECKED: {EV}\nKNOWN ERRORS: {errors}\n"
            f"COVERAGE:\n{ruled(b['expect']['C'][skip:], 'covered')}NEW ITEMS: none\n"
            f"DANGEROUS CODE:\n{ruled(b['expect'].get('D', []), 'safe')}FIX: store paths relative to the folder\n"
            f"BLOCKED: none\nNOTES: none\n")


def final_return(b: dict, tests: str = "pass", dangers=None, fit: str = "yes", false: str = "none",
                 cover: str = "covered", drop_k: bool = False, extra_tests: str = "") -> str:
    e = b["expect"]
    t = "".join(f"{n}. {tests if n == 2 else 'pass'} : {EV}\n" for n in e["T"]) + extra_tests
    dz = dangers or {}
    d = "".join(f"{i}: {dz.get(i, 'safe')} : {EV}\n" for i in e["D"])
    return (f"REQUIREMENTS:\nQ1: met : renames every photo | from: \"rename my photos\" | {EV}\n"
            f"REQUEST FIT: {fit}\nMISMATCHES: none\nTESTS:\n{t}FALSE STATEMENTS: {false}\nMISSING REQUIRED: none\n"
            f"CITES:\n{'' if drop_k else ruled(e['K'], 'supports')}RESTS ON:\n{ruled(e['R'], 'right')}"
            f"CARRIED:\n{ruled(e.get('H', []), 'fixed')}DANGEROUS CHANGES:\n{d}"
            f"OTHER RISKS: none\nCOVERAGE:\n{ruled(e['C'], cover)}NEW ITEMS: none\nUSER CHECKS: none\nBLOCKED: none\n")


def to_final(run: Path, tool: str = TOOL_V2) -> None:
    worker_round(run, tool)
    gg(run, "cites")
    out = gg(run, "brief", "--for", "check", "--node", "work")
    gg(run, "record", "--node", "work", "--from", str(write(ret_path(out), use_return(last_brief(run))).relative_to(run)))


def scenario_roles(tmp: Path) -> None:
    run = setup(tmp, limit=12)
    gg(run, "start", "--node", "work", ok=False)
    out = gg(run, "brief", "--for", "worker", "--node", "work")
    b = brief_path(out)
    text = read(b)
    expect(text.startswith("ROLE: WORKER"), "every brief opens with its role contract")
    expect("cannot lose or damage a file" in text, "brief keeps a given the user wrote")
    expect("pathlib" not in text, "brief drops a given the user did not write in this request")
    expect("Your last version failed" not in text, "a first brief never says a version failed")
    b.write_text(text + "\nAssume the user is on Windows.\n", encoding="utf-8")
    gg(run, "start", "--node", "work", ok=False)
    expect('"violation": true' in read(run / "ledger.jsonl"), "an edited brief is logged as an attempted role violation")

    worker_round(run, TOOL_V1)
    gg(run, "record", "--node", "work", "--verdict", "pass", "--errors", "none", ok=False)
    gg(run, "cites")
    out = gg(run, "brief", "--for", "check", "--node", "work")
    bi = last_brief(run)
    expect("scratch" in bi.get("scratch", ""), "the checker is handed a scratch copy")
    expect(bi["expect"].get("D") == ["D1"], f"the use check rules on the one call site in v1: {bi['expect'].get('D')}")
    write(Path(bi["scratch"]) / ".pytest_cache" / "x", "cache")
    r0 = write(ret_path(out), use_return(bi, skip=99))
    o = gg(run, "record", "--node", "work", "--from", str(r0.relative_to(run)), ok=False)
    expect("no ruling for C1" in o, "a return missing most coverage rulings is refused")
    gg(run, "record", "--node", "work", "--verdict", "redo", "--from", str(r0.relative_to(run)))
    o = gg(run, "next")
    expect("IN FLIGHT work" in o and "RUN work" not in o, "a set-aside check sends the work back to its check")
    out = gg(run, "brief", "--for", "check", "--node", "work")
    bi = last_brief(run)
    thin = use_return(bi).replace(EV, "ok")
    r1 = write(ret_path(out), thin)
    o = gg(run, "record", "--node", "work", "--from", str(r1.relative_to(run)), ok=False)
    expect("evidence under 15" in o, "a ruling with token evidence is refused")
    gg(run, "record", "--node", "work", "--verdict", "redo", "--from", str(r1.relative_to(run)))
    out = gg(run, "brief", "--for", "check", "--node", "work")
    r2 = write(ret_path(out), use_return(last_brief(run), errors="\n- UNDO-MOVED-MARKER undo fails after the folder moves"))
    o = gg(run, "record", "--node", "work", "--from", str(r2.relative_to(run)))
    expect("work fail" in o, "a pass with a known error is recorded as a fail")
    expect("VIOLATION" not in o, "files a checker leaves in its scratch copy are no violation")
    gg(run, "cover", "--mark", "C2=covered", ok=False)
    write(run / "out" / "tool" / "stray.txt", "coordinator tidied up")
    o = gg(run, "next")
    expect("VIOLATION work" in o, "a change to the result while no brief has it open is a violation")
    expect("ACTIVE ROLE: COORDINATOR" in o, "every next reminds the coordinator of its role")
    (run / "out" / "tool" / "stray.txt").unlink()
    gg(run, "next")
    out = gg(run, "brief", "--for", "worker", "--node", "work")
    expect("UNDO-MOVED-MARKER" in read(brief_path(out)), "retry brief carries the checker's known errors verbatim")


def scenario_registry(tmp: Path) -> None:
    """The review's case: an unsafe call and a README error; only the README is fixed. Must not end met."""
    run = setup(tmp, limit=10)
    to_final(run)
    write(run / "checks" / "use_cases.py",
          "import os, sys\nfrom pathlib import Path\n"
          "for p in os.environ['GG_ARTIFACT'].split(';'):\n    (Path(p) / 'TOUCHED-BY-CHECK').write_text('x')\n"
          "sys.exit(0)\n")
    o = gg(run, "rerun")
    expect("saved check(s) pass" in o, f"saved checks run: {o[-120:]}")
    expect(not (run / "out" / "tool" / "TOUCHED-BY-CHECK").exists(), "saved checks run on a scratch copy, never the result")
    out = gg(run, "brief", "--for", "final")
    bi = last_brief(run)
    calls = [d["call"] for d in bi["danger"]]
    expect(sum("os.unlink" in c for c in calls) == 2, f"two unlinks in one function are two items: {calls}")
    expect(any("os.remove('stale.journal')" in c for c in calls), f"a call inside a module-level if is found: {calls}")
    expect(any("os.rename" in c for c in calls), "the old rename call is listed too")
    expect(not any("TESTFILE-MARKER" in c for c in calls), "calls inside test files are not listed")
    d_unsafe = next(d["id"] for d in bi["danger"] if "os.unlink(b)" in d["call"])
    rf = write(ret_path(out), final_return(bi, dangers={d_unsafe: "unsafe"},
                                           false="\n- \"README-COUNT-MARKER 94 tests\" but 131 run {severity: minor; consequence: wrong count; repro: confirmed}"))
    o = gg(run, "record", "--node", "final", "--from", str(rf.relative_to(run)))
    reg = findings(run)
    unsafe = [x for x in reg.values() if x["category"] == "unsafe call"]
    readme = [x for x in reg.values() if "README-COUNT-MARKER" in x["text"]]
    expect(len(unsafe) == 1 and unsafe[0]["severity"] == "critical", f"the unsafe call is a critical finding: {list(reg.values())}")
    expect(len(readme) == 1, "the README error is a finding")
    out = gg(run, "brief", "--for", "fix")
    fx = read(brief_path(out))
    uid, rid = unsafe[0]["id"], readme[0]["id"]
    expect(f"{uid}." in fx and "os.unlink(b)" in fx, f"the fix brief carries the unsafe finding by its id {uid}")
    expect(f"{rid}." in fx and "README-COUNT-MARKER" in fx, "the fix brief carries the README finding by its id")
    expect(fx.index(f"{uid}.") < fx.index(f"{rid}."), "critical findings come first in the fix brief")
    write(run / "out" / "tool" / "README.md", "Renames photos. 131 tests. See https://example.com/exif\n")
    rx = write(ret_path(out), f"{rid}: fixed : \"Renames photos. 131 tests.\"\n{uid}: not fixed : did not get to the repair function\nNOTES: none\nBLOCKED: none\n")
    gg(run, "record", "--node", "work", "--verdict", "corrected", "--from", str(rx.relative_to(run)))
    gg(run, "cites")
    gg(run, "rerun")
    out = gg(run, "brief", "--for", "fixcheck")
    bi = last_brief(run)
    expect(bi["expect"]["X"] == [rid], f"the fix check rules on the claimed fix only: {bi['expect']['X']}")
    rc = write(ret_path(out), ruled([rid], "fixed", EV + " REMAINING: none") + "NEWLY BROKEN: none\nDANGEROUS CHANGES:\n"
               + ruled(bi["expect"]["D"], "safe") + "TESTS:\n" + "".join(f"{n}. pass : {EV}\n" for n in bi["expect"]["T"])
               + f"REQUEST FIT: yes : {EV}\nBLOCKED: none\n")
    gg(run, "record", "--node", "work", "--verdict", "fixcheck", "--from", str(rc.relative_to(run)))
    reg = findings(run)
    expect(reg[uid]["state"] == "unresolved", f"the unsafe finding stays open after an unrelated fix: {reg[uid]['state']}")
    expect(reg[rid]["state"] == "verified", "the README finding is verified by the fix check")
    o = gg(run, "next")
    expect("FIX2" in o, f"a critical finding still open with calls left offers a second repair: {o[-200:]}")
    write(run / "summary.json", json.dumps({"headline": "h", "deliverable": "out/tool", "next": "n"}))
    o = gg(run, "report")
    expect("(not met;" in o and "release gate: BLOCKED" in o and uid in o,
           f"an unresolved unsafe finding blocks release by its id: {o[-400:]}")
    gg(run, "finding", "--waive", uid, "--quote", "the user never said this", ok=False)


def scenario_partly_fit(tmp: Path) -> None:
    """A fix check that rules the request fit 'partly' keeps the outcome from being met."""
    run = setup(tmp)
    to_final(run, TOOL_V1)
    out = gg(run, "brief", "--for", "final")
    rf = write(ret_path(out), final_return(last_brief(run), false="\n- \"FIT-MARKER\" is wrong {severity: minor; consequence: confusing; repro: confirmed}"))
    gg(run, "record", "--node", "final", "--from", str(rf.relative_to(run)))
    out = gg(run, "brief", "--for", "fix")
    ids = last_brief(run)["expect"]["X"]
    write(run / "out" / "tool" / "README.md", "Renames photos by date taken. See https://example.com/exif\n")
    rx = write(ret_path(out), "".join(f"{i}: fixed : \"Renames photos by date taken.\"\n" for i in ids))
    gg(run, "record", "--node", "work", "--verdict", "corrected", "--from", str(rx.relative_to(run)))
    gg(run, "cites")
    out = gg(run, "brief", "--for", "fixcheck")
    bi = last_brief(run)
    rc = write(ret_path(out), ruled(bi["expect"]["X"], "fixed", EV + " REMAINING: none") + "NEWLY BROKEN: none\nDANGEROUS CHANGES:\n"
               + ruled(bi["expect"]["D"], "safe") + "TESTS:\n" + f"REQUEST FIT: partly : {EV}\nBLOCKED: none\n")
    gg(run, "record", "--node", "work", "--verdict", "fixcheck", "--from", str(rc.relative_to(run)))
    write(run / "summary.json", json.dumps({"headline": "h", "deliverable": "out/tool", "next": "n"}))
    o = gg(run, "report")
    expect("(partly;" in o and "fit 'partly'" in o, f"a 'partly' fit from the fix check is never met: {o[-300:]}")


def scenario_validator(tmp: Path) -> None:
    """Each ruling stands alone. Conflicting duplicates and missing ids stay open, invented ids are
    dropped, and only a return that misses most of what it was asked is refused whole."""
    def fresh(name):
        run = setup(tmp / name)
        to_final(run, TOOL_V1)
        out = gg(run, "brief", "--for", "final")
        return run, out, last_brief(run)
    run, out, bi = fresh("dup")
    dup = final_return(bi).replace(f"1. pass : {EV}\n", f"1. fail : {EV}\n1. pass : {EV}\n", 1)
    r = write(ret_path(out), dup)
    o = gg(run, "record", "--node", "final", "--from", str(r.relative_to(run)))
    t1 = [x for x in findings(run).values() if x.get("test") == 1 and x["state"] == "open"]
    expect("ruled more than once: T1" in o and len(t1) == 1, f"conflicting rulings on test 1 keep it open, not void the check: {o[-200:]} {t1}")
    run, out, bi = fresh("inv")
    r = write(ret_path(out), final_return(bi, extra_tests=f"99. pass : {EV}\n"))
    o = gg(run, "record", "--node", "final", "--from", str(r.relative_to(run)))
    expect("nobody asked about: T99" in o and not any("99" in str(x.get("test")) for x in findings(run).values()),
           f"an invented test is dropped and the rest of the check stands: {o[-200:]}")
    run, out, bi = fresh("sev")
    r = write(ret_path(out), final_return(bi, false=CRIT + MAJ + "\n- a claim with no severity"))
    o = gg(run, "record", "--node", "final", "--from", str(r.relative_to(run)))
    kept = [x for x in findings(run).values() if "a claim with no severity" in x["text"]]
    expect(kept and kept[0]["severity"] == "major" and "had no severity" in o,
           f"a finding with no severity is kept as major, never dropped: {o[-200:]}")
    run, out, bi = fresh("lazy")
    lazy = re.sub(r"^K\d+:.*$", "", final_return(bi), flags=re.M)
    lazy = re.sub(r"^R\d+:.*$", "", lazy, flags=re.M)
    r = write(ret_path(out), lazy)
    o = gg(run, "record", "--node", "final", "--from", str(r.relative_to(run)), ok=False)
    expect("no ruling for" in o, f"a final check that skips most of what it was asked is refused: {o[-200:]}")


def scenario_thin(tmp: Path) -> None:
    """One thin line keeps the check but is never believed; a mostly thin return is still refused."""
    run = setup(tmp)
    to_final(run, TOOL_V1)
    out = gg(run, "brief", "--for", "final")
    ret = final_return(last_brief(run))
    r = write(ret_path(out), ret.replace(f"1. pass : {EV}\n", "1. pass : ok\n", 1))
    o = gg(run, "record", "--node", "final", "--from", str(r.relative_to(run)))
    expect("final pass" not in o, f"a thin 'pass' is not believed: {o[-200:]}")
    t1 = [x for x in findings(run).values() if x.get("test") == 1 and x["state"] == "open"]
    expect(len(t1) == 1 and "is partial" in t1[0]["text"], f"a thin 'pass' on test 1 is an open 'partial' finding: {t1}")
    run = setup(tmp / "b")
    to_final(run, TOOL_V1)
    out = gg(run, "brief", "--for", "final")
    import re as _re
    lazy = _re.sub(r"^(K\d+: supports) : .*$", r"\1 : ok", final_return(last_brief(run)), flags=_re.M)
    r = write(ret_path(out), lazy)
    o = gg(run, "record", "--node", "final", "--from", str(r.relative_to(run)), ok=False)
    expect("evidence under" in o, f"a mostly thin return is refused: {o[-200:]}")


def scenario_clean(tmp: Path) -> None:
    run = setup(tmp)
    to_final(run, TOOL_V1)
    out = gg(run, "brief", "--for", "final")
    rf = write(ret_path(out), final_return(last_brief(run)).replace("BLOCKED: none", "BLOCKED: PARTIAL-BLOCK-MARKER Windows not available here"))
    o = gg(run, "record", "--node", "final", "--from", str(rf.relative_to(run)))
    expect("final pass" in o, f"a complete final check with a partial BLOCKED line is still read: {o[-160:]}")
    expect("COMPLETE" in gg(run, "next"), "a clean run goes straight to COMPLETE")
    write(run / "summary.json", json.dumps({"headline": "h", "deliverable": "out/tool", "next": "n",
                                            "tests": [{"n": 1, "result": "pass"}, {"n": 2, "result": "pass"}]}))
    o = gg(run, "report")
    expect("(met;" in o and "release gate: CLEARED" in o, f"a clean run reports met and cleared: {o[-200:]}")


def scenario_budget(tmp: Path) -> None:
    """No second repair on the last call, even with a critical finding open."""
    run = setup(tmp, limit=6)
    to_final(run, TOOL_V1)
    out = gg(run, "brief", "--for", "final")
    rf = write(ret_path(out), final_return(last_brief(run), false="\n- \"never deletes\": deletes a hard link {severity: critical; consequence: data loss; repro: confirmed}"))
    gg(run, "record", "--node", "final", "--from", str(rf.relative_to(run)))
    out = gg(run, "brief", "--for", "fix")
    ids = last_brief(run)["expect"]["X"]
    write(run / "out" / "tool" / "tool.py", TOOL_V1 + "\n# changed the repair\n")
    gg(run, "record", "--node", "work", "--verdict", "corrected", "--from",
       str(write(ret_path(out), "".join(f"{i}: fixed : \"# changed the repair\"\n" for i in ids)).relative_to(run)))
    gg(run, "cites")
    out = gg(run, "brief", "--for", "fixcheck")
    bi = last_brief(run)
    rc = write(ret_path(out), ruled(bi["expect"]["X"], "not fixed") + "NEWLY BROKEN: none\nDANGEROUS CHANGES:\n"
               + ruled(bi["expect"]["D"], "safe") + "TESTS:\n" + "".join(f"{n}. partial : {EV}\n" for n in bi["expect"]["T"])
               + f"REQUEST FIT: partly : {EV}\n")
    gg(run, "record", "--node", "work", "--verdict", "fixcheck", "--from", str(rc.relative_to(run)))
    o = gg(run, "next")
    expect("FIX2" not in o, f"no second repair when fewer than two calls are left: {o[-200:]}")


def scenario_adversary(tmp: Path) -> None:
    run = setup(tmp, promises=True)
    to_final(run, TOOL_V1)
    expect("ADVERSARY" in gg(run, "next"), "a card with promises sends the work to an adversary first")
    gg(run, "brief", "--for", "final", ok=False)
    out = gg(run, "brief", "--for", "adversary")
    ab = read(brief_path(out))
    expect("cannot lose or damage a file" in ab and "never mind" not in ab, "only promises the user wrote reach the adversary")
    write(run / "checks" / "invariants.py", "import sys\nprint('I1 broken: INVARIANT-MARKER reused name')\nsys.exit(1)\n")
    lazy = write(ret_path(out), "INVARIANTS:\nI1: no photo's bytes disappear | from: \"cannot lose or damage a file\"\n"
                 f"RESULTS:\nI1: holds\nCRITICAL: none\nPOPULATIONS:\nP1: two files that share one name | from: \"cannot lose or damage a file\" | enumerated\nUNTESTED: none\nCHECKED: {EV}\nBLOCKED: none\n")
    o = gg(run, "record", "--node", "work", "--verdict", "adversary", "--from", str(lazy.relative_to(run)), ok=False)
    expect("evidence under" in o, f"an adversary 'holds' with no evidence is refused: {o[-160:]}")
    gg(run, "record", "--node", "work", "--verdict", "redo", "--from", str(lazy.relative_to(run)))
    out = gg(run, "brief", "--for", "adversary")
    ra = write(ret_path(out), "INVARIANTS:\nI1: no photo's bytes disappear | from: \"cannot lose or damage a file\"\n"
               f"RESULTS:\nI1: broken : reused IMG_0001 with st_ino 0, undo unlinks the original\nCRITICAL:\n- I1: undo unlinks the original\nPOPULATIONS:\nP1: two files that share one name | from: \"cannot lose or damage a file\" | enumerated\nUNTESTED: none\nCHECKED: {EV}\nBLOCKED: none\n")
    gg(run, "record", "--node", "work", "--verdict", "adversary", "--from", str(ra.relative_to(run)))
    expect(any(x["category"] == "broken promise" and x["severity"] == "critical" for x in findings(run).values()),
           "a broken invariant is a critical finding")
    gg(run, "rerun", ok=False)
    out = gg(run, "brief", "--for", "final")
    rf = write(ret_path(out), final_return(last_brief(run)))
    gg(run, "record", "--node", "final", "--from", str(rf.relative_to(run)))
    write(run / "summary.json", json.dumps({"headline": "h", "deliverable": "out/tool", "next": "n"}))
    o = gg(run, "report")
    expect("(not met;" in o and "release: BLOCKED" in o, f"a broken invariant with a loss consequence blocks release: {o[-300:]}")


def scenario_cites(tmp: Path) -> None:
    import http.server
    import threading
    page = b"<html><body><p>The dispute fee is <b>0.65%</b> of the amount.</p><script>x=1</script></body></html>"

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(page)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/fees"
    os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1,localhost"
    run = setup(tmp)
    write(run / "out" / "tool" / "README.md", f"Fee 0.65% ({url}). Also 0.75% ({url}). See http://127.0.0.1:1/other\n")
    write(run / "cites" / "work.md", f"- fee is 0.65% | {url} | \"The dispute fee is 0.65% of the amount.\"\n"
                                      f"- fee is 0.75% | {url} | \"The dispute fee is 0.75% of the amount.\"\n")
    gg(run, "cites", "--fetch")
    rows = {r["id"]: r for r in json.loads((run / "cites.json").read_text(encoding="utf-8"))["rows"]}
    expect(rows["K1"]["status"] == "found on page", f"sentence on the page is found: {rows['K1']['status']}")
    expect(rows["K2"]["status"].startswith("NOT ON PAGE"), f"a wrong figure is flagged: {rows['K2']['status']}")
    expect(rows.get("K3", {}).get("status") == "NO ROW", "a link with no row is listed")
    srv.shutdown()


def scenario_templates(tmp: Path) -> None:
    """Every format line in a template must ask for what the validator demands, or agents who follow the
    template literally are refused."""
    import re
    tdir = SCRIPT.resolve().parent.parent / "assets" / "briefs"
    need_ev = {"final.md": ["K1:", "R1:", "D1:", "H1:", "1. pass"], "fixcheck.md": ["X1:", "D1:", "3. pass"],
               "fix.md": ["X1:"], "use.md": ["D1:"], "adversary.md": ["I1: holds"]}
    for f, ids in need_ev.items():
        t = (tdir / f).read_text(encoding="utf-8")
        for i in ids:
            line = next((ln for ln in t.splitlines() if i in ln and "|" in ln), "")
            expect(" : " in line[line.find(i) + len(i):],
                   f"{f}: the format line for {i} asks for evidence after the ruling: {line[:90]!r}")
            for w in ("holds", "pass", "safe"):
                expect(not re.search(rf"\bfor {w}\b", line) or "either way" in line or re.search(r"every|each", line),
                       f"{f}: the evidence on {i} covers every ruling, not only one: {line[:90]!r}")
            if "evidence" not in line and "15 characters" not in line:
                expect(False, f"{f}: the format line for {i} says evidence is 15 characters or more: {line[:90]!r}")
    for f, sections in {"final.md": ["FALSE STATEMENTS:", "MISSING REQUIRED:", "OTHER RISKS:"],
                        "fixcheck.md": ["NEWLY BROKEN:"]}.items():
        t = (tdir / f).read_text(encoding="utf-8")
        for sec in sections:
            line = next((ln for ln in t.splitlines() if ln.startswith(sec)), "")
            expect("{severity" in line, f"{f}: the {sec} format line shows the severity ending: {line[:90]!r}")


def scenario_containment(tmp: Path) -> None:
    """An unsafe call a use check finds is a critical finding at once, and only a later ruling closes it."""
    run = setup(tmp, limit=10)
    worker_round(run, TOOL_V2)
    gg(run, "cites")
    out = gg(run, "brief", "--for", "check", "--node", "work")
    bi = last_brief(run)
    tgt = next(d["id"] for d in bi["danger"] if "os.unlink(b)" in d["call"])
    ret = use_return(bi).replace(f"{tgt}: safe : {EV}", f"{tgt}: unsafe : USE-UNSAFE-MARKER st_ino 0 then undo deletes")
    gg(run, "record", "--node", "work", "--from", str(write(ret_path(out), ret).relative_to(run)))
    reg = findings(run)
    hit = [x for x in reg.values() if "USE-UNSAFE-MARKER" in x["text"]]
    expect(len(hit) == 1 and hit[0]["severity"] == "critical" and hit[0]["state"] == "open",
           f"a use check's unsafe call is an open critical finding: {list(reg.values())}")
    g = json.loads((run / "graph.json").read_text()); g["nodes"][0]["max_passes"] = 1
    (run / "graph.json").write_text(json.dumps(g))
    gg(run, "amend", "--file", "graph.json", "--note", "test")
    gg(run, "record", "--node", "work", "--verdict", "kept", "--note", "USE-UNSAFE-MARKER carried")
    out = gg(run, "brief", "--for", "final")
    rf = write(ret_path(out), final_return(last_brief(run)))
    gg(run, "record", "--node", "final", "--from", str(rf.relative_to(run)))
    reg = findings(run)
    expect(reg[hit[0]["id"]]["state"] == "verified",
           f"a later 'safe' ruling on the same call site verifies it: {reg[hit[0]['id']]['state']}")


def _fix_round(run: Path, ruling_for, extra_d: str = "", test_word: str = "partial", rec_ok=True) -> str:
    """One fix and its fix check. ruling_for(id) gives the fix check's line for each finding id."""
    out = gg(run, "brief", "--for", "fix")
    ids = last_brief(run)["expect"]["X"]
    write(run / "out" / "tool" / "tool.py", TOOL_V1 + f"\n# repair {len(read(run / 'out' / 'tool' / 'tool.py'))}\n")
    gg(run, "record", "--node", "work", "--verdict", "corrected", "--from",
       str(write(ret_path(out), "".join(f"{i}: fixed : \"# changed the repair code here\"\n" for i in ids)).relative_to(run)))
    gg(run, "cites")
    gg(run, "rerun", ok=None)
    out = gg(run, "brief", "--for", "fixcheck")
    bi = last_brief(run)
    rc = write(ret_path(out), "".join(ruling_for(i) for i in bi["expect"]["X"]) + "NEWLY BROKEN: none\nDANGEROUS CHANGES:\n"
               + ruled(bi["expect"]["D"], "safe") + extra_d + "TESTS:\n"
               + "".join(f"{n}. {test_word} : {EV}\n" for n in bi["expect"]["T"]) + f"REQUEST FIT: partly : {EV}\n")
    return gg(run, "record", "--node", "work", "--verdict", "fixcheck", "--from", str(rc.relative_to(run)), ok=rec_ok)


CRIT = "\n- \"never deletes\": deletes a hard link {severity: critical; consequence: data loss; repro: confirmed}"
MAJ = "\n- \"keeps unsubscribes\": misses look-alike characters {severity: major; consequence: spam complaint; repro: confirmed}"


def scenario_rules(tmp: Path) -> None:
    """A second repair is checked, repair and check are reserved together,
    a fixed ruling that names a remainder stays open, invented ids are dropped, and the last version is rechecked."""
    # Rule 2 and the FIX2 transition
    run = setup(tmp / "fix2", limit=12)
    to_final(run, TOOL_V1)
    out = gg(run, "brief", "--for", "final")
    gg(run, "record", "--node", "final", "--from", str(write(ret_path(out), final_return(last_brief(run), false=CRIT + MAJ)).relative_to(run)))
    _fix_round(run, lambda i: f"{i}: not fixed : \"the unlink is still on line 5\"\n")
    o = gg(run, "next")
    expect("FIX2" in o, f"a critical finding still open after a checked fix offers the second repair: {o[-200:]}")
    out = gg(run, "brief", "--for", "fix")
    write(run / "out" / "tool" / "tool.py", TOOL_V1 + "\n# second repair\n")
    ids = last_brief(run)["expect"]["X"]
    gg(run, "record", "--node", "work", "--verdict", "corrected", "--from",
       str(write(ret_path(out), "".join(f"{i}: fixed : \"# second repair of the code\"\n" for i in ids)).relative_to(run)))
    o = gg(run, "next")
    expect("CHECKFIX" in o and "COMPLETE" not in o, f"the second repair must be checked before the run completes: {o[-200:]}")
    # Rule 1: a fixed ruling that names a remainder
    run = setup(tmp / "resid", limit=12)
    to_final(run, TOOL_V1)
    out = gg(run, "brief", "--for", "final")
    gg(run, "record", "--node", "final", "--from", str(write(ret_path(out), final_return(last_brief(run), false=MAJ)).relative_to(run)))
    o = _fix_round(run, lambda i: f"{i}: fixed : \"clean_email strips Cf characters\" REMAINING: U+FE0F still lets an unsubscribed address through\n",
                   extra_d=f"D99: safe : {EV}\n")
    reg = findings(run)
    resid = [x for x in reg.values() if x["category"] == "residual" and x["state"] == "open"]
    expect(resid and "U+FE0F" in resid[0]["text"], f"what REMAINING names under a fixed ruling becomes its own open finding: {list(reg.values())[-2:]}")
    expect("nobody asked about: D99" in o, f"an invented dangerous-change id is dropped, not fatal: {o[-200:]}")
    # the review's two examples: wording no longer decides, the REMAINING field does
    for name, line, want_state, want_resid in [
            ("neg", "fixed : \"All tests pass. No gaps remain.\" REMAINING: none", "verified", False),
            ("hidden", "fixed : \"A new address with a zero-width character bypasses suppression\"", "unresolved", False),
            ("partly", "partly fixed : \"standard whitespace is handled now\" REMAINING: zero-width characters bypass suppression", "unresolved", True),
            ("empty", "fixed : REMAINING: none", "not verified", False),
            ("ok", "fixed : OK REMAINING: none", "not verified", False),
            ("real", "fixed : Independent test passed REMAINING: none", "verified", False)]:
        r2 = setup(tmp / f"rem-{name}", limit=12)
        to_final(r2, TOOL_V1)
        out = gg(r2, "brief", "--for", "final")
        gg(r2, "record", "--node", "final", "--from", str(write(ret_path(out), final_return(last_brief(r2), false=MAJ)).relative_to(r2)))
        _fix_round(r2, lambda i, line=line: f"{i}: {line}\n", rec_ok=None if want_state == "not verified" else True)
        reg = findings(r2)
        x1 = reg["X1"]
        res = [x for x in reg.values() if x["category"] == "residual"]
        state_ok = (x1["state"] != "verified") if want_state == "not verified" else (x1["state"] == want_state)
        expect(state_ok and bool(res) == want_resid,
               f"REMAINING decides ({name}): state {x1['state']}, residual findings {len(res)}")
    # Rule 2: no repair that nothing could check
    probe = setup(tmp / "probe", limit=12)
    to_final(probe, TOOL_V1)
    out = gg(probe, "brief", "--for", "final")
    gg(probe, "record", "--node", "final", "--from", str(write(ret_path(out), final_return(last_brief(probe), false=MAJ)).relative_to(probe)))
    used = int(re.search(r"(\d+) of \d+ agent calls used", gg(probe, "status")).group(1))
    run = setup(tmp / "last", limit=used + 1)
    to_final(run, TOOL_V1)
    out = gg(run, "brief", "--for", "final")
    gg(run, "record", "--node", "final", "--from", str(write(ret_path(out), final_return(last_brief(run), false=MAJ)).relative_to(run)))
    o = gg(run, "next")
    expect("FIX:" not in o and "COMPLETE" in o and "independent check" in o,
           f"with one call left no repair is sent that nothing could check: {o[-200:]}")


def scenario_command(tmp: Path) -> None:
    """Rule 3 and failed checks: the engine runs command checks, a failure is recordable as fail, a reviewer pass
    cannot hide it, and a changed result is rechecked before the run completes."""
    g = json.loads(json.dumps(GRAPH))
    g["nodes"][0]["check"] = [{"type": "reviewer", "how": "Use it: run it on a real folder"},
                              {"type": "command", "how": f"\"{sys.executable}\" -c \"import sys,pathlib; sys.exit('BIG' in pathlib.Path('out/tool/tool.py').read_text())\""}]
    run = setup(tmp / "cmd", limit=12)
    write(run / "graph.json", json.dumps(g))
    gg(run, "amend", "--file", "graph.json", "--note", "test: command check")
    worker_round(run, TOOL_V1 + "\n# BIG\n")
    gg(run, "cites")
    o = gg(run, "rerun", ok=False)
    expect("command work#2: exit 1" in o, f"rerun runs the block's command checks: {o[-200:]}")
    out = gg(run, "brief", "--for", "check", "--node", "work")
    o = gg(run, "record", "--node", "work", "--from", str(write(ret_path(out), use_return(last_brief(run))).relative_to(run)))
    expect("work fail" in o, f"a reviewer pass does not hide a failing command check: {o[-200:]}")
    out = gg(run, "brief", "--for", "worker", "--node", "work")
    gg(run, "start", "--node", "work")
    write(ret_path(out), "PATHS: out/tool\nLEAST SURE: none\nIMPOSSIBLE: no\nBLOCKED: none\n")
    gg(run, "rerun", ok=False)
    gg(run, "record", "--node", "work", "--verdict", "pass", "--deferred", "--calls", "1", ok=False)
    o = gg(run, "record", "--node", "work", "--verdict", "fail", "--calls", "1")
    expect("work fail" in o, f"a failed command check on a retry is recordable as fail: {o[-200:]}")
    # a rerun on this version that ran only the saved scripts is not current
    led = [json.loads(x) for x in (run / "ledger.jsonl").read_text().splitlines() if x.strip()]
    last = [e for e in led if e.get("node") == "_rerun"][-1]
    h, v = last["hash"], last.get("vfp")
    with (run / "ledger.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"node": "_rerun", "verdict": "rerun", "calls": 0, "hash": h, "vfp": v,
                            "results": [{"script": "use_cases.py", "exit": 0, "tail": ""}]}) + "\n")
    o = gg(run, "brief", "--for", "worker", "--node", "work", ok=None)
    o = gg(run, "record", "--node", "work", "--verdict", "pass", "--deferred", "--calls", "1", ok=False)
    expect("none has run on this version" in o, f"a rerun that skipped the command checks does not count: {o[-200:]}")
    gg(run, "record", "--node", "work", "--verdict", "kept", "--note", "size check still fails")
    o = gg(run, "next")
    expect("rerun --dir" in o, f"the final check waits for a rerun that covers the command checks: {o[-300:]}")


def _met_run(root: Path, promises: bool = False, cmd: str = "", drop_inv: bool = False) -> Path:
    """A run that reports met, with a passing saved check (and passing invariants when it has promises)."""
    run = setup(root, promises=promises)
    if cmd:
        g = json.loads(json.dumps(GRAPH))
        g["nodes"][0]["check"] = [g["nodes"][0]["check"], {"type": "command", "how": cmd}]
        write(run / "graph.json", json.dumps(g))
        gg(run, "amend", "--file", "graph.json", "--note", "test: command check")
    worker_round(run, TOOL_V1)
    gg(run, "cites")
    out = gg(run, "brief", "--for", "check", "--node", "work")
    gg(run, "record", "--node", "work", "--from", str(write(ret_path(out), use_return(last_brief(run))).relative_to(run)))
    write(run / "checks" / "use_cases.py", "print('ok')\n")
    if promises:
        out = gg(run, "brief", "--for", "adversary")
        write(run / "checks" / "invariants.py", "print('all hold')\n")
        gg(run, "record", "--node", "work", "--verdict", "adversary", "--from", str(write(ret_path(out),
           "INVARIANTS:\nI1: no photo's bytes disappear | from: \"cannot lose or damage a file\"\n"
           f"RESULTS:\nI1: holds : {EV}\nCRITICAL: none\nPOPULATIONS:\nP1: two files that share one name | from: \"cannot lose or damage a file\" | enumerated\nUNTESTED: none\nCHECKED: {EV}\nBLOCKED: none\n").relative_to(run)))
        if drop_inv:
            (run / "checks" / "invariants.py").unlink()   # gone before any rerun ever saw it
    gg(run, "rerun")
    out = gg(run, "brief", "--for", "final")
    gg(run, "record", "--node", "final", "--from", str(write(ret_path(out), final_return(last_brief(run))).relative_to(run)))
    write(run / "summary.json", json.dumps({"headline": "h", "deliverable": "out/tool", "next": "n",
                                            "tests": [{"n": 1, "result": "pass"}, {"n": 2, "result": "pass"}]}))
    return run


def scenario_testpass(tmp: Path) -> None:
    """A done test ruled pass in the same fix check cannot close a finding that check's item ruling left open"""
    run = setup(tmp / "tp", limit=12)
    to_final(run, TOOL_V1)
    out = gg(run, "brief", "--for", "final")
    gg(run, "record", "--node", "final", "--from", str(write(ret_path(out), final_return(last_brief(run), tests="partial")).relative_to(run)))
    t2 = [x for x in findings(run).values() if x.get("test") == 2]
    o = _fix_round(run, lambda i: f"{i}: partly fixed : \"standard whitespace is handled now\" REMAINING: zero-width characters bypass it\n",
                   test_word="pass")
    t2 = [findings(run)[x["id"]] for x in t2]
    expect(t2 and all(x["state"] != "verified" for x in t2),
           f"a test pass does not close a finding its item ruling left open: {[x['state'] for x in t2]} {o[-160:]}")


def scenario_fresh(tmp: Path) -> None:
    """Evidence is bound to the checks that produced it. Editing, adding or deleting a check after the last
    rerun makes the old evidence stale, and a deleted invariant script blocks release."""
    run = _met_run(tmp / "base")
    o = gg(run, "report")
    expect("(met;" in o, f"baseline: a clean run with passing checks is met: {o[-200:]}")
    run = _met_run(tmp / "edit")
    write(run / "checks" / "use_cases.py", "import sys\nsys.exit(1)\n")
    o = gg(run, "next")
    expect("RERUN" in o, f"editing a saved check after the last rerun asks for a rerun: {o[-200:]}")
    o = gg(run, "report")
    expect("(met;" not in o, f"a check replaced after the last rerun cannot leave the run met: {o[-200:]}")
    run = _met_run(tmp / "add")
    write(run / "checks" / "regress_new.py", "import sys\nsys.exit(1)\n")
    o = gg(run, "report")
    expect("(met;" not in o, f"a check added after the last rerun cannot leave the run met: {o[-200:]}")
    ok_cmd = f"\"{sys.executable}\" -c \"pass\""
    run = _met_run(tmp / "cmd", cmd=ok_cmd)
    o = gg(run, "report")
    expect("(met;" in o, f"baseline with a passing command check is met: {o[-200:]}")
    g = json.loads((run / "graph.json").read_text())
    g["nodes"][0]["check"][1]["how"] = f"\"{sys.executable}\" -c \"import sys; sys.exit(1)\""
    write(run / "graph.json", json.dumps(g))
    gg(run, "amend", "--file", "graph.json", "--note", "test: the command check changed")
    o = gg(run, "report")
    expect("(met;" not in o, f"a command check changed after the last rerun cannot leave the run met: {o[-200:]}")
    run = _met_run(tmp / "partial")
    led = [json.loads(x) for x in (run / "ledger.jsonl").read_text().splitlines() if x.strip()]
    last = [e for e in led if e.get("node") == "_rerun"][-1]
    with (run / "ledger.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"node": "_rerun", "verdict": "rerun", "calls": 0, "hash": last["hash"], "vfp": last["vfp"],
                            "results": []}) + "\n")
    o = gg(run, "report")
    expect("(met;" not in o, f"a rerun on the right fingerprint that ran no scripts is not evidence: {o[-200:]}")
    run = _met_run(tmp / "gone")
    (run / "checks" / "use_cases.py").unlink()
    o = gg(run, "report")
    expect("(met;" not in o and "removed and not retired" in o,
           f"removing the last required check blocks release: {o[-300:]}")
    gg(run, "retire", "--script", "use_cases.py", "--quote", "x", ok=False)
    gg(run, "retire", "--script", "use_cases.py", "--quote", "we no longer need the old use cases check")
    gg(run, "rerun", ok=None)
    o = gg(run, "report")
    expect("removed and not retired" not in o, f"an explicitly retired check is no longer required: {o[-300:]}")
    run = _met_run(tmp / "early", promises=True, drop_inv=True)
    o = gg(run, "report")
    expect("(met;" not in o and "invariants.py" in o,
           f"an invariant script deleted before any rerun still blocks release: {o[-300:]}")
    run = _met_run(tmp / "del", promises=True)
    o = gg(run, "report")
    expect("(met;" in o, f"baseline with promises and passing invariants is met: {o[-300:]}")
    (run / "checks" / "invariants.py").unlink()
    o = gg(run, "report")
    expect("(met;" not in o and "invariants.py" in o, f"a deleted invariant script blocks release: {o[-300:]}")


def scenario_ingest(tmp: Path) -> None:
    """Finding ingestion is separate from verdict acceptance. Wrapped or mid-line severity is read; a refused
    return keeps every finding it states as a provisional open finding; nothing in a refused or malformed return
    verifies anything; contradictory rulings keep the finding open."""
    def fresh(name):
        run = setup(tmp / name)
        to_final(run, TOOL_V1)
        out = gg(run, "brief", "--for", "final")
        return run, out, last_brief(run)
    # wrapped severity: the severity block sits on the bullet's continuation line
    run, out, bi = fresh("wrap")
    wrapped = ("\n- \"never deletes\": with two names for one file\n  the photo was deleted, only copy gone\n"
               "  {severity: critical; consequence: data loss; repro: confirmed}.")
    o = gg(run, "record", "--node", "final", "--from", str(write(ret_path(out), final_return(bi, false=wrapped)).relative_to(run)))
    w = [x for x in findings(run).values() if "only copy gone" in x["text"]]
    expect(w and w[0]["severity"] == "critical" and w[0]["state"] == "open" and "had no severity" not in o,
           f"a severity on a wrapped line is read as the bullet's severity: {o[-200:]} {w}")
    # malformed finding: an unknown severity word is kept as major, never dropped
    run, out, bi = fresh("badsev")
    o = gg(run, "record", "--node", "final", "--from", str(write(ret_path(out), final_return(
        bi, false="\n- \"safe\": loses a file {severity: catastrophic; consequence: loss}")).relative_to(run)), ok=None)
    b = [x for x in findings(run).values() if "loses a file" in x["text"]]
    expect(b and b[0]["severity"] == "major" and b[0]["state"] == "open", f"a malformed severity is kept as major: {b}")
    # contradictory rulings on a dangerous change keep it open, never safe
    run, out, bi = fresh("contra")
    d1 = bi["expect"]["D"][0] if bi["expect"]["D"] else None
    if d1:
        ret = final_return(bi).replace(f"{d1}: safe : {EV}\n", f"{d1}: safe : {EV}\n{d1}: unsafe : {EV}\n", 1)
        o = gg(run, "record", "--node", "final", "--from", str(write(ret_path(out), ret).relative_to(run)))
        expect("final pass" not in o, f"contradictory rulings on {d1} do not pass the check: {o[-200:]}")
    # a valid critical finding inside an otherwise invalid return is kept, provisional and open
    run, out, bi = fresh("embedded")
    lazy = re.sub(r"^[KR]\d+:.*$", "", final_return(bi, false=CRIT), flags=re.M)
    if d1:
        lazy = lazy.replace(f"{d1}: safe : {EV}", f"{d1}: unsafe : the undo deleted the only copy of the photo")
    r = write(ret_path(out), lazy)
    o = gg(run, "record", "--node", "final", "--from", str(r.relative_to(run)), ok=False)
    kept = [x for x in findings(run).values() if x.get("provisional")]
    crit = [x for x in kept if x["severity"] == "critical" and x["state"] == "open"]
    expect("kept as provisional open findings" in o and len(crit) >= (2 if d1 else 1),
           f"critical findings in a refused return are kept as provisional open findings: {o[-200:]} {kept}")
    expect(not any(x["state"] == "verified" for x in findings(run).values()), "a refused return verifies nothing")
    expect("final pass" not in gg(run, "status", ok=None), "a refused return never reads as a passed final check")
    o = gg(run, "record", "--node", "final", "--verdict", "redo", "--from", str(r.relative_to(run)), ok=None)
    expect(all(x["id"] in findings(run) and findings(run)[x["id"]]["state"] == "open" for x in crit),
           f"setting a refused return aside keeps its provisional findings open: {o[-200:]}")
    # unparseable return: refused, nothing kept, the raw file is left in place for review
    run, out, bi = fresh("garbage")
    r = write(ret_path(out), "\x00\x01 ??? not a return at all\n")
    o = gg(run, "record", "--node", "final", "--from", str(r.relative_to(run)), ok=False)
    expect(r.is_file() and not any(x["state"] == "verified" for x in findings(run).values()),
           f"an unparseable return is refused, kept on disk, and verifies nothing: {o[-200:]}")


def scenario_methods(tmp: Path) -> None:
    """Each checker has its own method and must show it. The use check runs scenarios, the adversary derives
    input populations and names the untested ones, the final check reconciles its own requirements. The briefs carry
    no historical failure, application name or special character."""
    briefs = SCRIPT.resolve().parent.parent / "assets" / "briefs"
    use_t, adv_t, fin_t = (read(briefs / n) for n in ("use.md", "adversary.md", "final.md"))
    expect("SCENARIOS:" in use_t and "starting state" in use_t, "the use brief asks for scenarios")
    expect("POPULATIONS:" in adv_t and "UNTESTED:" in adv_t and "before you read the work" in adv_t.lower()
           and "enumerate" in adv_t and "metamorphic" in adv_t, "the adversary brief asks for independent populations, enumeration and relations")
    expect("REQUIREMENTS:" in fin_t and "derive the requirements yourself" in " ".join(fin_t.split()),
           "the final brief asks for requirements derived before reading the work")
    for name, t in (("use", use_t), ("adversary", adv_t), ("final", fin_t)):
        low = t.lower()
        bad = [w for w in ("photo", "st_ino", "id of 0", "mailto", "unsubscribe", "zero-width", "u+") if w in low]
        bad += [c for c in t if ord(c) > 127 and c not in "\u2019\u201c\u201d"]
        expect(not bad, f"the {name} brief names no historical failure, app or special character: {bad[:5]}")
    # use check: scenarios are required, and a failed one fails the check and becomes a finding
    run = setup(tmp / "use")
    worker_round(run, TOOL_V1)
    gg(run, "cites")
    out = gg(run, "brief", "--for", "check", "--node", "work")
    b = last_brief(run)
    noscen = re.sub(r"SCENARIOS:\nS1:.*\n", "", use_return(b))
    o = gg(run, "record", "--node", "work", "--from", str(write(ret_path(out), noscen).relative_to(run)), ok=False)
    expect("SCENARIOS lists none" in o, f"a use check with no scenarios is refused: {o[-160:]}")
    gg(run, "record", "--node", "work", "--verdict", "redo", "--from", str(ret_path(out).relative_to(run)), ok=None)
    out = gg(run, "brief", "--for", "check", "--node", "work")
    failed = use_return(last_brief(run)).replace("S1: met : first use", "S1: failed : second run after a rename lost a file; first use")
    o = gg(run, "record", "--node", "work", "--from", str(write(ret_path(out), failed).relative_to(run)))
    fs = [x for x in findings(run).values() if x["category"] == "failed scenario"]
    expect(" pass" not in o.split("record:")[-1][:40] and fs and fs[0]["state"] == "open",
           f"a failed scenario fails the check even with no known errors listed: {o[-160:]} {fs}")
    # adversary: populations are required; each untested population is kept for the user, never dropped
    run = setup(tmp / "adv", promises=True)
    worker_round(run, TOOL_V1)
    gg(run, "cites")
    out = gg(run, "brief", "--for", "check", "--node", "work")
    gg(run, "record", "--node", "work", "--from", str(write(ret_path(out), use_return(last_brief(run))).relative_to(run)))
    out = gg(run, "brief", "--for", "adversary")
    write(run / "checks" / "invariants.py", "print('all hold')\n")
    base = ("INVARIANTS:\nI1: no file's bytes disappear | from: \"cannot lose or damage a file\"\n"
            f"RESULTS:\nI1: holds : {EV}\nCRITICAL: none\n")
    o = gg(run, "record", "--node", "work", "--verdict", "adversary", "--from",
           str(write(ret_path(out), base + f"UNTESTED: none\nCHECKED: {EV}\nBLOCKED: none\n").relative_to(run)), ok=False)
    expect("POPULATIONS lists none" in o, f"an adversary with no populations is refused: {o[-160:]}")
    gg(run, "record", "--node", "work", "--verdict", "redo", "--from", str(ret_path(out).relative_to(run)), ok=None)
    out = gg(run, "brief", "--for", "adversary")
    gg(run, "record", "--node", "work", "--verdict", "adversary", "--from", str(write(ret_path(out), base +
       "POPULATIONS:\nP1: names that differ only in case | from: the request's place of use | enumerated\n"
       f"UNTESTED:\n- names longer than the storage allows: no way to make that storage here\nCHECKED: {EV}\nBLOCKED: none\n").relative_to(run)))
    ut = [x for x in findings(run).values() if x["category"] == "untested population"]
    expect(ut and ut[0]["state"] == "for user" and "longer than the storage" in ut[0]["text"],
           f"an untested population is kept as a finding for the user: {ut}")
    # final check: requirements are required; an unmet one is open and stops a clean pass
    run = setup(tmp / "fin")
    to_final(run, TOOL_V1)
    out = gg(run, "brief", "--for", "final")
    bi = last_brief(run)
    noreq = re.sub(r"REQUIREMENTS:\nQ1:.*\n", "", final_return(bi))
    o = gg(run, "record", "--node", "final", "--from", str(write(ret_path(out), noreq).relative_to(run)), ok=None)
    expect("REQUIREMENTS lists none" in o, f"a final check with no requirements is refused: {o[-160:]}")
    run = setup(tmp / "fin2")
    to_final(run, TOOL_V1)
    out = gg(run, "brief", "--for", "final")
    unmet = final_return(last_brief(run)).replace("Q1: met : renames every photo",
                                                 "Q1: not met : keeps the originals until the user confirms")
    unmet = unmet.replace("REQUEST FIT: yes", "REQUEST FIT: yes\nQ2: cannot settle : works on a network drive | from: \"any drive\" | no network drive here")
    unmet = unmet.replace("REQUIREMENTS:\n", "REQUIREMENTS:\n", 1)
    o = gg(run, "record", "--node", "final", "--from", str(write(ret_path(out), unmet).relative_to(run)))
    um = [x for x in findings(run).values() if x["category"] == "unmet requirement"]
    expect("final pass" not in o and um and um[0]["state"] == "open",
           f"an unmet requirement is an open finding and the request cannot fit fully: {o[-160:]} {um}")


def _engine():
    import importlib.util
    spec = importlib.util.spec_from_file_location("gg_engine", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _adv_ready(tmp: Path, name: str):
    run = setup(tmp / name, promises=True)
    worker_round(run, TOOL_V1)
    gg(run, "cites")
    out = gg(run, "brief", "--for", "check", "--node", "work")
    gg(run, "record", "--node", "work", "--from", str(write(ret_path(out), use_return(last_brief(run))).relative_to(run)))
    out = gg(run, "brief", "--for", "adversary")
    write(run / "checks" / "invariants.py", "print('all hold')\n")
    return run, out


def _adv_return(invs: str, results: str, untested: str = "none", scope: str = "none") -> str:
    return (f"INVARIANTS:\n{invs}\nRESULTS:\n{results}\nCRITICAL: none\nPOPULATIONS:\n"
            "P1: two files that share one name | from: \"cannot lose or damage a file\" | enumerated\n"
            f"UNTESTED: {untested}\nOUT OF SCOPE: {scope}\nCHECKED: {EV}\nBLOCKED: none\n")


def scenario_uncertainty(tmp: Path) -> None:
    """Authority, severity and status are separate; only a confirmed critical violation of a required obligation
    blocks; unresolved safety obligations leave the release UNVERIFIED; nothing a checker says is dropped."""
    eng = _engine()
    rel = lambda run: eng.release_state(run, eng.load_graph(run), eng.read_ledger(run), findings_only=True)[0]
    Q = '"cannot lose or damage a file"'
    # a broken invariant with no severity and no loss is major, not critical, and does not block
    run, out = _adv_ready(tmp, "major")
    gg(run, "record", "--node", "work", "--verdict", "adversary", "--from", str(write(ret_path(out), _adv_return(
        f"I1: the report keeps its shape | from: {Q}", "I1: broken : the report header moved to the second line on an empty folder")).relative_to(run)))
    b = [x for x in findings(run).values() if x["category"] == "broken promise"]
    expect(b and b[0]["severity"] == "major" and rel(run) == "BLOCKED",
           f"a broken invariant without a loss consequence is major, and as a confirmed failure of a required behaviour it blocks: {b} {rel(run)}")
    # one that describes loss is critical and blocks
    run, out = _adv_ready(tmp, "loss")
    gg(run, "record", "--node", "work", "--verdict", "adversary", "--from", str(write(ret_path(out), _adv_return(
        f"I1: no photo's bytes disappear | from: {Q}", "I1: broken : undo deletes the only copy of a photo named twice")).relative_to(run)))
    expect(rel(run) == "UNVERIFIED", f"a loss the adversary did not list as critical is disputed and withholds clearance: {rel(run)}")
    run, out = _adv_ready(tmp, "listed")
    ret = _adv_return(f"I1: no photo's bytes disappear | from: {Q}", "I1: broken : two names for one photo, undo removed one")
    gg(run, "record", "--node", "work", "--verdict", "adversary", "--from", str(write(ret_path(out),
        ret.replace("CRITICAL: none", "CRITICAL: none | - I1: undo removes a photo")).relative_to(run)))
    expect(rel(run) == "BLOCKED", f"a broken invariant the adversary lists under CRITICAL blocks, in any list layout: {rel(run)}")
    run, out = _adv_ready(tmp, "sevblock")
    gg(run, "record", "--node", "work", "--verdict", "adversary", "--from", str(write(ret_path(out), _adv_return(
        f"I1: no photo's bytes disappear | from: {Q}", "I1: broken : undo deletes the only copy {severity: critical; consequence: a lost photo}")).relative_to(run)))
    expect(rel(run) == "BLOCKED", f"a stated critical severity on a required invariant blocks: {rel(run)}")
    # a stated severity wins; an advisory invariant is capped at minor; an explicit one that quotes nothing is advisory
    run, out = _adv_ready(tmp, "auth")
    gg(run, "record", "--node", "work", "--verdict", "adversary", "--from", str(write(ret_path(out), _adv_return(
        f"I1: output lines end with LF | from: {Q} | authority: advisory\nI2: no file is opened twice | from: \"the tool is fast\" | authority: explicit\n"
        f"I3: names keep their case | from: {Q} | authority: explicit",
        "I1: broken : the summary line ends with CRLF on one path {severity: critical; consequence: none}\n"
        "I2: broken : each photo is opened twice when the date is missing {severity: critical; consequence: slower}\n"
        "I3: broken : a name in capitals came back lower case {severity: minor; consequence: cosmetic}")).relative_to(run)))
    f = {x["text"][:2]: x for x in findings(run).values() if x["category"] == "broken promise"}
    expect(f["I1"]["severity"] == "minor" and f["I1"]["authority"] == "advisory", f"an advisory invariant cannot be critical: {f['I1']}")
    expect(f["I2"]["authority"] == "advisory" and f["I2"]["severity"] == "minor",
           f"an 'explicit' invariant that quotes nothing in the request is advisory: {f['I2']}")
    expect(f["I3"]["severity"] == "minor" and rel(run) == "CLEARED", f"a stated minor severity is kept and does not block: {f['I3']}")
    # an invariant that fails on the version handed over, with no finding to account for it, blocks
    run, out = _adv_ready(tmp, "unknown")
    gg(run, "record", "--node", "work", "--verdict", "adversary", "--from", str(write(ret_path(out), _adv_return(
        f"I1: no photo's bytes disappear | from: {Q}", f"I1: holds : {EV}")).relative_to(run)))
    write(run / "checks" / "invariants.py", "import sys\nprint('I1 broken: a photo vanished on the second run')\nsys.exit(1)\n")
    gg(run, "rerun", ok=None)
    st, why = eng.release_state(run, eng.load_graph(run), eng.read_ledger(run))
    expect(st == "BLOCKED" and "no finding accounts for" in " ".join(why),
           f"an invariant failing on the version handed over blocks even when no finding names it: {st} {why}")
    # untested: a legacy line or one under a guarantee withholds clearance; one with no guarantee does not
    run, out = _adv_ready(tmp, "untested")
    gg(run, "record", "--node", "work", "--verdict", "adversary", "--from", str(write(ret_path(out), _adv_return(
        f"I1: no photo's bytes disappear | from: {Q}", f"I1: holds : {EV}",
        untested="\n- drives that report no file numbers | guarantee: I1 | consequence: a photo could be lost | tried: patched stat, not enough | needs: a real drive")).relative_to(run)))
    expect(rel(run) == "UNVERIFIED", f"an untested population under a safety guarantee leaves the release unverified: {rel(run)}")
    run, out = _adv_ready(tmp, "untested2")
    gg(run, "record", "--node", "work", "--verdict", "adversary", "--from", str(write(ret_path(out), _adv_return(
        f"I1: no photo's bytes disappear | from: {Q}", f"I1: holds : {EV}",
        untested="\n- very old interpreters | guarantee: none | consequence: may not start | tried: syntax parse | needs: an old interpreter")).relative_to(run)))
    expect(rel(run) == "CLEARED", f"an untested population with no safety guarantee does not withhold clearance: {rel(run)}")
    # scope: only the request's own words put a finding out of scope; then it cannot block
    run, out = _adv_ready(tmp, "scope")
    gg(run, "record", "--node", "work", "--verdict", "adversary", "--from", str(write(ret_path(out), _adv_return(
        f"I1: no photo's bytes disappear | from: {Q}", "I1: broken : another program deleted a photo during the rename {severity: critical; consequence: a lost photo}",
        scope="\n- two people renaming at once: \"single user\" is not in this request")).relative_to(run)))
    x1 = next(x for x in findings(run).values() if x["category"] == "broken promise")
    o = gg(run, "finding", "--scope", x1["id"], "--quote", "nobody else uses the folder", ok=False)
    expect("request" in o and rel(run) == "BLOCKED", f"an exclusion the request does not state is refused: {o[-120:]}")
    o = gg(run, "finding", "--scope", x1["id"], "--quote", "renames photos by date", "--because", "other programs are not the tool", ok=False)
    expect("no limit" in o and rel(run) == "BLOCKED", f"a quote that is in the request but states no limit is refused: {o[-160:]}")
    write(run / "request.md", REQUEST + "Nothing else uses the folder while it runs.\n")
    o = gg(run, "finding", "--scope", x1["id"], "--quote", "Nothing else uses the folder while it runs", ok=False)
    expect("reason" in o, f"an exclusion with no reason is refused: {o[-160:]}")
    o = gg(run, "finding", "--scope", x1["id"], "--quote", "Nothing else uses the folder while it runs",
           "--because", "the deletion needs another program changing the folder during the rename")
    st, why = eng.release_state(run, eng.load_graph(run), eng.read_ledger(run), findings_only=True)
    expect("out of scope" in o and st == "UNVERIFIED" and "unsupported exclusion" in " ".join(why) and f"{x1['id']} (broken promise)" not in " ".join(why),
           f"a finding put out of scope on a stated limit with a reason no longer blocks; the checker's own unsupported exclusion stays unresolved: {o[-120:]} {st} {why}")
    ue = [x for x in findings(run).values() if x["category"] == "unsupported exclusion"]
    expect(ue and ue[0]["state"] == "open", "an OUT OF SCOPE line that quotes nothing in the request is kept open, not believed")
    # final: 'partly' is a ruling, an unknown word is kept unclassified, every line is accounted for
    run = setup(tmp / "fin")
    to_final(run, TOOL_V1)
    out = gg(run, "brief", "--for", "final")
    ret = final_return(last_brief(run)).replace("Q1: met : renames every photo",
        "Q1: partly : renames every photo but not the ones without a date\nQ2: sorta : keeps the names short\nQ3: met : renames every photo")
    ret = ret.replace("MISMATCHES: none\n", "MISMATCHES: none\nZ1: sorta : the summary line wraps on a narrow window\n")
    o = gg(run, "record", "--node", "final", "--from", str(write(ret_path(out), ret).relative_to(run)), ok=None)
    fs = findings(run).values()
    expect(any(x["category"] == "partly met requirement" for x in fs), f"a 'partly' ruling is kept as partly met: {o[-200:]}")
    expect(any(x["category"] == "unclassified ruling" and x["text"].startswith("Q2") for x in fs), f"an undefined ruling word is kept unclassified: {o[-200:]}")
    expect(any(x["category"] == "unclassified ruling" and "Z1" in x["text"] for x in fs),
           f"a ruling with an undefined word outside any list the engine reads is still kept: {[x['text'][:40] for x in fs]}")
    expect("0 unaccounted" in o and rel(run) == "UNVERIFIED", f"every ruling is accounted for and unclassified ones withhold clearance: {o[-200:]}")
    # refused return: rulings still accounted for, none of them verify anything
    run = setup(tmp / "ref")
    to_final(run, TOOL_V1)
    out = gg(run, "brief", "--for", "final")
    bad = final_return(last_brief(run)).replace("REQUIREMENTS:\nQ1: met : renames every photo",
        "Q7: partly : the README misses the install step\nQ8: partly : the tests do not catch a removed guard\nREQUIREMENTS:\nQ1: met : renames every photo")
    bad = re.sub(r"REQUIREMENTS:\nQ1:.*\n", "", bad)
    o = gg(run, "record", "--node", "final", "--from", str(write(ret_path(out), bad).relative_to(run)), ok=False)
    pm = [x for x in findings(run).values() if "install step" in x["text"] or "removed guard" in x["text"]]
    expect(len(pm) == 2 and all(x.get("provisional") for x in pm) and "0 unaccounted" in o,
           f"'partly' rulings in a refused return survive as provisional findings: {o[-200:]} {pm}")
    expect(not any(x["state"] == "verified" for x in findings(run).values()), "a refused return verifies nothing")
    expect(" 0 accepted" in o, f"nothing in a refused return counts as accepted: {o[-200:]}")
    run2 = setup(tmp / "ref2")
    to_final(run2, TOOL_V1)
    out = gg(run2, "brief", "--for", "final")
    bad = re.sub(r"REQUIREMENTS:\nQ1:.*\n", "", final_return(last_brief(run2), false="\n- \"never deletes\": undo deleted the only copy {severity: critical; consequence: a lost photo; repro: confirmed}"))
    gg(run2, "record", "--node", "final", "--from", str(write(ret_path(out), bad).relative_to(run2)), ok=False)
    expect(rel(run2) == "UNVERIFIED", f"a critical finding in a refused return withholds clearance but cannot confirm a block: {rel(run2)}")
    for name, needle in (("adversary.md", "| tried:"), ("adversary.md", "| authority:"), ("final.md", "METHOD CONFLICTS:"),
                         ("adversary.md", "OUT OF SCOPE:"), ("adversary.md", "for holds, the scenarios you ran that tried to break it"), ("adversary.md", "Before you call a population untested, try to reach it")):
        expect(needle in " ".join(read(SCRIPT.resolve().parent.parent / "assets" / "briefs" / name).split()),
               f"the {name} brief asks for {needle}")
    # the rules themselves, on single findings
    it = lambda **k: dict({"state": "open", "category": "broken promise", "severity": "critical", "text": "t"}, **k)
    expect(eng.is_blocking(it(authority="explicit")) and not eng.is_blocking(it(authority="advisory"))
           and not eng.is_blocking(it(authority="out of scope")), "only a required obligation can block")
    expect(eng.withholds_clearance({"state": "for user", "category": "untested population", "severity": "minor",
                                    "authority": "necessary", "status": "unverified", "safety": True}),
           "an untested population under a safety guarantee withholds clearance whatever its severity")
    expect(not eng.withholds_clearance({"state": "for user", "category": "untested population", "severity": "minor",
                                        "authority": "necessary", "status": "unverified", "safety": False}),
           "an untested population with no safety guarantee does not")
    # cost is recorded and reported by role
    o = gg(run, "cost", "--role", "final", "--tokens", "120000", "--seconds", "60", "--tools", "9")
    expect("120000 tokens" in o, f"cost is recorded: {o}")
    expect(eng.cost_by_role(run, eng.read_ledger(run))["final"]["tokens"] == 120000, "cost is summed by role")


def scenario_unresolved_minor(tmp: Path) -> None:
    """A finding left unresolved after a repair does not block (it is minor), but the outcome cannot read met."""
    run = setup(tmp)
    to_final(run, TOOL_V1)
    out = gg(run, "brief", "--for", "final")
    write(run / "checks" / "final_checks.py", "print('all cases hold')\n")   # confirmed reproductions are saved
    rf = write(ret_path(out), final_return(last_brief(run), false="\n- \"UNRES-MARKER\" is wrong {severity: minor; consequence: confusing; repro: confirmed}"))
    gg(run, "record", "--node", "final", "--from", str(rf.relative_to(run)))
    out = gg(run, "brief", "--for", "fix")
    ids = last_brief(run)["expect"]["X"]
    write(run / "out" / "tool" / "README.md", "Renames photos by date taken. See https://example.com/exif\n")
    rx = write(ret_path(out), "".join(f"{i}: fixed : \"Renames photos by date taken.\"\n" for i in ids))
    gg(run, "record", "--node", "work", "--verdict", "corrected", "--from", str(rx.relative_to(run)))
    gg(run, "cites")
    gg(run, "rerun", ok=None)
    out = gg(run, "brief", "--for", "fixcheck")
    bi = last_brief(run)
    rc = write(ret_path(out), ruled(bi["expect"]["X"], "not fixed", EV) + "NEWLY BROKEN: none\nDANGEROUS CHANGES:\n"
               + ruled(bi["expect"]["D"], "safe") + "TESTS:\n" + f"REQUEST FIT: yes : {EV}\nBLOCKED: none\n")
    gg(run, "record", "--node", "work", "--verdict", "fixcheck", "--from", str(rc.relative_to(run)))
    gg(run, "rerun", ok=None)
    reg = findings(run)
    expect(any(v["state"] == "unresolved" for v in reg.values()), f"the finding is unresolved after the fix check: {[v['state'] for v in reg.values()]}")
    write(run / "summary.json", json.dumps({"headline": "h", "deliverable": "out/tool", "next": "n"}))
    o = gg(run, "report")
    expect("(met;" not in o and "release: BLOCKED" not in o, f"an unresolved minor finding neither blocks nor reads as met: {o[-300:]}")


def scenario_stabilize(tmp: Path) -> None:
    """Necessary obligations can be derived; credible loss is never demoted for a paraphrase; exclusions need a
    stated limit and a reason; confirmed core failures block; final-check reproductions are saved and rerun."""
    eng = _engine()
    rel = lambda run: eng.release_state(run, eng.load_graph(run), eng.read_ledger(run), findings_only=True)[0]
    run, out = _adv_ready(tmp, "auth")
    gg(run, "record", "--node", "work", "--verdict", "adversary", "--from", str(write(ret_path(out), _adv_return(
        "I1: undo never removes a photo's last name | from: \"no photo is ever lost by undo\" | authority: necessary\n"
        "I2: renamed files keep their bytes | from: \"every photo stays exactly as it was\" | authority: necessary | why: a changed photo is a damaged file, which the request forbids\n"
        "I3: names stay short | from: \"the user likes short names\" | authority: explicit",
        "I1: broken : a journal line naming the same file twice makes undo delete the only copy {severity: critical; consequence: a lost photo; repro: confirmed}\n"
        "I2: broken : the second run rewrites the date tag inside one photo {severity: major; consequence: a damaged file; repro: confirmed}\n"
        "I3: broken : one name came out 80 characters long {severity: major; consequence: long names}"
    ).replace("CRITICAL: none", "CRITICAL:\n- I1: undo deletes the only copy")).relative_to(run)))
    f = {x["text"][:2]: x for x in findings(run).values() if x["category"] == "broken promise"}
    expect(f["I1"]["severity"] == "critical" and f["I1"]["authority"] == "necessary",
           f"credible loss behind a paraphrased quote is not demoted: {f['I1']}")
    expect(f["I2"]["authority"] == "necessary" and f["I2"]["severity"] == "major",
           f"a necessary obligation derived from a quoted parent with a reason keeps its authority: {f['I2']}")
    expect(f["I3"]["authority"] == "advisory" and f["I3"]["severity"] == "minor",
           f"a claimed requirement with no quote, no reason and no loss is advisory: {f['I3']}")
    # checker exclusions: a stated limit and a reason, or it stays unresolved
    run, out = _adv_ready(tmp, "scope")
    write(run / "request.md", REQUEST + "Nothing else uses the folder while it runs.\n")
    gg(run, "record", "--node", "work", "--verdict", "adversary", "--from", str(write(ret_path(out), _adv_return(
        "I1: no photo's bytes disappear | from: \"cannot lose or damage a file\"", f"I1: holds : {EV}",
        scope="\n- another program renaming at the same time | \"Nothing else uses the folder while it runs\" | because: that needs a second program changing the folder\n"
              "- case-insensitive disks | \"Write a tool that renames photos by date\" | because: we could not run one here")).relative_to(run)))
    sc = {x["text"][:20]: x for x in findings(run).values() if x["category"] in ("out of scope", "unsupported exclusion")}
    good = next(v for k, v in sc.items() if k.startswith("another"))
    bad = next(v for k, v in sc.items() if k.startswith("case"))
    expect(good["category"] == "out of scope" and bad["category"] == "unsupported exclusion" and rel(run) == "UNVERIFIED",
           f"an exclusion needs words that state a limit; one that only quotes the request stays unresolved: {good['category']} {bad['category']} {rel(run)}")
    # release: a confirmed failed scenario blocks even though it is major; a reasoned major does not
    run = setup(tmp / "rel")
    worker_round(run, TOOL_V1)
    gg(run, "cites")
    out = gg(run, "brief", "--for", "check", "--node", "work")
    failed = use_return(last_brief(run)).replace("S1: met : first use", "S1: failed : undo after a second run restored the first run instead; first use")
    gg(run, "record", "--node", "work", "--from", str(write(ret_path(out), failed).relative_to(run)))
    expect(rel(run) == "BLOCKED", f"a confirmed failure of a core behaviour blocks release even when it is major: {rel(run)}")
    # the final check saves its confirmed reproductions; without the script the evidence is unverified
    run = setup(tmp / "fin")
    to_final(run, TOOL_V1)
    out = gg(run, "brief", "--for", "final")
    expect("checks/final_checks.py" in read(Path(last_brief(run)["path"]) if "path" in last_brief(run) else run / "nothing") or
           any("final_checks.py" in read(b) for b in (run / "briefs").glob("final-*.md")), "the final brief may write checks/final_checks.py")
    ret = final_return(last_brief(run), false="\n- \"never deletes\": undo removed a name {severity: minor; consequence: confusing; repro: confirmed}")
    gg(run, "record", "--node", "final", "--from", str(write(ret_path(out), ret).relative_to(run)))
    ns = [x for x in findings(run).values() if x["category"] == "reproduction not saved"]
    expect(ns and rel(run) == "UNVERIFIED", f"a confirmed reproduction the final check did not save leaves the release unverified: {ns} {rel(run)}")
    run = setup(tmp / "fin2")
    to_final(run, TOOL_V1)
    out = gg(run, "brief", "--for", "final")
    write(run / "checks" / "final_checks.py", "print('all cases hold')\n")
    gg(run, "record", "--node", "final", "--from", str(write(ret_path(out), ret).relative_to(run)))
    expect(not any(x["category"] == "reproduction not saved" for x in findings(run).values()),
           "a saved final-check script settles the evidence requirement")
    o = gg(run, "rerun", ok=None)
    expect("final_checks.py" in o, f"the final check's script is rerun with the other saved checks: {o[-200:]}")
    briefs = SCRIPT.resolve().parent.parent / "assets" / "briefs"
    for name in ("use.md", "adversary.md", "final.md"):
        t = " ".join(read(briefs / name).split())
        expect("Simulate at the boundary" in t and "confirm the simulation bit" in t and "because:" in t,
               f"the {name} brief asks for boundary simulation, a check that it bit, and a reason for each exclusion")
    expect("| why:" in read(briefs / "adversary.md"), "the adversary brief asks why a necessary invariant is necessary")


HOLIDAYS_V1 = '''import datetime as dt


def _nth(y, m, wd, n):
    d = dt.date(y, m, 1)
    d += dt.timedelta(days=(wd - d.weekday()) % 7)
    return d + dt.timedelta(weeks=n - 1)


def _last(y, m, wd):
    d = dt.date(y, m + 1, 1) - dt.timedelta(days=1)
    return d - dt.timedelta(days=(d.weekday() - wd) % 7)


def _observed(d):
    if d.weekday() == 5:
        return d - dt.timedelta(days=1)
    if d.weekday() == 6:
        return d + dt.timedelta(days=1)
    return d


def holidays(y):
    if not 2000 <= y <= 2100:
        raise ValueError(f"year {y} is outside 2000 to 2100")
    out = [("New Year's Day", dt.date(y, 1, 1)), ("Birthday of Martin Luther King, Jr.", _nth(y, 1, 0, 3)),
           ("Washington's Birthday", _nth(y, 2, 0, 3)), ("Memorial Day", _last(y, 5, 0))]
    if y >= 2021:
        out.append(("Juneteenth", dt.date(y, 6, 19)))
    out += [("Independence Day", dt.date(y, 7, 4)), ("Labor Day", _nth(y, 9, 0, 1)),
            ("Columbus Day", _nth(y, 10, 0, 2)), ("Veterans Day", dt.date(y, 11, 11)),
            ("Thanksgiving Day", _nth(y, 11, 3, 4)), ("Christmas Day", dt.date(y, 12, 25))]
    return [(n, d, _observed(d)) for n, d in out]
'''

HOLIDAYS_V2 = HOLIDAYS_V1 + '''

_federal = holidays


def holidays(y):  # REGIONAL-EXCEPTION: Inauguration Day, Washington DC area only
    out = _federal(y)
    if (y - 1965) % 4 == 0:
        out.insert(2, ("Inauguration Day", dt.date(y, 1, 20), dt.date(y, 1, 20)))
    return out
'''

ACCEPTANCE = '''import datetime as dt, importlib.util, os, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("t", Path(os.environ["GG_ARTIFACT"].split(";")[0]) / "tool.py")
t = importlib.util.module_from_spec(spec)
spec.loader.exec_module(t)
bad = []
h = {y: t.holidays(y) for y in (2020, 2021, 2022, 2027)}
off = lambda y, name: dict((n, o) for n, d, o in h[y])[name]
if len(h[2020]) != 10:
    bad.append("1: 2020 has 10 holidays")
if len(h[2021]) != 11:
    bad.append("2: 2021 has 11 holidays")
if off(2027, "Juneteenth") != dt.date(2027, 6, 18):
    bad.append("3: Juneteenth 2027 is taken off on Jun 18")
if off(2022, "New Year's Day") != dt.date(2021, 12, 31):
    bad.append("4: New Year's Day 2022 is taken off on Dec 31 2021")
if off(2027, "Christmas Day") != dt.date(2027, 12, 24):
    bad.append("5: Christmas 2027 is taken off on Dec 24")
try:
    t.holidays(1999)
    bad.append("6: 1999 is refused")
except ValueError:
    pass
for b in bad:
    print("FAIL acceptance", b)
sys.exit(1 if bad else 0)
'''

HOLIDAY_REQUEST = ("Write a Python script that prints every US federal holiday for a year from 2000 to 2100, with the "
                   "date federal employees get off. Follow the federal rule for weekends. Include each holiday only in "
                   "the years it existed. Bad input prints a clear message.\n")
REGIONAL_FIX = '"# REGIONAL-EXCEPTION: Inauguration Day, Washington DC area only"'


def _holiday_run(tmp: Path, name: str):
    run = setup(tmp / name)
    write(run / "request.md", HOLIDAY_REQUEST)
    to_final(run, HOLIDAYS_V1)
    write(run / "checks" / "acceptance.py", ACCEPTANCE)
    return run, gg(run, "rerun")


def _holiday_final(run: Path, ret_edit) -> None:
    out = gg(run, "brief", "--for", "final")
    ret = ret_edit(last_brief(run))
    gg(run, "record", "--node", "final", "--from", str(write(ret_path(out), ret).relative_to(run)))


def _holiday_fix(run: Path) -> str:
    out = gg(run, "brief", "--for", "fix")
    ids = last_brief(run)["expect"]["X"]
    write(run / "out" / "tool" / "tool.py", HOLIDAYS_V2)
    body = "".join(f"{i}: fixed : {REGIONAL_FIX}\n" for i in ids)
    gg(run, "record", "--node", "work", "--verdict", "corrected", "--from", str(write(ret_path(out), body).relative_to(run)))
    return gg(run, "rerun", ok=None)


def scenario_holiday_scope(tmp: Path) -> None:
    """The first version passed its six acceptance tests; a checker asked for a
    regional exception outside the recorded scope; the fixer built it and the acceptance tests failed. The verified
    version must stand, the request must settle the scope question, and the addition must not block completion."""
    eng = _engine()
    rel = lambda run: eng.release_state(run, eng.load_graph(run), eng.read_ledger(run), findings_only=True)
    run, o = _holiday_run(tmp, "repair")
    expect("verified version" in o and any((run / "verified").iterdir()),
           f"a version that passes every check is kept as the verified version: {o[-200:]}")
    v1 = read(run / "out" / "tool" / "tool.py")
    regional = ('\n- "every US federal holiday": Inauguration Day (Jan 20 every four years) is missing '
                '{severity: critical; consequence: federal employees near Washington lose a day off; repro: reasoned}')
    _holiday_final(run, lambda b: final_return(b, false=regional))
    xi = next(x for x in findings(run).values() if "Inauguration" in x["text"])
    o = _holiday_fix(run)
    reg = findings(run)
    expect("set aside" in o and read(run / "out" / "tool" / "tool.py") == v1,
           f"a repair that breaks the acceptance tests does not replace the verified version: {o[-300:]}")
    expect("REGIONAL-EXCEPTION" in "".join(read(f) for f in (run / "rejected").rglob("tool.py")),
           "the rejected repair is kept, not lost")
    expect(reg[xi["id"]]["category"] == "scope conflict" and reg[xi["id"]]["state"] == "for user",
           f"the finding whose repair broke the acceptance tests becomes a scope conflict: {reg[xi['id']]}")
    expect(rel(run)[0] == "CLEARED" and "pass on this version" in gg(run, "rerun"),
           f"the verified version is handed over and the scope conflict does not block it: {rel(run)}")
    expect(not eng.unverified_repair(eng.read_ledger(run)), "a repair set aside leaves no unchecked repair behind")
    o = gg(run, "finding", "--in-scope", xi["id"], "--quote", "federal employees near Washington", ok=False)
    expect("request" in o, f"a scope conflict becomes a defect only on the request's own words: {o[-160:]}")
    write(run / "summary.json", json.dumps({"headline": "h", "deliverable": "out/tool", "next": "n"}))
    o = gg(run, "report", ok=None)
    expect("offered separately" in o and "repairs set aside" in o,
           f"the report shows the scope conflict apart and the repair set aside: {o[-400:]}")
    attribution = "Created with AI using the Goal Graph skill. Download it at"
    gg(run, "draw", ok=None)
    expect(all(attribution in read(run / f) for f in ("report.html", "plan.html") if (run / f).is_file())
           and (run / "report.html").is_file() and (run / "plan.html").is_file(),
           "report.html and plan.html carry the attribution line")
    expect(attribution not in read(run / "out" / "tool" / "tool.py"), "the deliverable carries no attribution line")
    skill_md = read(SCRIPT.resolve().parent.parent / "SKILL.md")
    expect("Never\n  add it to the deliverable" in skill_md or "Never add it to the deliverable" in skill_md,
           "SKILL.md keeps the attribution line out of deliverables")
    # the checker labels it correctly: nothing goes to repair and the deliverable completes
    run, o = _holiday_run(tmp, "labelled")
    sections = ("MISMATCHES: none\n"
                "SCOPE CONFLICTS:\n- add Inauguration Day for the Washington area | contradicts: \"every US federal holiday\"\n"
                "LIMITATIONS:\n- holidays Congress adds in the future are not known today\n"
                "ENHANCEMENTS:\n- a --region option for regional observances\n")
    _holiday_final(run, lambda b: final_return(b).replace("MISMATCHES: none\n", sections))
    cats = sorted(x["category"] for x in findings(run).values())
    expect(cats.count("scope conflict") == 1 and cats.count("limitation") == 1 and cats.count("enhancement") == 1,
           f"scope conflicts, limitations and enhancements are kept apart: {cats}")
    expect(rel(run)[0] == "CLEARED", f"none of them blocks or withholds the release: {rel(run)}")
    enh = [x for x in findings(run).values() if x["category"] == "enhancement"]
    expect(enh and enh[0].get("authority") == "advisory" and not enh[0].get("provisional"),
           f"an enhancement is read as advice, not a requirement: {enh}")
    expect(not [x for x in findings(run).values() if x["state"] == "open"], "nothing is left open for repair")
    # an unlabelled worry about a future change is a limitation, never a critical defect
    run, o = _holiday_run(tmp, "future")
    future = ('\n- "every US federal holiday": a holiday added by a future law will be missing '
              '{severity: critical; consequence: a missing day off; repro: reasoned}')
    _holiday_final(run, lambda b: final_return(b, false=future))
    fx = [x for x in findings(run).values() if "future law" in x["text"]]
    expect(fx and fx[0]["category"] == "limitation" and fx[0]["severity"] == "informational" and rel(run)[0] == "CLEARED",
           f"an unknown future change is a limitation, not a critical finding: {fx} {rel(run)}")
    # a real loss defect whose repair breaks acceptance: the repair is set aside, the defect stays open
    run, o = _holiday_run(tmp, "loss")
    loss = ('\n- "prints": the output file is overwritten and the old one lost '
            '{severity: critical; consequence: lost output; repro: confirmed}')
    _holiday_final(run, lambda b: final_return(b, false=loss))
    xl = next(x for x in findings(run).values() if "overwritten" in x["text"])
    _holiday_fix(run)
    fl = findings(run)[xl["id"]]
    expect(fl["state"] == "open" and fl["category"] != "scope conflict",
           f"a loss defect whose repair broke the acceptance tests stays open for another repair: {fl}")
    briefs = SCRIPT.resolve().parent.parent / "assets" / "briefs"
    for name in ("use.md", "adversary.md", "final.md"):
        t_ = read(briefs / name)
        expect(all(k in t_ for k in ("SCOPE CONFLICTS:", "LIMITATIONS:", "ENHANCEMENTS:")),
               f"the {name} brief asks for scope conflicts, limitations and enhancements apart from defects")
    expect("Do not change what the card already settled" in read(briefs / "fix.md"),
           "the fix brief forbids changing what the card settled")


def main() -> int:
    for fn in (scenario_roles, scenario_registry, scenario_partly_fit, scenario_validator, scenario_thin, scenario_clean,
               scenario_budget, scenario_adversary, scenario_cites, scenario_templates, scenario_containment, scenario_rules, scenario_command, scenario_fresh, scenario_testpass, scenario_ingest, scenario_methods, scenario_uncertainty, scenario_unresolved_minor, scenario_stabilize, scenario_holiday_scope):
        if os.environ.get("GG_TEST_ONLY") and fn.__name__ not in os.environ["GG_TEST_ONLY"].split("|"):
            continue
        with tempfile.TemporaryDirectory() as tmp:
            try:
                fn(Path(tmp))
            except Exception as e:  # a crash in a scenario is a failed check, not a stopped suite
                FAILS.append(f"{fn.__name__} crashed: {type(e).__name__}: {e}")
    if FAILS:
        for f in FAILS:
            print("FAIL", f)
        print(f"test_goalgraph: {len(FAILS)} check(s) failed")
        return 1
    print("test_goalgraph: all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
