# Running Forkcast

All commands start in the root of a git checkout. Forkcast tests a commit, so a folder without git does not work.

## Before you start

| Need | For |
| --- | --- |
| Git and [uv](https://docs.astral.sh/uv/) | everything. uv installs Python 3.12 if it is missing |
| Node 22.12 or newer | building the pages |
| access to PyPI | the first run installs the shop's locked packages |
| Linux | the only system this was tested on. macOS may work, Windows will not |

```
uv sync
(cd apps/web && npm ci && npm run build)
uv run python -m forkcast doctor --mode rehearsal
```

`doctor` prints `ok`, `missing` or `not tested` for each thing a mode needs. It contacts nothing, so it never says that a service works. It returns 1 when something needed is missing.

## Commands

| Command | What it does |
| --- | --- |
| `serve` | the API and the pages on `127.0.0.1:8080` |
| `doctor` | lists what the mode needs |
| `hash-passphrase` | makes a strong passphrase and shows it once with its hash. `--stdin` hashes one you type |
| `run` | one experiment in the terminal |
| `export-demo ID --yes` | publishes the sanitised report of a finished experiment |
| `import-demo FILE` | shows a report that was exported on another machine |
| `replay ID` | copies the patches out and prints the command that measures them again |

All of them are used as `uv run python -m forkcast COMMAND` and take `--mode`, except `hash-passphrase`. Settings are environment variables, listed in `.env.example`. To keep them in a file:

```
cp .env.example .env
uv run --env-file .env python -m forkcast serve
```

A wrong setting stops the program with the name of the variable. The value is not printed. Each mode has its own folder below the data folder, for example `~/.local/share/forkcast/rehearsal`, so rehearsals never mix with real runs. `FORKCAST_DATA_DIR` moves it. Keep it outside this checkout, because in local mode an agent works in a folder below it.

## Rehearsal

A complete experiment that asks no model and needs no cloud. The fixes were prepared in advance, not written by a coding agent during this run, and everything else is real. `rehearsal/README.md` says what is a stand-in.

### In the browser

```
uv run python -m forkcast hash-passphrase
export FORKCAST_OWNER_PASSPHRASE_SHA256=...
uv run python -m forkcast serve --mode rehearsal
```

`scripts/dev.sh` does these steps and the web build for you, with a new passphrase each time.

1. Open `http://127.0.0.1:8080/workspace` and sign in with the passphrase.
2. Add a project. Any owner and name will do, for example `local` and `forkcast`. The commit has to exist in this checkout, so use the output of `git rev-parse HEAD`.
3. Import issue 1. It is the synthetic one from `rehearsal/issue.md`, and there is no other.
4. Make a plan, read it and approve it. The default is two fixes. With three you also see the one that fails with two processes.
5. Start it. On a four-core machine two fixes with three trials each took two and a half minutes, and three fixes three.

Options for `serve` and `run`: `--no-winner` uses three fixes that all fail. `--trials 1` is a quick look at what passes and what breaks. Below three trials Forkcast says nothing about which fix is faster.

### In the terminal

```
uv run python -m forkcast run --mode rehearsal --candidates 3
```

It prints the plan with its hash and asks for a yes. Without a terminal it stops there and prints the option that approves exactly this plan:

```
uv run python -m forkcast run --mode rehearsal --approve HASH
```

A hash that belongs to no waiting plan starts nothing. Ctrl-C stops the run and removes its sandboxes.

| Exit code | Meaning |
| --- | --- |
| 0 | finished, also when nobody won |
| 1 | the experiment failed |
| 2 | refused, for example a wrong setting or hash |
| 3 | the plan was shown and not approved |
| 130 | stopped |

## Local mode with a coding agent

**Local mode isolates nothing.** The coding agent runs as you, in a folder on your machine, and could read your files. Use it with an agent you already trust like this. It has not been tried with a real agent yet.

```
export FORKCAST_MODE=local
export FORKCAST_CODING_AGENT=claude-code
export FORKCAST_MODEL=the-model-you-want
export FORKCAST_AGENT_ENV=NAME_OF_THE_KEY_VARIABLE
export FORKCAST_PLANNING_USD=0.30
export FORKCAST_MAX_MODEL_USD=1
uv run python -m forkcast doctor
```

The built-in agent works here too, and its model never touches your files except through its own few tools. Load one of the files in `infrastructure/models/` and name the variable that holds the key in `FORKCAST_AGENT_ENV`. The tests it runs are still written by a model and run as you.

- The agent's program has to be installed. It starts with an empty home folder, so a saved sign-in is not found.
- `FORKCAST_AGENT_ENV` holds names, not values. Those variables are handed to the planner's and the agent's program, and to nothing else. Behind a proxy, add its variables here too.
- `FORKCAST_MAX_MODEL_USD` is the most that any plan may ask for. It is 0 until you set it, and a plan needs its own limit as well: `--model-usd` in the terminal, or the field on the page.
- With a flat-rate plan or a free model set `FORKCAST_MODEL_METERED=false` and list the model in `FORKCAST_FREE_MODELS`. Any other model is refused then.
- The planner uses the agent's program unless you set `FORKCAST_PLANNER`. One planning call may cost `FORKCAST_PLANNER_CALL_USD`, and three calls have to fit into the plan's share for planning.

## The hub on Fly.io

`docs/LIVE_RUN.md` has every step with its cost and what to do when it fails. It has not been done yet. In short:

```
export FLY_ORG=YOUR-ORG
uv run python infrastructure/sprites_admin.py setup --repo OWNER/NAME --model NAME --yes
uv run python infrastructure/sprites_admin.py on-hub doctor --live --yes
uv run python infrastructure/sprites_admin.py on-hub calibrate --yes
```

After that everything happens in the browser. A run on the hub takes two sandboxes and 2400 seconds unless the plan says otherwise.

| Command | What it does |
| --- | --- |
| `doctor --live` | on the hub: tries token and connectors, and stops before anything costs credit |
| `doctor --live --yes` | the same, then the model, a fork, the network rules, the authoriser, one case and its database. It stops at the first failure and says what to do |
| `python -m forkcast.compose.calibrate --yes` | measures the unchanged shop once and projects a full run. No model |

**Planning costs something before anyone approves anything.** It asks the model, and with a program such as Claude Code it also makes a Sprite. So it is off until the operator sets `FORKCAST_PLANNING_USD`, the most that one plan may cost. Use 0 for a free model. `doctor` shows it as `planning budget`. This is separate from `FORKCAST_MAX_MODEL_USD`, which is the ceiling for the whole experiment.

### A hub that only shows a recorded run

It needs no token, no passphrase and no model. Nobody can sign in, and visitors read one report.

```
uv run python -m forkcast export-demo EXPERIMENT_ID --yes        # where the experiment ran
uv run python -m forkcast import-demo demo.json                  # on the hub
uv run python -m forkcast serve --mode local --host 0.0.0.0
```

The exported file is `<mode>/public/demo.json` in the data folder. `import-demo` cannot check where a report came from. It says so, and the page shows it among the limits. Stop the server before exporting, because the database belongs to one process at a time. Without `--yes`, `export-demo` only says what it would publish. A rehearsal is refused unless you add `--allow-rehearsal`, and its page still says that the patches were prepared in advance.

## Measuring again

```
uv run python -m forkcast replay EXPERIMENT_ID --mode rehearsal
```

It writes the recorded patches to a folder and prints the command for the evaluator. That measures the same patches again on this machine. No model is asked.

## When something fails

| What you see | What to do |
| --- | --- |
| "These settings are not right" | fix the variables it names. An empty variable counts as not set |
| "Nobody can sign in" at start | set `FORKCAST_OWNER_PASSPHRASE_SHA256` |
| Sign-in works but the next page is signed out | the browser refused the secure cookie over plain http. Use the default host, or set `FORKCAST_SECURE_COOKIES=false` for a test on your own network |
| "The data folder cannot be used" | another Forkcast has the database open. Stop it first |
| Only the API answers | build the pages, or point `FORKCAST_WEB_DIR` to them |
| "address already in use" | choose another port with `--port` |
| "could not install the locked packages" | no way to PyPI. Behind a proxy, `HTTPS_PROXY` and `SSL_CERT_FILE` are passed on to the installer |
| "the commit is not a full SHA", or git cannot read it | the project's commit is not in this checkout. Fetch it or use another one |
| "the lockfile is not the one in the plan" | the project's commit has other shop packages than the current commit. Check that commit out |
| "The evaluator or setup changed since approval" | plan and approve again |
| "GitHub is not connected. The only issue here is number 1" | import issue 1 |
| The baseline is inconclusive, or many "infrastructure" results | the machine is overloaded. Close other work and run it again |
| "This may take N model requests, and M are left" | the limit for 24 hours is too low for this plan. Take one fix, wait, or lower `FORKCAST_LOOP_REQUESTS` |
| "AgentRun.adapter ... does not list" | the contract does not know the built-in agent yet, so its runs could not be saved |
| The run ended at its time limit | raise the seconds in the plan. `FORKCAST_MAX_RUN_SECONDS` is the ceiling |

Stopping the server with Ctrl-C or SIGTERM ends a running experiment, removes its sandboxes and records why. If the process is killed instead, the shops under test end by themselves, and the next start removes the sandboxes, ends what an agent may have left running, and closes the experiment as failed.
