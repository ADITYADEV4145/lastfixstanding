# Connector evidence

**Nothing has been called yet.** The code exists and its tests use mocks. Only a call made from a Sprite through a connector counts here, and a mock receipt says `test_double` in `via`.

| Provider | Connected | Tested | Evidence |
| --- | --- | --- | --- |
| GitHub | no | no | none |
| Box | no | no | none |
| Pinecone | no | no | none |
| Deepgram | no, optional and off | no | none |
| Model for the coding agent | no | no | none |
| WorkOS | not built | | It is a sign-in service, not a Sprites connector |

## Receipts

Copy a row only from the output of `python -m forkcast.connectors.smoke` or from the controller's database, and only when `via` is `sprites_gateway`. Leave out Box ids.

| Time (UTC) | Provider | Operation | HTTP status | Response SHA-256 | Evidence id | What it proves |
| --- | --- | --- | --- | --- | --- | --- |
| | | | | | | |

## What each provider has to show before it is named in the entry

| Provider | Needed |
| --- | --- |
| GitHub | `read issue`, 200, for the issue shown in the interface, and `verify commit`, 200, for the pinned commit |
| Box | `read file details` and `download file` for the requirements, then `create folder`, `upload file` 201 and `download file` for one finished experiment |
| Pinecone | `describe index`, `embed passage`, `upsert failure`, then in a second experiment `embed query` and `search failures` that return the first one's failure as a `semantic` match |
| Deepgram | `transcribe clip`, 200 |
| Model | an accepted patch from a candidate. `list models` alone only shows that the gateway answers |
