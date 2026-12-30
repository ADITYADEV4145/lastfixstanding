# Handoff: hardening after the review

```text
status: DONE for local mode. Everything that needs Fly.io, a connector or a model is still BLOCKED.
branch: agent/harden
interface versions: contracts 1.1.0, evaluator lastdrop-1.1.0+269bdf385229, fixture lastdrop-v2
live vs mock vs skipped: local processes and real HTTP, the Sprites code against its double. No
        Fly.io host, no connector, no model.
next gate: merge, then docs/LIVE_RUN.md
```

The review is in `qa.md`. This page says what became of each finding.

## Findings

| Finding | State | Evidence |
| --- | --- | --- |
| C1 page build | fixed on the page's side, not in this branch | see the lead's merge |
| C2 who wrote the patches | fixed in backend and documents. The page's own words are the interface's | `test_honesty.py` |
| H1 hostile database | fixed for the local and the Sprites reader, which share `evaluation/store.py` | `test_hostile_database.py`, 11 forms |
| H2 flood of the payment stand-in | fixed | `test_authoriser_flood.py` |
| H3 wrong fixes pass | fixed, 5 of the review and 7 more | `test_a_wrong_fix_is_rejected` |
| H4 speed with one trial | fixed, nothing is said below three | `test_eval_decision.py`, `test_one_trial_never_names_a_faster_fix` |
| H5 agents and the hidden cases in local mode | data folder outside the checkout, documents corrected. The page's own words are the interface's | `settings.py`, `doctor` warns when the folder is inside |
| H6 description of the search | fixed in backend and documents. The page's own words are the interface's | |
| H7, H8, M5, L1, L2, L3 | fixed by the lead before this branch | `test_http_boundary.py`, `test_redaction.py` |
| M1 processes after `kill -9` | fixed | `test_leftovers.py`, with a real `kill -9` |
| M2 process that outlives its trial | fixed, on Sprites with the same program against the double | `test_nothing_of_the_shop_outlives_its_trial`, `test_what_left_the_shops_environment_ends_with_it` |
| M3 slow payment stand-in | fixed, 22 to 23 ms for 20 on new and reused connections | `docs/EXPERIMENT_PROTOCOL.md` |
| M4 shadowed client | fixed, the name is reserved | `test_hostile_patches.py` |
| M6 imported report | says that the origin was not checked, and adds that to the limits of the decision, which the page shows | `test_compose_serve.py` |
| M7 answer that is not JSON | fixed, asked again where that is safe | `test_an_answer_of_another_shape_is_a_lifecycle_error` |
| L4 absurd hunk length | fixed | `test_hostile_patches.py` |
| L5 "address already in use" in the log | fixed in both runtimes, the words count only while somebody holds the port | `test_words_about_a_taken_port_do_not_make_it_infrastructure` |
| L6 private folders in a report | fixed for the usual ones | `test_redaction.py` |
| L7 label of an unfinished rehearsal | **open**, `apps/web/src/lib/provenance.ts` | on the release checklist |
| L8 seeded database that the shop can reach | fixed, it is kept in memory | `test_a_shop_cannot_change_the_database_of_the_next_trial` |
| L9 formatting | clean | `ruff format --check .` |
| L10 defaults that do not fit the Free plan | **open**, the defaults are in the contract | said in `LIVE_RUN.md` and on the release checklist |

## How it works now

- **`evaluation/keeper.py`** starts the shop and stays its parent. Linux hands orphans to it, so a process that changes its session and empties its environment still ends with the trial. It watches its standard input and ends everything when the controller is gone. The same text runs in a Sprite.
- **`leftovers.py`** writes a note with the marker, the controller's number and its start time beside each running program: shops, commands in local sandboxes and the planner's program. The next start ends what belongs to a controller that no longer exists. It never looks for a name or a pattern.
- **The hub's server** is ended by its number and a mark in its environment. `pkill` is gone.
- **Names inside `demo/lastdrop/app`.** `authoriser_client*` is refused. Anything else is allowed, also `json.py` or `httpx/`, because Python only finds it as `app.json`. Nothing beside `app/` can be added, so no real module can be shadowed. A patch can still replace the client while it runs, which only the ledger answers.
- **Fairness.** Every check is stated in the shop's README. Both kinds of agent are now shown that file, the built-in one was not before. The shop's own tests cover the amount, the second item and invalid input.

## Results

| Command | Result |
| --- | --- |
| `ruff check .`, `ruff format --check .`, `mypy`, `mypy infrastructure/*.py` | clean |
| the full suite in four parts side by side | 902 passed, none skipped, no `xfail` left, 264 s |
| five reference fixes, final evaluator, three trials | table in `docs/EXPERIMENT_PROTOCOL.md`, every fix qualifies or fails as before |
| the reviewer's conditional update, three trials | 48 of 48, p95 186 ms |
| rehearsal `mixed`, three fixes, three trials | recommended hold-then-confirm, 183 s, before the change 188 s and more |
| rehearsal `--no-winner`, three fixes, three trials | `no_winner`, 157 s |
| fresh clone, `uv sync`, `doctor`, `run --mode rehearsal` answered with yes | recommended hold-then-confirm, 143 s, data outside the checkout |
| `scripts/secret_scan.sh` | clean, after allowing one made-up token in `test_redaction.py` by its exact text |

The machine has four shared cores, and another agent's browser tests ran during part of this.

The page build was not run here. It needs the interface's branch (C1).

## Still open, and why

- Sprites, connectors and coding agents have not run. That needs the owner's accounts.
- A shop in local mode can kill its keeper, and a flood still costs processor time. Only a sandbox helps.
- The keeper on Sprites needs `python3` there, as the evaluator already did, and was only tried against the double.
- A patch that recognises the evaluator passes. No test from outside can rule it out.
- A crash after the capture needs `ScenarioParams.crash_point`, see `core.md`.

## Contract changes wanted

1. `docs/CONTRACTS.md`: "the stock of every other item must not move" should read "may change only by what was bought of it", because a follow-up buys two of the second item. "One item, one in stock" and the two mentions of a single item should name the second one.
2. `DemoReport.imported: bool`, so that the page can say it at the top and the decision's own limits stay as they were recorded.
3. `Budget` defaults of 2 sandboxes, 1 worker and 2400 seconds (L10).

## If the product gets another name

`uv run python scripts/rename_product.py OLD NEW --dry-run` lists the places, and without `--dry-run` it changes them. It was tested and not run here. It touches the name only where it stands alone as a word, in every tracked text file except the specification, this page, itself and its test.

**Display text, changed by the script**

| Where | What |
| --- | --- |
| `README.md`, `rehearsal/README.md`, `docs/*.md` | headings and sentences |
| `apps/web/src/app/layout.tsx`, `components/{header,home,evidence,owner-gate,states,workspace}.tsx`, `components/stage/run-stage.tsx`, `api/client.ts` | page titles, the header and messages. Look again after the redesign |
| `apps/web/brand/card.html` | the text of the social card |
| `backend/forkcast/api/app.py`, `schemas/openapi.json` | title of the API |
| `backend/forkcast/{connectors,orchestrator,lifecycle}` | messages, comments, and the author of the first commit in a sandbox |
| `infrastructure/sprites_admin.py`, `scripts/backup.sh` | what they print |
| tests that look for these texts | the same words |

**By hand afterwards:** render `apps/web/public/social-card.png` again with `apps/web/brand/render.mjs`, rebuild the pages, the names of the repository, the folder and the post, `docs/FORKCAST_SPEC.md` if it is published, and pictures or recordings that show the old name.

**Identifiers that can stay**, because nobody but the operator sees them

- the package and command `forkcast`, `python -m forkcast`, classes such as `ForkcastEngine` and `ForkcastEvent`, the project name in `pyproject.toml`
- variables that start with `FORKCAST_`
- sandbox names `fcx-...` and `forkcast-hub`, the labels `forkcast-controller` and `forkcast-sandbox`, grants that start with `forkcast-`. Connector policies depend on the first two
- the built-in agent's name `forkcast-loop`. It is stored and **shown on the page** beside a patch, so give it a display name there
- the header `x-forkcast-request`, the cookie `forkcast_session`, the event name `forkcast`
- the folders `~/.local/share/forkcast`, `~/.config/forkcast` and temporary ones that start with `forkcast-`
- the evaluator's name `lastdrop-...` and the shop `LastDrop` do not contain the product's name
