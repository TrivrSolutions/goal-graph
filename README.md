# Goal Graph

**Give your AI a goal. Get a result you can verify.**

Tired of fighting loops, graphs and prompts? Goal Graph plans the work, checks it, fixes what's wrong and tells you what's proven, inside the Claude chat you already use. No prompt engineering. No managing AI reviews.

```
/goal-graph Here's my script and its tests. Keep fixing it until every test passes.
/goal-graph Build a renewal pricing calculator and don't stop until it handles every case in the spec.
/goal-graph Work on this onboarding checklist until it covers every step in our policy doc.
```

More about it: [trivr.com/ai-skills/goal-graph](https://www.trivr.com/ai-skills/goal-graph)

## Getting AI to finish real work is harder than it looks

There are two ways people try today. Both put the hard part back on you.

**Just ask, and you become the tester.** It says done when it isn't. You keep asking it to check again. A correction in round four quietly undoes what worked in round two, and helpful extras change the scope.

**Build your own loops and agent graphs, and you become the engineer.** Loops run forever or quit too early. The agent grades its own homework. A complex setup drifts from what you asked for.

Goal Graph gives you the loop and the graph, already built. You describe the goal. It sets the stop rules, keeps the checkers separate from the builders, holds the scope to your words, and tells you plainly what is proven and what is not.

## How a run goes

1. **Define.** Your request is saved word for word. It asks only about what's missing, then writes a numbered list of what done means. You approve the list, the size and the limits in one message.
2. **Plan.** It picks the smallest structure that fits. When work is split into parts, a separate agent that didn't plan it assembles the whole.
3. **Run and check.** Agents do the work. Separate checkers try it in real use and go after edge cases. A final check reads the result against your original request without seeing how it was made.
4. **Fix and report.** One or two bounded repairs address what the checks found, and every change is checked again. Saved checks rerun on each version.

You never draw the structure or configure it:

| Shape | What happens | Example |
| --- | --- | --- |
| One pass | Build it, check it, done | Write a checklist from this policy |
| Loop | Try, check, try again, and stop if it gets stuck | Fix this script until its tests pass |
| Graph | Split into parts that run side by side, check each, then assemble the whole | Compare five vendors and recommend one |

## What you get

The result, plus a report with one of three endings:

- **CLEARED**: proven against your criteria
- **BLOCKED**: something real is still wrong
- **UNVERIFIED**: not enough evidence yet

The report shows what was checked, what passed, what failed and what is still uncertain.

## Honest limits

- A run usually takes 7 to 16 AI calls and counts toward your plan's usage limits. It trades usage for dependability, not speed.
- Rules for the AI agents are enforced softly. Breaches are detected and reported, not prevented.
- It works best for goals that can be checked. Pure taste or opinion tasks gain little.

## Install

**Claude Code**, as a plugin:

```
/plugin install goal-graph --marketplace TrivrSolutions/goal-graph
```

The command is then `/goal-graph:goal-graph`, or just describe your goal and ask for Goal Graph.

**Skills CLI:**

```
npx skills add TrivrSolutions/goal-graph
```

**By hand:** copy the `skills/goal-graph` folder to one of these, then restart your session.

```
~/.claude/skills/goal-graph/                 # macOS / Linux
%USERPROFILE%\.claude\skills\goal-graph\     # Windows
```

**Claude app:** download the `.skill` file from [trivr.com](https://www.trivr.com/ai-skills/goal-graph).

### Requirements

Python 3.9 or later, with nothing else to install. Goal Graph works best in Claude Code or the Claude desktop app, where each check runs as its own agent. Without subagents it runs in one session, and the report says so.

## What it runs on your machine

`skills/goal-graph/scripts/goalgraph.py` keeps the run's records and builds the report. It uses only the Python standard library. It also:

- writes the run's files to a `goal-graph/<run name>/` folder in your working directory
- runs the check commands and saved check scripts for your goal, such as your test suite
- fetches web pages that a result cites, to confirm the quoted text is there
- restores the last verified version of a result when a repair breaks a check that passed, and keeps the rejected version in the run folder

To run the script's own regression tests (about three minutes):

```
python skills/goal-graph/scripts/test_goalgraph.py
```

## License

[CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/) plus business use. Free to use and to adapt, including within your own business. Don't sell it, resell it or bundle it into a paid product. Keep the credit to Trivr Solutions LLC and a link to [www.trivr.com](https://www.trivr.com). See [LICENSE](LICENSE).
