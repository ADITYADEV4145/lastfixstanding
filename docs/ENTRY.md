# Hack-mas entry

Submissions close January 1, 2027, 11:59 PM Pacific, which is January 2, 1:29 PM in India. The owner posts and submits.

## The form

| Question | Answer |
| --- | --- |
| What is your agent called? | Last Fix Standing |
| What does your agent do? | Last Fix Standing is a personal agent that doesn't trust a bug fix just because its tests are green. It lives on a Fly.io Sprite, reads a bug report from GitHub, writes rival fixes on separate Sprites, and has a separate judge try to break each one with crashes, double clicks and traffic spikes. It recommends only what survives, and never merges anything itself. |
| Connectors | GitHub (to read the bug report) and OpenRouter (the model that plans and writes the fixes) |
| Code | https://github.com/ADITYADEV4145/lastfixstanding |
| Demo | https://lastfix-hub-cas2d.sprites.app |
| Anything else? | On January 1 the agent wrote two fixes on Fly.io. My judge wrongly rejected both because it mistook Fly.io network errors for the shop's own answers. I repaired the judge and re-tested the same patches on fresh Sprites: one passed all 16 tests, three times each, and the other broke on nine. The demo shop and its bug were made for this project, and it knows only that one shop so far. The hidden tests are in the public repo, but the agent never gets them. Claude Code wrote most of the code under my direction. |

## Every claim and what stands behind it

| Claim | Evidence |
| --- | --- |
| It lives on a Sprite and each fix gets its own | `exp_bd5ed7410a8f0ed1`, January 1, 2027, five Sprites |
| It used the GitHub and OpenRouter connectors | [Receipts](SPONSOR_EVIDENCE.md), with `via: sprites_gateway` |
| The agent wrote two fixes | [Both patches](runs/2027-01-01) |
| One passed 16 of 16 tests, the other 7 | [The receipt](runs/2027-01-01/rejudge.json), mode `sprites`, 144 trials |
| 900 measured trials, "Hold, then confirm" survives 60 of 60 | `apps/web/src/data/grid.json`, mode `local` |
| The judge is separate from the agent | [The protocol](EXPERIMENT_PROTOCOL.md). The same AI assistant helped to build the judge, so say "separate", not "independent" |
| It never merges | [Connectors](CONNECTORS.md): the GitHub part cannot write |
| NASA crashed an airliner on purpose | [Sources of the film](FILM.md) |

Surviving means that these tests did not break it. It is not a proof.
