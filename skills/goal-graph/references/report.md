*Developed by Trivr Solutions LLC, [www.trivr.com](https://www.trivr.com)*

# Report

## summary.json

Write this in the run folder after the final check (and the fix check, if any). The
script works out the outcome, the request fit and every done test from the
checkers' recorded returns; you do not write them. If `summary.json` carries one
that disagrees, `report` refuses and says what the returns give.

```json
{
  "headline": "The importer now handles quoted commas, with tests that prove it.",
  "changed": ["Test 3 was tightened after preflight: it passed before any work."],
  "next": "Revert the README change or accept it.",
  "deliverable": "src/importer/parser.py",
  "result_files": ["src/importer/parser.py", "tests/test_import_quotes.py"],
  "user_checks": [{"what": "It runs on macOS", "how": "python -m rename --dry-run ~/Pictures/test"}],
  "comparability": {"status": "controlled", "why": "same models, tools and context as the comparison"},
  "checked_in_session": false
}
```

- `headline`: what the user got, measured against their message, and consistent
  with the outcome the script prints. Never a count of tests passed. The deliverable
  and its report name no run file the user was not handed.
- `changed`: every check or card line altered after approval, and every stall
  change. Empty list if none.
- `deliverable`: the path or link of the finished thing named on the card. Required.
- `next`: one sentence. If the run stopped for a limit, what would get it the rest of
  the way.
- `checked_in_session`: true when there were no subagents and the checker returns
  were written in this session.

The outcome is `met` only when nothing stands against it: every block settled; the
final check passed, or the fix left nothing open and the fix check confirmed every
item and broke nothing; every done test `pass` on the last return that ruled on it;
every coverage item in or excluded on the user's words; every dangerous call settled.
A fit of `no` makes it `not met`. Anything else is `partly`, and the report's stop line
names each reason.

The report keeps five more dimensions apart from the outcome, so a good result cannot
hide a broken process: execution compliance (violations the script saw, and refused
attempts to step outside a role), verification completeness, enforcement (always
"soft" here), harness (independent, or assisted when `note --harness` logged a step)
and comparability (from `summary.json`, "not stated" otherwise).

## What report.html shows, in order

1. Headline and outcome, the user's request word for word, and how well the result fits it; then the stop reason when the run did not reach `DONE`.
2. The done tests: result and evidence for each.
3. The graph: blocks laid out by wave, colored by state, feedback edges dashed.
4. Every pass: time, block, verdict, pass number, score if any, the checker's note.
5. Limits used against limits set, and anything changed mid-run.
6. The card.

## Chat message

Two to five lines: met or not; which tests; why it stopped if early and what would
finish it; where the files are. Then send `report.html` and the result files.

Plain words only. The user never saw the card or the graph, so do not write
"request fit", "block", "verify", "test 4" or an id: say "the final check found",
"the cost section", "the part about undo". Anything the final check named that is
still in the result, and every item left out, is listed in the message, not left
for the report. The first
sentence matches the outcome: "partly" does not open with "you have what you asked
for". Say what was checked and by what, never more: not "nothing is missing" but
"checked against the stores' own submission pages"; and the checkers were agents,
not people.

## Parts kept as they stand

When a block failed its check and was recorded `kept` (it ran out of tries or the
budget could not cover another), the deliverable marks that part where the reader
meets it, in plain words: what is weak and why it was left. `summary.json` lists it
under `next` as the first thing a further round would fix. The script names kept
blocks in the report's stop line; the outcome is "met" only if the final check
passed anyway or the fix call closed their faults.

## For you to check

`summary.json` may carry `user_checks`: a list of `{"what": ..., "how": ...}`, one per
thing no agent could run (another operating system, a signed-in screen, the user's own
data). `what` is the claim in plain words; `how` is the exact steps or commands. The
report shows them under the outcome and the chat message ends with them. They do not
lower the outcome when the result itself says plainly that the thing was not run.
A thing an agent could have run and did not is not a user check; it is a gap.

## Release

The release is decided apart from the outcome, by fixed rules, as one of three states:

- **BLOCKED:** a confirmed violation of a required obligation (explicit, necessary or
  standard) that is critical, or major and a confirmed failure of a core behaviour (a
  failed use scenario, a broken invariant, an unmet requirement, a reproduced defect);
  or an invariant failing on the version handed over that no finding accounts for.
- **UNVERIFIED:** nothing blocks, but a required safety obligation is unresolved: an
  untested population under a guarantee, an unsettled or disputed critical, a finding
  from a refused return, an unclassified ruling, an unsupported exclusion, a confirmed
  reproduction with no saved script, or a gap in the checks (removed, not rerun, a fix
  nobody checked).
- **CLEARED:** neither. Minor and advisory findings are disclosed, not blocking.

Authority: explicit quotes the request; necessary quotes a parent requirement and says
why breaking it defeats it, and credible loss is never demoted for a paraphrased quote;
advisory cannot block. Out of scope needs the request's own words stating a limit and a
reason the condition falls under it; anything less is an unsupported exclusion and stays
unresolved. An UNVERIFIED release never reads as met.
