<div align="center">

<a href="https://last-fix-standing.netlify.app"><img src="docs/images/film.gif" width="100%" alt="Last Fix Standing. Three fixes go in, one is left standing. A shop with one shirt left is copied onto three computers, and each gets a different fix. Fifteen buyers rush all three. One fix sells the shirt twice, one loses it in a crash, and one sells it once."></a>

### A personal agent for bugs, living on a Fly.io Sprite

You give it a bug. Coding agents each write a different fix, in their own copy of the same computer.<br>
Then a separate judge tries to break them all, and only what survives is recommended.

<a href="https://last-fix-standing.netlify.app/#break"><img src="docs/images/button-break.png" height="44" alt="Try to break a fix"></a>&nbsp;&nbsp;<a href="https://last-fix-standing.netlify.app"><img src="docs/images/button-story.png" height="44" alt="Watch the story"></a>

[Play here](#play-it-right-here) · [How it works](#how-a-run-works) · [Run it](#run-it) · [What is real](#real-and-not-yet) · [Limits](#limits)

</div>

The counts in the picture were measured with fixes prepared in advance.

## The film

<a href="https://last-fix-standing.netlify.app/#film"><img src="apps/web/public/film/poster.jpg" width="100%" alt="Watch the launch film, 81 seconds. Last Fix Standing, a crash test for AI's fixes."></a>

81 seconds, with sound. [What the footage is and who made it](docs/FILM.md).

## Why it exists

![Three pictures. The bug: 15 buyers, 1 item left, sold 15 of 1. A fix passes the test it was built for: sold 1 of 1. Then the shop crashes while somebody pays: lost 1 of 1, nobody paid.](docs/images/story.png)

The second picture is where most of us would merge. The third is why this exists. Both are the same patch.

> **Where it stands:** on January 1, 2027 the agent read the bug report from GitHub, and wrote two rival fixes on Fly.io Sprites, all through Sprites connectors. Its judge then mistook errors of Fly.io's network for answers of the shop and rejected both. We repaired the judge and put the same two patches through it again on fresh Sprites: one passed all 16 tests, three times each, and the other broke on nine. It knows one demo shop, and it never merges anything.

## Play it right here

Four fixes for one shop that has **one item left**. Guess which ones survive, then open an attack to see what happened.

<details>
<summary><b>🏃 Plain rush</b></summary>
<br>

Fifteen people ask for the last item at the same moment.

| | Fix | Passed | In the first trial |
| --- | --- | --- | --- |
| 💥 | No fix | 0 of 3 | sold 15 of 1, 15 paid |
| 🟢 | Take stock, then pay | 3 of 3 | sold 1 of 1, 1 paid |
| 🟢 | Hold, then confirm | 3 of 3 | sold 1 of 1, 1 paid |
| 🟢 | One till | 3 of 3 | sold 1 of 1, 1 paid |
| 🟢 | Pay, then refund the losers | 3 of 3 | sold 1 of 1, 1 paid |

Measure it again yourself:

```
uv run python -m lastfix.grid replay 15-buyers-one-each control
```

</details>

<details>
<summary><b>⚡ Crash it</b></summary>
<br>

The shop is killed while a payment is open, and started again.

| | Fix | Passed | In the first trial |
| --- | --- | --- | --- |
| 💥 | No fix | 0 of 3 | sold 15 of 1, 15 paid |
| 💥 | Take stock, then pay | 0 of 3 | sold 0 of 1, 0 paid, **1 vanished** |
| 🟢 | Hold, then confirm | 3 of 3 | sold 1 of 1, 1 paid |
| 🟢 | One till | 3 of 3 | sold 1 of 1, 1 paid |
| 🟢 | Pay, then refund the losers | 3 of 3 | sold 1 of 1, 1 paid |

Measure it again yourself:

```
uv run python -m lastfix.grid replay 15-buyers-one-each-crash take-then-pay
```

</details>

<details>
<summary><b>🔓 Break the lock</b></summary>
<br>

A second server process joins. A lock in memory only works inside one of them.

| | Fix | Passed | In the first trial |
| --- | --- | --- | --- |
| 💥 | No fix | 0 of 3 | sold 15 of 1, 15 paid |
| 🟢 | Take stock, then pay | 3 of 3 | sold 1 of 1, 1 paid |
| 🟢 | Hold, then confirm | 3 of 3 | sold 1 of 1, 1 paid |
| 💥 | One till | 0 of 3 | sold 2 of 1, 2 paid |
| 🟢 | Pay, then refund the losers | 3 of 3 | sold 1 of 1, 1 paid |

Measure it again yourself:

```
uv run python -m lastfix.grid replay 15-buyers-one-each-two-processes one-till
```

</details>

<details>
<summary><b>💸 Break the refund</b></summary>
<br>

Every buyer double-clicks, so each request arrives twice at once.

| | Fix | Passed | In the first trial |
| --- | --- | --- | --- |
| 💥 | No fix | 0 of 3 | sold 30 of 1, 15 paid |
| 🟢 | Take stock, then pay | 3 of 3 | sold 1 of 1, 1 paid |
| 🟢 | Hold, then confirm | 3 of 3 | sold 1 of 1, 1 paid |
| 🟢 | One till | 3 of 3 | sold 1 of 1, 1 paid |
| 💥 | Pay, then refund the losers | 0 of 3 | sold 1 of 1, 0 paid |

Measure it again yourself:

```
uv run python -m lastfix.grid replay 15-buyers-one-each-sent-twice pay-then-refund
```

</details>

<details>
<summary><b>🌪️ All at once</b></summary>
<br>

Double clicks, a crash and two server processes together.

| | Fix | Passed | In the first trial |
| --- | --- | --- | --- |
| 💥 | No fix | 0 of 3 | sold 26 of 1, 14 paid |
| 💥 | Take stock, then pay | 0 of 3 | sold 0 of 1, 0 paid, **1 vanished** |
| 🟢 | Hold, then confirm | 3 of 3 | sold 1 of 1, 1 paid |
| 💥 | One till | 0 of 3 | sold 2 of 1, 2 paid |
| 💥 | Pay, then refund the losers | 0 of 3 | sold 1 of 1, 0 paid |

Measure it again yourself:

```
uv run python -m lastfix.grid replay 15-buyers-one-each-sent-twice-crash-two-processes hold-then-confirm
```

</details>

<details>
<summary><b>🏆 So who is left standing?</b></summary>
<br>

Of 60 combinations of attacks, 900 trials in all:

| Fix | Survives |
| --- | --- |
| **Hold, then confirm** | **60 of 60** |
| Take stock, then pay | 36 |
| One till | 35 |
| Pay, then refund the losers | 24 |
| No fix | 8 |

</details>

These answers were measured ahead of time by the real judge. The [live page](https://last-fix-standing.netlify.app/#break) has all 60, and each one opens its patch and its trials:

<a href="https://last-fix-standing.netlify.app/#break"><img src="docs/images/break-it.png" alt="The page Try to break it. With a crash during a payment, three of four fixes survive."></a>

## How a run works

![Four steps. Save the computer. Copy it for each fix. Keep the patch. Try to break it.](docs/images/run.png)

```mermaid
flowchart TD
    bug["🐞 Bug report<br/>from GitHub"] --> plan["📋 Plan"]
    plan --> you{"You approve<br/>this exact plan"}
    you -- yes --> save["💾 Saved computer"]
    save --> a["Copy A<br/>agent writes a fix"]
    save --> b["Copy B<br/>agent writes another"]
    a -- patch only --> judge["⚖️ Judge<br/>on clean copies"]
    b -- patch only --> judge
    judge --> planned["Planned tests"] --> surprise["Surprise tests"] --> hidden["Hidden tests"]
    hidden --> left["🏆 Last fix standing<br/>or no winner"]
    surprise -. "what broke a fix<br/>comes back next time" .-> memory[("Past failures")]
    memory -.-> plan
```

- **The judge did not write the code.** It reads the shop's database itself and keeps its own payment ledger. What the app says about itself is checked against both.
- **It looks past the plan.** A fixed method picks cases the plan left out, without seeing the patches. What broke an earlier fix comes back as a test in later runs.
- **Some tests stay hidden.** They are fixed before any patch is written and run last.
- **You approve one exact plan.** Change a limit or a test and it needs a new yes.
- **"No winner" is an answer.** So are "tie" and "could not be measured". Nothing is ever merged or deployed for you.

On Fly.io the saved computer is a Sprite with a checkpoint, and each fix gets its own fork. On one machine the copies are only folders, which is fine for trying it and isolates nothing.

The shop is [LastDrop](demo/lastdrop), made for this, with one hoodie left and a real race in its checkout. No real customers, no real payments. The seven rules a fix has to keep are in the [experiment protocol](docs/EXPERIMENT_PROTOCOL.md).

## Two fixes the agent wrote

Judged on Fly.io Sprites on January 1, 2027, in 21 minutes:

| | Planned tests | Surprise tests | Hidden tests | Result |
| --- | --- | --- | --- | --- |
| No fix | 2 of 7 | 3 of 4 | 0 of 5 | the bug |
| [Reserve in one step](docs/runs/2027-01-01/atomic.patch) | 7 of 7 | 4 of 4 | 5 of 5 | 🏆 **recommended** |
| [Pending, then confirm](docs/runs/2027-01-01/two-phase.patch) | 5 of 7 | 0 of 4 | 2 of 5 | 💥 broke on double clicks, retries and crashes |

Nemotron 3 Ultra wrote both, a free model, through the OpenRouter connector. These are the results of the second judging, for the reason given [at the top](#why-it-exists). The [receipt](docs/runs/2027-01-01/rejudge.json) has every test, and [LIVE_RUN.md](docs/LIVE_RUN.md) the command that repeats it.

## One rehearsal, from start to decision

| | Planned tests | Surprise tests | Hidden tests | Result |
| --- | --- | --- | --- | --- |
| No fix | 2 of 7 | 2 of 4 | 0 of 5 | the bug |
| A. Take stock, then pay | **7 of 7** | **2 of 4** | not reached | 💥 broke on a crash during payment |
| B. Hold, then confirm | 7 of 7 | 4 of 4 | 5 of 5 | 🏆 **recommended** |
| C. One till | 6 of 7 | 3 of 4 | not reached | 💥 broke with two server processes |

A test counts only when it passed three times out of three. Fix A did everything the plan asked. Then the judge tried a case the plan had left out, and four of five items were gone, neither sold nor in stock.

<details>
<summary><b>▶️ Watch the recording</b></summary>
<br>

![The recorded run plays back: the shop is saved once, three fixes branch off, two pass every planned test, one of those loses four of five items in a crash, and one fix is left.](docs/images/replay.gif)

Played from its own event log. It took 2 min 41 s, and the waiting is cut out. It was filmed before the pages got their new look.

</details>

## Run it

You need Linux, Git, [uv](https://docs.astral.sh/uv/) and Node 22.12 or newer. A rehearsal needs no account, no key and no model.

```
git clone https://github.com/ADITYADEV4145/lastfixstanding.git
cd lastfixstanding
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
| Fixes | the agent wrote [two](docs/runs/2027-01-01) during the run on Fly.io. The four under "Play it right here" were prepared in advance |
| Fly.io Sprites | a whole run on January 1, 2027, on five Sprites: plan, two agents, judge. Then the same patches once more through the repaired judge |
| Defend the title | the winning fix can be challenged with one sentence. Tested, and no fix holds the title yet |
| GitHub and the model | both took part in that run: one read of the issue, 23 answers from the model, [receipts](docs/SPONSOR_EVIDENCE.md) |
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

Evidence recorded before this repository was made names commits of [its first home](https://github.com/ADITYADEV4145/lastfix-standing), where the bug report is too.

MIT, see [LICENSE](LICENSE).
