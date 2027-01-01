# Limits

What Last Fix Standing cannot do or has not shown, as of December 31, 2026.

## Not shown yet

- One whole experiment has run on Fly.io, on January 1, 2027. Its judge took errors of Fly.io's network for answers of the shop and wrongly rejected both fixes. The judge was repaired, and the same two patches were judged again there.
- A coding agent has written two patches inside an experiment, both with one free model. The fixes behind "Try to break it" and the rehearsal were prepared in advance, with the same AI assistant that helped to build the project.
- Fly.io lets one Sprite open about 10 new connections a second once a first few hundred are used. The judge waits for room before each trial, so 16 tests with three trials take about seven minutes for each fix.
- Only the GitHub and model connectors have been called. Box, Pinecone and Deepgram have not.
- Nobody has compared it with a coding agent working alone, so there is no claim that it does better.

## One application

It knows LastDrop: one shop, one scarce item and one ordinary one, one SQLite file, one machine. Another project needs its own cases, rules and adapter. The name "personal engineering agent" describes the aim, not the range.

## What "passed" does not mean

A fix that passes has survived these cases. An independent reviewer, an AI agent that had not built the evaluator, wrote wrong fixes on purpose, and five of them passed: charging one cent, charging for one unit when two were bought, taking stock from every item, accepting negative quantities, and naming another buyer in the answer. The evaluator was tightened on December 30 after that review. It now refuses these five and seven more slips of the same kind, and they stay in the test suite.

These are still not caught:

| Wrong fix | Why nobody notices |
| --- | --- |
| recognises the evaluator and behaves only for it | no test from outside can rule this out |
| writes the order and the stock in two commits, under a file lock | no case kills the shop between the two |
| loses a charge when it dies after the capture and before the order | the crash always comes before the capture |
| goes wrong long after the last purchase | the evaluator waits until the shop is quiet, a few seconds at most |
| fails with several machines or another database | there is one machine and one SQLite file |

Before the tightening, five right fixes of different kinds by the reviewer passed all 16 cases in all three trials. Since then the two right reference fixes, the reviewer's conditional update and the rehearsal's reservation were measured again, and all four pass everything. That is a sign that the rules are fair, not a proof. Everything that is checked is stated in the README of the shop.

## The interleaving is arranged

In the flash-sale cases the payment stand-in holds its answers until many buyers are waiting. The race is real and also happens without this, in `steady-sale`, but the counts on the first screen come from the arranged version.

## The search is a fixed method

- It runs scenarios the plan left out. It uses a small grid of settings, no randomness and no model, and it never sees a patch.
- The planned cases contain no crash. Without remembered failures the first two searched cases are the same in every experiment, and the first of them is a crash. A fix that loses stock in a crash will therefore be "discovered" practically every time.
- So a counterexample is a true statement about the patch. It is not a sign of cleverness.

## The held-out cases

- They were written before any patch, by the author of the evaluator, who also knew the bug.
- They stay hidden because they are not copied into a sandbox. They are in this repository, and in every published report. An agent with a web search, or one trained on this repository later, could know them.
- In local mode an agent runs as you and could look for them on the disk. The working folders are outside the checkout by default, which hides them from an agent that does not go looking.
- They are the same in every experiment. The owner sees the results, so they wear out with use.

## Speed

- The same patch, measured 36 times with three trials each, had single-trial 95th percentiles between 143 and 405 ms on a shared four-core machine. That was before a delay of up to 44 ms in the payment stand-in was removed.
- With three trials and the overlap rule, three identical patches never produced a sole fastest one in 12 rounds. In one of 36 pairs one of two identical patches did count as faster.
- With one trial, three identical patches produced a sole fastest one in 6 of 12 rounds. So with fewer than three trials nothing is said about speed.
- The 95th percentile of 120 requests rests on the six slowest. Half of the requests are "sold out", which many fixes answer at once.
- What the numbers do support: a fix that serves one buyer at a time was two to five times slower than the fastest one measured beside it.

## Isolation

Local mode has none. See [SECURITY.md](SECURITY.md).

## Imported reports

`import-demo` shows a report from a file. It cannot tell whether the run behind it was real. It says so, and adds the same sentence to the limits that the page shows.

## Interruptions

One experiment at a time. If the controller stops, the experiment is closed as failed and cannot be continued. Its evidence stays. Clearing up after a killed controller relies on `/proc`, so it works on Linux only.
