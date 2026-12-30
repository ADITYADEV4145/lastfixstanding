# Limits

What Forkcast cannot do or has not shown, as of December 30, 2026.

## Not shown yet

- It has never run on Fly.io. No Sprite was created, forked or measured.
- No coding agent has written a patch inside an experiment. Every result so far uses patches that were prepared in advance. The rehearsal says they were written "by hand, not by a model". The git history shows that the AI assistant that built this project committed them, so read that label as "prepared in advance".
- No connector has been called.
- Nobody has compared it with a coding agent working alone, so there is no claim that it does better.

## One application

It knows LastDrop: one shop, one item, one SQLite file, one machine. Another project needs its own cases, rules and adapter. The name "personal engineering agent" describes the aim, not the range.

## What "passed" does not mean

A fix that passes has survived these cases. The reviewer, an AI agent that had not built the evaluator, wrote wrong fixes on purpose, and these passed every case in one trial each:

| Wrong fix | Why nobody noticed |
| --- | --- |
| charges one cent for a hoodie | amounts are not compared |
| charges for one unit when two were bought | the same |
| takes stock from every item in the table | there is only one item |
| accepts negative quantities | no case sends an invalid request |
| names another buyer in its answer | only status, quantity and request are compared |
| writes the order and the stock in two commits, under a file lock | no case kills the shop between the two |
| recognises the evaluator and behaves only for it | no test from outside can rule this out |

Other known gaps:

- A crash after a payment is captured and before its order is written.
- Work the shop does later. The evaluator waits until the shop is quiet, at most a few seconds.
- Several shops on several machines, and databases other than SQLite.

The reviewer also wrote five right fixes of different kinds: a conditional update with a unique request, an exclusive transaction, a file lock, a reservation with clean-up at start, and a queue with one worker. All five passed all 16 cases in all three trials. That is a sign that the rules are fair, not a proof.

## The interleaving is arranged

In the flash-sale cases the payment stand-in holds its answers until many buyers are waiting. The race is real and also happens without this, in `steady-sale`, but the counts on the first screen come from the arranged version.

## The search is a fixed method

- It uses a small grid of settings, no randomness and no model. It does not read the patch.
- The planned cases contain no crash. Without remembered failures the first two searched cases are the same in every experiment, and the first of them is a crash. A fix that loses stock in a crash will therefore be "discovered" practically every time.
- So a counterexample is a true statement about the patch. It is not a sign of cleverness.

## The held-out cases

- They were written before any patch, by the author of the evaluator, who also knew the bug.
- They stay hidden because they are not copied into a sandbox. They are in this repository, and in every published report. An agent with a web search, or one trained on this repository later, could know them.
- In local mode an agent can read them from the disk.
- They are the same in every experiment. The owner sees the results, so they wear out with use.

## Speed

- The same patch, measured 36 times with three trials each, had single-trial 95th percentiles between 143 and 405 ms on a shared four-core machine.
- With three trials and the overlap rule, three identical patches never produced a sole fastest one in 12 rounds. In one of 36 pairs one of two identical patches did count as faster.
- **With one trial, three identical patches produced a sole fastest one in 6 of 12 rounds.** Ignore the speed ranking of a run with one trial.
- The 95th percentile of 120 requests rests on the six slowest. Half of the requests are "sold out", which many fixes answer at once.
- The payment stand-in is set to answer after 20 ms. On a reused connection it takes 64 ms, because of a socket setting. All fixes suffer from it, but not all equally.
- What the numbers do support: a fix that serves one buyer at a time was five to eight times slower here.

## Isolation

Local mode has none. See [SECURITY.md](SECURITY.md).

## Interruptions

One experiment at a time. If the controller stops, the experiment is closed as failed and cannot be continued. Its evidence stays.
