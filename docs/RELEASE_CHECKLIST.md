# Release checklist

State on December 30, 2026, at commit `9dcec80`. A tick means that somebody did it and saw the result. The person or date is behind it. Untick everything in "Code" when the code changes.

Deadline: Saturday, January 2, 2027, 1:29 PM IST (January 1, 11:59 PM Pacific). Planned freeze: January 2, 9:30 AM IST.

**[owner]** marks a step that only the owner may do or decide.

## Code

- [ ] The pages build from a fresh clone. **Fails now**: `apps/web/fixtures/build.ts` lacks the field `redacted`
- [ ] `npm run typecheck` is clean. Fails for the same reason
- [x] `uv sync`, `ruff check`, `mypy` in a fresh clone (QA, December 30)
- [x] 493 unit tests and 59 integration tests pass in a fresh clone (QA, December 30)
- [x] 122 page tests pass (QA, December 30)
- [x] A rehearsal with three fixes and three trials ends with a decision (QA, December 30, 188 s)
- [x] `npm audit` and `pip-audit` report nothing (QA, December 30)
- [x] The history holds no secret by pattern (QA, December 30)
- [ ] Every finding marked critical or high in `docs/agents/qa.md` is fixed or written down as a limit
- [ ] `tests/security` passes, and every remaining `xfail` is still true
- [ ] All of this again at the release commit, in a new clone

## Accounts and money

- [ ] **[owner]** Fly.io account, plan and card decided
- [ ] **[owner]** Two short-lived Fly.io tokens made, never pasted anywhere
- [ ] **[owner]** GitHub and the model provider connected in the Fly.io dashboard
- [ ] **[owner]** Each connector's policy: GitHub, Box and Pinecone for `forkcast-hub` only, the model for `fcx-cand-` and the hub
- [ ] **[owner]** Spending limits at Fly.io and at the model provider, and `FORKCAST_MAX_MODEL_USD`
- [ ] **[owner]** Box and Pinecone, only if there is time

## Proof on Fly.io

- [ ] `infrastructure/smoke.py --yes` passes, receipt kept
- [ ] From an evaluation fork the internet and the model's gateway cannot be reached
- [ ] From a candidate the GitHub, Box and Pinecone connectors refuse
- [ ] The unfixed shop oversells on a Sprite
- [ ] The issue is read through the GitHub connector, receipt with `via: sprites_gateway`
- [ ] A coding agent, not a person, writes at least two patches in two forks
- [ ] One complete experiment ends with a decision, whatever it is
- [ ] `fly sprites list` shows only the hub afterwards
- [ ] Real cost written down
- [ ] Every claim in the README that says "not yet" is checked again and changed only where it is now true

The Free plan needs 2 sandboxes, 1 agent at a time and about 2400 seconds. The default of 900 seconds is too short there.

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
- [ ] **[owner]** Decide whether `docs/FORKCAST_SPEC.md` goes public. It holds a name and private planning notes
- [ ] **[owner]** Decide whether the held-out cases go public before or after the final run. After is better
- [ ] No page or document says that the rehearsal patches were written "by hand, not by a model", unless a person really wrote them
- [ ] **[owner]** Say in the README how the project was built. The commits name an AI assistant
- [ ] Box at the top of the README, connector table and `docs/SPONSOR_EVIDENCE.md` match the final run
- [ ] **[owner]** Repository created and pushed
- [ ] Cloned from the public address and set up by following the README

## The entry

- [ ] Demo recorded from a real run, see `docs/DEMO_SCRIPT.md`. A rehearsal in the recording is called a rehearsal
- [ ] Only connectors with a receipt are named
- [ ] **[owner]** Public post, with the tag the rules ask for
- [ ] **[owner]** Form filled in and sent
- [ ] **[owner]** Confirmation saved

## Afterwards

- [ ] **[owner]** Tokens revoked, teardown run, bill checked
