# Security

Reviewed December 30, 2026, at commit `9dcec80`, by an AI agent that reviewed the code and had written none of it. Everything marked "tested" was run on one Linux machine in mode `local` or against the application in memory. **Nothing here was tested on Fly.io**, so every statement about Sprites comes from reading the code and Fly.io's documentation.

The findings that need a fix are in [docs/agents/qa.md](agents/qa.md). The tests are in `tests/security/`. A test marked `xfail` there is an open finding, and the suite fails when somebody fixes it and leaves the mark.

## What is worth protecting

| Thing | Where it is | Who must not have it |
| --- | --- | --- |
| the right to spend money: Sprites and model calls | the owner's session, the hub's token, the model connector | visitors, coding agents, patched shops |
| the verdict | the evaluator and its ledger, on the controller | the author of a patch |
| the held-out cases | `evaluation/heldout/` | a coding agent, before the patches are written |
| the evidence | the database and artifact files on the controller | anyone, for changes |
| the owner's machine or the hub | | a patch or an agent |

## Who is not trusted

- **Visitors.** They may read one published report.
- **Text from outside**: issues, documents, model output, logs, remembered failures. It is data.
- **The coding agent.** It may be wrong, and text in an issue may steer it.
- **The patched shop.** It is code that the agent wrote, and the evaluator runs it.

The owner, the operator and Fly.io are trusted. So is a file given to `import-demo`: nothing checks that its numbers came from a real run.

## What is enforced

### The web server

| Rule | Checked |
| --- | --- |
| 18 of the 24 API routes answer 401 without the owner's session. The list is generated from the API description, so a new route is covered | tested |
| Every change needs a header that a form on another site cannot send. The cookie is `HttpOnly`, `SameSite=strict` and, off this machine, `Secure` | tested |
| A new token at each sign-in. A cookie chosen by someone else is not accepted. Signing out ends the session | tested |
| Bodies above 64 KB and bodies without a length are refused | tested |
| Page addresses cannot leave the folder with the pages | tested, 13 forms |
| Artifact paths are built from generated ids. File names are limited to letters, digits, dot, dash and underscore, so they cannot add a header | read, and three forms tested |
| Errors do not repeat internal text | tested |
| Text from the report is shown as text. A report with markup in every free field was opened on nine pages and played in Chromium. Nothing ran, and no other host was contacted | tested |
| A policy header limits scripts, images and connections to this server, and forbids frames | tested. It allows inline scripts, because the static pages need them, so it is no second defence against injected markup |

### Spending

- Nothing is created before the owner approves the digest of one exact plan. The digest, the evaluator, the held-out suite, the fixture and the lock file are compared again at the start.
- Twenty approvals at once gave one approval. Twenty starts at once gave one run. A second experiment is refused while one runs. (tested)
- The plan cannot ask for more than the operator allows. A run with a limit of 60 s ended after 61 s and left nothing behind. (tested)
- A time limit is not a spending limit. Codex and Gemini CLI get no limit in dollars from Forkcast, so set one at the provider.
- Planning calls a model before approval. That spending has its own small limit.

### Patches

A patch must be a plain text diff of ordinary files inside `demo/lastdrop/app/`. About fifty hostile forms were tried: parent folders, links, submodules, renames, mode changes, other alphabets, capital letters, hidden second files, files beside the application that would shadow a standard module, `conftest.py`, `sitecustomize.py` and `.pth` files. Those are refused. Python code inside the application folder is accepted, because that is what a patch is.

`authoriser_client.py` is protected as a file and not as a behaviour. A patch can add a package with the same name that Python prefers, or call the payment stand-in directly. What keeps the result honest is the evaluator's own ledger, not that rule.

### Clean-up

- Only names with our prefix, the experiment's id and a record in the ledger are ever destroyed, after the id is compared.
- After `kill -9` at five different moments and a restart, no sandbox folder and no slot was lost, the events had no gap, and the experiment was closed as failed with its evidence. (tested)
- In local mode the shop's own processes and their folders in the temporary directory do survive a `kill -9`. This is an open finding.

## What local mode does not enforce

Local mode is folders and ordinary processes. A patched shop or a coding agent runs as you. A test patch did all of this:

- it found and could read the held-out cases, like every other file of yours
- it read the environment of your other processes, where keys often are
- it left a process behind that outlived the trial

Nothing stops it from filling the disk or using up the processor and memory either. By default the working folders lie inside this checkout, in `var/`, so the held-out file is only a few folders away from the agent.

Run local mode only with code and agents that you would run anyway. Without isolation the held-out suite is held out only by good manners.

## What Sprites should enforce, and what they do not

| Attack | On Sprites, by design | Still open there |
| --- | --- | --- |
| read the evaluator, the held-out cases, the hub's token | they are on the hub, not in the sandbox | |
| reach another sandbox | no grant for it | |
| reach the internet | deny rule, except for the model's gateway in a candidate | whether the rule behaves as documented is not confirmed |
| use other connectors | the gateway has one host for all of them, so only each connector's own policy stops a sandbox | set each policy to the hub only |
| leave a process behind | it ends with the sandbox | it can live from one trial to the next inside the same sandbox |
| fill the disk, use all memory | limited to that sandbox | the run ends as failed or at its time limit |
| replace Python or the tools in its own sandbox | nothing prevents it, the shop has `sudo` there | the source digest and the database copy come from that sandbox after the shop has run. HTTP answers and the ledger do not |
| hand the hub a database that never ends | **not prevented** | the hub reads it without a limit and can run out of memory. Open finding |
| send the payment stand-in a huge request | **not prevented** | it runs on the hub and has no size limit. A 300 MB body raised it to 950 MB. Open finding |

The last two matter most: they let one bad patch stop the controller.

## Secrets and personal data

- The history of all branches holds no key, token, private key or passphrase hash. (scanned by pattern)
- It holds the owner's name in `LICENSE` and in `docs/FORKCAST_SPEC.md`. The specification also describes a planned form with contact details, without the details. Decide whether that file belongs in a public repository.
- Commits carry no personal mail address and no path of a private machine.
- `npm audit` and `pip-audit` reported no known vulnerability in the locked packages of the pages, the controller and the shop.
- Logs, events, artifacts and the public report pass through a redactor. It knows a fixed set of shapes. It misses an authorization header inside JSON, a bare bearer token, and Google, AWS and Slack keys. **Read a report before publishing it.**
- A published report holds the held-out cases with all their settings. After that they are not hidden from anyone.

## Reporting a problem

Open an issue without the details, or write to the owner of the repository. This is a hackathon project with no guaranteed answer time.
