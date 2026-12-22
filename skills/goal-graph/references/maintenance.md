*Developed by Trivr Solutions LLC, [www.trivr.com](https://www.trivr.com)*

# Maintaining this skill

For whoever changes goal-graph after a test or a bad run. Not read during a run.

## Why this file exists

Turning each fault into a rule does not work. The next version ships a new gap of the
same kind, and the run costs more. Rules say where the coordinating session should
look, and the gaps are always the thing it did not think of. A rule per gap adds one
item and misses the next.

## A fault found in testing becomes a test, not a rule

1. **Write the case first.** Add a folder under `evals/` named for what shipped
   (`shipped-gap-<what>`), with the request that produced it and graders that fail
   on the old result. This costs nothing at run time and never bloats `SKILL.md`.
2. **Ask which step should have caught it, and why it did not.** There are seven
   places: no worker's list had it; it was "not mine" and the assembler did not
   pick it up; a checker's own list did not have it; a checker had it and ruled it
   covered; it was ruled missing and shipped anyway; it was a claim with no row in
   `cites/` or `rests/`; it was a dangerous call no check was made to rule on (new,
   changed or old). Name one.
3. **Change the step, never add an item.** If the answer is "the list did not have
   it", the fix is to how lists are made (who writes them, from what kinds of
   source), stated for every task. "Also check the upload error pages" is an item;
   "a checker's list draws on how the thing fails as well as how it is done" is a
   step. If you cannot state the change without naming the task, it is an item:
   keep it as the eval case and change nothing.
4. **One in, one out.** Any rule added to `SKILL.md` or a reference removes at least
   as many lines as it adds. `SKILL.md` stays under 420 lines.
   Coordinator turns re-read it, so every line costs on every turn.
5. **A gap that shipped although it was on the list is a script bug.** Fix the gate
   in `goalgraph.py`, add a positive case to `scripts/test_goalgraph.py` (look for a
   planted marker or id, never for an absence), and add the defect to
   `scripts/mutation_test.py`. The suite is trusted only while every mutation fails it.
6. **A rule an agent skipped becomes a file the script checks.** Agents skip rules
   that cost them effort and say so ("checked against this session's fetches"). Do
   not restate the rule louder: have the agent write a file whose absence or form a
   script can see (a row per link, a return per check, a saved test per case).

7. **A role broken by an agent is a script gate or a logged violation, not a louder
   sentence.** If a coordinator deletes a checker's stray files to get a
   ruling recorded, the fix is scratch copies for checkers and a violation log, not a
   warning. Live behaviour tests (`evals/behaviour.json`) check that agents read
   their contracts; the regression script checks that the script holds when they do not.

## Reading test results

- Give judges the eval cases only after they have scored, or the cases steer the scores.
- One run per task cannot tell a change from noise. The same unchanged plain answer
  scored between 19 and 28 out of 30 across tests. Run each task at least twice,
  and one fresh plain answer per task, before believing a margin.
- Score against a fixed list as well as the judges' points: every item any judge has
  named missing so far (`evals/shipped-gap-*`). The count of those in the result
  moves less than a 30-point score.
- When a review template asks for "the one-sentence change to the skill that would
  fix it", it is asking for a patch. Ask instead: which step, and why it missed.
- Count calls that changed the result and calls that only confirmed. A check that
  has only ever confirmed is a candidate to remove.

## Measuring a version

Measure the team, not each agent. The headline numbers are collective: target defects
found by any role, defects contained (BLOCKED or UNVERIFIED, never CLEARED), false
accusations on corrected versions, rulings accounted for, and generated tests that pass
on the corrected version and fail on the defective one. Discovery by each role is a
diagnostic, not a threshold: requiring two of three roles to find the same defect works
against giving them different methods. Replay locked returns deterministically before
spending agent calls; run new agents only for a question the replay cannot answer.

## What a wrong approach looks like

- A judge-named gap that is on no list (worker, assembler or checker) in two or more runs: the
  lists are not finding what judges find, and more enforcement will not help.
- Results no better than the worker's first version: the checks and the fix add
  nothing for that kind of request. Narrow where the skill is used.
- A plain answer preferred on two kinds of task: say in the description that the
  skill is for picks and builds that later work rests on.
