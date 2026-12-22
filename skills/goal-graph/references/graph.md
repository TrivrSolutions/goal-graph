*Developed by Trivr Solutions LLC, [www.trivr.com](https://www.trivr.com)*

# The graph file

Contents: format, block kinds, edges, sizing rules, worked graphs (coding, knowledge
work, improve a number).

## Format

`graph.json` in the run folder. Paths are relative to the run folder unless they start
with a drive or `/`; use forward slashes.

```json
{
  "rung": "graph",
  "limits": {"passes_per_block": 3, "agent_calls": 30, "minutes": 30},
  "nodes": [
    {
      "id": "outline",
      "kind": "task",
      "role": "technical writer",
      "job": "Write the outline: one heading per question on the card",
      "needs": [],
      "artifact": "out/outline.md",
      "check": {"type": "reviewer", "how": "Every numbered question on the card has its own heading"},
      "serves": [1],
      "model": "sonnet"
    }
  ]
}
```

Fields on a block:

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | Short lowercase name, unique |
| `kind` | yes | `task`, `improve`, `gate`, `verify` |
| `job` | yes | One sentence, one job |
| `role` | task, improve | The kind of professional who does this job ("market sizing analyst", "fact checker", "test engineer"); it opens the worker's brief |
| `deliverable` | one block | `true` on the block whose artifact is what the user is handed |
| `needs` | yes | Ids whose artifacts this block reads; `[]` if none |
| `artifact` | task, improve | The one file or folder it writes |
| `check` | task, improve | `{"type": "command" or "reviewer" or "you", "how": "..."}`, or a list of them when the block must pass several (all must pass; record one verdict with a note covering each) |
| `audit` | no | `true` adds a diff audit by a fresh agent after a command check passes; only when the user turned it on |
| `serves` | task, improve | Done test numbers this block moves toward |
| `model` | no | `haiku`, `sonnet`, or `inherit` (default) |
| `max_passes` | no | Overrides `passes_per_block` for this block (at most 10) |
| `back_to` | no | Id of an earlier block to reopen when this block's check fails for an upstream reason; a list of ids when several blocks feed this one |
| `only_if` | no | Plain condition; when false, record the block `skipped` |
| `metric` | improve | `{"direction": "up" or "down", "target": 0.9, "plateau_after": 3}`; target optional |

The status of a block is never written here. The script works it out from
`ledger.jsonl` and the artifact's fingerprint.

## Block kinds

- **task**: work, then its own check by something that is not the worker. Passes when
  the check passes on the artifact as it stands.
- **improve**: repeated small steps on one artifact, each scored by a command. A step
  that beats the best score is kept; any other is reverted. Ends on target, plateau or
  cap, always holding the best version. Use for "raise this number" goals.
- **gate**: the user signs off. No artifact. Place it directly before any block that
  sends, publishes, pushes, deletes or spends.
- **verify**: the final blind check against the done tests. Exactly one, and it needs
  every block that has no other block after it.

## Edges

- `needs`: a dependency. Only when the later block reads the earlier artifact. Blocks
  with no path between them run in the same wave.
- `back_to`: a feedback edge. When this block's check fails for a reason that sits
  upstream (the draft is fine but the outline was wrong), the named block and everything
  after it reopen. The reopened block's next brief carries this checker's note. Use
  sparingly: one or two blocks per graph carry one. A block fed by several others
  lists them (`"back_to": ["fees", "refunds"]`) and you name the one at fault when
  recording (`--back fees`). A failed check recorded without `--back` just retries its
  own block.
- `only_if`: a conditional edge in words ("only if the repo has a Windows build"). You
  decide it from the artifacts when the block comes up and record `skipped` with the
  reason.

## Shape rules

- Draw it before you run it (`goalgraph.py draw`). If every step holds one block, you
  have a queue: look for work that can branch.
- Branch by independent slice: one block per source to validate, per candidate to
  size, per component to build, each with its own artifact, joined by a later block
  that reads them all. Side-by-side branches are where a graph earns its cost.
- Give a go-back edge to any block whose check can show an earlier block was wrong
  (a scorer that finds the candidates are the wrong kind of thing sends work back to
  the block that listed them).
- Nothing is sent back from the final check: what it finds goes to the one fix call,
  which `estimate` and `next` always keep a call for.
- Different jobs get different specialists. If two blocks have the same role, ask
  whether they are one job split by habit.

## Sizing rules

- Start from the deliverable and the done tests and work backwards: what artifact would let each one pass,
  and what does that artifact need to exist first.
- 3 to 8 blocks for most goals. Over 10, look for blocks that are one job split by
  habit.
- A block should take one agent one sitting: under about 60k tokens of reading. Bigger
  work becomes two blocks with different artifacts.
- Put a check between stages only where a mistake would otherwise be built on. Not
  every arrow needs a reviewer.
- Parallel branches must write different artifacts. Shared files (a manifest, an
  index, a config) belong to one block that runs after the branches.
- Cheap command checks first. A reviewer check costs an agent call per pass.
- Check where it pays. In test runs about half the reviewer calls confirmed work that
  was already sound. Give a block its own reviewer when its error would change the
  result and nothing later would catch it (a cost model, a licence reading, a safety
  property). A fact sheet per source is checked by a command (every claim has a link
  that resolves, required fields present) or by the reviewer of the block that reads
  it, told to open the sources behind the figures it uses.
- The deliverable block carries a use check as well as, or instead of, a reading
  review (`assets/briefs/use.md`). It is the only check that can fail a result for
  being correct and unusable. In `graph.json` it is a `reviewer` check whose
  sentence starts "Use it:" and says what the user will do with the result.
- Budget the deliverable's size on the card and put it in the builder's brief: the
  reader, what they will do, the limit. A builder with no limit writes everything.

## Preflight

Run `rerun` now, before any work: the script runs every command check itself and logs
each exit code and last lines. Record each block that carries one: `record --node <id>
--preflight --verdict fail|pass` (a preflight costs no agent calls). A check that already passes
is either true (record `--preflight --verdict pass`; that block is done) or too weak
(tighten it). A check on a block whose inputs do not exist yet cannot be judged at
preflight; the script refuses a pass there. Anything the card says must not change and
that git does not guard gets fingerprinted now with `goalgraph.py guard --dir <run>
--path <file or folder>`; the same command later answers `unchanged` or fails, so a
check can prove it stayed the same. For reviewer checks, read the test once more against
an empty or placeholder artifact: it must fail.

## Sizes

The size is recorded before anything is drawn (`goalgraph.py size`), and it sets the
call limit on the card. Nothing is done twice at any size.

- **S, 7 calls.** One `task` block marked `"deliverable": true` with `max_passes` 2
  and one reviewer check that starts "Use it:", then `verify`. One worker does the
  whole job from the request; the use check rules on it; one retry if it fails; the
  final check; the fix call; the check of the fix; one spare for a return that
  cannot be read. A guide, a checklist, a document, a small tool.
- **M, 10 calls.** The same shape with `max_passes` 3, or two blocks when one thing
  must exist before the other can be checked (a tool, then its packaging). An
  `improve` block for a number. Code with safety promises usually belongs here: the
  first build tends to fail its use check on something real.
- **L, 16 calls.** A graph, only for work one agent cannot hold: a pick or decision
  the request says later work will be built on, or a build with several parts.
  Three or four parts side by side (per source, per candidate, per component), each
  checked by a command (every claim has a link, required fields present; for code,
  its own tests); where the result rests on sums, one part that does them with a
  reviewer who recomputes them; then one **assembler** block, `"deliverable": true`,
  that needs all the parts and carries the use check. Then the final check and the
  fix. A build with more than a handful of parts needs a limit the user sets.
- **The split is a first guess.** Part workers report what is needed but not theirs;
  the assembler fills gaps between parts and may ask for one more part. Add it with
  `amend` when the calls left cover it.
- **Done tests at S:** the ones that decide the answer and keep it honest. Breadth
  comes from the coverage list, not from extra tests.
- **The deliverable has a size target, not only a ceiling.** Put the reader, what
  they will do with it and a target well under the limit in the brief. A result
  that sits at its cap has no room for what the fix call must add; every fix that
  adds something cuts something of less use.
- A run does not grow in size on its own. If an S run turns up something worth
  running down, the result says so and offers the larger size.

## Worked graph: coding

Goal: "The CSV importer handles quoted commas; tests prove it; nothing else changes."

```json
{
  "rung": "graph",
  "limits": {"passes_per_block": 3, "agent_calls": 20, "minutes": 30},
  "nodes": [
    {"id": "failing-test", "kind": "task", "role": "test engineer", "job": "Add tests for quoted commas that fail on the current code",
     "needs": [], "artifact": "../../tests/test_import_quotes.py",
     "check": {"type": "command", "how": "pytest tests/test_import_quotes.py exits non-zero with assertion failures, not import errors"},
     "serves": [1], "model": "sonnet"},
    {"id": "fix", "kind": "task", "role": "software engineer", "deliverable": true, "job": "Change the parser so the new tests pass",
     "needs": ["failing-test"], "artifact": "../../src/importer/parser.py",
     "check": {"type": "command", "how": "pytest exits 0 for the whole suite"},
     "serves": [1, 2], "model": "sonnet", "back_to": "failing-test"},
    {"id": "scope", "kind": "task", "role": "code reviewer", "job": "List every changed file and why",
     "needs": ["fix"], "artifact": "out/changes.md",
     "check": {"type": "command", "how": "git diff --stat against the branch point shows only parser.py and the new test file"},
     "serves": [3], "model": "haiku"},
    {"id": "final", "kind": "verify", "job": "Rule on each done test from the artifacts", "needs": ["scope"]}
  ]
}
```

The test-first block's check is a failure on purpose: it proves the tests can fail.

## Worked graph: knowledge work

Goal: "A pricing memo for the desktop app that answers the four questions on the card,
every number sourced."

```json
{
  "rung": "graph",
  "limits": {"passes_per_block": 3, "agent_calls": 24, "minutes": 40},
  "nodes": [
    {"id": "rivals", "kind": "task", "role": "pricing researcher", "job": "Collect current prices and tiers for the five named rivals",
     "needs": [], "artifact": "out/rivals.md",
     "check": {"type": "reviewer", "how": "All five rivals present, each price with a link and the date read"},
     "serves": [2], "model": "haiku"},
    {"id": "buyers", "kind": "task", "role": "customer researcher", "job": "Summarise what buyers say about price in the review files",
     "needs": [], "artifact": "out/buyers.md",
     "check": {"type": "reviewer", "how": "Each claim carries a quoted review line and its file"},
     "serves": [2], "model": "haiku"},
    {"id": "memo", "kind": "task", "role": "pricing strategist", "deliverable": true, "job": "Write the memo answering the four questions from the two notes",
     "needs": ["rivals", "buyers"], "artifact": "out/memo.md",
     "check": {"type": "reviewer", "how": "Four headings matching the four questions; a recommendation; every number traceable to a note"},
     "serves": [1, 2, 3], "model": "inherit", "back_to": "rivals"},
    {"id": "final", "kind": "verify", "job": "Rule on each done test from the artifacts", "needs": ["memo"]}
  ]
}
```

`rivals` and `buyers` share no edge, so they run in one wave.

## Worked graph: improve a number

Goal: "Classifier prompt reaches 0.90 accuracy on the held-out set without touching the
set or the scorer."

```json
{
  "rung": "loop",
  "limits": {"passes_per_block": 8, "agent_calls": 24, "minutes": 45},
  "nodes": [
    {"id": "tune", "kind": "improve", "role": "prompt engineer", "deliverable": true, "job": "Change one thing in prompt.txt per step, aimed at the most common failure in the last run",
     "needs": [], "artifact": "../../prompt.txt",
     "check": {"type": "command", "how": "python score.py --set heldout prints accuracy"},
     "metric": {"direction": "up", "target": 0.9, "plateau_after": 3},
     "serves": [1], "model": "sonnet"},
    {"id": "final", "kind": "verify", "job": "Rule on each done test from the artifacts", "needs": ["tune"]}
  ]
}
```

Tune on a working set and score the done test on the held-out set where both exist;
otherwise the loop learns the test.
