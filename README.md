# Last Fix Standing

Last Fix Standing is a personal engineering agent that takes a bug report, has coding agents write competing fixes in copies of the same computer, and measures every fix with tests the agents never see. It keeps the evidence, remembers what broke, and recommends a patch only when one passed everything.

> **Status, December 30, 2026: complete and tested on one machine, not yet run on Fly.io.**

| Part | What is real today |
| --- | --- |
| Shop, evaluator, state machine, evidence, pages | real processes, real requests and real measurements on one machine |
| Sprites | written from the documentation, tested against a double. No Sprite was ever made |
| Fixes | prepared in advance. No coding agent has written one during a run yet |
| GitHub, model, Box, Pinecone, Deepgram | written and tested against doubles. Nothing is connected |

Last Fix Standing was built with Claude Code during Fly.io Hack-mas 2026, under its owner's direction. Claude wrote most of the code, the tests, the prepared fixes and these pages. An agent that had written none of it reviewed it, and [its findings](docs/agents/qa.md) and [what became of them](docs/agents/harden.md) are in the repository.

## What makes it different

Copying a computer is the easy part. The point of Last Fix Standing is the measurement.

- **The judge did not write the code.** A patch leaves its sandbox as a diff, is checked, and is applied to a clean copy that no agent has touched.
- **Two independent records.** The evaluator reads the shop's database itself, and it runs the payment stand-in with a ledger of its own. What the application says about itself is compared with both.
- **It goes beyond the plan.** After the planned cases come scenarios the plan left out, such as a crash in the middle of a payment. A fixed method picks them without seeing the patches. Failures from earlier experiments come back as cases.
- **Some cases stay hidden.** They are fixed before any patch is written and run last.
- **"No winner" is an answer.** So are "tie" and "inconclusive". A fast patch that breaks one rule is out.
- **You approve one exact plan.** Approval is tied to a hash. Change a limit or a test and it has to be approved again.

You could also ask one coding agent for a fix, and often you should. What the same conversation cannot give you is a judge that did not write the code, equal starting points, and a record that somebody else can run again.

## How it works

```mermaid
flowchart LR
  owner([Owner]) -->|approves one plan| api
  visitor([Visitor]) -->|reads the public report| api

  subgraph controller[Controller, trusted]
    api[API and pages] --- engine[Orchestrator]
    engine --- judge[Evaluator]
    judge --- ledger[Payment stand-in<br/>with its own ledger]
    engine --- store[(Evidence and<br/>failure memory)]
  end

  subgraph clean[Template, no secrets]
    base[Pinned commit<br/>and checkpoint]
  end

  subgraph work[Candidates, not trusted]
    a[Agent and fix A]
    b[Agent and fix B]
  end

  subgraph test[Evaluation, not trusted]
    control[Unfixed shop]
    ta[Shop with fix A]
    tb[Shop with fix B]
  end

  engine -->|prepares| base
  base -->|fork| a
  base -->|fork| b
  a -->|patch only| engine
  b -->|patch only| engine
  base -->|fresh fork| control
  base -->|fresh fork| ta
  base -->|fresh fork| tb
  judge -->|same requests| test
  test -->|asks to charge| ledger
```

A candidate never sees the evaluator, the hidden cases, another candidate, or the controls for creating computers. In local mode these borders are only folders.

The system under test is LastDrop, a small shop in `demo/lastdrop` with one hoodie left. Its checkout has a planted and documented race: twenty people click buy, and it can sell the hoodie twenty times. There are no real customers or payments.

1. The owner approves a plan: the fixes to try, the cases, the number of trials, the limits and the hash of the hidden suite.
2. The unfixed shop and every fix get the same requests with the same seeds.
3. A fix qualifies only when seven rules hold in every trial of every case. Among them: never sell more than there is, one order for each request, one charge of the right amount for each order, and no false answer to a buyer. "Could not be measured" never counts as passed.
4. Qualified fixes are ranked by 95th percentile response time, then by patch size. A difference inside the noise is a tie, and with fewer than three trials nothing is said about speed.
5. If nobody qualifies, there is no recommendation. Last Fix Standing never merges or deploys anything.

The full method is in [docs/EXPERIMENT_PROTOCOL.md](docs/EXPERIMENT_PROTOCOL.md).

## Quick start

You need Linux, Git, [uv](https://docs.astral.sh/uv/), and Node 22.12 or newer for the pages. The rehearsal asks no model and needs no cloud account and no key.

```
uv sync
(cd apps/web && npm ci && npm run build)
scripts/dev.sh
```

The script prints a passphrase and an address. Sign in, add a project with any owner and name and the commit from `git rev-parse HEAD`, import issue 1, read the plan, approve it, and watch.

Without the pages:

```
uv run python -m lastfix run --mode rehearsal
```

It shows the plan and its hash and waits for a yes. [docs/RUNNING.md](docs/RUNNING.md) has the details and what to do when something fails, and [docs/LIVE_RUN.md](docs/LIVE_RUN.md) the way to a run on Fly.io.

| Mode | Computers | Fixes come from | Counts as evidence for |
| --- | --- | --- | --- |
| `rehearsal` | folders on this machine | four patches prepared in advance, in `rehearsal/` | the evaluator and the interface |
| `local` | folders on this machine | a coding agent you choose | the agent and the evaluator, not isolation |
| `sprites` | Fly.io Sprites | a coding agent, inside each candidate or beside the controller | the whole system |

Every result, event and decision stores where it really ran.

## What a rehearsal measured

Trials passed out of three, on a shared four-core machine on December 30, 2026. The patches were prepared in advance, not written by a coding agent during this run, so this shows that the evaluator can tell fixes apart. It says nothing about what an agent would write.

| | Unfixed | Conditional decrement | Reservation that expires | Lock in the process |
| --- | --- | --- | --- | --- |
| Flash sale, one process | 0 | 3 | 3 | 3 |
| Flash sale, two processes | 0 | 3 | 3 | **0** |
| Five other planned cases | 6 of 15 | 15 of 15 | 15 of 15 | 15 of 15 |
| Four generated cases | 6 of 12 | **6 of 12** | 12 of 12 | **9 of 12** |
| Five held-out cases | 0 of 15 | not reached | 15 of 15 | not reached |
| 95th percentile, ms | 303 | 261 | 195 | 476 |
| Lines changed | | 29 | 131 | 7 |

The conditional decrement passed every planned case. Then two cases that the plan had left out stopped the shop in the middle of a payment, and the stock was gone although nobody had bought anything. The run took three minutes.

## Connectors

They go through the Sprites gateway, so no key is stored on a Sprite. None is connected yet.

| Connector | What it does here |
| --- | --- |
| GitHub | reads the issue that starts an experiment, read only |
| Model provider | runs the planner and the coding agents |
| Box | reads one file with requirements, and stores the finished evidence in an approved folder |
| Pinecone | finds earlier failures that mean something similar |
| Deepgram | turns a recorded request into text, no page uses it yet |

Without them, the issue comes from a file, failures are searched in the local database, and the evidence stays on disk.

## Security and cost

- Only the owner can plan, approve, run, cancel or export. Visitors can read one published report and nothing else, and nothing is published on its own.
- Text from issues, documents and models is treated as data. It cannot change the tests, the limits or the files a patch may touch.
- A patch may change `demo/lastdrop/app` and nothing else, and not the shop's payment client.
- The model budget is zero until the operator raises it, and each plan has its own limit on top. Not every coding agent can enforce a spending limit itself, so set one at the provider too.
- On Fly.io, an experiment is estimated at a few cents of compute. That is arithmetic from published prices, not a measurement.

[docs/SECURITY.md](docs/SECURITY.md) says what was tried and what is not prevented.

## Limits

- It knows one application, LastDrop. Another project needs its own adapter, cases and rules.
- We planted the bug and wrote the tests, the hidden ones too. The answer to that is the order of events, the hash in the plan, and right fixes of several kinds that pass.
- Local mode does not isolate anything. A coding agent there runs as you, on your machine.
- Passing means these cases did not break the patch. It is not a proof. A crash between a charge and its order is not tested, and a patch that recognises the evaluator would pass.
- The hidden suite is in this repository. It stays hidden from the agents because it is never copied into their sandboxes.

[docs/LIMITATIONS.md](docs/LIMITATIONS.md) has the rest.

## Project layout

| Path | Contents |
| --- | --- |
| `apps/web` | the pages, a static Next.js export |
| `backend/lastfix` | API, orchestrator, planner, coding agents, evaluator, Sprites and connector code |
| `demo/lastdrop` | the shop with the bug |
| `evaluation` | the payment stand-in, the clean fixture and the held-out cases |
| `rehearsal` | the prepared patches and a synthetic issue |
| `infrastructure`, `scripts` | setup, checks and helpers |
| `docs` | contracts, method, runbooks and status |

```
uv run ruff check . && uv run mypy && uv run pytest -q
```

About 900 tests, up to a quarter of an hour on four cores. They need no account, only PyPI, because some of them install the shop.

## Licence

MIT, see [LICENSE](LICENSE).
