*Developed by Trivr Solutions LLC, [www.trivr.com](https://www.trivr.com)*

# Intake

## Read before asking

- The whole chat, every attached file, every link the user gave. Copy attached files
  into `inputs/` in the run folder: briefs list what is there and nothing else.
- The folder or repo shape when the goal touches it: what the test command is, where
  output belongs, what is next to the work.
- Memory and project docs, to talk to the user well and to apply their format rules
  to what you write them. Stored context does not go on the card or into any brief
  unless the request or an answer states it: the run answers the request as any
  reader with that request would need it answered. In testing, a run that carried
  the user's platform, location and toolchain into its briefs built for one setup
  where the request described a general one. Where a stored fact would change the
  answer, ask; the answer is then the user's words and binds.

Keep a private list: known, missing, and "next to this work and probably off limits".

## Question rules

- Ask only what the material does not answer and what would change the run.
- One round. With a question tool, up to four questions in one call, the most
  consequential first, each able to stand alone. Without one, a single message with the
  draft tests and at most four short questions, each with its choices as short phrases
  on their own lines.
- A recommended answer wherever one exists (not for facts only the user has, such as
  which app or where the code is). Multi-select when answers can be true together. No letters or framework terms the user has not been shown in that message.
- Do not restate an earlier answer unless this question depends on it.
- "You decide" means take the recommended answer and list it under Assumed.
- "Just run" means stop asking now.
- When the request is a line or two and does not say what the answer is for, one of
  the four questions asks it: "What will you do with the answer?", with choices such
  as "A quick steer" and "A decision I will build on". The answer picks the run
  size (`references/graph.md`, Sizes): a quick steer is answered directly. This one
  is single choice.

Questions that pay most, in the order they usually matter:

1. **The target state.** "What would you look at to know this is finished?" Better than
   "what is the goal".
2. **The check.** "What would you run, open or count to confirm it?" This becomes the
   done tests.
3. **The scar.** "What went wrong the last time something like this ran on its own?"
   Each answer is an off-limits line.
4. **The part that cannot be undone.** This names the sign-offs.
5. **The limit.** How long or how many passes is this worth? Offer the defaults.

Propose, then confirm: draft the done tests, the off-limits list and the sign-offs
yourself from what you read, and let the user strike or add.
- A question where several answers can be true together never carries a "none", "not
  sure" or "skip" choice among them. Those cannot be true alongside the others, and a
  user who ticks "Linux, Web, None" has given an answer you then have to guess at.
  Say in the question that leaving it empty means none.

## Pinning the request

The full rules behind steps 3 and 4 of intake.

Read the request clause by clause and pin three things on the card, quoting the
user: the **unit** (what one item of the result is: a market, a file, a screen),
the **order** they set, if any ("before", "then", "first"), and each **key term**
that decides what gets built or measured, with the reading you take. A number keeps
its ordinary meaning: something labelled "market size" is what all buyers spend,
not one seller's revenue. If a key term has two plausible readings that lead to
different results, it is a question to the user, never a line under Assumed.

Pin the **conditions**: every qualifier in the request ("for prosumers", "native
apps", "based on this report", "under $50"), each marked as one of two kinds
(`references/intake.md` has the test). **Scope** says what kind of thing a result
must be; it is settled by definition and can remove a candidate. **Proof** says how
well something is shown; it is scored and marked with a confidence, and it never
removes a candidate. "Not found" means unknown: score it low and flag it. A
qualifier naming a source means candidates are drawn from all of that source; one
naming what the user makes is the lens for scoring fit, not a demand for proof that
others already sell it. Also pin what the user **expects back**: if the request is
plural or asks for the top of something, write how many candidates get considered
and how many get named (`Expect:` on the card).

Pin the **deliverable**: the finished thing the user is handed, and its format. Every
run ends in one, decided from the goal: an analysis, comparison or recommendation is
a designed, self-contained HTML report with charts and tables (a published page
where the session can publish one), not a markdown file; a coding goal is working
code plus a note of what changed; a document goal is the document in the format it
will be used in. The run's own `report.html` never counts. If the goal does not
settle the form, ask, with choices named by what the user would do with it.
The card's Deliverable line also names the reader, what they will do with it, and a
size limit that fits that use (`references/gate.md`, Sized for use).

## The card

Save as `card.md` in the run folder. The script reads the `Goal:` line, the numbered
done tests, and the `## Limits` lines.

```
# Goal card

Goal: <the target state, one sentence, the user's words where possible>
Unit: <what one item of the result is> ("<the user's words it comes from>")
Order: <the sequence the user set, or "none stated">
Expect: <how many candidates are considered and how many are named, such as "8 to 12 areas scored, top 3 to 5 named"; "one result" when the goal is a single thing>
Deliverable: <the finished thing the user is handed and its format, such as "an HTML report with the ranked markets, charts and sources">
Reader and size: <who reads it, what they do with it, and the limit, such as "the owner follows it step by step; under 80 steps, only steps that apply to a Mac and Windows desktop app">
Built on it: <only when the request says later work rests on this answer: the user's words for that later work, quoted. What it needs comes from the workers' and checkers' lists, not from you>
Pool: <compare or pick goals: the named options are the starting pool; a dead one is marked, its nearest live alternative is scored, labelled "not named by you">
For: <who uses the result>
Kind: coding | knowledge | number

## Conditions
- "<qualifier as the user wrote it>": <what kind of thing a result must be> (scope)
- "<qualifier as the user wrote it>": <what is scored, and what earns a high or low mark> (proof)

## Key terms
- "<term as the user wrote it>": <the reading taken> (source: the user said so | their stored definition | ordinary meaning | asked and answered)

## Promises
- "<the request's own words that promise safety or correctness, quoted>": <what must always hold>

## Done tests
1. <what is true of the result> (check: command `<the command>`)
2. <what is true of the result> (check: reviewer)
3. <what is true of the result> (check: you)

## Givens
- <what is fixed, each with the user's words or the stored preference it comes from>

## Off limits
- <what must not be touched or done, each with the user's words it comes from>

## Sign-offs
- <each step that waits for a yes: sending, publishing, pushing, deleting, spending>

## Limits
passes per block: <2 at S, 3 at M and L>
agent calls: <the run size's limit: 7, 10 or 16, unless the user set another>
minutes: 30

## Assumed
- <each answer you filled in without the user>

## Open questions
- <only while the card is a draft: what you asked and are waiting on; remove at approval>
```

Promises are only the request's own words: "cannot lose or damage a file", "no
overwrites", "I need to be able to trust it". The script keeps a Promises line only
when every quote in it is in `request.md` or a recorded answer. Promises send the work
to an adversary before the final check, and its invariants are rerun on every version.

Limits lines are `name: number`. `graph.json` may lower a limit for a small job but
never raise one; `validate` refuses a graph limit above the card's.

Every done test ends with `(check: ...)`. Three kinds:

- `command`: a command whose exit code or output settles it. Preferred wherever one
  exists.
- `reviewer`: a fresh agent reads the artifact against the sentence. Write the sentence
  so two reviewers would agree.
- `you`: only the user can tell (taste, a private fact). Keep these few; each one is a
  stop in the run.

## Scope or proof: how to tell

Ask of each qualifier: could a candidate be shown to meet it by definition alone,
without going to look for evidence? If yes, it is scope ("for individuals", "on
Windows", "not a regulated field"). If meeting it depends on what evidence turns up
("validated", "demand exists", "an app like this sells", "people pay themselves"), it
is proof. "Validate as much as you can" is an instruction about effort and honesty,
never a filter: what could not be checked is reported as unchecked.

Scope conditions get a done test that removes. Proof conditions get a scoring
criterion with anchors written on the card before any work, plus a confidence mark
(supported, partly, unknown). Write the anchors so that "nothing found" has a defined
low score.

## Analysis goals: rank, score, size, compare, recommend

These fail quietly, because a tidy table of the wrong thing passes every test about
tidiness. Before drafting tests:

- **Unit.** State what one row is, in the user's word. If they asked for areas or
  markets, a row is a market (a recurring job, who does it, what they use today) and
  no row names a product. Add a test that checks every row is that kind of thing.
- **Order.** If they said validate, then size, then propose, the graph runs in that
  order and nothing from a later stage is invented in an earlier one. Add a test.
- **Labels.** Each number carries the name of what it is in ordinary use, its formula
  and its sources. If two quantities could share a name (what all buyers spend; what
  the user's company could earn), show both, each labelled, and the second as a
  percentage of the first.
- **Everything asked for does work.** If they asked for sizing "to determine" the
  answer, size enters the rank or a stated rule says how it gates it.
- **Scope removes, proof scores.** "For prosumers" is scope: an area bought only by
  managers for teams is out, by definition. "Building native apps" is what the user
  makes: score how much an installed app helps in each area, and flag where nobody
  sells one yet as an open field or an unproven one, with the evidence. "Based on this
  report" is the source: draw candidates from every part of it, and carry each claim's
  validation verdict as a confidence mark on the row. None of these three deletes an
  area for lack of evidence.
- **Rank everything, in bands.** Every candidate that is in scope gets sized, scored
  and ranked. Present them in three bands: supported, plausible but unproven, and
  excluded by the user's standing rules (listed with the rule). Name the top of the
  list as the card's `Expect` line says. Merge candidates that have the same buyers
  and the same products before ranking.
- **Record the seeding check.** Compare the pool with the user's existing products and
  floated ideas, write the result down, and flag overlaps on the row. Do not add or
  remove a candidate because of it.
- **Market size is three nested figures**, each labelled, with its formula, sources and
  its share of the one above. Size the whole market first, then narrow:
  1. Total market (TAM): what every buyer of tools for this job spends per year,
     individuals, teams and enterprises together, worldwide unless the user limits it.
  2. Serviceable market (SAM): the part the user can serve with what they sell and to
     whom (for a prosumer studio: individuals buying for themselves, on the platforms
     shipped), as if they won all of it.
  3. Obtainable market (SOM): what they can realistically capture in the first year:
     SAM times a stated capture-rate range (low, base, high) with the reasoning for
     the range. Comparable products of their size are a cross-check on that range, not
     the source of the number; too few comparables is a note, not a failure.
  Say which of the three enters the ranking, and why. The specialist for this block is a
  market sizing analyst; if a market-sizing or market-screening skill is installed,
  the brief points the worker at it.
- **The deliverable is a report someone can read cold.** The answer first, the ranked
  table with all three sizes, a chart of the sizes, what the evidence does and does
  not support, the method, and sources as links. HTML, self-contained.
- **Candidates come from the material, not from the user's shelf.** Do not seed the
  pool with what they already own or have floated. Add a check that confirms it.
- **Criteria measure the thing, not your priors.** None awards points for a property
  you gave the candidates yourself. Read each scoring anchor and ask who it favours.

## Done-test ideas by kind

Use only what serves the goal.

**Coding**
- The test command exits 0, and the new tests fail when the change is reverted.
- The build or type check passes with no new warnings.
- The app runs and the named action produces the named result (run it; read the output).
- No file outside the named paths changed (`git diff --stat` against the branch point).

**Knowledge work**
- The document answers each numbered question the user asked, under its own heading.
- Every figure and factual claim carries a source that says it (reviewer opens three at
  random).
- It fits the stated length and names a recommendation, a first step and the open risks.
- It contradicts none of the givens.

**Improve a number**
- The score from `<command>` is at or above the target on the held-out set.
- No case that passed at baseline fails now.
- The change that moved the score is described in one line per kept step.

For a number goal, also record on the card: the exact scoring command, the baseline
score, which way is better, the target, and what the scorer must not be allowed to
change (the test set, the scorer itself).
