![Last Fix Standing. Rival fixes for one bug. A judge they never meet tries to break them all.](docs/images/banner.png)

A personal agent that lives on a Fly.io Sprite. You give it a bug. Coding agents each write a different fix, in their own copy of the same computer. Then a separate judge puts every fix through the same trouble, including trouble nobody planned for, and only what survives is recommended.

![Three pictures. The bug: 15 buyers, 1 hoodie left, sold 15 of 1. A fix passes the test it was built for: sold 1 of 1. Then the shop crashes while somebody pays: lost 1 of 1, nobody paid.](docs/images/story.png)

The second picture is where most of us would merge. The third is why this exists. Both are the same patch, measured on December 30, 2026.

> **Where it stands:** the hub runs on a Fly.io Sprite, reads the bug report from GitHub through a connector, and has measured the unfixed shop there: 16 orders for the last item. No whole experiment has run on Fly.io yet, and the fixes shown here were prepared in advance. No agent has written one during a run so far.

## Watch a run

![The recorded run plays back: the shop is saved once, three fixes branch off, two pass every planned test, one of those loses four of five items in a crash, and one fix is left.](docs/images/replay.gif)

A rehearsal from start to decision, played from its own event log. It took 2 min 41 s, and the waiting is cut out.

| | Planned tests | Tests it searched for | Hidden tests | Result |
| --- | --- | --- | --- | --- |
| No fix | 2 of 7 | 2 of 4 | 0 of 5 | the bug |
| A. Take stock, then pay | **7 of 7** | **2 of 4** | not reached | broke on a crash during payment |
| B. Hold, then confirm | 7 of 7 | 4 of 4 | 5 of 5 | **recommended** |
| C. One till | 6 of 7 | 3 of 4 | not reached | broke with two server processes |

A test counts only when it passed three times out of three. Fix A did everything the plan asked. Then the judge tried a case the plan had left out, and four of five items were gone, neither sold nor in stock.

![The branching view of the same run. One saved copy, eleven forks, and a line for each fix that stops at the test that broke it.](docs/images/result.png)

## Try to break it

![The page Try to break it. With a crash during a payment, three of four fixes survive.](docs/images/break-it.png)

Pick the number of buyers, a double click, a crash, a second server process, and see who is left. Every answer was measured ahead of time by the real judge, 900 trials in all, so nothing runs when you click. Each one opens its patch, its trials and the command that repeats it:

```
uv run python -m lastfix.grid replay 15-buyers-one-each-crash take-then-pay
```

Of 60 combinations, "Hold, then confirm" survives 60. "Take stock, then pay" survives 36, "One till" 35, "Pay, then refund the losers" 24, and the unfixed shop 8.

## How a run works

![Four steps. Save the computer. Fork it for each fix. Keep the patch. Try to break it.](docs/images/run.png)

- **The judge did not write the code.** It reads the shop's database itself and keeps its own payment ledger. What the app says about itself is checked against both.
- **It looks past the plan.** A fixed method picks cases the plan left out, without seeing the patches. What broke an earlier fix comes back as a test in later runs.
- **Some tests stay hidden.** They are fixed before any patch is written and run last.
- **You approve one exact plan.** Change a limit or a test and it needs a new yes.
- **"No winner" is an answer.** So are "tie" and "could not be measured". Nothing is ever merged or deployed for you.

On Fly.io the saved computer is a Sprite with a checkpoint, and each fix gets its own fork. On one machine the copies are only folders, which is fine for trying it and isolates nothing.

The shop is [LastDrop](demo/lastdrop), made for this, with one hoodie left and a real race in its checkout. No real customers, no real payments. The seven rules a fix has to keep are in the [experiment protocol](docs/EXPERIMENT_PROTOCOL.md).

## Run it

You need Linux, Git, [uv](https://docs.astral.sh/uv/) and Node 22.12 or newer. A rehearsal needs no account, no key and no model.

```
git clone https://github.com/ADITYADEV4145/lastfix-standing.git
cd lastfix-standing
uv sync
(cd apps/web && npm ci && npm run build)
scripts/dev.sh
```

The script prints an address and a passphrase. Sign in, add a project with any name and the commit from `git rev-parse HEAD`, import issue 1, read the plan, approve it, and watch.

In the terminal instead:

```
uv run python -m lastfix run --mode rehearsal --candidates 3
```

[RUNNING.md](docs/RUNNING.md) has the details, [LIVE_RUN.md](docs/LIVE_RUN.md) the way to a run on Fly.io.

## Real, and not yet

| Part | Today |
| --- | --- |
| Shop, judge, evidence, pages | real processes, real requests, real measurements on one machine |
| Fixes | prepared in advance. The agents are wired in and none has written a patch in a run yet |
| Fly.io Sprites | the live check passed on December 31, 2026: a Sprite was built, saved, forked, closed off from the internet, tested and deleted. No whole experiment yet |
| Defend the title | the winning fix can be challenged with one sentence. Tested, and no fix holds the title yet |
| GitHub and the model | connected and called from the hub, [receipts](docs/SPONSOR_EVIDENCE.md) |
| Box, Pinecone, Deepgram | written as Sprites connectors and tested against stand-ins. Not connected |

GitHub brings in the issue, and the model's connector runs the agents. Box would hold requirements and evidence, and Pinecone would find similar past failures. Deepgram can turn a spoken request into text, and no page uses it yet. Keys stay with the gateway and never reach a Sprite.

Last Fix Standing was built with Claude Code during Fly.io Hack-mas 2026, under its owner's direction. Claude wrote most of the code, the tests, the prepared fixes and these pages. An agent that had written none of it reviewed it. [Its findings](docs/agents/qa.md) and [what became of them](docs/agents/harden.md) are here.

## Limits

- It knows one shop. Another project needs its own adapter, cases and rules.
- We planted the bug and wrote the tests. The answer to that is the order of events: the hidden tests are fixed, and their hash is in the plan you approve, before any fix is written.
- Surviving means these cases did not break it. It is not a proof.
- A lock can win by luck. Some failures depend on timing, so trials can differ, and the page shows it when they do.
- The hidden tests are in this repository. The agents never get them, and you can read them.

More in [LIMITATIONS.md](docs/LIMITATIONS.md) and [SECURITY.md](docs/SECURITY.md).

## Look around

| Path | What is there |
| --- | --- |
| `apps/web` | the pages |
| `backend/lastfix` | API, orchestrator, agents, judge, Sprites and connectors |
| `demo/lastdrop` | the shop with the bug |
| `evaluation` | payment stand-in and hidden tests |
| `rehearsal` | the prepared patches and the bug report |
| `docs` | method, runbooks, [status](docs/STATUS.md) |

```
uv run ruff check . && uv run mypy && uv run pytest -q
```

About 960 tests, up to a quarter of an hour on four cores. The pages have their own, in `apps/web`.

MIT, see [LICENSE](LICENSE).
