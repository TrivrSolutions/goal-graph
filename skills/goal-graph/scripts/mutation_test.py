#!/usr/bin/env python3
"""Mutation test for goalgraph.py: put each known defect back on purpose and require test_goalgraph.py to fail.
A mutation the suite does not catch means the suite cannot see that defect. Standard library only, pathlib.
Run: python scripts/mutation_test.py
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = (HERE / "goalgraph.py").read_text(encoding="utf-8")

TEMPLATE_MUTATIONS = [
    ("final template drops scope conflicts", "final.md", "SCOPE CONFLICTS:", "NOTES 3:"),
    ("fix template may change what the card settled", "fix.md", "Do not change what the card already settled", "Change what the card settled if needed"),
    ("final template stops asking to save reproductions", "final.md", "checks/final_checks.py", "checks/notes.txt"),
    ("adversary template stops asking for boundary simulation", "adversary.md", "Simulate at the boundary", "Simulate where convenient"),
    ("use template drops the reason for exclusions", "use.md", "| because: <why this condition falls under them>", "| note:"),
    ("adversary template stops asking what was tried", "adversary.md", "| tried:", "| note:"),
    ("final template stops asking for method conflicts", "final.md", "METHOD CONFLICTS:", "NOTES 2:"),
    ("adversary template stops asking for authority", "adversary.md", "| authority:", "| source:"),
    ("adversary template stops asking for untested populations", "adversary.md", "UNTESTED: none |", "NOTES: none |"),
    ("use template stops asking for scenarios", "use.md", "SCENARIOS:\n", "STORIES:\n"),
    ("final template stops asking for requirements", "final.md", "REQUIREMENTS:\n<one line", "NOTES:\n<one line"),
    ("final template stops asking for link evidence", "final.md",
     "K1: supports | does not support | not on page : <the words in the copied sentence that settle it, 15 characters or more>>",
     "K1: supports | does not support | not on page>"),
    ("final template drops the severity ending", "final.md",
     "what is true instead, ending {severity", "what is true instead, ending {sev"),
    ("adversary template asks evidence only for broken", "adversary.md",
     "<for holds, the scenarios you ran that tried to break it; for broken, the smallest scenario and what happened, then",
     "<the smallest scenario and what happened, then"),
]

MUTATIONS = [
    ('a repair that breaks verified checks replaces the verified version', '    base = last_verified(read_ledger(run))\n    if base and any(', '    base = last_verified(read_ledger(run))\n    if False and any('),
    ('a loss defect becomes a scope question', '        if LOSS_RE.search(it["text"]) or it["category"] == "unsafe call":', '        if False:'),
    ('a finding whose repair broke acceptance stays a defect', '            it["was_category"], it["category"] = it["category"], "scope conflict"', '            it["was_category"] = it["category"]'),
    ('separate categories can block', '    enhancements never block.\"\"\"\n    if it.get("category") in SEPARATE_CATS:\n        return False', '    enhancements never block.\"\"\"'),
    ('separate categories withhold clearance', ' or it.get("category") in SEPARATE_CATS:\n        return False\n    auth, sev, status = dims_of(it)', ':\n        return False\n    auth, sev, status = dims_of(it)'),
    ('a future change can be critical', '            and category not in SEPARATE_CATS and FUTURE_RE.search(', '            and False and FUTURE_RE.search('),
    ('the final check ignores scope sections', '        out_of_scope_items(run, reg, r, src)\n        separate_items(run, reg, r, src)\n', '        out_of_scope_items(run, reg, r, src)\n'),
    ('a scope conflict becomes a defect without the request', '        if len(quote.split()) < 3 or quote not in request_text(run):  # in-scope\n            raise Fail("finding: a scope conflict', '        if False:\n            raise Fail("finding: a scope conflict'),
    ('a repair set aside counts as unchecked', 'e.get("fixcheck") or e.get("reverted")', 'e.get("fixcheck")'),
    ('no verified version is kept', '        entry["verified_snapshot"] = f"verified/{h[:12]}"', '        pass'),
    ('a paraphrase demotes credible loss', '    if loss and declared in BLOCKING_AUTHORITY:\n        return "necessary"', '    if False:\n        return "necessary"'),
    ('a derived necessity is not accepted', '    if len(why) >= 15 and parent:', '    if False:'),
    ('an unquoted claim keeps its authority', '        return "advisory", "claimed required but quotes nothing', '        return declared, "claimed required but quotes nothing'),
    ('an exclusion needs no stated limit', '    if not any(LIMIT_RE.search(q) for q in qs):', '    if False:'),
    ('an exclusion needs no reason', '    if len(norm_text(because).split()) < 4:', '    if False:'),
    ('unsupported exclusions do not withhold clearance', '"unclassified ruling", "unsupported exclusion", "reproduction not saved")', '"unclassified ruling", "reproduction not saved")'),
    ('a confirmed major core failure does not block', '    return sev == "major" and (it.get("category") in CORE_FAILURES or it.get("repro") == "confirmed")', '    return False'),
    ('an unsaved reproduction goes unnoticed', '        if confirmed and not (run / CHECKS_DIR / "final_checks.py").is_file():', '        if False:'),
    ('the coordinator scopes without a reason', '        ok, why = scope_ok(run, f\'"{args.quote.strip()}" because {args.because}\')\n        if not ok:', '        ok, why = True, ""\n        if not ok:'),
    ('blocking ignores authority', ' or status != "violated" or auth not in BLOCKING_AUTHORITY:', ' or status != "violated":'),
    ('advisory obligations are not capped', '            if auth == "advisory" and sev in ("critical", "major"):', '            if False:'),
    ('untested safety populations do not withhold clearance', ' or (it.get("category") == "untested population" and it.get("safety", True))', ''),
    ('an undefined ruling word is dropped', '            if cls == "unknown":\n                add_finding(reg, src, "unclassified ruling"', '            if cls == "unknown":\n                continue\n                add_finding(reg, src, "unclassified ruling"'),
    ('text before the first heading is ignored', '        out["PREAMBLE"] = pre.strip()', '        pass'),
    ('partly is not a ruling', '"partly": "partly met",', ''),
    ('scope needs no words of the request', '        if len(quote.split()) < 3 or quote not in request_text(run):\n            raise Fail("finding: a finding is put out of scope', '        if False:\n            raise Fail("finding: a finding is put out of scope'),
    ('the CRITICAL list is ignored', '                if k in crit_ids:', '                if False:'),
    ('an unlisted loss is a confirmed violation', '("disputed" if "disputed" in basis.split("; authority:")[0] else "violated")', '"violated"'),
    ('a provisional critical blocks', '    if it.get("provisional") and status == "violated":\n        status = "unverified"', '    if False:\n        status = "unverified"'),
    ('unresolved obligations still clear', '    if unver or gaps:\n        return "UNVERIFIED"', '    if False:\n        return "UNVERIFIED"'),
    ('a refused return counts as accepted', 'out["accepted" if accepted else "provisional"] += 1   # coverage', 'out["accepted"] += 1   # coverage'),
    ('a use check without scenarios is accepted', '        if kind == "use" and not scen:', '        if False:'),
    ('a failed scenario is not an error', ' + [f"scenario {k} failed: {rest}" for k, w, rest in scen if w == "failed"] + [', ' + ['),
    ('an adversary without populations is accepted', '        if not pops:\n            problems.append("POPULATIONS lists none")', '        if False:\n            problems.append("POPULATIONS lists none")'),
    ('untested populations are dropped', '        for u in bullet_items(r.get("UNTESTED", "")):', '        for u in []:'),
    ('a final check without requirements is accepted', '        if not reqs:\n            problems.append("REQUIREMENTS lists none")', '        if False:\n            problems.append("REQUIREMENTS lists none")'),
    ('an unmet requirement is not kept', '        for k, w, rest in unmet:\n            text, f = parse_sev(rest)', '        for k, w, rest in []:\n            text, f = parse_sev(rest)'),
    ('a wrapped line is not part of its bullet', '            items[-1] += " " + st', '            pass'),
    ('severity read only at the very end of a line', 'SEV_RE = re.compile(r"\\{([^{}]*\\bseverity\\s*:[^{}]*)\\}", re.I)', 'SEV_RE = re.compile(r"\\{([^{}]*)\\}\\s*$")'),
    ('a refused return loses its findings', '            kept = salvage_findings(run, rp)\n            acc = account_return(run, rp, accepted=False)', '            kept = 0\n            acc = {}'),
    ('a refused finding with no severity is dropped', '            f = f or {"severity": "major", "consequence": "(no severity given)", "repro": "reasoned"}', '            if not f:\n                continue'),
    ('an unsafe ruling in a refused return is dropped', '    for m in re.finditer(r"^\\s*(D\\d+)\\s*:\\s*unsafe\\s*:\\s*(.+)$", r["_text"], re.M | re.I):', '    for m in []:'),
    ('REMAINING counts toward the evidence minimum', '        thin = [k for k, v in got.items() if len(split_remaining(v["evidence"])[0].strip()) < MIN_EVIDENCE]', '        thin = [k for k, v in got.items() if len(v["evidence"]) < MIN_EVIDENCE]'),
    ('earlier reruns leave no obligation', '    seen = {r.get("script") for e in ledger if e.get("node") == "_rerun" for r in e.get("results", []) if r.get("script")}', '    seen = set()'),
    ('a removed required check does not withhold release', '        if missing_obligations(run, graph, ledger):\n            gaps.append', '        if False:\n            gaps.append'),
    ('a retired check is still required', '    retired = {e.get("script") for e in ledger if e.get("node") == "_retire"}', '    retired = set()'),
    ('a test pass closes a finding its item ruling left open', '                    if it["id"] in bad and v_["ruling"] == "pass":', '                    if False:'),
    ('check script contents left out of the fingerprint', '        h.update(b"\\0" + sp.name.encode() + b"\\0" + sp.read_bytes())', '        pass'),
    ('command definitions left out of the fingerprint', '    h.update(json.dumps(command_checks(graph), sort_keys=True).encode())', '    pass'),
    ('a deleted invariant script does not block release', '    if adversary_done(ledger) and not (run / CHECKS_DIR / "invariants.py").is_file():', '    if False:'),
    ('fixed with no REMAINING field counts as fixed', '            if g["ruling"] == "fixed" and remaining is None:', '            if False:'),
    ('what REMAINING names under a fixed ruling is ignored', '            if g["ruling"] == "fixed" and remaining:', '            if False:'),
    ('saved scripts left out of the expected set', '    want = {f"command {nid}#{i}" for nid, i, _ in command_checks(graph)} | {sp.name for sp in check_scripts(run)}', '    want = {f"command {nid}#{i}" for nid, i, _ in command_checks(graph)}'),
    ('a rerun that skipped some checks counts as current', '    return want == {r.get("script") for r in cur.get("results", [])}', '    return True'),
    ('second repair goes straight to complete', '    return last_fix > last_chk', '    return False'),
    ('repair sent with one call left', 'REPAIR_COST = 2   #', 'REPAIR_COST = 1   #'),
    ('partly fixed leaves no residual finding', '            if g["ruling"] in ("partly fixed", "fixed but wrong"):', '            if False:'),
    ('invented ids void the whole return', '    for i in invented:\n        got.pop(i, None)', '    if invented:\n        problems.append(f"{label}: ids nobody asked about: {\', \'.join(invented[:8])}")\n    for i in invented:\n        got.pop(i, None)'),
    ('reviewer pass hides a failing command', '    if args.from_file and kind == "task" and args.verdict == "pass" and cfail:', '    if False:'),
    ('failed command only recordable as deferred pass', '    command_fail = bool(not args.from_file and args.verdict == "fail" and cfail)', '    command_fail = False'),
    ('rerun skips command checks', '    for node_id, i, how in command_checks(graph):', '    for node_id, i, how in []:'),
    ("a refused adversary return cannot be set aside", '"use|review|final|fix|fixcheck|impossible|audit|adversary")', '"use|review|final|fix|fixcheck|impossible|audit")'),
    ("a thin favourable ruling is believed", "                down = THIN_DOWNGRADE.get(got[k][\"ruling\"])", "                down = None"),
    ("any thin line voids the whole return", "        if thin and len(thin) * 2 > max(len(got), 1):", "        if thin:"),
    ("a partial BLOCKED line voids a complete return", "        if probe or not has_core:", "        if True:"),
    ("use-check unsafe call not registered",
     "                add_finding(reg, f\"{kind} check ({rel})\", \"unsafe call\"", "                (lambda *a, **k: None)(reg, f\"{kind} check ({rel})\", \"unsafe call\""),
    ("unsafe call left out of the registry",
     'add_finding(reg, src, "unsafe call", f"{where}: {v_[\'evidence\']}", "critical", "can destroy data",\n                            "confirmed", site=site_key(d))',
     'None'),
    ("critical findings left out of the fix brief",
     "items = sorted(open_findings(reg), key=",
     "items = sorted([i for i in open_findings(reg) if i['severity'] != 'critical'], key="),
    ("missing rulings ignored", "    if exp and len(missing) * 2 > len(exp):", "    if False:"),
    ("conflicting rulings: last one wins", "        if key in got and got[key][\"ruling\"] != word:\n            dup.append(key)", "        if False:\n            dup.append(key)"),
    ("invented ids accepted", "    invented = [i for i in got if i not in exp]", "    invented = []"),
    ("token evidence accepted", "MIN_EVIDENCE = 15", "MIN_EVIDENCE = 1"),
    ("a finding with no severity is dropped", "            f = {\"severity\": \"major\", \"consequence\": \"(no severity given; counted as major)\", \"repro\": \"reasoned\"}", "            continue"),
    ("partial fit after a fix reads as met", "    if fit != \"yes\":\n        why.append", "    if False:\n        why.append"),
    ("unresolved findings forgotten after a repair",
     "    still = [it for it in reg[\"items\"] if it[\"state\"] not in CLOSED]",
     "    still = [it for it in reg[\"items\"] if it[\"state\"] not in CLOSED and it[\"state\"] != \"unresolved\"]"),
    ("calls nested in a module-level if missed", "            walk(ch, u, us)", "            walk(ch, u, us) if type(ch).__name__ != 'If' else None"),
    ("one item per function, not per call",
     "                    sites.append({\"unit\": u,",
     "                    if any(x['unit'] == u for x in sites):\n                        continue\n                    sites.append({\"unit\": u,"),
    ("edits outside a write window allowed", "        if not window_open(ledger, n):", "        if False:"),
    ("saved checks run on the real result",
     "GG_ARTIFACT=\";\".join(copies.values())",
     "GG_ARTIFACT=\";\".join(abs_of(run, n[\"artifact\"]) for n in deliverable_nodes(graph))"),
    ("a critical finding does not block release", "    block = [f\"{it['id']} ({it['category']})\" for it in reg[\"items\"] if is_blocking(it)]", "    block = []"),
    ("a broken invariant does not block release",
     "                if unknown:\n                    block.append",
     "                if False:\n                    block.append"),
]


def main() -> int:
    survived, missing = [], []
    only = [x for x in os.environ.get("GG_MUT_ONLY", "").split("|") if x]   # rerun named mutations only
    with tempfile.TemporaryDirectory() as tmp:
        for name, old, new in MUTATIONS:
            if only and name not in only:
                continue
            if old not in SRC:
                missing.append(name)
                continue
            mutant = Path(tmp) / "goalgraph.py"
            mutant.write_text(SRC.replace(old, new, 1), encoding="utf-8")
            # the brief templates and report page are found relative to the script, so link them in
            assets = Path(tmp).parent / "assets"
            env = dict(os.environ, GG_SCRIPT=str(mutant))
            mut_dir = Path(tmp) / "skill" / "scripts"
            mut_dir.mkdir(parents=True, exist_ok=True)
            (mut_dir / "goalgraph.py").write_text(mutant.read_text(encoding="utf-8"), encoding="utf-8")
            link = Path(tmp) / "skill" / "assets"
            if not link.exists():
                import shutil
                shutil.copytree(HERE.parent / "assets", link)
            env["GG_SCRIPT"] = str(mut_dir / "goalgraph.py")
            p = subprocess.run([sys.executable, str(HERE / "test_goalgraph.py")], env=env, capture_output=True,
                               text=True, encoding="utf-8", errors="replace")
            caught = p.returncode != 0
            print(f"{'caught  ' if caught else 'SURVIVED'} {name}")
            if not caught:
                survived.append(name)
        for name, fname, old, new in TEMPLATE_MUTATIONS:
            if only and name not in only:
                continue
            import shutil
            base = Path(tmp) / "tskill"
            if base.exists():
                shutil.rmtree(base)
            shutil.copytree(HERE.parent / "assets", base / "assets")
            (base / "scripts").mkdir(parents=True)
            (base / "scripts" / "goalgraph.py").write_text(SRC, encoding="utf-8")
            tp = base / "assets" / "briefs" / fname
            tt = tp.read_text(encoding="utf-8")
            if old not in tt:
                missing.append(name)
                continue
            tp.write_text(tt.replace(old, new, 1), encoding="utf-8")
            p = subprocess.run([sys.executable, str(HERE / "test_goalgraph.py")],
                               env=dict(os.environ, GG_SCRIPT=str(base / "scripts" / "goalgraph.py")),
                               capture_output=True, text=True, encoding="utf-8", errors="replace")
            caught = p.returncode != 0
            print(f"{'caught  ' if caught else 'SURVIVED'} {name}")
            if not caught:
                survived.append(name)
    if missing:
        print("mutation_test: could not apply (the code moved): " + "; ".join(missing))
    if survived or missing:
        print(f"mutation_test: {len(survived)} of {len(MUTATIONS) + len(TEMPLATE_MUTATIONS)} mutation(s) survived, {len(missing)} not applied")
        return 1
    print(f"mutation_test: all {len(MUTATIONS) + len(TEMPLATE_MUTATIONS)} mutations caught by the regression suite")
    return 0


if __name__ == "__main__":
    sys.exit(main())
