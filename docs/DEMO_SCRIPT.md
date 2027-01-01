# Demo script, two minutes

It follows the replay on the public page. The replay takes about 60 to 72 seconds by itself, so there is time to say what the picture does not.

**Replace every `[…]` with a value from the run you publish.** Do not fill them from the rehearsal table in the README. If a sentence is not true for that run, leave it out.

## Before recording

- Use a finished run with mode `sprites` and patches from a coding agent. The bar on top must say "Ran on Fly.io Sprites" and must not say "Rehearsal".
- Read `[baseline sold]`, `[fixes]`, `[broken fix]`, `[searched case]`, `[winner]` and `[minutes]` from the page and write them here first.
- Browser at 1440 by 900, one tab, no bookmarks bar, no other account visible.
- Keep a second tab with the GitHub issue, if it was read through the connector.

## Script

| Time | On screen | Say |
| --- | --- | --- |
| 0:00 | First screen, still: "The shop had 1 item. It sold `[baseline sold]`." | "One hoodie left. Twenty people click buy. This is a small test shop with a real bug, and it sold that hoodie `[baseline sold]` times." |
| 0:12 | Press **Play the run**. Scene Bug | "The bug is a GitHub issue. Last Fix Standing read it through the Sprites connector." Only with a receipt. Otherwise: "The bug report comes from a file." |
| 0:20 | Plan | "It proposes `[number]` different fixes and a list of tests. I approve this exact plan. Nothing costs money before that." |
| 0:28 | Snapshot, Forks | "The shop is set up once and saved. Then one Sprite is forked for every fix, so all start from the same disk." |
| 0:38 | Patches | "In each fork a coding agent writes its fix. This one is `[agent and model]`. The agents do not get the tests." |
| 0:50 | Tests | "Now a separate evaluator takes over. It puts each patch on a fresh fork, sends the same requests, and reads the database and the payment record itself. We line up the twenty buyers on purpose, so the race happens every time." |
| 1:05 | Search, and the break if there is one | "Now it runs scenarios the plan left out, for example a crash in the middle of a payment. `[broken fix]` had passed every planned test. Here it lost the stock." |
| 1:18 | Held out | "Last come cases that were written before the fixes and kept back." |
| 1:25 | Decision | "It recommends `[winner]`. It would also say no winner, or a tie." |
| 1:33 | **Read the whole patch**, then the tab **Log** with the Sprite names | "This is the patch as the agent wrote it, and every Sprite by name. Nothing was merged. That stays my decision." |
| 1:45 | Back to the first screen | "The whole run took `[minutes]` minutes. You can open this page and check every number. Last Fix Standing. Three fixes went in. One is left standing." |
| 1:55 | Address on screen | |

If no fix broke in the search, say at 1:05: "The extra tests found nothing new this time, and it says so." If nobody won, say at 1:25: "No fix passed everything, so it recommends none."

## Sentences to avoid

- "It proves the fix is correct." It passed these cases.
- "The AI found the counterexample", or "it went looking for a way to break the patch". A fixed method runs what the plan left out, and it never sees the patch.
- "In parallel", unless the log shows forks at work at the same time. On the Free plan they take turns.
- "X percent faster", unless three trials each stand behind it and the page itself says so.
- "Better than a coding agent alone." Nobody measured that.

## If something fails

1. **The public page is slow or down.** Serve the same exported report on your own machine with `import-demo` and `serve --mode local`, and record that. The page still says where the run took place.
2. **There is no complete run on Sprites.** Show the rehearsal and say so in the first ten seconds: "Everything you see was measured on one machine, and these patches were prepared before the run. No coding agent wrote them during it." Then show the smoke test on Fly.io, if it passed, as a separate thing. Do not blend the two.
3. **The replay stutters.** Turn on reduced motion in the system. It then steps from one finished picture to the next.

## Questions a judge will ask

| Question | Honest answer |
| --- | --- |
| You wrote the bug, the tests and the hidden tests. Isn't this rigged? | The bug is documented and planted. The tests were fixed before the patches existed, and their hash is in the approved plan. A separate reviewer, also an AI agent, wrote right fixes of five kinds, which passed, and wrong ones, which made us tighten the checks. |
| Does it always find that crash? | Yes, for a fix that cannot survive one. The planned cases leave crashes out, and the search tries what they left out. What is new each time is which fixes survive. |
| Couldn't a patch cheat? | Lying about the database or the answers was tried and caught, because the payment record is ours. A patch that recognises the evaluator would pass. `docs/LIMITATIONS.md` says so. |
| Are the hidden tests hidden? | They are not in the agents' Sprites. They are in the public repository. |
| Why not ask the agent for three versions and run my tests? | You can. This adds equal starting points, a judge that did not write the code, and a record. |
| Who wrote Last Fix Standing? | The owner directed it and Claude Code wrote most of it during Hack-mas. The README and the commits say so. |
| Did you change the evaluator? | Yes, once, before any agent wrote a patch. A review showed that it accepted a fix that charges one cent. The change and every new number are in `docs/EXPERIMENT_PROTOCOL.md`. |
| Does it work for my project? | Not yet. It knows this one shop. |
