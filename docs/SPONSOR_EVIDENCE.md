# Connector evidence

**GitHub and the model were called on December 31, 2026, by checks and not by an experiment.** The others have only been tested with mocks. Only a call made from a Sprite through a connector counts here, and a mock receipt says `test_double` in `via`.

| Provider | Connected | Tested | Evidence |
| --- | --- | --- | --- |
| GitHub | yes | yes, December 31 | receipts below |
| Box | no | no | none |
| Pinecone | no | no | none |
| Deepgram | no, optional and off | no | none |
| Model for the coding agent | yes, OpenRouter | yes, December 31 | receipt below. In `doctor --live` Nemotron 3 Ultra also answered with a tool call. No patch yet |
| WorkOS | not built | | It is a sign-in service, not a Sprites connector |

## Receipts

Copy a row only from the output of `python -m lastfix.connectors.smoke` or from the controller's database, and only when `via` is `sprites_gateway`. Leave out Box ids.

| Time (UTC) | Provider | Operation | HTTP status | Response SHA-256 | Evidence id | What it proves |
| --- | --- | --- | --- | --- | --- | --- |
| 2026-12-31 17:45:45 | GitHub | read repository | 200 | `512190fc8c0055a846c9f74ca4f92bf7b65e9039168362a9bb707bccfb3a666f` | `evd_a2415f4e380784f7` | The hub reads the approved repository |
| 2026-12-31 17:45:45 | GitHub | read issue | 200 | `2e9d7d88cc258d895864f0d78dc4686fd53c598c06ee11e95ff3fb4427622de8` | `evd_969dd6c742e0708e` | Issue 1 comes from GitHub |
| 2026-12-31 17:45:46 | GitHub | verify commit | 200 | `cdc723d18982177a57ba5b562f1733e4051131378a1b674489d0de35378adfd1` | `evd_2b1b333caae9515c` | Commit `e8ccc0e` exists there |
| 2026-12-31 17:45:53 | Model (OpenRouter) | list models | 200 | `9e835b7f8db3d01d57fbd313971918d4b96064a5b734b5e80424ba5f0f02fec2` | `evd_8f3ba23afc120e84` | The gateway answers. It does not show a patch |

## What each provider has to show before it is named in the entry

| Provider | Needed |
| --- | --- |
| GitHub | `read issue`, 200, for the issue shown in the interface, and `verify commit`, 200, for the pinned commit |
| Box | `read file details` and `download file` for the requirements, then `create folder`, `upload file` 201 and `download file` for one finished experiment |
| Pinecone | `describe index`, `embed passage`, `upsert failure`, then in a second experiment `embed query` and `search failures` that return the first one's failure as a `semantic` match |
| Deepgram | `transcribe clip`, 200 |
| Model | an accepted patch from a candidate. `list models` alone only shows that the gateway answers |
