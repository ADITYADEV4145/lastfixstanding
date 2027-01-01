# Status

January 1, 2027. Contract version 1.1.0.

**A whole experiment has run on Fly.io.** The agent read the bug report through the GitHub connector and wrote two fixes through the model connector, on five Sprites. Its judge took errors of Fly.io's network for answers of the shop and wrongly rejected both. The repaired judge ran the same patches again on Sprites: one passed 16 of 16 tests, the other 7, [receipt](runs/2027-01-01/rejudge.json).

| Part | State |
| --- | --- |
| Shop, evaluator, state machine, evidence, pages | works in local mode with real processes and requests |
| Rehearsal, with patches prepared in advance | runs from plan to decision in about three minutes |
| Sprites client, hub setup, checkpoints and forks | `doctor --live --yes` passed all eight steps on December 31, and the calibration finished |
| Defend the title: champion, challenges, graveyard | works against doubles and on the hub's pages. No champion yet |
| GitHub and model connectors | called from the hub, [receipts](SPONSOR_EVIDENCE.md). Both took part in the run |
| Box, Pinecone and Deepgram connectors | written and tested against doubles |
| Coding agents | the built-in agent and four others are wired in. The built-in one wrote both [patches](runs/2027-01-01) of the run on January 1 |
| Independent review | done, [findings](agents/qa.md) and [what became of them](agents/harden.md) |

## Gates

| Gate | State |
| --- | --- |
| Bug reproduced and a whole experiment, local | passed |
| Sprite access, connector discovery, `doctor --live` | passed on December 31 |
| One whole experiment on Fly.io with a coding agent | passed on January 1, `exp_bd5ed7410a8f0ed1`. Its verdicts were wrong, see above |
| Box and Pinecone in that experiment | open |
| Public page and entry | open |

## Next

1. A new run with the repaired judge, so that the plan, the patches and the verdicts come from one experiment.
2. Box and Pinecone in that run.
