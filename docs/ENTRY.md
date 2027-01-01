# Hack-mas entry, draft

Written December 31, 2026, for the owner to edit. Nothing here has been posted or sent.

**Today the hub runs on a Fly.io Sprite and has called the GitHub and model connectors. No whole experiment has run there, and no agent has written a fix during a run.** The entry needs both. TITLE has happened, the other events have not. Everything below that depends on them is marked, and has a second version that is true without them.

How to read the marks:

- `[brackets]` stand for a value from the published run. Never fill one from a rehearsal.
- **A** is the line to use if the real run succeeded. **B** is the honest one if it did not.
- Events: **RUN** is the first complete experiment on real Sprites. **PATCH** is a fix written by an agent in that run. **PAGE** is the public address opening without a sign-in. **TITLE** is "Defend the title" merged and working. **BOUT** is a finished challenge against a champion, on Sprites.

An entry has to run on a Sprite and use at least one connector. If neither happens before the deadline, version B is an honest description of the project, but the project does not meet the rules. See [the decision](#if-the-real-run-does-not-happen).

## 1. What to say about it

### The pitch, one sentence

> Last Fix Standing is your own agent that never trusts the fix you just merged: the winning fix is only the champion, and it has to beat every challenger you send to keep its title.

Needs TITLE. Until then:

> Last Fix Standing is your own agent that never trusts a fix because its tests are green: it puts rival fixes for one bug through the same trouble and recommends only what survives.

### For the form, "What does your agent do?"

**A**, needs RUN, PATCH and TITLE:

> Last Fix Standing is a personal agent that never trusts the fix you just merged. From a Fly.io Sprite it has a coding agent write rival fixes for one bug, tries to break each in a fresh fork, and names a champion that must defend its title whenever you send a challenger. It knows one demo shop so far, and it never merges anything for you.

Without TITLE, end the second sentence after "in a fresh fork, and recommends only what survives."

**B**, true today:

> Last Fix Standing is meant to be a personal agent that never trusts a fix because its tests are green. Today it is a working rehearsal: it takes fixes prepared in advance for one demo shop, tries to break them all, and recommends only what survives. Its hub runs on a Fly.io Sprite and reads the bug report through the GitHub connector, but no complete experiment has finished there yet.

### The other answers on the form

| Question | Answer |
| --- | --- |
| Which connector did you use? | `[only connectors with a sprites_gateway receipt]`. The one that reaches the model counts, if it was called. Never list one because its code exists |
| Link to your code | `https://github.com/ADITYADEV4145/lastfix-standing` |
| Link to your demo | `[public address]`, tried in a private window first |
| Link to your post | `[post address]` |
| Anything else? | "The shop is made for this and its bug is planted. The hidden tests are in the public repository, but the agents do not get them. Claude Code wrote most of the project under my direction." Add the three-minute path from section 2 |

## 2. The video and the three minutes after it

### Shot list, about 72 seconds

Record at 1440 by 900 with no other account visible. Shot 1 is staged: use a practice pull request in a throwaway repository, and do not merge anything real for it.

| Time | On screen | Say |
| --- | --- | --- |
| 0:00 | Close on a hand at a laptop, evening light. Green checks, a click on Merge, the lid closes | "It is late. The tests are green. You press merge." |
| 0:05 | "Try to break it": 15 buyers, one item each, one in stock, no crash. The row "No fix" | "This is a small test shop with one hoodie left. Fifteen people click buy. The bug sells it fifteen times." |
| 0:13 | Same page, the row "Take stock, then pay". It survives. Change Crash to "During a payment". It breaks. Caption: "Fix prepared in advance. Measured on one machine." | "This fix solves that. Now the shop crashes while somebody pays. The hoodie is gone, and nobody bought it." |
| 0:22 | The name, on a plain background | "Last Fix Standing is your own agent that never trusts the fix you just merged." |
| 0:29 | The replay: saved copy, forks, patches | Line 1 below |
| 0:43 | The replay: the break, then the decision | Line 2 below |
| 0:51 | The champion's page and its gravestones, or the matching fallback | Line 3 below |
| 1:03 | The whole patch, then the address | "It knows one small shop so far, and it never merges anything. That stays your call. Claude Code built most of it." |

**Line 1, how it works**

- **A**, needs RUN and PATCH: "It lives on a Fly.io Sprite. It saves the shop once and makes a fork for each fix. A coding agent wrote these `[number]` rivals. A separate judge tries to break them all." Caption: "Connectors used: `[from receipts]`".
- **B**, true today: "This is a rehearsal on one computer. These three fixes were prepared in advance. Each gets its own copy of the shop, and a separate judge tries to break them all." Keep the caption "Rehearsal" on screen for the whole shot.

**Line 2, the result**

- **A**, if a fix that passed the plan broke later: "`[broken fix]` passed every planned test. Then the judge tried `[searched case]`, and it broke. `[winner]` was left."
- **A**, if nothing broke in the search: "The extra tests found nothing new this time, and it says so. `[winner]` was left."
- **A**, if nobody won: "No fix passed everything, so it recommends none." Then there is no champion, and line 3 has to be the last one below.
- **B**, true today: "Take stock, then pay passed every planned test. Then came a crash, and it broke. Hold, then confirm was left."

**Line 3, the title**

- **A**, needs TITLE and BOUT: "But the winner is only the champion. I describe a challenger in one sentence, the agent writes it, and both face the same judge. The champion `[kept or lost]` its title."
- TITLE without BOUT: "But the winner is only the champion. You can describe a challenger in one sentence, and both will face the same judge. Nobody has challenged this one yet."
- **B**, without TITLE, true today: "And it remembers. When its search breaks a fix, that case comes back as a test in later runs."

Things not to say: that it proves a fix, that it watches your repository or starts by itself, that it "went looking" for a weak spot in a patch, or that agents worked in parallel when the log does not show it. The crash is always among the first cases it searches, unless earlier failures take the first places.

### Try it in three minutes

For the form and the README. Needs PAGE. No account, nothing to install.

1. **One minute.** Open `[public address]` and press **Play the run**. Watch the lines: each is one fix, and it stops where it broke. The bar on top says where the run took place.
2. **One minute.** Go to **Try to break it**. Choose 15 buyers, one item each, and no crash. Then set Crash to "During a payment" and see who is left. These results were measured in advance on one machine, so nothing runs when you click.
3. **Half a minute.** Open the fix that broke. Its patch, its three trials and the command that repeats them are there.
4. **Half a minute.** With TITLE: look at the champion and at the gravestones, and read what each fix died of. Without TITLE: open the test that broke a fix in the recorded run and read the evidence.

If the owner gives judges an invite code with TITLE, add: "You can send a challenger in one sentence with the code in the form. It waits in a list until the owner approves it, so you will not see a result at once." Put the code in the form only, never in a post or the repository.

**B**, without PAGE: the only path is the rehearsal in the README. It takes longer than three minutes to set up, and it was tested on Linux only. On a Mac the `lastfix.grid replay` command answered "could not be measured" on December 31. Say so, and let the video carry the first look.

## 3. Posts

Attach the video to both. The rules ask for a short demo and the tag.

### X

**A**, needs RUN, PATCH, PAGE and TITLE:

```text
You merged the fix. Tests were green. My agent still doesn't trust it.

It writes rival fixes for one bug on @flydotio Sprites, and a separate judge tries to break them. The winner is only the champion until a challenger beats it.

One test shop so far. [public address]
```

Without TITLE, the last sentence of the second paragraph becomes "It recommends only what survives."

**B**, true today:

```text
You merged the fix. The tests were green. I'm building an agent that still doesn't trust it.

It tries to break rival fixes for one bug. So far it's a rehearsal on my computer, with fixes prepared in advance. The hub is on a Sprite, a full run isn't yet.

For @flydotio Hack-mas: [repository]
```

### LinkedIn

**A**, needs RUN, PATCH, PAGE and TITLE:

```text
It is late, the tests are green, and you press merge. How much do you trust that fix?

In a small test shop I use, one hoodie was left and fifteen people clicked buy. The bug sold it fifteen times. One fix solved that. Then we crashed the shop while somebody was paying, and the hoodie was gone although nobody had bought it. Same fix, one more test. (That one was prepared in advance and measured on one machine.)

So for Fly.io Hack-mas I made Last Fix Standing, an agent of my own that never trusts the fix I just merged.

It saves the shop once on a Fly.io Sprite and forks it for each fix. A coding agent writes the rivals. A separate judge puts them all through the same trouble, including cases the plan left out. The winner is only the champion. I can describe a challenger in one sentence, and then both face the same judge.

The first full run on Sprites took [minutes] minutes and compared [number] fixes. Result: [winner, tie or no winner]. Connectors used: [from receipts].

What it can't do yet: it knows this one shop, whose bug we planted. Surviving is not proof that a fix is right. It never merges anything, that stays with me.

Claude Code wrote most of it, under my direction.

See the run and try to break the fixes: [public address]
Code: https://github.com/ADITYADEV4145/lastfix-standing

@flydotio
```

Without TITLE, replace "The winner is only the champion. I can describe a challenger in one sentence, and then both face the same judge." with "It recommends only what survives."

**B**, true today. Replace the paragraphs from "So for" to "Connectors used" with these, and the public address with the video:

```text
So for Fly.io Hack-mas I started Last Fix Standing, an agent that is meant never to trust the fix I just merged.

What works today is a rehearsal on one computer. It gives each fix its own copy of the shop, and a separate judge puts them all through the same trouble, including cases the plan left out. It recommends only what survives.

The hub already runs on a Fly.io Sprite and reads the bug report through the GitHub connector. What does not exist yet: a complete run there, or a fix written by an agent during a run. The fixes in this video were prepared in advance.
```

In LinkedIn, pick Fly.io's company page from the list while typing the tag, because plain text does not notify anyone.

## 4. A new top for the README

First screen only. It replaces everything above "Watch a run". Paste it after RUN, PATCH, PAGE and TITLE, with the brackets filled in. The lines to swap before that are below it.

---

![Last Fix Standing. Rival fixes for one bug. A judge they never meet tries to break them all.](images/banner.png)

**Your own agent that never trusts the fix you just merged.**

The tests are green, so you merge. Last Fix Standing keeps asking. It has a coding agent write rival fixes for the same bug, each in its own fork of one saved computer, and a separate judge tries to break them all. The one left is only the champion. Describe a challenger in one sentence, and the champion has to defend its title.

### [See the run](#) &nbsp;·&nbsp; [Try to break the fixes](#) &nbsp;·&nbsp; [Watch the video](#)

No account, nothing to install.

![Three pictures. The bug: 15 buyers, 1 hoodie left, sold 15 of 1. A fix passes the test it was built for: sold 1 of 1. Then the shop crashes while somebody pays: lost 1 of 1, nobody paid.](images/story.png)

The second picture is where most of us would merge. The third is why this exists. Both are the same patch.

> **Where it stands:** the first full run on Fly.io Sprites was on `[date]`. It compared `[number]` fixes written by `[agent and model]` in `[minutes]` minutes, through these connectors: `[from receipts]`. It knows one demo shop so far. It never merges anything for you.

---

Swap these lines until the event has happened:

| Without | Use instead |
| --- | --- |
| RUN and PATCH | Second paragraph: "The tests are green, so you merge. Last Fix Standing keeps asking. It takes rival fixes for the same bug, gives each its own copy of the shop, and a separate judge tries to break them all. It recommends only what survives." |
| RUN and PATCH | Status: "**Where it stands:** the hub runs on a Fly.io Sprite, reads the bug report from GitHub through a connector, and has measured the unfixed shop there: 16 orders for the last item. No whole experiment has run on Fly.io yet, and the fixes shown here were prepared in advance. No agent has written one during a run so far. It knows one demo shop." |
| TITLE | Leave out the last two sentences of the second paragraph and write "It recommends only what survives." The bold line becomes "Your own agent that never trusts a fix because its tests are green." |
| PAGE | Leave out the row of links and "No account, nothing to install." |

In the README the image paths start with `docs/images/`. The date under the pictures, December 30, 2026, can stay in the caption, because that is when they were measured.

## 5. Every claim and what stands behind it

"Checked" means somebody looked at the evidence again for this draft on December 31.

### True today

| Claim | Evidence |
| --- | --- |
| Fifteen buyers, one hoodie, sold fifteen times | `apps/web/src/data/grid.json`, case `15-buyers-one-each`, `control`: 15 orders in each of 3 trials. Checked. The payment stand-in lines the buyers up, so say "test shop" |
| "Take stock, then pay" sells it once | Same case, `take-then-pay`: 1 order, 1 charge, 3 of 3 trials pass. Checked |
| With a crash during a payment the hoodie is gone and nobody bought it | Case `15-buyers-one-each-crash`, same fix: 0 orders, 0 in stock, 0 charges, 3 of 3 trials. Checked |
| That fix passed all planned tests in the rehearsal and then broke, and "Hold, then confirm" was left | README, table under "Watch a run". The event log of that run is not in the repository, so this was not checked again |
| 900 measured trials. "Hold, then confirm" survives 60 of 60 combinations, "Take stock, then pay" 36 | `grid.json`, counted again. Checked. The 900 include the shop without a fix. Mode `local`, four shared cores |
| The judge did not write the fixes and reads the database and the payment record itself | `docs/EXPERIMENT_PROTOCOL.md`, `backend/lastfix/evaluation`. The same AI assistant wrote both the judge and the prepared fixes, so say "separate judge", not "independent" |
| It tries cases the plan left out | `docs/EXPERIMENT_PROTOCOL.md`, "Generated cases". A fixed method that never sees a patch |
| A failure found in a run comes back as a test later | `docs/EXPERIMENT_PROTOCOL.md`, "Verified failures from memory", two at most in a run. Failures in hidden tests are left out on purpose |
| It never merges or deploys | README and `docs/CONNECTORS.md`: the GitHub part has no way to write |
| It knows one shop, and the bug is planted | `docs/LIMITATIONS.md` |
| Claude Code wrote most of it, under the owner's direction | README. The owner still has to confirm the wording |
| Built during Hack-mas | First commit December 30, 2026. Checked |
| The code is public | The GitHub address answers and is public. Checked |

### Only after an event

| Claim | Needs | Evidence to collect |
| --- | --- | --- |
| It runs on Fly.io Sprites, and each fix gets a fork | RUN | The published run with mode `sprites`, Sprite names in its log |
| It uses `[connectors]` | RUN | A receipt with `via: sprites_gateway` for each, in `docs/SPONSOR_EVIDENCE.md` |
| A coding agent writes the fixes | PATCH | At least two patches from the run, with the agent and model on the page |
| `[number]` fixes, `[minutes]` minutes, `[winner]`, `[broken fix]`, `[searched case]` | RUN, PATCH | Read from the published page |
| Anyone can open it without an account | PAGE | A private window on a computer and on a phone |
| The winner is a champion that can be challenged in one sentence | TITLE | The merged feature and its passing tests |
| The champion `[kept or lost]` its title | BOUT | The bout on the page. A bout from a rehearsal has to be called one |
| Gravestones say what each fix died of | TITLE | The page, with causes taken from recorded evidence |

### Words that need care

- **"Never trusts the fix you just merged"** is the attitude, not a watcher. It does not see your merges and does not start by itself. A challenge begins when you send one and approve its plan.
- **"Your own agent"** means that it runs in your account with your keys at Fly.io's gateway. It does not mean that it works on your project yet. Always keep "one shop so far" close by.
- **"Champion"** means that it survived these cases. It is not a proof.

### If the real run does not happen

The owner decides, and there are three honest cases:

| What happened | What the entry can say |
| --- | --- |
| The hub runs on a Sprite and called a connector, but no experiment finished | Use the B lines and add: "The hub runs on a Fly.io Sprite and has called `[connector]`, and no complete experiment has finished there yet." Whether that meets the rules is for the judges |
| Only the smoke test passed | B lines, and name the smoke test as a separate thing. Do not call it a run of the agent |
| Nothing ran on Fly.io | The project does not meet the two conditions of the rules. Better not to enter it than to answer the connector question with one that was never called |

## 6. Sending it in, in order

Submissions close January 1, 2027, 11:59 PM Pacific, which is **January 2, 1:29 PM in India**. **[owner]** marks what only the owner can do.

- [ ] **[owner]** Fly.io account, spending limits, GitHub and the model connected, as in [LIVE_RUN.md](LIVE_RUN.md), steps 1 and 2
- [x] `doctor --live --yes` passed on December 31. It has to pass once more after the connectors are locked
- [ ] **[owner]** Approve the exact plan. Then one complete experiment on Sprites, with an agent writing the fixes
- [x] TITLE merged and tested, or its lines left out everywhere
- [ ] If there is time, one challenge. **[owner]** approves that plan as well
- [ ] **[owner]** Read the report from start to end, then publish it
- [ ] **[owner]** Open the page to everyone. Then try it in a private window on a computer and a phone, and time the three-minute path
- [ ] Choose A or B for every marked line, fill in the brackets from the page, and search all texts for leftover `[`
- [ ] New top of the README, connector table, `STATUS.md`, `LIMITATIONS.md` and `SPONSOR_EVIDENCE.md` say what is now true
- [ ] **[owner]** Confirm the sentence about Claude Code
- [ ] Follow the README once in a fresh clone of the final commit
- [ ] **[owner]** Film shot 1, record the voice, and watch the finished video once against section 5
- [ ] **[owner]** Post it with the video and @flydotio, then open the post while signed out
- [ ] **[owner]** Fill in the form: name, e-mail, the Fly.io account's e-mail if it is another one, and the answers from section 1. Send it
- [ ] **[owner]** Save the confirmation, and leave the page and its Sprite running until the prizes are announced, by January 7
