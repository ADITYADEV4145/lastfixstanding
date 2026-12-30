# Handoff: QA, security and methodology

```text
status: DONE for local mode. Everything that needs Fly.io, GitHub or a model is BLOCKED.
branch/commit: agent/qa, review of 9dcec80
owned files: tests/security/, docs/{SECURITY,LIMITATIONS,RELEASE_CHECKLIST,DEMO_SCRIPT}.md, this file
interface versions: contracts 1.1.0, evaluator lastdrop-1.0.0+7ecbcfe7167f
live vs mock vs skipped: local processes and real HTTP. No Fly.io host, no connector, no model.
next gate: fix C1 and C2, then the high findings, then the clean checkout again
```

The reviewer is an AI agent that had written none of the code. No other module was changed. Findings with a test have it as `xfail(strict=True)` in `tests/security/`, so the owner sees it flip.

## Findings

Paths under `backend/forkcast/` are given without that prefix.

### Critical

**C1. The pages do not build from a clean checkout.** `apps/web/fixtures/build.ts:915`. Contract 1.1.0 added the required field `redacted` to `PatchText`, and the sample data lacks it. `npm run build` and `npm run typecheck` end with an error, so the README's second command fails and `scripts/dev.sh` stops. Fix: add `redacted: false` there. With that one line the build passes. Run the page build in the merge check.

**C2. The rehearsal says something untrue about its patches.** `rehearsal.py:27-28`, `rehearsal/README.md:11`, `README.md`, `apps/web/src/lib/provenance.ts:9`, `compose/parts.py:315`. Everything says "written by hand, not by a model" and "No model wrote or changed them". Commit `5d9bace`, which added the patches, is by Claude and names Claude Opus as co-author. Any judge can see that. Fix: "prepared in advance, not written by a coding agent during this run", and say in the README that an AI assistant built the project. The stored fields, the page label and the tests that match on "by hand" have to change together. Test: `test_honesty.py`.

### High

**H1. A patch can stop the controller through its database.** `evaluation/runtime.py:47-60`. The evaluator reads `items` and `orders` with `fetchall` and neither a limit nor a deadline. A patch that replaces `items` with an endless view kept a thread reading and memory growing until the process died. The wall clock does not help, because a thread cannot be cancelled. On Sprites the copy is read on the hub, so the hub dies. Fix: accept only rows of `sqlite_master` with type `table` for both names, stop after 1,000 rows, set a progress handler with a deadline. Test: `test_an_endless_view_cannot_exhaust_the_controller`.

**H2. The payment stand-in accepts a body of any size, before it checks the channel.** `evaluation/authoriser.py:200`. A 300 MB request with a made-up channel raised its memory from 47 to 950 MB. On Sprites it runs on the hub, which has 2 GB, and every sandbox may connect. Fix: refuse more than 4 KB by `content-length` and refuse bodies without one, before parsing. Also cap the charges in one channel. Test: `test_the_authoriser_refuses_a_large_body`.

**H3. Wrong fixes qualify.** `evaluation/invariants.py:102-160`, `contracts/models.py:399`. Each of these passed all 16 cases, one trial each: charging one cent, charging one unit for two, taking stock from every item, accepting negative quantities, naming another buyer in the answer. The README promises "one charge for each order" and a sceptic will ask about the amount first. Fix, in this order: keep `amount_cents` in `StoreCharge` and compare it with price times quantity. Compare `buyer_id` and `item_id` in answers. Send one quantity of 0, one of -1 and one unknown item before the workload, and expect 422, 422 and 404. Seed a second item with stock that must not change. The last one changes the fixture. Test: `test_a_wrong_fix_is_rejected`.

**H4. With one trial, the same patch is "clearly ahead" of itself.** `evaluation/decision.py:175-201`. Three identical patches, timed once each, had a sole leader in 6 of 12 rounds. Two identical patches differed "clearly" in 20 of 36 pairs. With three trials it was 0 of 12 and 1 of 36. `docs/RUNNING.md` recommends `--trials 1`. Fix: with fewer than three trials, treat the timed metric as a tie and say so. Test: `test_one_trial_never_names_a_faster_fix`.

**H5. Two sentences about the agents are not true in local mode.** `apps/web/src/components/home.tsx:86-87` "The agents never had the evaluator or its tests", `apps/web/src/lib/words.ts:56` "never shown to a coding agent", `stage/scenes.tsx:346`. In local mode the agent runs as the user, its folder is inside the checkout by default (`settings.py:43`), and the held-out file was readable from a patch. Fix: other words when `mode` is `local`, and a default data folder outside the repository for local mode with an agent.

**H6. The search is described as cleverer than it is.** `apps/web/src/components/home.tsx:187-190`, `stage/scenes.tsx:402-404`: "The evaluator went looking for a test that breaks it". The search never sees the patch. Without memories its first two cases are the same in every experiment, and the first is a crash, which the planned cases leave out. Fix: "Then come scenarios the plan left out, such as a crash", and one sentence that the method is fixed.

**H7. Anyone can keep the owner out.** `security/auth.py:28-40`, `api/app.py:154`. Ten wrong passphrases lock sign-in for five minutes for everybody, and ten more every five minutes keep it locked. Fix: check the passphrase first and let a right one through, delay wrong ones, and require generated passphrases. Until then run the public page on a hub without a passphrase, as `docs/RUNNING.md` describes. Test: `test_a_stranger_cannot_lock_the_owner_out`.

**H8. The redactor misses common secrets.** `security/redact.py:5-14`. Not hidden: `"Authorization": "Bearer ..."` inside JSON, a bare bearer token, Google keys (Gemini is a supported agent), `x-goog-api-key`, AWS and Slack keys, `password=...`, a token in an address fragment. Fix: add the shapes, and allow quotes between a header's name and its value. Test: `test_redaction.py`.

### Medium

**M1. `kill -9` leaves the shop running in local mode.** `evaluation/runtime.py:180-240`, `docs/RUNNING.md:160`. After a kill during an evaluation and a restart, 2 to 4 shop processes and their `forkcast-run-*` folders were still there. The document says that the next start cleans up. Sandboxes, slots, events and evidence were fine. Fix: write the process group to the experiment's folder and end it at start, or start the shop so that it dies with its parent.

**M2. A shop process can outlive its trial.** `evaluation/runtime.py:232`. Only the process group is killed. A process that starts its own session stays, and can slow down or watch later trials. `lifecycle/local.py` has a sweep by marker that the runtime could use. On Sprites it ends with the sandbox, but not between trials. Test: `test_nothing_of_the_shop_outlives_its_trial`.

**M3. The payment stand-in is slower than its plan.** `evaluation/authoriser.py:295`. With 20 ms configured, a call on a reused connection takes 64 ms and on a new one 34 ms. The listening socket is made without a protocol number, so asyncio does not switch off Nagle's algorithm on it. Every timing contains this, and a patch that opens new connections looks faster. Fix: build the socket with `socket.IPPROTO_TCP`. I measured 23 ms after that. It changes the evaluator's version, so do it before the real run.

**M4. The protected client can be replaced.** `evaluation/patches.py:20`. `app/authoriser_client/__init__.py` is accepted, and Python prefers the package to the module. The ledger still catches wrong charges. Fix: refuse any path whose first part below `app/` starts with `authoriser_client`. Test: `test_the_protected_client_cannot_be_shadowed`.

**M5. An open event stream survives signing out.** `api/app.py:265`. Fix: check the session in the loop. Test: `test_an_open_event_stream_ends_with_the_session`.

**M6. `import-demo` believes the file.** `compose/public.py:69`. I edited the rehearsal's report to say `sprites`, `coding_agent` and `claude-code`. It was imported without a warning. Only the owner can do this. Fix: print "the origin was not checked", and show the hash of the report on the page.

**M7. An answer that is not JSON gets past the Sprites client's error handling.** `lifecycle/client.py:96`, `:114`. A 200 with an HTML page raises `JSONDecodeError`, not a `LifecycleError`, so there is no retry and the experiment ends with "internal error". Nothing wrong is deleted. Fix: turn `ValueError`, `KeyError` and `TypeError` into `StreamInterrupted` at the edge of the client.

### Low

- **L1.** `/%00` and an address of 5,000 characters answer 500. `api/app.py:298`. Test exists.
- **L2.** A 500 has no security headers. `api/app.py:89`. Test exists.
- **L3.** `Last-Event-ID: ²` answers 500, and a number of 30 digits breaks the stream. `api/app.py:263`. Only the owner can send it.
- **L4.** A hunk length of 5,000 digits raises `ValueError`, which is recorded as an infrastructure problem and not as a refused patch. `evaluation/patches.py:23`. Test exists.
- **L5.** A shop that prints "address already in use" and exits is mostly recorded as an infrastructure problem. `evaluation/runtime.py:210`. It never qualifies, but it can turn "no winner" into "inconclusive".
- **L6.** The public report hides six top folders only, not `/workspace`, `/mnt` or `/data`. `artifacts/demo.py:30`. Test exists.
- **L7.** The page's rehearsal label looks at patches and agents, the server's also at the planner. A rehearsal that stops before the first patch has no label on the page. `apps/web/src/lib/provenance.ts:5`.
- **L8.** The cached clean database in local mode is checked once and then trusted, although the shop can reach it. `evaluation/runtime.py:151`.
- **L9.** `ruff format --check .` wants to change `docs/agents/orchestration.md`.
- **L10.** The default of 900 s and 3 sandboxes does not fit the Free plan. `docs/SPRITES_RUNBOOK.md` says so, the form does not.

## What held

- Every private route refuses a visitor, and header, cookie, sign-out and path rules hold.
- A report full of markup ran nothing in Chromium on nine pages and in the replay.
- About fifty hostile diffs: the ones that leave the folder or hide something are refused.
- Lies are caught: a tidied database, a false 201 for the losers, voided charges, a changed health answer.
- Five right fixes of different kinds passed 48 of 48 trials each.
- Twenty approvals, starts and cancels at once gave one of each. A limit of 60 s ended the run after 61 s.
- `kill -9` at five moments: no lost sandbox, no lost slot, no gap in the events, evidence kept.

## Clean checkout

`git clone` of the branch, then the commands of `README.md` and `docs/RUNNING.md`. Four shared cores, Node 22.24, uv 0.11.32.

| Command | Result |
| --- | --- |
| `uv sync` | ok |
| `npm ci && npm run build` in `apps/web` | **fails**, C1 |
| `python -m forkcast doctor --mode rehearsal` | ok, returns 0 |
| `ruff check .` and `mypy` | clean, 88 files |
| `ruff format --check .` | one Markdown file, L9 |
| `npm run lint` | clean |
| `npm run typecheck` | **fails**, C1 |
| `npm test` | 122 passed |
| `pytest -q tests/unit` | 493 passed, 83 s |
| `pytest -q tests/integration` | 59 passed, 246 s |
| `npm audit`, `pip-audit` for both lock files | nothing known |
| `run --mode rehearsal --candidates 3` without a terminal | shows the plan, returns 3 |
| the same with `--approve` and a wrong hash | refused, nothing ran |
| the same with the right hash | recommended hold-then-confirm, 162 results, 240 events, 188 s |
| `export-demo` without and with `--allow-rehearsal`, without and with `--yes` | refused, described, written |
| `replay ID`, then the printed command with one trial | same verdict for each patch |
| `scripts/dev.sh rehearsal --trials 1`, after fixing C1 in the copy | sign in, project, issue, plan, approve, start and finish work in a browser |

The whole suite on this branch, `tests/security` included: 606 passed, 30 expected failures, 6 live tests left out, 339 s. `npx playwright test` and the live tests were not run.

Where a newcomer gets stuck: at C1, on the second command. After that, nowhere. The README could say that `pytest` takes about six minutes, and `docs/RUNNING.md:160` is wrong (M1).

## Acceptance

Only what the reviewer ran counts.

| Item | Result | Evidence |
| --- | --- | --- |
| A1 fixture and defect | PASS, local | clean clone, `flash-sale` failed 3 of 3 with final stock -19, the shop's README explains it |
| A2 GitHub connector | BLOCKED | no Sprite, no GitHub. The page says that the issue came from a file |
| A3 approval, repeats, sign-in | PASS, local | 20 parallel approvals and starts, wrong digest refused, 18 private routes answer 401 |
| A4 checkpoint and forks | BLOCKED | local folders: template digest unchanged, one fork for each. Not Sprites |
| A5 patches from a model | BLOCKED | no model. The rehearsal's patches were prepared in advance, see C2 |
| A6 independent evaluation | PASS, local | a fresh copy for each patch, digests equal, database reset for each trial |
| A7 checks, no winner by speed, no winner at all | PASS, local, with H3 | five wrong fixes qualify, four lies do not. An experiment with three failing patches ended as `no_winner` |
| A8 counterexample | PASS, local, with H6 | `probe-d0e92d3f` broke take-stock-then-pay after all planned cases, marked as exploratory. Fresh confirmation ran for the finalist |
| A9 evidence and replay | PASS, local | results, manifest, patches, logs, decision, `replay` reproduced the verdicts |
| A10 cancel, limits, restart, clean-up | PASS for sandboxes, **FAIL** for processes | M1, M2 |
| A11 public demo | PASS, local | read-only, no spending route. Not on a public host. H7 and H8 open |
| A12 Box, Pinecone, Deepgram, WorkOS | BLOCKED | nothing connected. WorkOS SKIP, not built |
| A13 builds, tests, clean setup, secrets | **FAIL** | C1. Tests, lint, types of the backend, lock files and secret scan pass |
| A14 public repository and demo | BLOCKED | the owner has to approve and publish |

## What a sceptical judge will attack

1. **"You planted the bug and wrote the tests and the hidden tests."** True. Say it first. The answer is the order of events, the hash in the plan, and five right fixes that passed.
2. **"The crash is always found."** True, H6.
3. **"Your winner charges one cent."** True until H3 is fixed.
4. **"The timing is noise."** Small differences are. Three trials and the overlap rule are sound for this machine, one trial is not. The large difference is real.
5. **"The hidden tests are on GitHub."** True. The agents' Sprites have no way to GitHub, a model with its own web search might.
6. **"Patches written by hand?"** C2.

## For the lead

Fix M3 and H3 before the real run, because both change the evaluator's version and the numbers. After any fix, remove the `xfail` mark of its test. `docs/LIMITATIONS.md` lists the wrong fixes that pass: shorten that table when H3 is fixed.
