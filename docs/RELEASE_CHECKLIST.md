# Release checklist

State on December 30, 2026, after the review's findings were closed. A tick means that somebody did it and saw the result. The person or date is behind it. Untick everything in "Code" when the code changes.

Deadline: Saturday, January 2, 2027, 1:29 PM IST (January 1, 11:59 PM Pacific). Planned freeze: January 2, 9:30 AM IST.

**[owner]** marks a step that only the owner may do or decide.

## Code

- [x] The pages build from a fresh clone of the public repository (December 30)
- [x] `npm run typecheck`, `npm run lint` and `npm test` are clean, 169 tests, and 113 browser tests pass (December 30)
- [x] In a fresh clone: `uv sync`, `doctor`, `ruff check`, `ruff format --check`, `mypy`, and the README's rehearsal without the pages, 143 s (hardening, December 30)
- [x] 907 backend tests pass in a fresh clone of the public repository, 6 live ones are left out (December 30)
- [x] The reference fixes were measured again with the final evaluator, `lastdrop-1.1.0+269bdf385229` (hardening, December 30). The rename afterwards changed names inside the evaluator files, so its version is now `lastdrop-1.1.0+a56efe12f9fa`, with the same rules
- [x] A rehearsal of both sets, three fixes and three trials each, ends with the expected decision: 183 s and 157 s (hardening, December 30)
- [x] Every critical and high finding of `docs/agents/qa.md` is fixed in the backend and the documents, see `docs/agents/harden.md`
- [x] `npm audit` and `pip-audit` reported nothing (QA, December 30, lock files unchanged since)
- [x] The history holds no secret by pattern (hardening, December 30)
- [x] The page's label for a rehearsal also looks at the planner, so that a rehearsal that stops before its first patch has one (`apps/web/src/lib/provenance.ts`)
- [x] The pages, the drawings and the sample data say "prepared in advance", nowhere "by hand"
- [x] Final name: Last Fix Standing (owner, December 30)
- [ ] All of this again at the release commit, in a new clone, the page build included

## Accounts and money

- [ ] **[owner]** Fly.io account, plan and card decided
- [ ] **[owner]** Two short-lived Fly.io tokens made, never pasted anywhere
- [ ] **[owner]** GitHub and the model provider connected in the Fly.io dashboard
- [ ] **[owner]** Each connector's policy: GitHub, Box and Pinecone for `lastfix-hub` only, the model for `lfx-cand-` and the hub
- [ ] **[owner]** Spending limits at Fly.io and at the model provider, and `LASTFIX_MAX_MODEL_USD`
- [ ] **[owner]** Box and Pinecone, only if there is time

## Proof on Fly.io

- [ ] `infrastructure/smoke.py --yes` passes, receipt kept
- [ ] From an evaluation fork the internet and the model's gateway cannot be reached
- [ ] From a candidate the GitHub, Box and Pinecone connectors refuse
- [x] The unfixed shop oversells on a Sprite, 16 orders for 1 in stock (`doctor --live`, December 31)
- [x] The issue is read through the GitHub connector, receipt with `via: sprites_gateway` (December 31, `SPONSOR_EVIDENCE.md`)
- [ ] A coding agent, not a person, writes at least two patches in two forks
- [ ] One complete experiment ends with a decision, whatever it is
- [ ] `fly sprites list` shows only the hub afterwards
- [ ] Real cost written down
- [ ] Every claim in the README that says "not yet" is checked again and changed only where it is now true

The Free plan needs 2 sandboxes, 1 agent at a time and about 2400 seconds. The form starts with 3 and 900, which do not fit there, so change them.

## The public page

- [ ] The published run has mode `sprites` and patches from a coding agent. A rehearsal is not published as the entry
- [ ] **[owner]** The report was read from start to end before `export-demo --yes`: names, addresses, prompts, notes from the agent
- [ ] The public hub has no passphrase, no token and no model, so nobody can sign in, start anything or lock anybody out
- [ ] Opened in a private window on a computer and a phone, without signing in
- [ ] `/api/experiments` answers 401 from outside
- [ ] The page still works after the hub slept
- [ ] **[owner]** The page is made public
- [ ] Address written here: `____________`

## The repository

- [ ] **[owner]** Licence and the name in it confirmed
- [ ] **[owner]** Decide whether the held-out cases go public before or after the final run. After is better
- [x] The README says how the project was built and who directed it (December 30). **[owner]** Read that paragraph and correct it if it is not how you would say it
- [ ] Box at the top of the README, connector table and `docs/SPONSOR_EVIDENCE.md` match the final run
- [x] Repository created by the owner and pushed, public (December 30)
- [x] Cloned from the public address and set up by following the README (December 30). Again at the release commit

## The entry

- [ ] Demo recorded from a real run, see `docs/DEMO_SCRIPT.md`. A rehearsal in the recording is called a rehearsal
- [ ] Only connectors with a receipt are named
- [ ] **[owner]** Public post, with the tag the rules ask for
- [ ] **[owner]** Form filled in and sent
- [ ] **[owner]** Confirmation saved

## Afterwards

- [ ] **[owner]** Tokens revoked, teardown run, bill checked
