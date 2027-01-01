# The live day

One page, from an empty Fly.io account to a finished experiment on real Sprites. **Steps 1 to 6 have run on Fly.io, on January 1, 2027. Box and Pinecone have not.** Times are estimates. Costs of Fly.io are upper bounds from its published rates.

Submissions close on January 1, 2027 before midnight Pacific time, which is Saturday, January 2, 13:30 in India. Start at least four hours before.

Marks: **C** needs a computer with a terminal, **P** works on a phone, **A** the agent can do it once it may reach `api.sprites.dev`. Without that access the owner runs the **A** steps on the same computer. No output holds a token.

## Before you start

| Who | What | Time |
| --- | --- | --- |
| P | Choose the model, [below](#which-model) | 2 min |
| P | Have the GitHub repository with one issue that describes the overselling | 5 min |
| C | `git`, [uv](https://docs.astral.sh/uv/) and Node 22.12 or newer, and this repository | 10 min |
| C | `curl -L https://fly.io/install.sh \| sh`, then `fly auth login` | 3 min |

## The steps

### 1. Set up the hub (C, 10 min, a few cents)

```
export FLY_ORG=YOUR-ORG
uv sync
uv run python infrastructure/sprites_admin.py setup --repo OWNER/NAME --model openrouter-free
```

The hub gets a token for names that begin with `lfx-` only. The [runbook](SPRITES_RUNBOOK.md#setup) says what it may do.

`fly orgs list` shows the name. Set it again in every new terminal, because all later commands use it.

It prints eight steps and changes nothing. Read them, then run it again with `--yes`. It makes its own two short-lived tokens through `fly`, and asks for a passphrase twice. You need that passphrase on your phone later, so save it in your password manager.

Expect `Done. The hub serves commit ...` and an address. Keep the address.

| If you see | Do this |
| --- | --- |
| `These settings are not right` | Fix the names it lists. They come from `infrastructure/models/` |
| `free_plan_limit` | Three Sprites exist. Delete one in the dashboard |
| 401 from `fly tokens create` although you are signed in | Check that the computer's clock is right |
| a step `ended with exit code` | Run the same command again. It goes on from there |
| `not set` at the spending limit | Dashboard, `lastfix-hub`, Spend limit, 1 dollar |

To change the model later, run the same command with another `--model`.

### 2. Connect GitHub and the model (P, 5 min, free)

In the Fly.io dashboard: the organization, **Sprites**, **Connectors**, **Add connector**. For each one, open it afterwards, turn off **Allow all sprites**, fill in **Name Prefix** and press **Save**.

| Connector | Name prefix |
| --- | --- |
| GitHub | `lastfix-hub` |
| the model, with `openrouter-free`, `gemini-free` or `claude` | `lastfix-hub` |
| the model, with `claude-code` or `codex-plan` | `lfx-cand-` |

A provider's key goes into Fly.io's form only. Box and Pinecone can wait until step 7.

### 3. Look without spending (A or C, 1 min, free)

```
uv run python infrastructure/sprites_admin.py on-hub doctor --live
```

Expect `[1/8] Token` and `[2/8] Connectors` to say ok, then a line that asks for `--yes`. After a failure it names the cause and, under `Do this`, the fix. Fix it and run it again.

### 4. Try every part once (A or C, 4 to 6 min, a few cents and one model request)

```
uv run python infrastructure/sprites_admin.py on-hub doctor --live --yes
```

It asks the model once, builds the shop, forks it, checks that a closed sandbox cannot reach the internet, lets it call back to the hub, runs one case and reads the shop's database. Then it deletes what it made.

Expect eight times ok and `Settled for the table`. Copy those answers into `docs/SPRITES_RUNBOOK.md`.

| It stops at | Most likely |
| --- | --- |
| 3 Model | Prefix, credit or the model's name. Free models disappear, so try the next name of the list |
| 4 Create | Free places: the Free plan allows three Sprites, the hub included |
| 6 Authoriser | It prints a value for `LASTFIX_INTERNAL_HOSTS`. Put it in a file and run setup with `--settings FILE --yes` |
| 7 One case | Set `LASTFIX_FORK_SERVICES=true` in the same way |

### 5. Measure the unchanged shop (A or C, 5 to 10 min, a few cents, no model)

```
uv run python infrastructure/sprites_admin.py on-hub calibrate --yes
```

Expect a time for each part and, under `projected`, how long a full run takes and the time limit to put in the plan. The unchanged shop is supposed to fail cases. That is the bug.

### 6. The experiment (P, 15 to 30 min, at most $0.25 of Fly.io credit and the model)

1. Open the address from step 1 in the browser where you are signed in to Fly.io. A page that says 401 means that you are not.
2. Go to the workspace and sign in with the passphrase.
3. Add the project: owner, name and the full commit that setup printed.
4. Import the issue and make a plan with two fixes, two sandboxes and the time limit from step 5. For a free model, give each agent 580 seconds, because free models answer slowly. For `claude`, allow 0.50 dollars for models.
5. Read the plan and approve it. Start it.
6. Leave the page open if you can. It keeps the hub awake if the hub's own way does not work.

Expect the baseline to fail, two patches and a decision. "Nobody won" is a real result as well.

| If it goes wrong | Do this |
| --- | --- |
| `Making a plan asks a model before you approve` | `LASTFIX_PLANNING_USD` is missing. All the ready model blocks set it |
| `This may take 34 model requests, and 20 are left` | Wait, plan one fix, or change the model |
| A fix failed with `rate limit` | The other one goes on. Run again with one fix, or change the model |
| It ended at its time limit | Use a higher limit. Up to 3600 is allowed |
| Anything about Sprites | The message names the Sprite and the next step. `sprites_admin.py status` shows what exists |

### 7. Box and Pinecone (P, then A or C, 20 min)

Only after step 6. `docs/CONNECTORS.md` has the clicks. Put the settings in a file, run setup with `--settings FILE --yes`, then for example `on-hub connectors.smoke box`. Run the experiment once more, so that they take part in it.

To judge finished patches again, for example after a change of the judge, without a model:

```
uv run python infrastructure/sprites_admin.py on-hub rejudge docs/runs/2027-01-01/atomic.patch docs/runs/2027-01-01/two-phase.patch --yes
```

### 8. Show it (A or C, 2 min, then the owner)

```
uv run python infrastructure/sprites_admin.py publish EXPERIMENT_ID        # then with --yes
```

It exports the sanitised report. The page is still private. Judges cannot open it then, only admins of your organization can. Opening it to everyone is the owner's decision: `fly sprites config update lastfix-hub --url-auth public`.

Before the judging on January 4 to 7, look at Billing in the dashboard for the day the free credit ends, and at [what else can take the page down](SPRITES_RUNBOOK.md#the-days-of-the-judging).

### 9. Clean up (A or C, 1 min)

`uv run python infrastructure/sprites_admin.py teardown --keep-hub` lists leftovers, `--yes` deletes them. The hub stays for the judges. After the judging, leave out `--keep-hub` and revoke both tokens in the dashboard.

## Which model

All of these use the built-in agent, so no sandbox ever reaches the model. The numbers and their sources are in [CONNECTORS.md](CONNECTORS.md#which-one-to-take).

| `--model` | Take it when | You need |
| --- | --- | --- |
| `claude` | a few cents are fine. The least likely to stop halfway | a Claude Console account with prepaid credit |
| `openrouter-free` | it has to cost nothing | a free OpenRouter account and key. One full run fits into a day |
| `gemini-free` | the one above is busy | a free key from Google AI Studio, in a project without billing |

## If Fly.io cannot be used at all

Local mode runs the real model, the real shop and the real evaluator on the owner's computer. It isolates nothing, and its results say `local`. They must not be shown as Fly.io results, and an entry has to run on Sprites. It is still worth doing to see the model work.

```
export MODEL_KEY=...                 # typed into this terminal only
set -a; . infrastructure/models/openrouter-free.env; set +a
export LASTFIX_AGENT_ENV=MODEL_KEY
scripts/dev.sh local
```

The second fallback is a recorded run: `import-demo` shows a report that was exported elsewhere, see `docs/RUNNING.md`.
