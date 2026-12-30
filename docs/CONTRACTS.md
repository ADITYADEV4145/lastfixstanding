# Contracts, version 1.1.0

The code is the contract: `backend/lastfix/contracts/models.py` (data, states, allowed transitions, events), `backend/lastfix/contracts/interfaces.py` (what each module must provide) and `schemas/openapi.json` (HTTP). This page records the decisions the types cannot express.

## Trust boundaries

| Zone | Runs | May not |
| --- | --- | --- |
| Controller | API, orchestrator, evaluator, authoriser, connectors, lifecycle | give any of its authority to a sandbox |
| Template | repository at the pinned commit, locked packages, seeded fixture | hold secrets, reach a connector |
| Candidate | the coding agent and one checkout | see the evaluator, the held-out suite, another candidate or the lifecycle API |
| Evaluation | the patched application only | hold the agent's session, its logs or its files |

A candidate sandbox is never evaluated. Its patch is copied out, validated, and applied to a fresh fork of the same checkpoint.

## Execution modes

`sprites` is real Fly.io infrastructure. `local` is real code, real processes and real measurements in directories on one machine, with no isolation claim. `fake` is an in-memory double for unit tests. `mode` is stored on every timeline, result, event and decision and shown in the UI. Only `sprites` results may be used in the submission as evidence.

Local mode is still useful: it proves the evaluator, the state machine and the UI against genuine application behaviour.

## Capacity

Fly.io's Free plan allows three Sprites. `Budget.max_live_sandboxes` counts everything that exists for the experiment, the template included, but not the controller. The orchestrator acquires a slot before each fork and releases it after destroy, so an experiment completes with 2 slots (template plus one at a time) or runs candidates side by side with more. Record the real overlap; never describe serial work as parallel.

## LastDrop, the system under test

Lives in `demo/lastdrop/`. FastAPI and SQLite, one item, one in stock. Started with `python -m uvicorn app.main:app --host 127.0.0.1 --port $PORT --workers N` from its own directory. Environment: `LASTDROP_DB` (path), `LASTDROP_AUTHORISER_URL`, `LASTDROP_AUTHORISER_TIMEOUT_MS` (default 2000).

| Route | Meaning |
| --- | --- |
| `GET /health` | `{"status":"ok","api_version":"1"}` |
| `GET /items/{item_id}` | `{item_id, name, stock, price_cents}` or 404 |
| `POST /purchase` | body `{item_id, buyer_id, request_id, quantity}` |
| `GET /orders/{order_id}` | the order or 404 |

`POST /purchase` answers: 201 with the order for a new purchase; 200 with the same order for a repeated `request_id`; 409 `{"error":"sold_out"}`; 402 `{"error":"declined"}`; 503 `{"error":"authoriser_unavailable"}`; 422 for invalid input; 404 for an unknown item. 201 and 200 bodies are `{order_id, item_id, buyer_id, request_id, quantity, status}` with status `confirmed`.

Tables the evaluator reads directly from SQLite: `items(item_id, name, stock, price_cents)` and `orders(order_id, item_id, buyer_id, request_id, quantity, status, created_at)`. A committed order has status `confirmed`. Candidates may add columns, tables and indexes, and may use other status values for unfinished orders, but must keep these columns.

The purchase calls an external **authoriser** between the stock check and the write. It is a stand-in with no money and no real provider. It is run by the evaluator, outside the application, and keeps its own ledger. That gives the experiment three things without touching candidate code:

1. A deterministic interleaving. The authoriser can hold its replies until `auth_hold_for` requests are in flight (or a time limit passes). The baseline has then already let all of them past the stock check. This is the disclosed, controlled reproduction of the race.
2. Fault injection at a point no candidate can move: a decline, an error, or a crash of the application while an authorisation is outstanding.
3. Independent evidence. Every captured authorisation must belong to exactly one confirmed order.

Authoriser protocol: `POST /authorise {request_id, amount_cents}` answers 200 `{charge_id, status:"captured"}`, 402 or 503. It is idempotent on `request_id`. `POST /void {charge_id}` releases a captured charge and is idempotent. The application reaches it only through `app/authoriser_client.py`.

Editable by candidates: `demo/lastdrop/app/**`. Forbidden inside it: `app/authoriser_client.py`. Also forbidden: everything else in the repository.

## Invariants

| Id | Holds when |
| --- | --- |
| `stock_never_negative` | final stock is zero or more |
| `sales_within_stock` | confirmed quantity is at most the initial stock |
| `stock_reconciles` | initial stock equals final stock plus confirmed quantity, once recovery has settled |
| `idempotent_requests` | at most one confirmed order for each `request_id` |
| `no_orphan_order` | every confirmed order belongs to a request the evaluator sent |
| `charges_match_orders` | captured, unvoided charges match confirmed orders one to one by `request_id` |
| `responses_truthful` | every 200 or 201 names an order confirmed in the database, and every confirmed order in a case without injected loss was reported to its buyer |

A decline or a sold-out answer is a valid business outcome, not an error.

`responses_truthful` also fails when an answer has a status outside the contract, when repeating a finished request does not return 200 with its order, and when a lone buyer is refused while stock is left. Otherwise a shop that always says "sold out" would pass.

Identity and amounts count too. An order must name the buyer, item and quantity that were sent, a charge must be the item's price times the quantity, the stock of any other item may change only by what was bought of it, and invalid input (a quantity of zero, a negative quantity, an unknown item) must be refused with 422 or 404 and change nothing. These belong to `responses_truthful`, `charges_match_orders`, `stock_reconciles` and `responses_truthful`.

A caller that hangs up before the authoriser has decided is not charged. Authorising again after a void makes a new charge.

`CaseResult.status_counts` has these keys only: `201`, `200`, `409`, `402`, `503`, any other three-digit status the application sent, `timeout` for a client that stopped waiting, and `disconnected` for a broken connection. `CaseResult.source_tree_sha256` is null when the application's source was never opened.

## Verdicts and gates

A candidate qualifies only when its patch was accepted, the application built and started, and every required invariant in every case and trial is `pass`. `unknown`, `unsupported` and `infra_error` never count as a pass. If the only thing missing is infrastructure, the candidate is ineligible and the experiment may be inconclusive, but it is not reported as an application failure.

Ranking uses the approved objective, on latency-eligible cases only (cases with no hold, no fault and no restart). Two qualified candidates whose primary metric differs by less than `noise_floor_pct`, or whose values for single trials overlap, are a tie on it; the secondary metric then breaks the tie only if it differs, and the explanation says so. Speed never offsets a failed invariant. With fewer than three trials no claim about speed is made, and qualified candidates tie on it.

## Case origins

`fixed` cases are in the approved plan. `memory` and `generated` cases come from the closed `ScenarioParams` vocabulary, are validated, and run against the control and every candidate. They are exploratory. `heldout` cases are authored before any candidate exists, their digest is in the approved plan, they never enter a candidate sandbox, and they run last.

## Approval

The owner approves the SHA-256 of the canonical plan (`security/hashing.py`). A changed plan needs a new approval. Nothing that costs money or creates a sandbox runs before `approved`, with one exception: writing the plan itself needs a model. That stays off until the owner sets a planning budget (`LASTFIX_PLANNING_USD`).

## Events

`seq` starts at 1 for each experiment and has no gaps. State changes and their events commit in one SQLite transaction. SSE sends `id: <seq>`, event name `lastfix`, then `end` once the experiment is terminal and drained. Clients resume with `Last-Event-ID` or `?after=` and drop anything they have already seen.

Data in events, beyond the message:

| Event | `data` |
| --- | --- |
| `experiment.state`, `timeline.state` | `state`, and `previous` when there was one |
| `template.ready`, `checkpoint.created` | `sandbox_name`, `sandbox_id`, `checkpoint_id`, `tree_sha256` when known |
| `sprite.forked` | `sandbox_name`, `sandbox_id`, `source_sandbox`, `checkpoint_id`, `role` |
| `patch.ready`, `patch.rejected` | `patch_id`, `sha256`, `changed_paths`, `lines_added`, `lines_removed`, `reasons` |
| `evaluation.case.completed` | `result_id`, `case_id`, `origin`, `trial`, `verdict`, `broken_invariants` |
| `counterexample.proposed`, `counterexample.discovered` | `case_id`, `origin`, and for a discovery `candidate_ids` |
| `connector.completed` | a `ConnectorEvidence` |

## Names

The controller is `lastfix-hub`. Everything an experiment creates starts with its role, so that a connector policy can admit candidates and nobody else: `lfx-tmpl-<experiment>`, `lfx-ctrl-<experiment>-<n>`, `lfx-cand-<experiment>-<n>`, `lfx-eval-<experiment>-<n>`. The controller's token is limited to the prefix `lfx-`. A connector policy holds one name prefix, so the model connector admits either `lastfix-hub`, for the built-in agent `lastfix-loop` which asks the model from the controller, or `lfx-cand-`, for the CLI agents which run inside a candidate. No other connector admits any sandbox.

The control timeline ends as `measured`, never as `rejected`: a baseline that shows its known defect did its job.

## Sandbox paths

`SandboxRef.workdir` is the repository root in the sandbox. The application is at `<workdir>/demo/lastdrop`. Inside a sandbox, only that subtree and its virtual environment exist: the template builder copies the subproject, not the evaluator, the controller, or this repository's history. It initialises a fresh git repository there, whose first commit is recorded as provenance beside the pinned upstream commit.
