# Status

December 30, 2026. Contract version 1.1.0.

**The core of the entry is not proven.** Everything below was measured on one machine. No real Sprite, connector call or model-written patch exists yet.

| Part | State |
| --- | --- |
| Shop, evaluator, state machine, evidence, pages | works in local mode with real processes and requests |
| Rehearsal, with patches prepared in advance | runs from plan to decision in about three minutes |
| Sprites client, hub setup, checkpoints and forks | written and tested against a double |
| GitHub, model, Box, Pinecone and Deepgram connectors | written and tested against doubles |
| Coding agents | the built-in agent and four others are wired in. None has written a patch in a run yet |
| Independent review | done, [findings](agents/qa.md) and [what became of them](agents/harden.md) |

## Gates

| Gate | State |
| --- | --- |
| Bug reproduced and a whole experiment, local | passed |
| Sprite access, connector discovery, `doctor --live` | open |
| One whole experiment on Fly.io with a coding agent | open |
| Box and Pinecone in that experiment | open |
| Public page and entry | open |

## Next

1. Connect the accounts, in the order of [LIVE_RUN.md](LIVE_RUN.md).
2. Calibrate on Fly.io, then plan, approve and run one experiment.
3. Replace what this page and the README say about rehearsals with what that run showed.
