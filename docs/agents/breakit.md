# Handoff: Try to break it

```text
status: DONE, measured in local mode. Nothing ran on Fly.io and no coding agent wrote these fixes.
branch: agent/breakit
owned files: backend/lastfix/grid.py, apps/web/src/components/break-it.tsx, apps/web/src/lib/grid.ts,
        apps/web/src/data/grid.json, tests/unit/test_grid.py, tests/integration/test_grid_replay.py,
        apps/web/test/grid.test.tsx, apps/web/e2e/break.spec.ts
interface versions: contracts 1.1.0, evaluator lastdrop-1.1.0+a56efe12f9fa, both unchanged
```

## What was measured

60 combinations, the unfixed shop and four prepared fixes, three trials each: 900 trials in 17 minutes on December 30, 2026, two side by side on four shared cores. Every trial ended in a pass or a fail.

| | Combinations survived, of 60 | Breaks when |
| --- | --- | --- |
| No fix | 8 | there is more than one buyer, or a repeated request |
| Take stock, then pay | 36 | the shop crashes, all 24 times |
| Hold, then confirm | 60 | never here |
| One till | 35 | there are two processes, 25 of 30 times |
| Pay, then refund the losers | 24 | a request is repeated, all 36 times |

- With two processes the lock depends on which process gets a request. In 12 combinations it failed in only one or two trials of three, and the page says so. "Break the lock" is recorded as 0 of 3. Measured again ten times, it broke every time, in 25 of 30 trials. The other five cells of the test gave the same figures five times in a row.
- Surviving is about the seven rules, not about selling well. With five buyers, two items each and a double click, "Take stock, then pay" sells two or four of its five items, because copies of a request hold stock while others are told that it is sold out. No rule forbids that.

## Commands

```
uv run python -m lastfix.grid replay 15-buyers-one-each-crash take-then-pay
uv run python -m lastfix.grid measure --machine "4 shared cores, Linux"
```

`measure` writes each trial to `var/grid.jsonl` and goes on from there after a stop. Remove that file to start over. It exports the shop from the commit that was current when it started.

A replay returns 0 when a fix broke or survived as recorded, and says so when single trials differ.

## When it has to be measured again

`tests/unit/test_grid.py` fails when the evaluator, the fixture, a patch or the options change. Any edit in `backend/lastfix/evaluation`, even a comment, changes the evaluator's version.

## Open

- The commit in the file has to stay in the history, so merge this branch without squashing it.
- The file is 455 KB, 26 KB compressed. It loads as its own part after the page, and our server does not compress.
- A choice is not kept in the address, so a combination cannot be linked to.
- The command on the page of a recorded test runs the whole suite. The evaluator's own program cannot run a single case.
