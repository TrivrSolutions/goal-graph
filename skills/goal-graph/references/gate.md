*Developed by Trivr Solutions LLC, [www.trivr.com](https://www.trivr.com)*

# The gate: the tests the card must pass before the user sees it

Run every test on the draft card. Fix what fails, then show the card. The first four
are the ones that decide whether the run answers what was asked; a run that skipped
them has returned one result where the user asked for several.

- **Covers the request.** Go through `request.md` clause by clause. Every instruction
  maps to a done test, including the quiet ones: the unit ("every item is a market,
  none names a product"), the order ("sizing is done before any proposal"), and "use X
  to determine Y" (X must change Y; a test that keeps X out of the result contradicts
  the request). A clause with no test gets one.
- **Only scope removes.** A candidate is dropped only by a scope condition or by the
  user's own exclusion. Everything about how well it is shown (a claim that could not
  be checked, evidence not found, no rival selling yet) lowers its score and its
  confidence mark and stays visible. Every surviving candidate is scored and ranked;
  none is left unscored.
- **A good result can pass.** For each test and rule, ask what a good answer would
  look like and whether it would get through. A rule that the best plausible answer
  fails is wrong, however rigorous it looks.
- **Count the survivors.** Before work starts, estimate how many candidates each rule
  removes, and after every narrowing step record the count
  (`goalgraph.py count --dir <run> --step <name> --in N --out M --rule "<what removed them>"`).
  If one rule removes more than half, or fewer remain than the card expects to name,
  the rule is the suspect, not the candidates: loosen it if it is yours, and if it is
  the user's, ask, with loosening it as one of the options.
- **What the user told you before still binds.** A stored definition or complaint that
  became a test stays a test. A reviewer may question it, but only the user lifts it;
  if it costs the run its answer, say so and ask, do not downgrade it to a flag.
- **Sized for use.** The card's Deliverable line names the reader, what they will do
  with it, and a size limit that fits that use (a checklist someone follows next
  month: the steps for their case, in order, with dates; not the store's whole
  rulebook). A test that says "all", "every" or "complete" is rewritten to name the
  bounded set: "every step this studio must take", not "every rule". Anything that
  applies only in cases the request does not describe goes in an appendix or is
  left out, and a test may not demand it. More items is not more done.
- **Estimates stay estimates.** A cost, saving or score built partly on your own
  estimate is shown as a rounded range and labelled as an estimate, with what it
  rests on. It is never printed to the cent, and it cannot be the only reason for
  the headline or the pick: say what the pick would be on the sourced figures alone.
  When the choice turns on an estimate, the done test asks the result to state what
  the pick depends on and where it flips. It never asks the result to show the pick
  holds across the whole range; an honest answer may not, and a test only a false
  headline can pass will get one.
  Options are costed on the same basis, each in the cheapest setup that does the
  job; if one is made to buy an extra the others get free, the report says so.
- **Added clauses are marked.** Go through each done test and tag every clause that
  no words in `request.md` ask for with `(added)`. Added clauses are allowed when
  they serve the goal, but they are yours: an added clause alone never fails a
  block and is the first thing cut when the result is too long or the budget is short.
- **The pool can change.** For a compare or pick request, the card says the named
  options are the starting pool: an option found dead, closed to new customers or
  replaced is marked so, and its successor or the nearest live alternative is
  scored beside the named ones, labelled "not named by you".
- **The design is the worker's.** A check written before the work tests a promise
  the request makes ("no overwrites", "an undo", "runs on Windows and macOS"),
  through behaviour anyone's design would show. It does not fix a command-line
  interface, file layout, function names or an algorithm, unless those are the
  user's words; a card that dictates the design has one author and no checker. Give
  the worker the promises and the checks' entry point, and let the checks adapt to
  what it builds (a small adapter the worker writes is fine). A brief never puts
  an example inside a promise ("a fallback, for example modified time"): the
  worker builds the example and stops there. State the promise and let the seat's
  own practice fill it.
- **Off-limits cannot starve a test.** A limit you add ("no sample files from the
  internet", "store pages only") may not remove the evidence a done test needs. If
  it does, drop the limit or narrow it, and say which in the playback.
- **Stored facts stay out of the run.** A stored fact or preference that the
  request and the answers do not state is not a given, an assumption or a branch.
  `brief` drops any card line whose quotes are not the user's words in this run.
  If a stored fact would change the answer, it is a question.
- **A branch is not a neutral choice.** Wherever the result leaves a choice to the
  user (two account types, two readings, two routes), it names what decides it. If
  a rule of the domain decides it (a store policy, a law, a vendor term), the
  result states that rule with its source and says which path the rule puts this
  user on. "Neither is picked for you" is right only when nothing but the user's
  preference decides.
- **The place of use sets the scope.** When the request names where the result will
  be used ("my real photo library", "a release next month", "our production
  database"), the card lists what that place ordinarily holds or demands, and each
  item is in scope or a named exclusion the user would accept. A narrow reading of
  a word ("a folder" as one flat folder of JPEGs) that leaves out what the place
  of use plainly contains fails the "a good result can pass" test. No brief may
  narrow the card further. The same holds for what will be built on the result:
  when the request says "I will build X on the answer", the card's `Built on it`
  line lists what building X needs from each option, and nothing on the card may
  rule that out as "not asked for".
- **Exclusions are the user's words.** Every given, exclusion and off-limits line
  cites `request.md`, a recorded answer or a stored preference. "Building the
  license server itself is out of scope", written by you, is how a needed item was
  lost in testing: the coverage list is not narrowed by the card, and `cover
  --exclude` accepts only a quote the script can find.
- **Only user-specific facts are deferred.** "Ask your accountant" or "check with
  the store" is right for a fact about this user that the run cannot know. A rule
  of the domain that a first-hand page states is stated, with its source.
- **The deliverable stands alone.** It names no file, script or command from the
  run folder that the user was not handed, and does not say a check passed unless
  the user can open or run that check.
- **A worker's claim about its own work is not a source.** What a worker's return
  says it tested or found goes into the deliverable only after a check reproduced
  it; a claim the final check cannot verify fails the test it supports.
- **Completeness is the coverage list's job.** Do not write a done test that says
  "nothing required is missing" and then decide what that means. The workers'
  and the checkers' own lists say what is required; the script holds the run
  open until each item is in, excluded on the user's words, or named as left out.
- **The size limit is a command.** Whatever limit the card sets on the deliverable
  (steps, words) gets a command check on the deliverable block.
- **Not rigged.** No test or scoring rule may reward by definition something you put
  in yourself. If a criterion would hand top marks to whatever the user already owns,
  or to the option you seeded, cut it or reword it.
- **Checkable.** Each test is pass or fail from the artifact alone. A forecast ("users
  will like it") is not a test; rewrite it as something present in the result.
- **Reachable.** A plausible result could pass every test inside the limits. If one
  demands proof that may not exist, it becomes "states the claim, cites what exists,
  names how to test the rest".
- **Serves the goal.** If the result passed this test, would the user be closer to what
  they asked for? Drop tests that only look rigorous.
- **Hard to pass for the wrong reason.** For each test ask how a lazy result could pass
  it. Tighten until the cheap route fails (a test file that asserts nothing, a section
  that exists but is empty, a metric moved by deleting cases).
