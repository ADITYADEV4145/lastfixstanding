# Sprites runbook

Written December 30, 2026 from the official Fly.io documentation. **Nothing here has run against Fly.io yet.** What the documentation did not settle is listed under [Unconfirmed](#unconfirmed) and is a setting in the code, not an assumption hidden in it.

## Setup

`docs/LIVE_RUN.md` has the steps in order. This page explains what stands behind them.

`infrastructure/sprites_admin.py setup` does all of it: the hub, the code of the current commit, the web pages, the token, the passphrase's hash, the settings, both services, the spending limit and the grants. It prints its plan, acts only with `--yes`, and skips what is done when it runs again. It refuses to run while a sandbox exists, because it restarts the server.

- It needs `fly` 0.5.34 or later with `fly auth login`, or `SPRITES_TOKEN` and `FORKCAST_HUB_TOKEN` in the shell. The older `sprite` command does not work with Sprites 2.
- Without them set, it makes two tokens itself, and later commands make the first one again. They go from `fly` into memory and are never shown:

   ```
   fly tokens create sprites --org ORG --name forkcast-setup --expiry 2h
   fly tokens create sprites --org ORG --name forkcast-hub --name-prefix fcx- --max-sprites 120 --expiry 168h
   ```

- On the hub, the token and the settings are two files in `~/.config/forkcast` that only its user can read. They are written with the file call, because command arguments show up in the session list.
- The plan: free without a card gives $1 of credit for 7 days. Adding a card gives $5 of usage each month, and passing it moves the organization to Developer and bills the whole month at standard rates. That is the owner's decision, and nothing here needs a card.
- `sprites_admin.py on-hub COMMAND` runs `python -m forkcast COMMAND` there with those settings, for longer than the ten minutes of one API command, and shows its output. Ctrl-C tells it to stop and clean up.
- `infrastructure/smoke.py --yes` tests forks alone, with an organization token and without a hub. It is for the case that step 4 of `doctor --live` fails and it is not clear why.

### Staying awake

A Sprite sleeps 30 seconds after its last connection or command ends. A running service does not count. While an experiment runs, the hub therefore holds itself awake with `sprite-env keep-awake --for 10m`, renewed every four minutes, and lets go at the end. If that call fails, the log says so, and an open page does the same.

The controller calls `sprites_evaluator(lifecycle, repo)` and `sprites_templates(lifecycle, repo, model_hosts=[...])` from `forkcast.lifecycle`. They hold the ports, labels and rules described here. Await `close()` on the evaluator at shutdown, because its authoriser stays up for the controller's whole life.

The controller's own page stays private to the organization. Making it public (`fly sprites config update forkcast-hub --url-auth public`) publishes the demo and is a separate decision.

## Names

| Name | What |
| --- | --- |
| `forkcast-hub` | the controller |
| `fcx-tmpl-<experiment>` | the clean template |
| `fcx-ctrl-<experiment>-<n>` | a fork that measures the unchanged shop |
| `fcx-cand-<experiment>-<n>` | a fork in which the coding agent works |
| `fcx-eval-<experiment>-<n>` | a fork that measures one patch |
| `fcx-cand-plan-<random>` | a short-lived Sprite in which a program makes a plan |
| `fcx-...-doctor-...`, `fcx-...-calib-...` | the checks and the measurement of `doctor --live` and `calibrate` |

The role comes first so that a rule for a prefix can tell the roles apart. The controller's token covers `fcx-` and therefore not the controller. A name that does not fit its role and experiment is refused before anything is sent.

## Connectors

| Connection | Admit | Why |
| --- | --- | --- |
| Model, built-in agent | `forkcast-hub` only | the hub asks the model for everybody, and candidates are closed like all others |
| Model, Claude Code, Codex or Gemini CLI | `fcx-cand-` only | the program works in a candidate, and plans are made in one of their own |
| GitHub, Box, Pinecone | `forkcast-hub` only | no sandbox has any business there |

Never admit `fcx-` as a whole, and never a label: forks inherit their labels from the template, so all of them look alike. With `fcx-` a patched application in `fcx-eval-` could spend model credit.

There is a second lock for the programs that run in a candidate. Forks inherit the template's network rules, which allow the model's gateway then. The controller closes `fcx-ctrl-` and `fcx-eval-` forks completely right after they are made (`SpritesSettings.measuring_policy`), and a fork whose rules cannot be set is deleted.

`doctor --live` reads the rules of a closed fork back and tries a request from it.

## Capacity

The Free plan holds three Sprites, running or not. A fourth is refused with 402 `free_plan_limit`.

| Slot | Free plan |
| --- | --- |
| 1 | `forkcast-hub`, the controller |
| 2 | the experiment's template |
| 3 | one fork at a time: control, each candidate, each evaluation |

So `Budget.max_live_sandboxes` is 2 on the Free plan, and candidates run one after another. A planning Sprite needs one free place and is gone before the template is made. With 4, two candidates are written at the same time and all three timelines are measured at the same time. The template cannot be deleted early, because live forks pin its checkpoint. Side by side work needs a larger plan. The smoke test needs two free slots, and makes both forks at once only when there are three.

A deleted Sprite may hold its slot for a few seconds. `destroy` waits for up to 30 seconds for it to go.

Other limits that matter: 10 creates a minute, 30 forks or checkpoints a minute for each source, 32 commands at once and 10 minutes for each command. Forkcast allows 585 seconds for a command, which keeps time to stop it, so `per_worker_seconds` above 585 is refused in this mode.

## How long an experiment takes

**No experiment has run on Fly.io, so these are estimates.** They come from complete experiments in which the real engine, evaluator, authoriser and shop worked through the Sprites code against the mocked API: two candidates, three trials for each case, two lanes. Every API call was delayed by 0.3 s, a fork or create by 5 s, a delete by 3 s. All of it shared four cores of one machine.

| | 2 slots | 4 slots |
| --- | --- | --- |
| Forks after the template | 9, one at a time | 7 |
| of these for candidates, control, evaluation | 2, 3, 4 | 2, 2, 3 |
| Trials | 129 | 129 |
| Commands sent | about 1,170 | about 1,150 |
| Whole run in that mock, agents taking no time | 436 s | 222 s |
| of this, measuring | 381 s | 179 s |
| The same without any delay | 178 s | 137 s |

In that run one candidate was rejected before the held-out cases. When both reach them there are 144 trials and one or, with 2 slots, one more fork, about 45 s more on 2 slots.

What the mock leaves out:

- Installing on a fresh Sprite: the tools, Python 3.12 if missing, the packages. Allow 60 to 120 s more.
- The coding agents. One after another on 2 slots, side by side on 4, each up to `per_worker_seconds`.
- The real delays. On 2 slots each extra 0.1 s in a command costs about 50 s, on 4 slots 10 to 17 s.

So with 300 s for each agent:

| | 2 slots | 4 slots |
| --- | --- | --- |
| Agents take 2 minutes each, commands 0.3 s | about 13 min | about 7 min |
| Agents use all 5 minutes, both reach the held-out cases, commands 0.3 s | about 20 min | about 10 min |
| The same with commands of 1 s | about 26 min | about 13 min |

**The default of 900 s is too short for the Free plan.** When the time is up, the experiment ends as inconclusive, after the model money is spent. The approved plan holds the limit, so set it when planning. A higher limit costs nothing by itself.

| `Budget` | Free plan | 4 slots |
| --- | --- | --- |
| `max_live_sandboxes` | 2 | 4 |
| `max_concurrent_workers` | 1 | 2 |
| `max_candidates` | 2 | 2 |
| `per_worker_seconds` | 300 | 300 |
| `wall_clock_seconds` | 2400 | 1500 |

`on-hub calibrate --yes` replaces these estimates. It builds the template, runs every fixed case once on the unchanged shop, and prints the real times, the length of a full run and the time limit to use. Its receipt is in `var/receipts` on the hub.

If it has to be shorter, use more lanes (`sprites_evaluator(..., lanes=3)`, the Sprites have four CPUs) before fewer trials. With one trial there are 40 response times and no way to see an overlap.

## Cost of one experiment

Published rates: $0.0385 for a CPU-hour used, $0.021875 for a GB-hour used, storage far below both. This is arithmetic, not a measurement.

| | Sandbox time | CPU | Memory | Total |
| --- | --- | --- | --- | --- |
| Expected: template, control, 2 candidates, their evaluations, controller | 25 min, plus 20 min of controller | 0.3 h, $0.012 | 0.6 GB-h, $0.013 | about $0.03 |
| Every sandbox pinned at 4 CPUs and 4 GB for 40 min, controller at 2 and 2 | 40 min, plus 40 min | 4.0 h, $0.154 | 4.0 GB-h, $0.088 | about $0.24 |

$1 covers several full experiments even in the worst row. The model provider's charge is separate and will usually be larger. `fly sprites usage` shows the real figure.

## Who may do what

Labels carry the rights. A fork inherits its source's labels and network rules as they are at that moment, so the template never holds a label with rights over others. The code refuses to create or keep a sandbox that has `forkcast-controller`.

| From | May use | On | How |
| --- | --- | --- | --- |
| `forkcast-controller` | services `lastdrop`, `lastdrop-2`, `-3`, `-4`, ports 8000 to 8003 | `forkcast-sandbox` | grants `forkcast-app`, `forkcast-app-2`, `-3`, `-4` |
| `forkcast-sandbox` | service `authoriser`, port 9100 | `forkcast-controller` | grant `forkcast-authoriser` |
| the controller process | create, exec, checkpoint, fork, network rules, delete | names starting `fcx-` | the scoped token in a file only it reads |
| `forkcast-sandbox` | nothing else on the internal network, no internet except the hosts in the run policy | | no grant, deny-all rules |

Several trials of one timeline run side by side in its fork. Each such lane has its own service and port: `lastdrop` on 8000, `lastdrop-2` on 8001, up to `lastdrop-4`. The template is created with all four and setup grants all four. If a fork turns out not to inherit them, use `sprites_evaluator(..., lanes=1)`, which needs only the first.

The authoriser is one process and one port for every sandbox. The evaluator separates experiments by an unguessable channel in the address, and its admin port listens only on loopback.

**Why a token and not only grants.** Fly.io can grant `sprite.create`, `.exec`, `.fork`, `.checkpoint`, `.destroy`, `.start` and `.stop` by label, and `setup --lifecycle-grants` creates those. Two things stand in the way of using them alone: setting a network policy is not in that list, and the public pages do not say how code inside a Sprite makes the granted calls. The client is ready for it: `FORKCAST_SPRITES_BASE_URL` with no token sends no Authorization header. Try it after the smoke test passes. Until then the grants are not needed, so do not create them.

### Settings the controller reads

| Variable | Meaning |
| --- | --- |
| `FORKCAST_SPRITES_BASE_URL` | default `https://api.sprites.dev/v1` |
| `FORKCAST_SPRITES_TOKEN_FILE` or `FORKCAST_SPRITES_TOKEN` | the scoped token. The file is preferred |
| `FORKCAST_SPRITES_API_VERSION` | default `2026-12-01` |
| `FORKCAST_INTERNAL_HOSTS`, `FORKCAST_FORK_SERVICES` | two switches for open questions, see [Unconfirmed](#unconfirmed) |

Setup writes the first two. `.env.example` lists every variable.

## Risks that remain

- The token on the controller can delete or run commands in any Sprite named `fcx-*` until it expires. Whoever breaks into the controller has that. It cannot name the controller itself.
- Fly.io's connector rules by prefix, and the closed rules on measuring forks, are written from the documentation. Until both are seen to work, assume that a patched application can call the model.
- The network rules say where a sandbox connects, not what it sends. The model gateway sees whatever the agent sends it.
- Inside its own Sprite the agent has `sudo`. It can change everything there, which is why a candidate is never evaluated and only its patch leaves.
- A process that clears its environment and leaves its session escapes the marker sweep described below. Destroying the Sprite ends it.
- File contents travel in command arguments, which the Sprite's session list shows while they run. `put_file` is not for secrets. Setup stores the token with the file endpoint instead.
- Measured latency includes Fly.io's internal network. Compare candidates with each other, not with other machines.

## Stopping and cleaning up

Cancelling the task that awaits `exec` ends the command, in this order:

1. The exec session is found by the run's marker in its command line and gets SIGKILL.
2. A sweep, as root, kills every process whose environment holds the marker. Children inherit it, also after `setsid`.
3. If the sweep cannot confirm that nothing is left, the whole Sprite is stopped cold.

A timeout does the same. Coreutils `timeout` inside the Sprite acts first, and the API's own limit 10 seconds later is the backstop. A command whose answer was cut off is also killed, because its outcome is unknown.

Ownership is written to a ledger file before a create or fork is sent. `destroy` refuses anything that is not in it, has another id, has the controller's label or lies outside the experiment's name. After a crash, `list_owned` finds half-made Sprites again. `unrecorded` lists Sprites that have the experiment's name but no record, for a person to look at.

If the ledger is lost, `sprites_admin.py teardown --keep-hub` lists every sandbox with both our prefix and our label, and deletes them only with `--yes`.

## When something fails

Each message names what was being done, the Sprite, Fly.io's own code and the next step. The log of the hub is on its page in the dashboard, and in sprites mode it shows every sandbox that is made, forked and deleted.

| What you see | Meaning and what to do |
| --- | --- |
| `free_plan_limit`, `CapacityExceeded` | Three Sprites exist. Run `status`, then remove leftovers with `teardown --keep-hub` |
| `sprite_spend_limit_reached` | The month's cap is reached. The disk is kept. Raise the limit or wait |
| `unauthorized` | The token is missing, expired or revoked |
| `forbidden` on network policy | The token lacks the `update` action. Make a new one |
| `unsupported_on_sprites_2`, or odd missing routes | The version header is missing or the Sprite is from Sprites 1 |
| `service_unreachable`, "does not answer, check the service grant" | The application listens on loopback only, or the grant is missing. `fly sprites info` shows what a Sprite may reach |
| Package installation is refused | The build policy misses a host. `fly sprites network-policy show -s NAME` shows the rules. An HTTPS error can also be a tool that does not trust the Sprite's own certificate authority |
| `exec_stream_lost` | The output was lost, the command may have run. It is reported as interrupted and killed |
| Work stops after 30 idle seconds | A Sprite with network rules is stopped, not suspended. The runtime keeps an exec open for this reason |
| "another program holds port 8000" | Something else in the fork answers there. The trial counts as an infrastructure error, never as the application's |
| `checkpoint_pinned` | A fork of it still exists. Delete the fork first |

## What the documentation confirms

| Fact | Source |
| --- | --- |
| Base `https://api.sprites.dev/v1`, header `Sprites-Api-Version: 2026-12-01`, bearer token | [API overview](https://docs.fly.io/sprites/api/2026-12-01/index.md) |
| `POST /sprites` with `name`, `labels`, `services`, `config` (`max_cpus`, `max_ram_gb`), 201. 402, 409 and 429 for limits and names | [Create](https://docs.fly.io/sprites/api/2026-12-01/sprites/create-a-sprite.md) |
| `DELETE /sprites/{name}`, 204, finishes in the background | [Delete](https://docs.fly.io/sprites/api/2026-12-01/sprites/delete-a-sprite.md), [Troubleshooting](https://docs.fly.io/sprites/sprites-2/troubleshooting.md) |
| `GET /sprites` filters by name prefix only, not by label | [List](https://docs.fly.io/sprites/api/2026-12-01/sprites/list-sprites.md) |
| `POST .../exec` with `argv`, `dir`, `env`, `user`, `timeout_ms` to 600000. NDJSON ending in `exec` with `exit_status`, or `error` with `exec_timeout`. No stdin | [Run a command](https://docs.fly.io/sprites/api/2026-12-01/exec/run-a-command.md) |
| `output_encoding: base64`, `stream: false`, 10 MiB of output at most, one `exec` line with base64 `stdout` | [OpenAPI](https://api.sprites.dev/openapi.json?version=2026-12-01), [Getting started](https://docs.fly.io/sprites/sprites-2/getting-started) |
| 128 arguments of 8192 bytes at most. No read endpoint. Files written by the API belong to root | [SDKs](https://docs.fly.io/sprites/sprites-2/sdks.md) |
| `PUT .../fs/write?path=&mode=`, 16 MiB, marked deprecated | [Write a file](https://docs.fly.io/sprites/api/2026-12-01/filesystem/write-a-file.md) |
| `GET .../exec` lists running commands, including `POST /exec` ones, and `POST .../exec/{id}/kill` signals any of them | [List](https://docs.fly.io/sprites/api/2026-12-01/exec/list-exec-sessions.md), [Signal](https://docs.fly.io/sprites/api/2026-12-01/exec/signal-an-exec-session.md) |
| `POST .../checkpoint` takes an own `id` and ends with an `info` line `ID: ...`. `GET .../checkpoints` lists them | [Create](https://docs.fly.io/sprites/api/2026-12-01/checkpoints/create-a-checkpoint.md), [List](https://docs.fly.io/sprites/api/2026-12-01/checkpoints/list-checkpoints.md) |
| `POST .../fork` with `id`, `new_sprite_name`, `ephemeral_disk`. Ends in `fork` or `error`, both inside a 200. Labels, config and network policy are inherited | [Fork](https://docs.fly.io/sprites/api/2026-12-01/checkpoints/fork-a-sprite-from-a-checkpoint.md) |
| `POST .../policy/network` with `rules`. The first rules cold-restart the Sprite, later sets apply in place. `*` with `deny` blocks everything. A Sprite cannot change its own | [Replace](https://docs.fly.io/sprites/api/2026-12-01/network-policy/replace-the-network-policy.md), [Egress policies](https://docs.fly.io/sprites/sprites-2/egress-policies.md) |
| `PUT .../services/{service}` with `endpoint`, `process` or both. A service without a process is allowed | [Services](https://docs.fly.io/sprites/api/2026-12-01/services/create-or-replace-a-service.md) |
| `POST /service-grants` with `service_name`, `source`, `target`. `DELETE /service-grants/{service}/{id}`. HTTP services answer at `http://SERVICE--SPRITE.sprite.internal/` | [Create a grant](https://docs.fly.io/sprites/api/2026-12-01/service-grants/create-a-service-grant.md), [Internal network](https://docs.fly.io/sprites/sprites-2/internal-network.md) |
| Token flags `--name-prefix`, `--max-sprites`, `--expiry`. Network policy needs the `update` action. Restricted tokens cannot change labels | [CLI](https://docs.fly.io/flyctl/cmd/fly_tokens_create_sprites), [Scoped tokens](https://docs.fly.io/sprites/sprites-2/scoped-tokens.md), [Update](https://docs.fly.io/sprites/api/2026-12-01/sprites/update-a-sprite.md) |
| Creating a Sprite from inside one without a grant gives 403 | [Troubleshooting](https://docs.fly.io/sprites/sprites-2/troubleshooting.md) |

## Unconfirmed

`doctor --live --yes` settles most of these and prints the answers under the names in the first column. Put them here with the date.

| Question | What the code does | Settled by |
| --- | --- | --- |
| token with a name prefix: does it work for exec, fork and rules? One page says that tokens limited to certain Sprites cannot control Sprites 2, another describes them as working | Recommends one | step 4. If refused, give setup a short-lived organization token as `FORKCAST_HUB_TOKEN` and record the wider risk |
| package registries during the build: do the presets cover PyPI and uv's Python downloads? | `BUILD_POLICY` | step 4 |
| own checkpoint id: does it come back in the `ID:` line? | Reads the line, then checks the list | step 4 |
| working folder field: the schema says `dir`, the prose `cwd` | Sends `dir` | step 4 |
| silent commands: does the answer to `POST /exec` survive minutes of silence? | One long read | step 4, only with a program in the candidate. The built-in agent has no long commands |
| network rules on a fork: do new ones apply in place? | Assumes so | step 5 |
| closed rules and Fly.io's own network: does deny-all also block `*.sprite.internal`? | Assumes not. `FORKCAST_INTERNAL_HOSTS` opens hosts for templates and measuring forks | step 6 |
| services on a fork: does it keep the four of its template? | Assumes so. `FORKCAST_FORK_SERVICES=true` makes them again on each fork | step 7 |
| service endpoint: does it reach the application? | Listens on `0.0.0.0` | step 7 |
| model connector from a candidate: is the lookup possible under closed rules, and is the gateway at `sprite.internal`? | Allows that host only | step 3, with a program in the candidate |
| Python, `venv`, Git and the coding programs in the image | `python` and `app_python` are parameters of the builder | step 4, `tools` in the receipt |
| Whether a killed command leaves children | Never relies on it, see above | `infrastructure/smoke.py`, `nothing_left_running` |
| Whether work started by `on-hub` outlives the command that started it | Says so if its log is missing | step 1, because it is started that way |
| Whether `keep-awake` works from the server's process | Logs a warning if not | the first experiment |
| Whether a changed service restarts its process | Ends the process itself, and `restart: always` starts it | setup, which waits for an answer |
| The address and sign-in for granted lifecycle calls from inside a Sprite, and what the target of a `sprite.create` grant means | Uses the public API with a scoped token. `--lifecycle-grants` is off | not needed. `ssh docs@sprites.dev`, topic "Service grants" |

The reference pages for `fly sprites grants create` and `fly sprites network-policy` could not be read, so the scripts use the HTTP API for both.
