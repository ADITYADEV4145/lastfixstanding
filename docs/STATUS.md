# Status

December 31, 2026. Contract version 1.1.0.

**The core of the entry is not proven.** Sprites and two connectors work, but no whole experiment has run on Fly.io and no agent has written a patch in a run.

| Part | State |
| --- | --- |
| Shop, evaluator, state machine, evidence, pages | works in local mode with real processes and requests |
| Rehearsal, with patches prepared in advance | runs from plan to decision in about three minutes |
| Sprites client, hub setup, checkpoints and forks | `doctor --live --yes` passed all eight steps on December 31, and the calibration finished |
| Defend the title: champion, challenges, graveyard | works against doubles and on the hub's pages. No champion yet |
| GitHub and model connectors | called from the hub, [receipts](SPONSOR_EVIDENCE.md). Both still admit every Sprite of the account, which has to change before a run |
| Box, Pinecone and Deepgram connectors | written and tested against doubles |
| Coding agents | the built-in agent and four others are wired in. None has written a patch in a run yet |
| Independent review | done, [findings](agents/qa.md) and [what became of them](agents/harden.md) |

## Gates

| Gate | State |
| --- | --- |
| Bug reproduced and a whole experiment, local | passed |
| Sprite access, connector discovery, `doctor --live` | passed on December 31. Since then it also refuses connectors that a fork could use, and that is open until they are locked |
| One whole experiment on Fly.io with a coding agent | open |
| Box and Pinecone in that experiment | open |
| Public page and entry | open |

## Next

1. Lock both connectors to `lastfix-hub`, step 2 of [LIVE_RUN.md](LIVE_RUN.md).
2. Plan, approve and run one experiment.
3. Replace what this page and the README say about rehearsals with what that run showed.
