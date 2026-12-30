# Connectors

Written December 30, 2026 from public documentation. **None of this has run against a real connector.** What could not be confirmed is under [Unconfirmed](#unconfirmed).

A connector keeps a provider's key at Fly.io. The Sprite calls an internal address and Fly.io adds the key, so Forkcast never has one, asks for one or stores one. If a page or a person asks you to paste a key into Forkcast, something is wrong.

## The rule for every connector

In the Fly.io dashboard, open the organization, then **Connectors**, then **Add connection**. After connecting, open the connector and set **Access Configuration**:

1. Turn off **Allow all sprites**.
2. Fill in **Name Prefix** as the table says, and save.
3. Check that **Authorized Sprites** lists only what you expect.

| Connector | Name prefix |
| --- | --- |
| GitHub, Box, Pinecone, Deepgram | `forkcast-hub` |
| Model provider | `fcx-cand-`, see below |

A prefix also matches longer names, so do not name anything else `forkcast-hub...`.

**A connector takes one prefix.** The policy has one `name_prefix`, and labels narrow it further instead of adding to it. So one model connector cannot admit both `forkcast-hub` and `fcx-cand-`, as our contract assumes. The coding agents need it, so give it `fcx-cand-`. Planning from the controller then needs one of these:

- a second connection to the same provider with the prefix `forkcast-hub`, if the dashboard offers one (not confirmed),
- planning inside a Sprite whose name starts with `fcx-cand-`.

Do not solve it with **Allow all sprites**. That would let the evaluation Sprites, which run patched code, spend model credit.

## GitHub

1. Add GitHub and approve it on GitHub's page. Access follows your own GitHub permissions, so grant only the Forkcast repository if GitHub offers that choice.
2. Set the prefix to `forkcast-hub`.
3. On the controller set `FORKCAST_GITHUB_REPO=owner/name`.
4. Check: `python -m forkcast.connectors.smoke github --issue 1 --commit FULL_SHA`. It only reads. Expect three lines about the repository, issue and commit, and three receipts with status 200.

The class has no way to write. The connector itself may allow writing, so the prefix still matters. GitHub makes no charge for this.

## Box

1. In Box, make a folder used for nothing else. Put the requirements file directly in it.
2. Add Box in Fly.io and approve it. Box asks for read and write to **everything your Box account can reach**, not one folder. A separate free Box account with only this folder is the safest choice.
3. Set the prefix to `forkcast-hub`.
4. Set `FORKCAST_BOX_FOLDER_ID` and `FORKCAST_BOX_REQUIREMENTS_FILE_ID`. Both are the numbers in the item's Box address. The root folder is refused.
5. Check reading: `python -m forkcast.connectors.smoke box`. Then writing: add `--yes`. That makes one new folder with one small file and reads it back.
6. Review the requirements: `python -m forkcast.connectors.review show`, then `approve --digest DIGEST --by YOUR_NAME`.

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

A tag is one of the invariants in `docs/CONTRACTS.md`, or `scenario` with names from `ScenarioParams`. The planner gets a sentence written by Forkcast plus a short quote. Entries that read like instructions are dropped and listed, but that filter is a word list and can be fooled, which is why you review the result. A scenario entry informs the plan. It does not add a test case by itself.

An export makes a new folder and never replaces anything. It holds the manifest, decision, results, counterexamples, replay notes and patches, plus `export.json` with their hashes. Agent logs stay out. A patch that seems to hold a secret or an address is left out and listed. Fly.io's connector cannot delete Box files, so remove old exports in Box yourself.

Fly.io allows 50 MiB for an upload and 64 MiB for a download. The Box connection expires after 60 days without use. A user reported on December 30 that the Box gateway sometimes answers HTTP 500 for minutes. Reads are repeated three times, uploads are not.

## Pinecone

1. In Pinecone, make a project for this and an API key limited to it. Enter the key in Fly.io's dashboard, nowhere else.
2. Set the prefix to `forkcast-hub`.
3. Set `FORKCAST_PINECONE_INDEX`, for example `forkcast-failures`.
4. Run `python -m forkcast.connectors.smoke pinecone` on the controller and read the usage line it prints. It should show where the gateway serves an index. Put that route, with `{index}` in place of the name, in `FORKCAST_PINECONE_INDEX_PATH`. Forkcast does not guess it.
5. Make the index: `python -m forkcast.connectors.smoke pinecone --create-index --yes`. An index made in Pinecone's own console is probably of the newer document kind, which does not take vectors and is refused.
6. After a first experiment found a real failure, check storing and finding: `python -m forkcast.connectors.smoke pinecone --database PATH/forkcast.db --yes`. It refuses to run without a verified failure, because it does not invent one.

The defaults are the hosted model `llama-text-embed-v2` with 1024 dimensions and cosine. Changing the model or dimension needs a new index. Pinecone has a free Starter plan. The model costs $0.16 for a million tokens beyond what a plan includes, and one failure is a few hundred tokens.

Every failure is also kept locally. If Pinecone does not answer within 15 seconds or has no match, local matching answers and its results say `structured`, not `semantic`.

## Deepgram, optional

Off unless `FORKCAST_DEEPGRAM=on`. It takes one PCM WAV clip of at most a minute and 8 MB. **Saving the key and each connection test in Fly.io's dashboard transcribes an 18-second sample that Deepgram bills.** So does each transcription. There is no screen for it. A transcript is only text and still needs an ordinary plan and approval.

## Model for the coding agent

Pick one, set `FORKCAST_MODEL_KIND` to `claude`, `codex` or `gemini`, and check with `python -m forkcast.connectors.smoke model`. That lists models and uses no tokens. It works on the controller only if the connector admits the controller.

| Kind | Connector | What the CLI is given | Cost |
| --- | --- | --- | --- |
| `claude` | Claude with linked billing, else an Anthropic key | `ANTHROPIC_BASE_URL`, and a placeholder `ANTHROPIC_API_KEY` | Anthropic bills your Claude organization. Needs prepaid credit. Set the cap on Claude's approval page |
| `codex` | Codex on a ChatGPT plan, else an OpenAI key | a `sprites` provider through `--config`, and a placeholder `OPENAI_API_KEY` | your ChatGPT plan's limits, or your OpenAI project |
| `gemini` | Gemini | `GOOGLE_GEMINI_BASE_URL`, and a placeholder `GEMINI_API_KEY` | your Google project |

If only candidates are admitted, run `lookup_command(...)` inside one and give its output to `endpoint_from_lookup(...)`.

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
| Pinecone: the connector works on an index by name and can embed with hosted models | [Changelog](https://fly.io/changelog/another-batch-of-sprites-connectors.md) |
| Pinecone: `indexes` and `rerank` are served at the connector's root, and creating an index works now. Deleting one does not. From a user's posts and staff answers | [Forum](https://community.fly.io/t/pinecone-connector-allow-creating-indexes/29170) |
| Pinecone API `2026-10`: describe, `POST /embed`, `POST /vectors/upsert`, `POST /query`, and the body for a dense vector index | [Describe](https://docs.pinecone.io/reference/api/2026-10/control-plane/describe_index.md), [Embed](https://docs.pinecone.io/reference/api/2026-10/inference/generate-vectors.md), [Upsert](https://docs.pinecone.io/reference/api/2026-10/data-plane/upsert.md), [Query](https://docs.pinecone.io/reference/api/2026-10/data-plane/query.md), [Create](https://docs.pinecone.io/guides/legacy/vectors-api/create-a-vector-index) |
| Deepgram: `POST /v1/listen`, 32 MB, 120 s, billed connection tests | [Ecosystem](https://fly.io/sprites/ecosystem.md), [Deepgram](https://developers.deepgram.com/docs/pre-recorded-audio) |
| Claude: base address without `/v1`, any placeholder key, `POST /v1/messages` and `GET /v1/models` | [Linked billing](https://docs.fly.io/sprites/concepts/claude-linked-billing.md) |
| OpenAI: base address with `/v1`. Codex 0.151 ignores `OPENAI_BASE_URL` and needs its own provider block | [Fly.io's docs change 245](https://github.com/superfly/sprites-docs/pull/245) |

## Unconfirmed

| Question | What the code does |
| --- | --- |
| Where the gateway serves a Pinecone index's own host | Required setting `FORKCAST_PINECONE_INDEX_PATH`, no default |
| Whether `embed` is at the root of the Pinecone connector, like `rerank` | Default `embed`, `FORKCAST_PINECONE_EMBED_PATH` |
| Whether the Pinecone connector passes on `X-Pinecone-Api-Version: 2026-10`. Another project reports using `2025-10` | `FORKCAST_PINECONE_API_VERSION`. Both answer formats are read |
| Whether the Box gateway follows Box's download redirect | A redirect that reaches Forkcast is refused, and the check fails visibly |
| Whether Box serves its other routes under `2.0` for every account type | `FORKCAST_BOX_API_PATH`, `FORKCAST_BOX_UPLOAD_PATH` |
| Where `access_reason` stands, and what the program's exit code is when nothing is connected | Reads the reason in both places, trusts the exit code only for `connected` |
| Whether the provider part of the address is exactly `github`, `box`, `pinecone`, `deepgram` | It has to contain that word, or the lookup is refused |
| Base address and route for Codex on a ChatGPT plan and for Gemini | Used as given, `confirmed` is false on the endpoint, and there is no free test for the first |
| Whether one provider can be connected twice, with two prefixes | See the rule above |
| Whether a Sprite with deny-all network rules still reaches the gateway | See the same line in `docs/SPRITES_RUNBOOK.md` |
| Free limits of Pinecone's Starter plan | Look at Pinecone's pricing page before heavy use |

Several of Fly.io's repositories on GitHub could not be read, because the reading service had reached its limit for that site.
