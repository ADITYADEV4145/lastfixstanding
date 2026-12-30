# Forkcast

Forkcast is a personal engineering agent that takes a bug report, has coding agents write competing fixes in copies of the same computer, and measures every fix with tests the agents never see. It keeps the evidence, remembers what broke, and recommends a patch only when one passed everything.

> **Where this stands, December 30, 2026**
>
> - The whole system works on one machine, with real processes and real measurements.
> - It has **not** run on Fly.io yet. The Sprites code was written from the documentation and has only met test doubles.
> - No coding agent has written a patch for it yet. The runs so far used patches written by hand, and they say so.
> - No connector is connected yet.

## What makes it different

Copying a computer is the easy part. The point of Forkcast is the measurement.

- **The evaluator did not write the patches.** A patch leaves its sandbox as a diff, is checked, and is applied to a clean copy that no agent has touched.
- **Two independent records.** The evaluator reads the shop's database itself, and it runs the payment stand-in with a ledger of its own. What the application says about itself is compared with both.
- **It looks for trouble after the patches exist.** New scenarios are built from a small fixed vocabulary and run against the unfixed code and every candidate. Failures from earlier experiments come back as cases.
- **Some cases stay hidden.** The held-out suite is fixed before any patch is written and runs last.
- **"No winner" is an answer.** So are "tie" and "inconclusive". A fast patch that breaks one rule is out.
- **You approve one exact plan.** Approval is tied to a hash of the plan. Change a limit or a test and it has to be approved again.

## Why not just ask a coding agent?

You should, and Forkcast does. A coding agent can write a good fix, write tests, and even run several attempts. What is hard to get from the same conversation is a judge that did not write the code. Forkcast adds the parts around the agent: equal starting points, the same workload for everyone, checks the agent cannot edit, and a record you can run again later. If you need one obvious change, you do not need this. If a wrong choice would cost you a night, it may be worth ten minutes.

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

A candidate never sees the evaluator, the hidden cases, another candidate, or the controls for creating computers. An evaluation copy gets the patch and nothing else from the agent. In local mode these borders are only folders. See [Limits](#limits).

The system under test is LastDrop, a small shop in `demo/lastdrop` with one hoodie left. Its checkout has a documented race: twenty people click buy, and it can sell the hoodie twenty times. There are no real customers or payments.

## Quick start

You need Git, [uv](https://docs.astral.sh/uv/), and Node 22.12 or newer for the pages. The rehearsal uses no model, no cloud account and no key.

```
uv sync
(cd apps/web && npm ci && npm run build)
scripts/dev.sh
```

The script prints a passphrase and an address. Sign in, add a project with any owner and name and the commit from `git rev-parse HEAD`, import issue 1, read the plan, approve it, and watch.

Without the pages:

```
uv run python -m forkcast run --mode rehearsal
```

It shows the plan and its hash and waits for a yes. [docs/RUNNING.md](docs/RUNNING.md) has the details and what to do when something fails.

## Modes

| Mode | Computers | Fixes come from | Counts as evidence for |
| --- | --- | --- | --- |
| `rehearsal` | folders on this machine | four patches written by hand in `rehearsal/` | the evaluator and the interface |
| `local` | folders on this machine | a coding agent you choose | the agent and the evaluator, not isolation |
| `sprites` | Fly.io Sprites | a coding agent inside each candidate | the whole system |

Every result, event and decision stores where it really ran. A rehearsal is stored as `local`, and its plan, its agent and its patches also say that no model was involved.

### What a rehearsal measured

Trials passed out of three, on a shared four-core machine on December 30, 2026. The patches were written by hand, so this shows that the evaluator can tell fixes apart. It says nothing about what an agent would write.

| | Unfixed | Conditional decrement | Reservation that expires | Lock in the process |
| --- | --- | --- | --- | --- |
| Flash sale, one process | 0 | 3 | 3 | 3 |
| Flash sale, two processes | 0 | 3 | 3 | **0** |
| Five other planned cases | 6 of 15 | 15 of 15 | 15 of 15 | 15 of 15 |
| Four generated cases | 6 of 12 | **6 of 12** | 12 of 12 | **10 of 12** |
| Five held-out cases | 0 of 15 | not reached | 15 of 15 | not reached |
| 95th percentile, ms | 300 | 282 | 209 | 1386 |
| Lines changed | | 29 | 131 | 7 |

The conditional decrement passed every planned case. Two generated cases killed the shop in the middle of a payment, and the stock was gone although nobody had bought anything. The run took five minutes.

## How it decides

1. The owner approves a plan: the fixes to try, the fixed cases, the number of trials, the limits and the hash of the hidden suite.
2. The unfixed shop and every fix run the same requests with the same seeds.
3. A fix qualifies only when seven rules hold in every trial of every case. Among them: never sell more than there is, one order for each request, one charge for each order, and no false answer to a buyer. "Could not be measured" never counts as passed.
4. Qualified fixes are ranked by 95th percentile response time, then by patch size. A difference inside the noise is a tie.
5. If nobody qualifies, there is no recommendation. Forkcast never merges or deploys anything.

The full method is in [docs/EXPERIMENT_PROTOCOL.md](docs/EXPERIMENT_PROTOCOL.md).

## Connectors

These go through the Sprites gateway, so no key is stored on a Sprite. The code is in `backend/forkcast/connectors/` and has only met test doubles.

| Connector | What it does here | Status |
| --- | --- | --- |
| GitHub | reads the issue that starts an experiment, read only | not connected yet |
| Model provider | runs the planner and the coding agents | not connected yet |
| Box | reads one file with requirements, and stores the finished evidence in an approved folder | not connected yet |
| Pinecone | finds earlier failures that mean something similar | not connected yet |
| Deepgram | turns a recorded request into text, no page uses it yet | not connected yet |

Without them, the issue comes from a file, failures are searched in the local database by scenario and words, and the evidence stays on disk.

## Security and cost

- Only the owner can plan, approve, run, cancel or export. Visitors can read one published report and nothing else.
- Nothing is published on its own. `export-demo` needs an explicit `--yes`, and it refuses a rehearsal unless you insist.
- Text from issues, documents, web pages and models is treated as data. It cannot change the tests, the limits or the files a patch may touch.
- The coding agent works in a copy that holds no secret. A patch may change `demo/lastdrop/app` and nothing else.
- The server listens on `127.0.0.1` unless you change it.
- The model budget is zero until the operator raises it, and each plan has its own limit on top. Not every coding agent can enforce a spending limit itself, so set one at the provider too.
- On Fly.io, an experiment is estimated at a few cents of compute. That is arithmetic from published prices, not a measurement. See [docs/SPRITES_RUNBOOK.md](docs/SPRITES_RUNBOOK.md).

## Limits

- It knows one application, LastDrop. Another project needs its own adapter, cases and rules.
- Local mode does not isolate anything. A coding agent there runs as you, on your machine.
- Passing means these cases did not break the patch. It is not a proof.
- A crash after a charge is captured and before the order is written is not tested.
- Response times on a shared machine move a lot. Small differences mean little.
- The hidden suite is in this repository. It stays hidden from the agents because it is never copied into their sandboxes.

## Project layout

| Path | Contents |
| --- | --- |
| `apps/web` | the pages, a static Next.js export |
| `backend/forkcast` | API, orchestrator, planner, coding agents, evaluator, Sprites and connector code |
| `demo/lastdrop` | the shop with the bug |
| `evaluation` | the payment stand-in, the clean fixture and the held-out cases |
| `rehearsal` | patches written by hand and a synthetic issue |
| `infrastructure`, `scripts` | setup, checks and helpers |
| `docs` | contracts, method, runbooks and status |

Development:

```
uv run ruff check . && uv run mypy && uv run pytest -q
```

## Licence

MIT, see [LICENSE](LICENSE).
