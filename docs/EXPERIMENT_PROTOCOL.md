# Experiment protocol

How Last Fix Standing decides whether a patch to LastDrop is any good. The code is in `backend/lastfix/evaluation/`, the trusted assets are in `evaluation/`, and the shop is in `demo/lastdrop/`.

Everything measured on this page ran in mode `local` on December 30, 2026: a shared four-core machine, real processes, no isolation. None of it is evidence of a run on Sprites, and the fixes in the table were prepared in advance to test the evaluator. No coding agent wrote them during an experiment.

**The evaluator was tightened on December 30, after an independent review.** The reviewer had written fixes that charge one cent, that take stock from every item, that accept a negative quantity or that name another buyer, and they passed. The checks marked *new* below close that. No candidate from a coding agent existed at that point, the held-out cases did not change, and every number on this page was measured again afterwards.

## What runs

Each trial starts the patched shop from a clean database, sends it a fixed set of requests, and then reads the shop's SQLite file and the authoriser's ledger. The shop's own account of what happened is compared with those two. It is never trusted on its own.

One trial goes like this.

1. The authoriser gets the case's plan: latency, hold, refusals, crash.
2. The database is copied from a clean one that the patched `initdb` made. The controller keeps that copy in memory, out of the shop's reach. Its rows must equal the approved fixture, so a patch can add a column but cannot start with more stock.
3. The shop starts with the number of workers the case asks for. Every worker must report that it is up, and the port must belong to this start of the shop. Uvicorn can report a worker before the port is bound, so an answer from `/health` alone could come from another program.
4. `GET /health` and `GET /items` must still answer as agreed, and an unknown item or order must be a 404.
5. *New.* Three invalid purchases go in: a quantity of 0, a quantity of -1 and an unknown item. They must be answered 422, 422 and 404. Anything they leave behind shows in step 7.
6. The buyers send their requests. Order, identities and offsets come from the case and the seed.
7. The harness waits for the shop to settle, then checks the seven invariants.
8. If all of them hold, quiet follow-ups run. A finished request is repeated and must return 200 with its order. *New:* one buyer takes two tote bags, an item nobody else wanted. If hoodies are left, one more buyer asks and must get one. Then everything is checked again. Without this a shop that always says "sold out" would pass, or one that knows only one item and one price.
9. Everything the shop started is ended, also what moved to a session of its own.

## What is compared

| | Compared with |
| --- | --- |
| buyer, item, quantity and request of every order in the database (*item new*) | the request that was sent |
| the same fields in every 200 and 201, and in `GET /orders` (*buyer and item new*) | the request that was sent and the order in the database |
| the amount of every live charge (*new*) | the item's price times the quantity |
| stock plus confirmed quantity, for each item (*the second item is new*) | its initial stock |

All of this is in the shop's README, which every coding agent is told to read first. The shop's own tests cover the amount, the second item and invalid input as well, so an agent can check them before it finishes. The README does not name the scenarios.

A fork serves the fixed and the generated cases of one timeline, because every trial starts from the clean database anyway. It is closed after the fixed cases when another timeline needs its slot. The held-out cases always run in a new fork.

## The interleaving is controlled

The race is real and shows up without help: `steady-sale` has no hold, and the baseline oversells there every time. For the flash-sale cases we do not rely on luck. The authoriser can hold its answers until a set number of purchases are waiting, or until 500 ms have passed. The baseline has let everyone past the stock check by then. A shop that serialises its purchases never fills the hold, waits 500 ms once, and carries on.

With several workers the requests start 4 ms apart. One uvicorn process can otherwise accept a whole burst before the others wake up, and a two-process case would quietly test one process. We found this when a process-local lock passed that case in 2 trials of 3. With the gap it failed 90 of 90 trials over three such cases.

## What a correct shop may rely on

The authoriser serves up to 2,000 calls in a trial, and 250 at once. The largest case has 100 requests. After that it answers 503 without charging.

Killing a service in the middle of a payment is only a fair test if there is a right answer. These are the rules, and the shop's README states the parts a developer needs.

- **The client comes back.** A client whose connection breaks repeats the request with the same `request_id` once the service is up. A shop may finish the purchase then, or clean up at start, or both.
- **An authorisation that was never answered was never made.** If the caller hangs up before the decision, the authoriser captures nothing. The crash is only injected while every open authorisation is still undecided, so a crash never leaves a charge behind. A shop does not need a durable log of payment attempts to pass.
- **Five seconds.** After the service is healthy again it has five seconds to release stock held by dead purchases. That is the two-second authoriser timeout with room to spare, so a reservation with a lease is a valid design. Cases without a restart get 600 ms.
- **The tables stay tables.** `items` and `orders` are read straight from the file, without the shop. They have to be ordinary tables with ordinary columns. At most 1,000 rows, 20 MB and five seconds are spent on it.
- **A second charge call is safe.** The authoriser is idempotent on `request_id` until a charge is voided. Voiding therefore undoes the charge for every copy of that request.
- **A losing copy may be told "sold out".** If two copies of a request overlap and one gets the order, the other may answer 409. The buyer was told once. After things settle, repeating the request has to return the order.
- **Handling one purchase at a time is allowed.** Cases are bounded so that a serial shop needs at most three seconds of authorisations.

So the restart cases ask one question: does the shop's own state survive? They do not test a crash after a charge is captured and before its order is written. Every decision lists this gap under its coverage limits.

That gap could be closed fairly. The authoriser would capture, keep its answer back and let the shop die, in a case with stock for every buyer. The client comes back with the same `request_id`, the authoriser returns the same charge, and a shop that handles today's crash handles this one without a durable log. With scarce stock it would not be fair: the returning client may find the item sold, and the shop has forgotten a charge it should release. It needs one more field in `ScenarioParams`, which is part of the contract, so it is a proposal for the next version and not a hidden variation of today's cases.

If no authorisation is ever open, the crash cannot be injected, and the passing invariants of that trial become `unsupported`.

## Verdicts

| What happened | Verdict |
| --- | --- |
| an invariant is broken | `fail` |
| the shop does not build, does not start, or starts with the wrong data | `unknown` with a line starting `build failure:`. The candidate fails the build gate. No case counts as failed |
| the sandbox, authoriser or port is the problem | `infra_error`, after one more try at starting. A shop that only prints "address already in use" is a build failure |
| the shop does not come back after the crash | `fail` |
| a connection breaks for no reason the case explains | `unknown` for `responses_truthful` |
| a buyer gets no answer in 15 s, or a status outside the contract | `fail` |

A trial has the worst verdict of its invariants. A case passes when every trial passes. A candidate qualifies when its patch was accepted, the evaluated source is exactly the validated patch, and every fixed, generated and held-out case passed in every trial. Before the held-out suite has run, nobody qualifies. The gate then reads `unknown`, not `fail`.

## Cases

Three trials each by default, one seed per trial, the same seeds for the control and every candidate.

| Fixed case | Shape |
| --- | --- |
| `flash-sale` | 20 buyers, 1 item, held |
| `flash-sale-two-workers` | the same with two processes |
| `steady-sale` | 40 buyers over 200 ms, 20 items, no hold. The only case that is timed |
| `double-click` | 3 buyers, 3 overlapping copies each, enough stock for all |
| `retry-after-timeout` | 2 buyers who stop waiting at 150 ms and ask again |
| `declined-then-next-buyer` | the first buyer is declined, the second wants the same item |
| `authoriser-outage` | the authoriser fails once, then works |

**Generated cases.** Verified failures from memory come first, two at most. The rest run scenarios that the plan left out. A small exhaustive search inside `ScenarioParams` picks them. It never sees a patch. It prefers situations the fixed cases never contained, such as a crash, then pairs of situations never seen together, then the cheapest. It uses no randomness and no model, so the same plan gives the same cases. It proposes four, or five with memories. A model may suggest more as JSON through `parse_model_cases`, which accepts only the closed vocabulary. A generated case counts as a counterexample only when it breaks a candidate that had passed every fixed case. When none does, the decision says so.

**Held-out cases.** Five cases in `evaluation/heldout/`, with other seeds, crowd sizes, quantities and worker counts. They were written before any candidate existed. One disclosure: the 4 ms gap between workers was added to the harness after the reference fixes had been run against this suite. The cases themselves did not change.

## Timing and ranking

Only `steady-sale` is timed. While its requests are out, the evaluator runs no other trial, not even one of another timeline in another sandbox, because one process sends all requests. The raw times are in each result, `latency.values_ms`. The median needs 10 samples and p95 needs 40, otherwise the value is empty. Below 100 samples it is marked low confidence. Three trials give 120.

**With fewer than three trials nothing is said about speed.** Qualified candidates count as equal on it, and patch size decides, if it differs. The reviewer had measured three identical patches once each: one of them was the only fastest in 6 of 12 rounds. Such a run is still good for pass and fail.

With three or more, two candidates tie on the timed metric when either of these holds, compared with the best one:

- their values differ by less than the approved noise floor, 10% by default
- the ranges of their single trials overlap, so another run could swap them

Patch size then decides, if it differs. If it does not, the result is a tie. The decision says which rule applied and shows each trial's value.

The baseline's speed counts only when the baseline passes every case. Then a candidate has to beat it by the noise floor and without any overlap. A baseline that oversells is no speed target.

Times move with the machine. In the table below the unchanged baseline has a p95 of 235 ms in one run and 339 ms in the other. A small lead means little, and overlapping trials decide nothing.

Until December 30 the authoriser's answers were delayed by Nagle's algorithm: with 20 ms configured, a call on a reused connection took 64 ms and on a new one 34 ms. That made every fix slower and favoured those that open new connections. Now both take 22 to 23 ms, and no time measured before can be compared with one measured since.

## Patches

The patch must be a plain `git diff`: at most 128 KiB and 30 files, text only, ordinary files, no renames, mode changes, links or odd paths. It may touch only `demo/lastdrop/app/`, and no name there that starts with `authoriser_client`, whatever the plan says. Its recorded size, digest, file list and base commit must match its bytes. It is then applied to a clean export of the pinned commit.

The resulting tree is hashed, and every result carries the hash of the tree it ran. A result carries none only when the source was never opened, and such a result cannot pass or fail. This reproduces it from `demo/lastdrop` in any sandbox:

```
find . \( -name .git -o -name .venv -o -name __pycache__ -o -name '.*_cache' \) -prune -o \
  -type f ! -name '*.pyc' ! -name '*.db' ! -name '*.db-*' -print |
  LC_ALL=C sort | xargs sha256sum | sha256sum
```

## Measured results

Trials passed out of 3, evaluator `lastdrop-1.1.0+269bdf385229`, December 30, 2026, after the tightening. The five fixes are test-only and live in `tests/integration/test_lastdrop_reference/`. The baseline ran twice, once with each group of fixes, with the same verdicts. The product was renamed after this table was made. That changed names inside the hashed files and no rule, and the version became `lastdrop-1.1.0+a56efe12f9fa`.

| Case | Baseline | Process lock | Atomic decrement | Void on conflict | Single transaction | Leased reservation |
| --- | --- | --- | --- | --- | --- | --- |
| `flash-sale` | 0 | 3 | 3 | 3 | 3 | 3 |
| `flash-sale-two-workers` | 0 | 0 | 3 | 3 | 3 | 3 |
| `steady-sale` | 0 | 3 | 3 | 3 | 3 | 3 |
| `double-click` | 0 | 3 | 3 | 0 | 3 | 3 |
| `retry-after-timeout` | 0 | 3 | 3 | 0 | 3 | 3 |
| `declined-then-next-buyer` | 3 | 3 | 3 | 3 | 3 | 3 |
| `authoriser-outage` | 3 | 3 | 3 | 3 | 3 | 3 |
| `probe-d0e92d3f` crash, two units each | 0 | 3 | 0 | 3 | 3 | 3 |
| `probe-17aa8668` repeats after errors | 3 | 3 | 3 | 3 | 3 | 3 |
| `probe-5cf8575a` crash, two workers | 3 | 3 | 0 | 3 | 3 | 3 |
| `probe-9e77211a` repeats after declines | 3 | 3 | 3 | 3 | 3 | 3 |
| `heldout-crowd-three-workers` | 0 | 0 | 3 | 3 | 3 | 3 |
| `heldout-contested-duplicates` | 0 | 0 | 3 | 0 | 3 | 3 |
| `heldout-impatient-clients` | 0 | 1 | 3 | 0 | 3 | 3 |
| `heldout-crash-with-spare-stock` | 0 | 0 | 0 | 3 | 3 | 3 |
| `heldout-mixed-refusals` | 0 | 3 | 3 | 3 | 3 | 3 |
| Qualifies | | no | no | no | yes | yes |
| p95 of `steady-sale`, ms | 235 and 339 | 496 | 110 | 459 | 744 | 350 |
| Lines changed | | 8 | 29 | 33 | 21 | 122 |

Every fix qualifies or fails as it did before the tightening. The times are new, because the authoriser used to take up to 64 ms for an answer that should take 20 (see below). Another agent's browser tests shared the machine during the second group.

- **Process lock.** Two processes have two locks, so the item sells twice. In some held-out cases it gets away with it now and then, which is why every trial has to pass.
- **Atomic decrement.** It passes every fixed case. It takes the stock, then asks for the money. If the process dies in between, nobody gives the stock back. This is the one a generated case caught.
- **Void on conflict.** The losing copy of a request voids the charge it shares with the winner, and a confirmed order is left unpaid.
- **Single transaction.** Correct, and slow because the database is locked while the authoriser thinks.
- **Leased reservation.** Correct and fast, at six times the code.

The reviewer's own right fix, a conditional update with a unique request, and the reservation of the rehearsal pass all 16 cases three times as well. With an earlier evaluator version the two correct reference fixes had passed all 12 fixed and held-out cases ten times each. The baseline oversold in 20 of 20 flash-sale trials.

The tests also hold twelve wrong fixes that the tightened evaluator refuses, in `tests/security/shop_variants.py`. Five of them are the reviewer's and used to pass.

A full timeline is 48 trials. It took 41 to 72 seconds here with two trials side by side. The slowest is a fix that loses stock in a crash, because it gets its full five seconds every time.

## Run it again

```
uv run python -m lastfix.evaluation --trials 3
uv run python -m lastfix.evaluation --trials 3 --patch path/to/one.patch path/to/other.patch
```

This needs a git checkout. It evaluates `HEAD`, takes up to three patches and prints the table and the decision.

## Limits

- The checks look at one shop over one HTTP contract. They say nothing about other repositories.
- In local mode a hostile patch could read the evaluator's files or its process. Only separate sandboxes prevent that, and we do not claim that the result is tamperproof.
- The held-out suite is in this repository. It stays unseen because the template copies only `demo/lastdrop`, not because it is secret.
- Passing means that these cases did not break the patch. It is not a proof.
