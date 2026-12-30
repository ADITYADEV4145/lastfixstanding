# Test-only reference patches

Five hand-written fixes for LastDrop, used to check the evaluator. They are not candidates. Nothing here is copied into a sandbox, shown to a coding agent or counted in a live experiment.

| Patch | Idea | Expected |
| --- | --- | --- |
| `process-local-lock` | one `threading.Lock` around the checkout | wrong with several processes |
| `atomic-decrement` | conditional `UPDATE`, stock given back in code after a refusal | loses stock in a crash |
| `void-on-conflict` | authorise first, void whenever the write loses | voids the winner's charge when a request is duplicated |
| `single-transaction` | `BEGIN IMMEDIATE` around everything, the authorisation included | correct, slow |
| `leased-reservation` | reservation row with a lease and a sweeper | correct, fast |

They apply with `git apply` from the repository root. `docs/EXPERIMENT_PROTOCOL.md` has the measured results.
