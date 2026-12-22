*Developed by Trivr Solutions LLC, [www.trivr.com](https://www.trivr.com)*

# Briefs

You do not write briefs. `goalgraph.py brief` builds each one from run files and
writes it to `briefs/`; you send that file to a fresh agent exactly as it is. The
templates are in `assets/briefs/`. Change a template only when changing the skill.

Why: in testing, briefs the coordinator wrote carried its own framing (assumptions,
a rule about a discontinued option, its list of doubts) and the user's stored setup
(platform, location, toolchain) that the request never mentioned. The plain answer
had none of it. A brief built from run files can carry only what the user said,
what earlier agents wrote, and what a checker found.

## What a brief can contain

| Field | Comes from |
|---|---|
| The request | the path to `request.md` |
| Fixed by the user | card Givens and Off limits lines, kept only when every quote in the line is found in `request.md` or a recorded answer. Other lines are dropped and counted in the command's output |
| Reader and size | the card's `Reader and size:` line |
| Files that came with it | everything under `inputs/` |
| User notes | `note` entries for that block, in the user's words |
| Retry note | the failed checker's KNOWN ERRORS and FIX lines, verbatim |
| Least sure | the worker's own LEAST SURE line |
| Coverage list | `coverage.json`, ids and text |
| Links | `cites.json`: every row, with what the script found |
| Rests on | every line of `rests/*.md` |
| Saved checks | the latest `rerun` results on this exact version |
| Changed lines | a diff of the result against the version a checker last saw |
| Findings (fix) | the final check's return, quoted |

Nothing else goes in. If something a worker needs is missing, it belongs in the
request (ask the user) or in a file under `inputs/`, never in a line you add.

## Kinds

`brief --dir <run> --for <kind> [--node <id>]`

| `--for` | Template | When |
|---|---|---|
| `worker` | `whole` (the only task block, S and M), `part` (L parts), `assembler` (the deliverable block with needs), `improve` | Each pass of a block, first try and retry. `start` refuses a block whose brief is missing or edited |
| `check` | `use` when the check sentence starts "Use it:", otherwise `review` | Once per block, on its first version. Snapshots the result |
| `adversary` | `adversary` | When the card has Promises, after every block is settled and before the final check. Writes `checks/invariants.py` |
| `final` | `final` | After every block is settled, `cites` and `rerun` are current. Carries the diff since the first checked version |
| `fix` | `fix` | After the final check found anything. Numbers every finding F1, F2... |
| `fixcheck` | `fixcheck` | After the fix is recorded and `cites` and `rerun` are current on the fixed version. Carries the fix's full diff |
| `impossible` | `impossible` | When a worker's return says IMPOSSIBLE |
| `audit` | `audit` | Blocks with `"audit": true`, after a command check passes |

## Contracts and scratch copies

Every brief opens with a contract built from `ROLES` in the script: what this role
may do, may never do, which paths it may write, what to do when blocked, and when it is
done. The same table is the one the script enforces, so the words and the checks do
not drift apart. Checker briefs (use, review, final, fix check) hand the checker a
scratch copy under `scratch/`: whatever it runs, installs or leaves there never
touches the result. `rerun` runs saved checks against a fresh scratch copy, whose path it
gives them in `GG_ARTIFACT`; the result itself is never the test workspace.

## Dangerous code

`brief --for check` (use checks on the deliverable) and `brief --for final` list every
unit of code in the result that holds a call that can delete, overwrite, move or
rename, numbered D1, D2..., with the ones changed since the first check marked. The
fix check gets the same list for the lines the fix changed. Each D id needs a ruling
(safe, unsafe, cannot settle) with the case the checker ran, real or simulated. The
list is the least a checker covers; it adds what it finds under OTHER RISKS.

## Findings and severity

Every finding a checker lists ends with `{severity: critical|major|minor|informational;
consequence: ...; repro: confirmed|reasoned}`; a finding with no severity is kept as major.
An unsafe dangerous call is critical. A broken invariant takes the severity its adversary
gives it (or its CRITICAL list); its authority decides whether it can block at all.
Each finding also carries authority and evidence status, and whether it blocks is decided
from the three together (`references/report.md`, Release). Each finding
goes into `findings.json` with a permanent id. The fix brief lists every open one by
that id; the fixer answers each (`X3: fixed : "<line now in the work>"`); the fix check
rules on every claimed fix by the same id. `goalgraph.py finding` lists the registry.

## Returns

Every agent writes its own return to the path its brief names and replies with that
path. `record --from <that path>` reads it: the verdict, KNOWN ERRORS, coverage
rulings, new items, test lines, false statements, link and rests rulings, what the
fix says it fixed, and what the fix check found. You do not type any of these. The
script refuses a return no brief asked for, one older than its brief, one recorded
twice, and a ruling on a version that changed while it was being checked.

One validator reads every kind of ruling (tests, coverage, links, rests-on claims,
dangerous calls, carried faults, findings). A return is refused when it leaves an id
it was given without a ruling, rules one twice, rules on one nobody asked about, uses
a word outside the allowed set, gives evidence under 15 characters, answers a version
of the result that has since changed, or leaves a required line out (the fix check must rule on the request fit again). A
refused or unreadable return is set aside:
`record --node <id> --verdict redo --from <file>` counts the call; build the same
brief again for a fresh agent. Each size holds one spare call for this. A return with
a `BLOCKED:` line is logged as a correct report of an obstacle, with its call.

## What the worker files are for

- `covers/<block>.md`: what a complete answer needs, written after the work. The
  script numbers new lists when it builds a check or final brief, and at `next`.
- `cites/<block>.md`: one row per link: claim | link | "sentence copied from the
  page" | date. `cites --fetch` looks for each sentence on its page and for every
  link in the result with no row. In testing, two of three workers told to re-open
  their pages did not, and said so. A row per link is something a script can count.
- `rests/<block>.md`: claims no page settles (what code does to files on each system
  the request names, sums, which path applies). The final check attacks each one.
- `checks/use_cases.py` (use check), `checks/invariants.py` (adversary) and
  `checks/final_checks.py` (final check, for every reproduction it marks confirmed):
  `rerun` runs every `checks/*.py` on the current version; the final and fix check
  briefs carry the result, at no agent call. A confirmed final-check reproduction with
  no saved script leaves the release UNVERIFIED.
