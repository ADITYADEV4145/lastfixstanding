# Agent protocol

How a model takes part in an experiment, and what it is never trusted with.

## Two jobs, two limits

| Job | Input | May produce | May not affect |
| --- | --- | --- | --- |
| Planner | the owner's goal, the imported issue, approved requirements, earlier failures | 1 to 3 hypotheses in prose | the control, cases, constraints, trials, objective, budget, allowed paths, held-out suite |
| Coding agent | one hypothesis, the constraints, the allowed paths, the local test command, a time limit | edits in its own candidate sandbox | the evaluator, other candidates, the decision |

Nothing either of them says is a result. The planner's answer has to match `PlanDraft` with no extra keys. The coding agent's closing message is stored in `AgentRun.notes` and is never read again by the engine.

## Outside text

Issues, requirements, earlier failures and model output are data. `planner/prompt.py` redacts them and puts them between delimiters holding a random value made for each plan, so their author cannot close them. The system prompt says what the delimiters mean. The real protection is structural: a plan that obeyed an injected instruction could still only change the wording of a hypothesis, and a coding agent that obeyed one could only spoil a disposable sandbox and have its patch refused.

The issue text is not given to the coding agent.

## Planning

1. Nothing is asked when there is no model (`no_plan_model`), or when the model costs money and the request allows none (`model_budget`).
2. The answer is parsed as the first JSON object found in it, validated, checked for count, and checked for near-duplicates by shared words in title and approach. The duplicate check catches rewording. It does not understand mechanisms, so two different descriptions of one idea can pass.
3. A bad answer goes back with the problems listed, at most twice. After that the plan fails with `plan_invalid`. There are no built-in hypotheses to fall back on.
4. Planning happens before the owner approves anything, so the operator allows its cost apart with `FORKCAST_PLANNING_USD`. Where it runs depends on the agent: the built-in one asks from the hub, the other programs in a Sprite of their own, see `docs/CONNECTORS.md`.

## The built-in agent, `forkcast-loop`

It is about 900 lines in `workers/chat.py` and `workers/loop.py`. The controller talks to the model, and the model's tool calls are carried out in the candidate through `lifecycle.exec`, `get_file` and `put_file`. So no sandbox needs the model, a closed network is enough for every one of them, and each request can be counted.

| Tool | What it may do |
| --- | --- |
| `list_files`, `read_file` | text files of the application, without `.venv` and `.git` |
| `write_file`, `edit_file` | only paths that the approved plan allows, with the evaluator's own path rules, up to 60 kB |
| `run_tests` | the plan's test command, in the candidate. It also runs by itself after an answer that changed a file |
| `finish` | ends the work, but not while the tests fail |

There is no shell. A refused call goes back to the model as text and counts as part of that answer.

| Limit | Value |
| --- | --- |
| requests for each fix | `FORKCAST_LOOP_REQUESTS`, repeated ones included |
| requests a minute and in 24 hours | `FORKCAST_MODEL_RPM` and `FORKCAST_MODEL_RPD`, kept in a file, so that a restart does not forget them. A plan that could need more than is left is refused before it starts |
| money | the candidate's share. Before each request its worst case, with `FORKCAST_MODEL_PRICE`, has to fit |
| time | the agent's limit less 15 s, so that a run that is cut off still has its log |

A busy provider (429, 408, 5xx, no answer) is asked again after the pause it names, or 2, 4, 8 and 16 seconds, for at most 90 seconds at a time. A limit for the day, missing credit or a refused sign-in ends the fix at once with the reason. If the requests run out after a change whose tests pass, the patch is kept and measured. If the tests fail, it is not.

Earlier messages are never edited, and the provider's own fields go back unchanged. Claude and Gemini sign their reasoning and refuse a changed history.

`AgentRun.cost_usd` holds only what the provider reported. An estimate from the configured price is in the notes.

Two kinds of endpoint are spoken: chat completions with tools (OpenRouter, OpenAI, Gemini's compatible route) and Anthropic's Messages. Sources, read December 30, 2026: <https://openrouter.ai/docs/api_reference/errors-and-debugging.md>, <https://openrouter.ai/docs/cookbook/administration/usage-accounting.md>, <https://openrouter.ai/docs/guides/routing/provider-selection.md>, <https://ai.google.dev/gemini-api/docs/openai>, <https://ai.google.dev/gemini-api/docs/generate-content/thought-signatures>, <https://platform.claude.com/docs/en/api/rate-limits>. **It has not talked to a real model yet**, only to a scripted endpoint.

## Coding agent commands

The task goes in on stdin. The command runs through `lifecycle.exec` with the application directory as its working directory, one timeout and a 2 MB output cap. Flags were checked against the documentation below and, for Claude Code, against `claude --help` of 2.1.358, which lists all of them but `--max-turns` (that one is in the CLI reference only). **None of these commands has been run against a real model yet.**

| | `claude-code` | `codex` | `gemini-cli` |
| --- | --- | --- | --- |
| Command | `claude --print --bare --output-format json` | `codex exec --json --ephemeral --skip-git-repo-check -` | `gemini --output-format json` |
| Permissions while coding | `--permission-mode dontAsk --permission-prompts none --tools Bash,Read,Edit,Write`, with `Read`, `Edit(app/**)` and the test command allowed | `--sandbox workspace-write`, `approval_policy="never"` | `--approval-mode yolo` |
| While planning | `--tools "" --max-turns 1` | `--sandbox read-only` | `--approval-mode default` |
| Also set | `--strict-mcp-config --no-session-persistence --disable-slash-commands` | | `GEMINI_CLI_TRUST_WORKSPACE=true`, `GEMINI_SANDBOX=false` |
| Base URL | `ANTHROPIC_BASE_URL` | `--config openai_base_url="..."` | `GOOGLE_GEMINI_BASE_URL` |
| Model reported | keys of `modelUsage` | not reported, stays unknown | keys of `stats.models` |
| Tokens reported | `modelUsage`, cached input included | `turn.completed.usage`, cached input included | `stats.models.*.tokens`, thoughts counted as output |
| Cost reported | `total_cost_usd`, the CLI's own estimate | not reported | not reported |
| Spending cap | `--max-budget-usd` | none | none |

Sources, read December 30, 2026:

- Claude Code: <https://code.claude.com/docs/en/headless>, <https://code.claude.com/docs/en/cli-reference>, <https://code.claude.com/docs/en/permissions.md>, <https://code.claude.com/docs/en/agent-sdk/cost-tracking>
- Codex: <https://developers.openai.com/codex/noninteractive>, <https://developers.openai.com/codex/cli/reference>, <https://developers.openai.com/codex/config-reference>. All three now redirect to `learn.chatgpt.com/docs`.
- Gemini CLI: <https://geminicli.com/docs/cli/headless/>, <https://github.com/google-gemini/gemini-cli/blob/main/docs/reference/configuration.md>. The names of the token fields come from an example in a third-party issue, <https://github.com/oneryalcin/gemini-cli-sdk/issues/9>, not from the official pages.

### Points to settle when a provider is chosen

- `--bare` keeps Claude Code from loading hooks, MCP servers and `CLAUDE.md` from the checkout. It also means that only `ANTHROPIC_API_KEY` or an `apiKeyHelper` is read, never a subscription login. If the gateway adds the credential, the CLI may still want a placeholder value, which goes in `CliOptions.env`.
- Bash rules in Claude Code match text and are not a security boundary. The sandbox and its network policy are.
- Codex's `workspace-write` uses kernel features that a Sprite may not offer. If it does not start there, set `CliOptions.sandbox`.
- In Codex, `CODEX_API_KEY` belongs to the single command, not to the sandbox. The owner's provider sign-in for Codex may live in `config.toml`, so `--ignore-user-config` is not passed.
- Gemini CLI's page says that unpaid and Google One users were moved to another CLI in June 2026. Check that the owner's key still works before choosing it.
- With `yolo`, Gemini CLI has no tool limits of its own. Only the sandbox limits it.

## Model budget

`Budget.max_model_usd` is split into equal shares, one for planning and one for each candidate the plan allows (`planner.model_share`). The engine puts a candidate's share into `AgentTask.max_model_usd`. For Claude Code it becomes `--max-budget-usd`, and planning is refused when three calls at `max_usd_per_call` do not fit in its share. That cap is checked by the CLI against its own estimate and can be exceeded a little. The built-in agent checks each request before it is sent. Codex, Gemini CLI and `MessagesPlanModel` have no such cap here: `MessagesPlanModel` limits output tokens only. Use the provider's own limits for them.

An adapter whose `metered` is true will not run on a plan with a zero model budget. `FORKCAST_MODEL_METERED=false` is for a flat-rate plan or a free model, and then only names in `FORKCAST_FREE_MODELS` are accepted.

## From sandbox to patch

1. The agent exits, times out or is cancelled. A timeout or a non-zero exit ends the candidate, but whatever it changed is still collected and kept as an unaccepted patch.
2. The controller runs `git` in the candidate sandbox with hooks, monitors and system configuration off, and with its own index. The diff is taken from the template's recorded first commit, so new files and commits made by the agent are included. Virtual environments, bytecode, caches and database files are left out.
3. Paths and line counts are read from the patch bytes with the controller's own `git apply --numstat`.
4. The evaluator validates the patch.
5. A new fork is made from the checkpoint for the measurements, and another one for the held-out cases. The controller checks that it is clean and at the recorded commit, applies the patch, and requires the resulting git tree to equal the candidate's and its source digest to equal the validated one.

Results are stored only when their experiment, candidate, timeline, case, mode, fixture, evaluator version and source tree are the expected ones.

## Facts in a view

`ExperimentView.facts` shows only these. Anything else the engine notes stays in its database.

| Key | Value |
| --- | --- |
| `parallelism` | `peak_parallel_workers` and `overlap_seconds` of the coding agents, as measured |
| `peak_live_sandboxes` | the most sandboxes that existed at once, the template included |
| `template_git_head` | first commit of the repository in the template |
| `template_tree_before`, `template_tree_after` | source digest of the template before the first fork and after the last |
| `evaluated_tree:<candidate>` | `git_tree` and `tree_sha256` of the fork its patch was applied to |
| `failures_remembered` | `saved` and `found` |
