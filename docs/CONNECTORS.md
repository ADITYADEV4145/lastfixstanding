# Connectors

Written December 30, 2026 from public documentation. Compared with Fly.io's pages again on December 31. GitHub and OpenRouter, with `v1/chat/completions` and tool calls, have answered through the gateway since. **Box, Pinecone, Gemini and Claude have not been tried.** What could not be confirmed is under [Unconfirmed](#unconfirmed).

A connector keeps a provider's key at Fly.io. The Sprite calls an internal address and Fly.io adds the key, so Last Fix Standing never has one, asks for one or stores one. If a page or a person asks you to paste a key into Last Fix Standing, something is wrong.

The checks below run on the hub. From your own computer, put `uv run python infrastructure/sprites_admin.py on-hub` in front and leave out `python -m lastfix.`, for example `on-hub connectors.smoke github --issue 1`.

## The rule for every connector

In the Fly.io dashboard, open the organization, then **Connectors**, then **Add connection**. After connecting, open the connector and set **Access Configuration**:

1. Turn off **Allow all sprites**.
2. Fill in **Name Prefix** as the table says, and save.
3. Check that **Authorized Sprites** lists only what you expect.

| Connector | Name prefix |
| --- | --- |
| GitHub, Box, Pinecone, Deepgram | `lastfix-hub` |
| Model, with the built-in agent | `lastfix-hub` |
| Model, with Claude Code, Codex or Gemini CLI | `lfx-cand-` |

A prefix also matches longer names, so do not name anything else `lastfix-hub...`.

**A connector takes one prefix.** With the built-in agent that is enough, because the hub asks the model for everybody and the candidates are closed. The other programs run inside a candidate, so their connector admits `lfx-cand-` and the hub cannot plan through it. Two ways lead out:

- `LASTFIX_PLANNER_PLACE=sandbox`, the default: each plan is made in a Sprite of its own named `lfx-cand-plan-...`. It exists before any template, reaches the model's gateway and nothing else, gets the prompt and no file of the repository, and is deleted whatever happens. One that could not be deleted is removed before the next plan.
- `LASTFIX_PLANNER_PLACE=hub`: a second connection to the same provider with the prefix `lastfix-hub`. Fly.io's pages speak of several accounts of one provider, but nobody here has tried it.

Do not solve it with **Allow all sprites**. That would let the evaluation Sprites, which run patched code, spend model credit.

## GitHub

1. Add GitHub and approve it on GitHub's page. Access follows your own GitHub permissions, and Fly.io's connector cannot be limited to one repository ([forum](https://community.fly.io/t/29492)). Our code reads only `LASTFIX_GITHUB_REPO`.
2. Set the prefix to `lastfix-hub`.
3. On the controller set `LASTFIX_GITHUB_REPO=owner/name`.
4. Check: `python -m lastfix.connectors.smoke github --issue 1 --commit FULL_SHA`. It only reads. Expect three lines about the repository, issue and commit, and three receipts with status 200.

The class has no way to write. The connector itself may allow writing, so the prefix still matters. GitHub makes no charge for this.

## Box

1. In Box, make a folder used for nothing else. Put the requirements file directly in it.
2. Add Box in Fly.io and approve it. Box asks for read and write to **everything your Box account can reach**, not one folder. A separate free Box account with only this folder is the safest choice.
3. Set the prefix to `lastfix-hub`.
4. Set `LASTFIX_BOX_FOLDER_ID` and `LASTFIX_BOX_REQUIREMENTS_FILE_ID`. Both are the numbers in the item's Box address. The root folder is refused.
5. Check reading: `python -m lastfix.connectors.smoke box`, on the hub. Then writing: add `--yes`. That makes one new folder with one small file and reads it back.
6. Review the requirements: `python -m lastfix.connectors.review show`, then `approve --digest DIGEST --by YOUR_NAME`.

Until step 6, plans are made without the file and the interface says so. If the file changes later, planning stops until it is reviewed again.

The file is Markdown with one tagged entry in each line, or JSON. Everything else in it is ignored.

```
- [sales_within_stock] We must never sell more units than we have.
- [scenario buyers=20 initial_stock=1] The Friday flash sale has twenty buyers.
```

```json
{"requirements": [
  {"invariant": "sales_within_stock", "text": "We must never sell more units than we have."},
  {"scenario": {"buyers": 20, "initial_stock": 1}, "text": "The Friday flash sale."}
]}
```

A tag is one of the invariants in `docs/CONTRACTS.md`, or `scenario` with names from `ScenarioParams`. The planner gets a sentence written by Last Fix Standing plus a short quote. Entries that read like instructions are dropped and listed, but that filter is a word list and can be fooled, which is why you review the result. A scenario entry informs the plan. It does not add a test case by itself.

An export makes a new folder and never replaces anything. It holds the manifest, decision, results, counterexamples, replay notes and patches, plus `export.json` with their hashes. Agent logs stay out. A patch that seems to hold a secret or an address is left out and listed. Fly.io's connector cannot delete Box files, so remove old exports in Box yourself.

Fly.io allows 50 MiB for an upload and 64 MiB for a download. The Box connection expires after 60 days without use. After about an hour without use the sign-in is renewed, and users saw calls fail with 500 `oauth_unreachable` for 55 to 80 seconds then. Fly.io released a fix on December 30 ([forum](https://community.fly.io/t/29466)). Such a call, an upload too, is repeated for up to 90 seconds. Other 500 answers are repeated three times, for reads only. If it lasts, connect Box again. One entrant had to delete the connection and make a new one.

## Pinecone

1. In Pinecone, make a project for this and an API key limited to it. Enter the key in Fly.io's dashboard, nowhere else.
2. Set the prefix to `lastfix-hub`.
3. Set `LASTFIX_PINECONE_INDEX`, for example `lastfix-failures`.
4. The gateway serves an index at `indexes/NAME`, which is the default. `LASTFIX_PINECONE_INDEX_PATH` changes it.
5. Make the index: `python -m lastfix.connectors.smoke pinecone --create-index --yes`. An index made in Pinecone's own console is probably of the newer document kind, which does not take vectors and is refused.
6. After a first experiment found a real failure, check storing and finding: `python -m lastfix.connectors.smoke pinecone --database PATH/lastfix.db --yes`. It refuses to run without a verified failure, because it does not invent one.

The defaults are the hosted model `llama-text-embed-v2` with 1024 dimensions and cosine. Changing the model or dimension needs a new index. Pinecone has a free Starter plan. The model costs $0.16 for a million tokens beyond what a plan includes, and one failure is a few hundred tokens.

**Hosted embedding may be refused.** Fly.io's page says that the connector runs hosted inference. An entrant [got a 403](https://community.fly.io/t/29450) for it on December 28. If the check in step 6 stops with "does not allow this kind of request", embedding is closed: leave Pinecone out of the demo, because our code makes no vectors of its own.

Every failure is also kept locally. If Pinecone does not answer within 15 seconds or has no match, local matching answers and its results say `structured`, not `semantic`.

## Deepgram, optional

Off unless `LASTFIX_DEEPGRAM=on`. It takes one PCM WAV clip of at most a minute and 8 MB. **Saving the key and each connection test in Fly.io's dashboard transcribes an 18-second sample that Deepgram bills.** So does each transcription. There is no screen for it. A transcript is only text and still needs an ordinary plan and approval.

## Model

One command chooses everything: `sprites_admin.py setup --model NAME`. The names are the files in `infrastructure/models/`, and each file is the complete set of variables with its limits explained.

| Name | Program | Connector | Prefix |
| --- | --- | --- | --- |
| `openrouter-free` | built in | OpenRouter, own free key | `lastfix-hub` |
| `gemini-free` | built in | Gemini, own free key | `lastfix-hub` |
| `claude` | built in | Anthropic key, or Claude with linked billing | `lastfix-hub` |
| `claude-code` | Claude Code | the same | `lfx-cand-` |
| `codex-plan` | Codex | Codex, signed in with ChatGPT | `lfx-cand-` |

`LASTFIX_MODEL_KIND=openai` works with the built-in agent and with Codex too, and has no ready file.

### Which one to take

Read on December 30, 2026. Some pages were stored copies from November and December.

| | Cost | Documented limits | For one run | Risk of a stop halfway |
| --- | --- | --- | --- | --- |
| Claude Haiku 5.5, built-in agent | [$0.10 and $0.50](https://platform.claude.com/docs/en/about-claude/pricing) for a million tokens read and written. Estimated 5 to 10 cents a run, at most the 50 cents of its plan | [4,000 requests a minute](https://platform.claude.com/docs/en/api/rate-limits) on the Start tier. New organizations may start lower | at most 54 requests | low |
| OpenRouter, a `:free` model | nothing | [20 a minute, 50 a day](https://openrouter.ai/docs/api_reference/limits.md), 1,000 a day once 10 credits were ever bought | at most 34 requests, so one full run a day | middle. Free providers are often busy, and a free model can disappear |
| Gemini 3.5 Flash-Lite, free key | nothing, and [Google uses the prompts](https://ai.google.dev/gemini-api/docs/pricing) to improve its products | Google [publishes no numbers](https://ai.google.dev/gemini-api/docs/rate-limits.md.txt) and shows them in AI Studio. [Others report](https://www.scriptbyai.com/gemini-api-free-tier-limits/) 10 to 15 a minute and 500 a day | at most 44 | middle. A small model, so the patches may be weaker |
| Gemini 3.8 Flash, free key | the same | reported 5 a minute and 20 a day | needs `LASTFIX_LOOP_REQUESTS=7` and leaves no second run | high |
| Codex on ChatGPT Plus | the plan | [an estimated 15 to 180 messages in five hours](https://learn.chatgpt.com/docs/pricing.md), by model, and weekly limits | not countable from here | middle. No page confirms the connector's route |
| Claude Code with Console credit | Sonnet 5.6, [$2 and $10](https://platform.claude.com/docs/en/about-claude/pricing). Estimated $1 to $3 | as above | its own choice, up to 60 turns a fix | low |

**Recommendation.** Use the built-in agent. With a few dollars of prepaid Claude credit, take `claude`: nothing about it is likely to stop a run. If it has to be free, take `openrouter-free` and keep `gemini-free` ready, since a change is one command.

How many requests a fix needs is an estimate. The shop has five Python files, about 9,000 characters, and all of them are in the first question, so an answer that writes the files, one repair and a closing word are three to eight requests. The limit is 15 to 25, by choice. In our scripted test two were enough, which only shows the machinery.

### What keeps a free model free

- With `LASTFIX_MODEL_METERED=false`, a model that is not in `LASTFIX_FREE_MODELS` is refused at start, the planner's too. So is a missing name.
- For OpenRouter, a name without `:free` is refused, and each request forbids every provider with a price above zero. If an answer still reports a cost, everything stops.
- Claude Code gets the same name for its small background tasks, which otherwise go to a Claude model.
- For Gemini nothing on our side can tell a free project from one with billing. Use a project without a billing account.
- A key with a spending limit of zero at the provider is one more lock.

### OpenRouter and the other programs

| Program | With OpenRouter |
| --- | --- |
| Claude Code | possible through its Anthropic address, `LASTFIX_MODEL_KIND=openrouter`. OpenRouter [guarantees it for Anthropic's own models only](https://openrouter.ai/docs/cookbook/coding-agents/claude-code-integration.md) |
| Codex | possible as a [provider of its own](https://openrouter.ai/docs/cookbook/coding-agents/codex-cli.md). With models that are not OpenAI's it warns about missing details |
| Gemini CLI | not possible |

Both make requests nobody here can count, so they do not fit into 50 a day. Fly.io's pages do not say whether its OpenRouter connector passes on the two routes they need.

### Check it

`on-hub connectors.smoke model` lists models and uses no tokens. `on-hub doctor --live --yes` asks the model one question and wants a tool call back, because the built-in agent works with nothing else.

## WorkOS

Not built. It is a sign-in service that would be added to the API directly, not a connector. The owner token protects the controller.

## Confirmed

| Fact | Source |
| --- | --- |
| `sprite-env connectors find NAME` prints JSON with `match` (`connected`, `restricted`, `available`, `none`), `connector.gateway_base_url`, `connector.usage_snippet`, `connector.manage_url`, `connector.request_scopes_url` and `next_step`. Add no Authorization header | [Connectors on Sprites 2](https://docs.fly.io/sprites/sprites-2/connectors.md) |
| `GET http://sprite.internal/v1/gateway/list` answers with `connections`, `restricted` and `available` | same |
| Addresses look like `http://sprite.internal/v1/gateway/PROVIDER/CONNECTION/PATH`. The older public address gives 404 on Sprites 2 | [Connectors](https://docs.fly.io/sprites/concepts/connectors.md), [Troubleshooting](https://docs.fly.io/sprites/sprites-2/troubleshooting.md) |
| The policy has one `name_prefix`, `sprite_labels` that must all match, `allow_all` and path lists. No policy admits nobody. 403 says "denies all sprites by default" or "endpoint not allowed", 401 means the caller is not a Sprite | [Connectors](https://docs.fly.io/sprites/concepts/connectors.md), [List connectors](https://docs.fly.io/sprites/api/connectors/list-connectors.md) |
| GitHub paths follow the base directly, as in `$gateway/repos/OWNER/REPO/issues` | [Connectors on Sprites 2](https://docs.fly.io/sprites/sprites-2/connectors.md) |
| A pull request read as an issue has `pull_request`. A moved issue gives 301, a deleted one 410. API version `2026-03-10` | [GitHub issues](https://docs.github.com/en/rest/issues/issues) |
| Box: 50 MiB up, 64 MiB down, no deletion or sharing, access to the whole account, 60 days until an unused connection expires | [Ecosystem](https://fly.io/sprites/ecosystem.md) |
| Box routes: `2.0/...`, and `upload/files/content` for uploads. A user found this in Fly.io's forum and it worked. Staff answered in the thread. The product pages do not state it | [Forum](https://community.fly.io/t/sprites-box-connector-enable-file-upload-and-version-endpoints/29168) |
| Box: the `attributes` part comes before `file`. A download answers 302 to another host, or 202 with `Retry-After` | [Upload](https://developer.box.com/reference/post-files-content), [Download](https://developer.box.com/reference/get-files-id-content) |
| Pinecone: `indexes/NAME/query` and `indexes/NAME/vectors/upsert`, with `X-Pinecone-Api-Version: 2026-10` passed on. Without the header it is `2025-10` | [Ecosystem](https://fly.io/sprites/ecosystem.md) |
| Gemini has a connector for a key from AI Studio. It passes on generation, streaming, token counting and the list of models | [Ecosystem](https://fly.io/sprites/ecosystem.md) |
| Pinecone: the connector works on an index by name and can embed with hosted models | [Changelog](https://fly.io/changelog/another-batch-of-sprites-connectors.md) |
| Pinecone: `indexes` and `rerank` are served at the connector's root, and creating an index works now. Deleting one does not. From a user's posts and staff answers | [Forum](https://community.fly.io/t/pinecone-connector-allow-creating-indexes/29170) |
| Pinecone API `2026-10`: describe, `POST /embed`, `POST /vectors/upsert`, `POST /query`, and the body for a dense vector index | [Describe](https://docs.pinecone.io/reference/api/2026-10/control-plane/describe_index.md), [Embed](https://docs.pinecone.io/reference/api/2026-10/inference/generate-vectors.md), [Upsert](https://docs.pinecone.io/reference/api/2026-10/data-plane/upsert.md), [Query](https://docs.pinecone.io/reference/api/2026-10/data-plane/query.md), [Create](https://docs.pinecone.io/guides/legacy/vectors-api/create-a-vector-index) |
| Deepgram: `POST /v1/listen`, 32 MB, 120 s, billed connection tests | [Ecosystem](https://fly.io/sprites/ecosystem.md), [Deepgram](https://developers.deepgram.com/docs/pre-recorded-audio) |
| Claude: base address without `/v1`, any placeholder key, `POST /v1/messages` and `GET /v1/models` | [Linked billing](https://docs.fly.io/sprites/concepts/claude-linked-billing.md) |
| OpenAI: base address with `/v1`. Codex 0.151 ignores `OPENAI_BASE_URL` and needs its own provider block | [Fly.io's docs change 245](https://github.com/superfly/sprites-docs/pull/245) |

## Unconfirmed

| Question | What the code does |
| --- | --- |
| Whether hosted embedding is allowed, and whether `embed` is at the root like `rerank` | Default `embed`, `LASTFIX_PINECONE_EMBED_PATH` |
| Whether the Box gateway follows Box's download redirect | A redirect that reaches Last Fix Standing is refused, and the check fails visibly |
| Whether Box serves its other routes under `2.0` for every account type | `LASTFIX_BOX_API_PATH`, `LASTFIX_BOX_UPLOAD_PATH` |
| Where `access_reason` stands, and what the program's exit code is when nothing is connected | Reads the reason in both places, trusts the exit code only for `connected` |
| Whether the provider part of the address is exactly `github`, `box`, `pinecone`, `deepgram` | It has to contain that word, or the lookup is refused |
| Base address and route for Codex on a ChatGPT plan and for Gemini CLI | Used as given, `confirmed` is false on the endpoint, and there is no free test for the first |
| Whether the Gemini connector passes on `v1beta/openai/chat/completions`. Its page lists generation, not this OpenAI-style route | Uses it. Step 3 of `doctor --live --yes` answers. A 403 or 404 there means it is closed, and no setting helps, because the built-in agent does not speak Gemini's own format. Use OpenRouter or Claude then |
| Whether one provider can be connected twice, with two prefixes. The lookup's page mentions several matching accounts | Not needed with the built-in agent |
| Whether a Sprite with deny-all network rules still reaches the gateway | See the same line in `docs/SPRITES_RUNBOOK.md` |
| Free limits of Pinecone's Starter plan | Look at Pinecone's pricing page before heavy use |

Several repositories on GitHub, among them public entries that use a Gemini connector, could not be read, because the reading service had reached its limit for that site.
