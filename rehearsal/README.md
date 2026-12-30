# Rehearsal

A complete experiment on one machine that asks no model and needs no cloud. It exists so that anyone can try Last Fix Standing, and so that the interface can be tested with real measurements.

| Real | Stand-in |
| --- | --- |
| the shop, its processes and its database | the planner, which reads `fixes.json` |
| the evaluator, the authoriser and every measurement | the coding agent, which applies a file from `patches/` |
| approval, state machine, events, artifacts | |

The four patches were prepared in advance, not written by a coding agent during this run. Like most of this repository they were written with Claude Code, before any rehearsal ran. A rehearsal is not evidence that Last Fix Standing works with a coding agent or on Fly.io.

| Patch | Idea | Weak point |
| --- | --- | --- |
| `take-then-pay` | conditional decrement, stock put back on refusal | a crash during a payment |
| `hold-then-confirm` | reservation that expires | size |
| `one-till` | lock in the web process | two processes |
| `pay-then-refund` | charge first, void the losers | two copies of one request |

`issue.md` is a synthetic bug report. It describes what went wrong and does not hint at a fix.
