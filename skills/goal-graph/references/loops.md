*Developed by Trivr Solutions LLC, [www.trivr.com](https://www.trivr.com)*

# Loops

A loop here is always five things: an artifact, a check from outside the worker, a
rule for what counts as progress, a cap, and what happens at the cap.

Contents: loop types; worker rules; checker rules; a pass for the wrong reason; stalls; improve loops; reviewer against the card; pauses and questions; picking up a run; the user speaks mid-run; run files nobody may edit; changing a check; retries; the fix call; the pool follows the facts; landing inside the budget; budget.

## Three loop types

| Type | Shape | Progress is | Usual cap |
|---|---|---|---|
| **Retry** | Same job again after a failed check | The checker's note is addressed | 3 |
| **Refine** | `back_to` an earlier block because the fault is upstream | The downstream check that failed now passes | The failing block's own cap (3 means two trips back) |
| **Improve** | Small scored steps, keep or revert | The score beats the best so far | 6 to 10 steps, plateau after 3 |

A reopened block starts a fresh count of passes; the block that sent it back does not,
which is what bounds the trips. Pick caps from the table unless the card says otherwise. Higher numbers buy little:
most blocks that pass, pass by the third try, and a block still failing then usually
has the wrong job or the wrong check.

## Worker rules

- One block, one artifact, one brief. The worker never sees the graph.
- The brief states the check in words so the worker knows the target, and forbids
  changing the check, the tests named as fixed, or anything off limits.
- On a retry the worker gets the checker's last note and the current artifact, and is
  told to change the artifact, not to argue with the note.
- The worker's return is a path and at most three lines: what it did, what it is unsure
  of, and whether it believes the goal for this block is impossible (with the reason).

## Checker rules

- **Command checks** you run yourself. Record the exit code and the last lines of
  output in the note. Never accept a worker's report that it ran the command.
- **Reviewer checks** go to a fresh agent with the brief `brief --for check` builds.
  It writes its own return file; `record --from` reads the verdict, known errors,
  rulings and new items from it. A reviewer never edits the artifact. There is one
  reviewer per block per run: a retry is confirmed by a command or handed on (see
  Retries below).
- **You do not write a checker's list or retype its ruling.** The script refuses
  `cover --mark`, `cover --add` and a reviewer verdict typed without `--from`. In
  testing a coordinator marked an item covered itself; another moved a partial test
  to pass on its own confirmation. Both are now impossible, not just forbidden.
- A reviewer runs on the same model as the worker or stronger.
- **User checks** show the user the artifact and the sentence, and wait.
- A reviewer fails a block only on a blocking fault: something that would change the
  result or mislead the user. Other gaps come back as NOTES. Carry the notes into the
  next block's brief and the report; do not spend a pass on them. Partial credit
  exists only in the final verify.
- A reviewer's return with an empty CHECKED line was not a review. `record --verdict
  redo --from <file>`, then build the brief again for a fresh agent.

## Catching a pass for the wrong reason

Before recording a pass, ask what the cheapest way to produce that verdict would have
been, and look for it:

- Tests pass: did a test get deleted, skipped or loosened? Diff the test files.
- Section exists: is it filled, or a heading over a sentence?
- Sources cited: open one. Does it say the thing?
- Score rose: did the scored set or the scorer change? Fingerprint both before the run.

If the cheap route was taken, record a fail with that as the note.

You ran the work, so your look is not independent. On coding goals the user can turn
on the diff audit, which hands this question to a fresh agent for each passed block.

## Known errors

A reviewer that finds a wrong sum and passes the block "with a note" has let a known
error through. The user then reads a headline figure next to its own correction and
has to work out which to believe. So:

- **Always a blocking fault, whatever the size:** a calculation that does not come
  out as stated; a figure that disagrees with its source; two places in the same file
  that give different values for the same thing; a headline, total, score or pick
  that a correction elsewhere in the file changes; a confidence mark stronger than
  the evidence the file itself describes.
- **Not this rule:** wording, a missing nice-to-have, a source that could be better.
  Those stay notes.
- **Also always blocking:** a total that leaves out a cost the same file says
  applies; an estimate printed as if it were exact; options costed on different
  bases; code that does not do what its own README or report says.
- **When a passing review names one anyway,** the pass does not stand. Record it as
  `fail` with the error as the note and send the block again, as long as `next` still
  offers it a try. One pass to fix a known number is the cheapest pass in the run.
  The script enforces the common case: a return whose KNOWN ERRORS line is not
  `none` is recorded as a fail whatever its VERDICT says.
  Read the NOTES line too: a false line, two places that disagree, a missing item
  or a "not stated" the page contradicts is an error whatever the reviewer called
  it, and goes to the retry or, when no try is left, to the fix call. A quote that
  keeps the page's meaning in other words, or a slip in help text that changes
  nothing a user does, is wording: it is fixed in passing and fails nothing.
- **An admitted gap is still a gap.** A README line saying "subfolders are skipped"
  or a note saying "not covered" does not settle a coverage item. It is ruled
  `missing`, goes to the retry or the fix call, and is named as left out only when
  the fix call could not close it.
- **A reviewer's fix is held against the request too.** A fix that would cost a done
  test or drop a coverage item (cut a column a test requires, remove an option to
  save words) is left out or narrowed; cut something no item needs instead.
- **A fact inside a fix is a claim.** A reviewer's FIX often carries a new fact
  ("the 0.5% does not also apply"). It goes into the retry brief as "the reviewer
  says X; open the page and confirm before you use it", never as settled, and
  never beside "everything else has been checked and is right".
- **A fault in code is fixed in code.** When a reviewer names a behaviour that is
  wrong or unsafe, the retry changes the code and adds a test for it. Writing the
  fault into a "known limitations" section is not a fix, unless the request allows
  that limit and the first screen of the report states it.
- **When no try is left** (`LAND`), the block is kept as it stands and its faults are
  carried, word for word, into the final check's brief and then the fix call. A
  "corrections" section under an uncorrected headline is never the delivered form.
- **Follow the correction through.** A changed score changes a total, and a changed
  total can change a ranking, a margin, or a "what would change the pick" line. The
  fix is not done until those are recomputed. If two corrections together produce a
  tie or flip the pick, the deliverable says so in its first screen.
- **The final check** treats a headline that disagrees with a correction in the same
  file as a failed done test, not a partial one.

## Retries

A retry is one worker call. It gets the checker's note and nothing softer. There is
no second reviewer for it, because in testing the rechecks mostly confirmed sound
work and used the calls that would have fixed what the final check found.

- **What a command can confirm, you confirm:** `rerun` the saved checks, recompute
  the sum, search the file for the corrected line. Record `--verdict pass --errors none
  --calls 1` with the command and its result in the note.
- **What only a reader can judge is handed on:** `--verdict pass --deferred --note
  "<each fault handed on>"`. Those faults go into the final check's brief under
  "said to be fixed: confirm each", with the diff of every line the retry changed.
  You do not rule on them yourself.
- **The worker's doubts travel the same way.** Every return ends with what the
  worker is least sure of. That line goes, word for word, into the next checker's
  brief to settle. One the pages cannot settle is stated on the result's first
  screen with what was tried. It is never dropped.
- **The use check runs once per run.**

## Stalls

The script calls a stall when two failed passes in a row leave the artifact's
fingerprint unchanged. That means the worker is not acting on the note. Change one
thing, once:

1. A model one tier up, if the block was on haiku or sonnet.
2. A narrower job: split what the note points at into its own instruction.
3. A different approach, named in the brief ("do not patch the regex again; parse by
   state machine").

Record what you changed in the next pass's note. If it stalls again the block stops and
the run reports it.

A block that stopped (out of tries, stalled twice, or confirmed impossible) takes no
more `start` or `record`. If it wrote a result, `next` says `LAND` and you keep it as
it stands (Landing inside the budget) so the run can finish. It runs again in two ways
only: work is sent back upstream (`--back`, or `reopen` of an earlier block), which
frees it without asking; or the user offers more tries of their own accord, logged
with `ask` and `answer`, then `reopen --node <id>`. You do not ask for them.

A different kind of stall: the artifact changes every pass and the check still fails
for the same reason. Three of those is the cap, and the note for the report is "the
approach, not the effort".

## Improve loops

1. Record the baseline score first (`record --preflight --score`).
2. Each step: the worker reads the failures from the last scored run, names the most
   common one, makes one change aimed at it, and saves a copy of the previous version
   next to the artifact (`<name>.prev`).
3. You run the scoring command, save its output to `last_score.txt` in the run folder
   (the next step's brief points there), and `record --score`. The script answers `KEEP` or
   `REVERT`. On `REVERT`, restore the `.prev` copy yourself before the next step. The
   script remembers the fingerprint of the best kept version and will not let the block
   settle on any other file (`next` prints `FIX`).
4. The block settles on target, on `plateau_after` steps in a row with no gain, or at
   the cap. Settled is a normal end; the best version is what stands.

Guard the measure: the worker may not edit the scored set or the scorer, and where a
held-out set exists the done test is scored on it, not on the set the worker reads
failures from. Aim each step at the most common failure, not the most recent one.

## When a reviewer and the card disagree

A reviewer sees one artifact and one check. It does not see the whole card, so its FIX
can ask for something the card forbids: drop candidates a done test says to keep, cut
a section the deliverable must have, tighten a condition the card marks as scored and
not as a filter. Neither side wins by default.

1. Before acting on any FIX, hold it against the card. If doing it would fail a done
   test, a condition or the request, quote that card line.
2. Do not apply the fix, and do not record a pass over the reviewer's head. You ran
   the work, so your ruling is not independent.
3. `record --node <id> --verdict void --note "<the fix> / <the card line>"`. It counts
   one agent call and no pass.
4. Run one fresh reviewer on the same brief with the card line added under "Also true
   and binding". Its verdict stands and is recorded as usual.
5. If that reviewer fails the block for the same reason, the check and the card truly
   conflict, and choosing between them is the user's call. The script refuses a second
   `void`. Log it with `ask --holds <id>`, show both lines and what each choice does
   to the result, and keep running every block that does not depend on it.
6. After the user rules, `answer` it. If the card stands, the check was wrong: correct
   the check's wording (in `graph.json`, then `amend`), list it as a changed check in
   the report, and have one fresh reviewer rule on the corrected check. If the
   reviewer was right, change the card line, `amend` it, and `record --verdict fail`
   with the reviewer's fix as the note; the block goes again.

A reviewer's FIX that the card allows is an ordinary fail, however much work it asks
for. This section is only for a fix the card forbids.

Prevention is cheaper: a reviewer brief carries the card conditions that bear on its
block (see the Reviewer check brief).

## Pauses and questions

A run that waits on the user can outlive the session that asked. So nothing about a
pause lives only in the chat.

- **Log the question before asking it:** `ask --dir <run> --id <short name> --question
  "<the question as the user will see it>" [--holds <block ids>]`. Name in `--holds`
  only the blocks that cannot run without the answer. Everything else keeps running;
  `next` prints `HOLD` for the held blocks and `RUN` for the rest.
- **Ask together.** Collect the questions a wave raised and send one message, not one
  per question. Each question is plain English, names what each choice does, and has
  a default the user can accept in a word.
- **Log the answer in the user's words:** `answer --id <short name> --answer "..."`.
  The script refuses a question that is open or already answered, so a resumed session
  cannot ask twice.
- More tries or a higher limit is never a question the run asks (Landing inside the
  budget). Sign-offs (`gate` blocks) are questions too. Log a sign-off with
  `ask` and no `--holds` (the gate already holds what follows it); after the user
  rules, `answer` it and `record --node <gate id> --verdict pass` or `fail`.
- **User away.** A question takes its recommended answer, logged with `answer --answer
  "default taken, user away: <the answer>"` and listed under Assumed in the report,
  only when the choice can be undone and changes no check. These always wait for the
  user: a sign-off, a change to what a check means, loosening a rule,
  a second reviewer-against-card conflict, and any change to the goal. Hold only the
  blocks that need the answer and keep running the rest.
- If `next` ends with `WAIT answer` and the user is away, verify what exists and
  report, with the open questions listed first.

## Picking up a run

When you did not start the run you are in (a new session, a resumed one, compacted
context), in this order:

1. `status --dir <run>`. Read every line: `IN FLIGHT`, `OPEN QUESTION`, `ANSWERED`,
   `USER NOTE`, `AMENDED`, `HELD BY`.
2. `claim --dir <run> --session <a short name you pick>`, then pass `--session <name>`
   on every command that writes. If it says another session holds the run and wrote
   recently, do not take over on a guess: ask the user. If that session is known to be
   gone, `claim ... --take`. Two sessions writing one log corrupt the count of passes.
3. `next` lists each block that has a worker out as `IN FLIGHT`, not as `RUN`, and
   says whether a new artifact was written. If the session that sent the worker is
   gone: a new artifact goes to the block's check (do not pay for the work twice); no
   artifact means `start` the block and send a worker again. If the worker may still
   be running (you sent it yourself, or the old session is alive), wait for it. Never
   put a second worker on an artifact someone is still writing.
4. Open questions: check the chat for an answer given after the old session stopped.
   If there is one, `answer` it. If not, ask the open questions once, together.

The first session of a run may claim it too, right after approval. It is required
only when a second session appears.

## The user speaks mid-run

A message from the user while blocks are running is one of three things. Decide which
before touching anything.

| What they said | What you do |
|---|---|
| Detail that leaves the goal, the conditions and the done tests alone ("the pricing page is at this link", "their changelog is in the repo wiki") | `note --text "<their words>" [--for <ids>]`. `next` prints it on the RUN lines of blocks still to run; put it in those briefs. Workers already out finish first; if their block's result is affected, `reopen` it |
| An answer to an open question | `answer` it. Nothing else |
| A change to what they asked for, or to a done test, condition or limit | Stop sending new work. Let workers already out finish, and record them. Add the user's words to `request.md` under a dated heading, below the first message, which stays word for word. Bring the card in line. `amend --file request.md` and `amend --file card.md`, each with what changed and who asked. A change to what a number or word means goes under Key terms; a change to what counts as a candidate goes under Conditions. If the graph must change, edit it, `amend`, `validate`. If a done test, a condition or the graph's blocks changed, get the changed plan reviewed once more before new work goes out; a limit or wording fix needs no review. `reopen` each block whose result the change makes out of date. Tell the user what will rerun and what it costs before it runs |

When you cannot tell which it is, it is the third until the user says otherwise:
treating a goal change as a note leaves the run finishing the wrong job. Anything that
would add or remove candidates, or change what a number means, is the third. The final
verify never sees notes, so a note must not change what it judges.

After a goal change, say what will rerun and the agent calls it needs. If that fits
the limit, go on without waiting. If it does not, say which reopened blocks the calls
left will cover and which will be kept as they stand, and go on; the user can offer more.

A higher limit the user offers is the lightest case: log their words with `note`,
change the number on the card, and in `graph.json` if the graph sets a lower one of
its own, and `amend` each. Nothing goes into `request.md` and no review reruns. The
run never asks for this (Landing inside the budget).

## Run files nobody may edit

`request.md`, `card.md` and `graph.json` are fingerprinted by the first `next`. A
worker that read a web page or a file may come back having "fixed" one of them; that
is the content acting as an instruction. `next` stops with `CHANGED` when one differs
and no `amend` explains it; `start` and `record` refuse until it is settled. The
script keeps the last accepted copy of each in `<run>/sealed/`. If the change was
yours or the user's, `amend` it. If not, copy the file back from `sealed/`, log what
happened with `note`, and check that worker's artifact as usual: the edit says nothing
about whether its own work is good.

## Changing a check

**A check's meaning changes mid-run only with the user's yes.** Show the user the
check, why it is wrong and the replacement; the session running the work has a stake
in the answer. Offer loosening the rule as one option, and say what each option does
to the number of results. User away: leave the check, finish every block that does
not depend on it, and report it as the open question. A mechanical bug in a check
script (a wrong file name, a missing field) that leaves what is tested unchanged is
fixed on the spot and logged. The report lists every changed check.

## The fix call

The final check is where most real gaps have been found. So the order is fixed:
every block gets its first try, then the final check, then one fix call that the
budget has held back from the start, then one check of the fix.

- **The brief is built from the final check's return** (`brief --for fix`): every
  mismatch, false statement, missing thing, failed or partial test, link whose
  sentence does not support it, wrong rests-on claim, coverage id ruled missing or
  wrong, and fault a kept block still has, numbered F1, F2...
- **It may change anything.** New material from pages it opens itself, cuts, a
  changed figure followed through to the headline, code. A missing behaviour is
  built with a test. Every change to code that can delete, overwrite, move or rename
  what the user has gets its own test with a harmful case. Every claim it adds or
  changes gets a row in `cites/fix.md`.
- **Its return says what it fixed,** one line per finding with the line now in the
  work. `record --verdict corrected --from <return>` reads it. A fixed coverage item
  whose quoted line is not in the work counts as open.
- **Then the fix is checked, once,** after `cites --fetch` and `rerun` on the fixed
  version. The fix check rules on every fixed item and on **every line the fix
  changed**, not only the lines the items point at. In testing, a retry added a
  "repair" that could destroy the user's only copy of something; every later check looked only at
  what it was told to look at and none caught it. A check after a change reviews the
  change.
- **One more repair, only for a critical fault.** When the fix check confirms a
  behaviour fault, an unsafe change or something newly broken, and at least two calls
  are left (one for the repair, one for its check), `next` offers `FIX2`. The repair
  gets only those items. It is never offered on the last call: a change nothing checks
  is not shipped as checked.
- **Otherwise nothing is edited after the fix check.** What it ruled not fixed or newly broken
  is named in the report, and the outcome is "partly". The script works the outcome
  out from the returns; `summary.json` cannot override it.
- **What stays open is named.** `cover --left <ids> --note "<why>"` for each item
  still missing or wrong, and the result says so under what is not covered.
- **A card that misread the request** is corrected before the fix call (tell the
  user what changed and `amend` it). This adds what the request asks; it never
  loosens a test.

## The pool follows the facts

A compare or pick request names options as the user knew them. When the first wave
finds that one cannot be bought or used (closed to new customers, discontinued,
merged), or that the vendor itself names a successor or a closer product for this
use, the pool changes, because a report that scores a dead option and footnotes
the live one answers a question the user no longer has.

- Add the successor or nearest live alternative as a scored candidate, labelled
  "not named by you", researched and checked like the others. Log it with `note`,
  change the card's pool line and `amend` it. This adds to what the request asks;
  it removes nothing the user named.
- The dead option stays in the report, marked in the first screen as not available,
  with the date and source. It is not ranked as if it could be chosen.
- If the calls left do not cover one more candidate, say so in the first screen
  and name the alternative as the first thing to look at next. Do not ask for more.
- Never add more than one such candidate per named option, and never swap out an
  option the user named.

## Landing inside the budget

The run is planned to finish on the agent calls it was given. It does not ask for
more, because a run that stops to ask has not delivered, and one that asks twice has
taught the user the limit means nothing.

- **First tries come first.** Every block gets one pass, and the final check and
  the fix call are always covered. A retry is paid for only out of what is left
  after that. `next` does this sum on every call.
- **`LAND <id>`** means a block failed its check and will not get another try: it is
  out of tries, stuck, or another try would eat calls the remaining blocks need. If
  it wrote a result, keep it: `record --node <id> --verdict kept --note "<what is
  still wrong, in the checker's words>"`. The script refuses `kept` while a try is
  still affordable, so it cannot be used to skip a check.
- **A kept block is finished but flagged.** Blocks after it run, and `next` prints
  `INPUT KEPT WEAK` on their RUN lines: put that in their briefs so they do not build
  on the weak part as if it were sound. Its faults go to the final check and the fix
  call; the outcome can be "met" only if the final check passes or the fix closes them.
- **An improve block** short of calls is recorded `kept` too; its best version stands
  and that is a normal end.
- **Spend where it counts.** When several blocks could retry and the calls cover only
  some, `next` takes them in graph order. If a later block matters more to the
  request, record the earlier one as kept yourself once `next` offers `LAND` for it.
- **`STOP budget`** now means the calls ran out before every block had a first try.
  That is a planning fault: say so, verify what exists, report it as the result so
  far, and name what was not reached. Still no request for more.
- **If the user offers more calls,** take them: change the card (and `graph.json` if
  it has its own lower limit), `amend` each, and `reopen` any kept block worth another
  try. That is the user's move, never yours.

## Budget

Each `record` adds agent calls to the run's count. Defaults: 1 for the worker, plus 1
if any of the block's checks is a reviewer, plus 1 if the block has the diff audit on;
0 for a preflight or a sign-off. A retry is 1. The fix call and the fix check are 1
each. An impossible check and a `redo` are 1. `cites`, `rerun` and every brief cost
none. Each size holds one call more than its plan needs, for a return that cannot be
read. `next` stops the run at the limit. Minutes are a guide for the approval
message, not enforced.
