# Design

Last Fix Standing should read as a laboratory record, not a dashboard. The page has one job: show the same tests hitting the unfixed shop and every fix, and let the reader check the result.

## What carries the idea

**The result first.** The first screen says "The shop had 1 item. It sold 20." and draws it: one unit in the frame, nineteen red ones that never existed. The slogan is only on the empty page and the social card. The sentence comes from the data. If the unfixed shop did not oversell, the title of the bug takes its place.

**The shelf.** A frame holds exactly as many slots as the shop had units. Each sold unit goes into a slot. A unit that was sold but never existed has no slot, so it lands outside in red. A unit that is neither in stock nor sold leaves a red hole. One figure goes with each picture: "Sold 20 of 1", "Lost 4 of 5", "9 orders from 3 buyers".

**The lines.** The saved computer is a frame on a line that never changes. Each fix leaves that line, is written in its own fork, and hands over one thing: its patch. A second fork from the same point then runs the tests. Every test is a mark on the line, quiet when it passed and a red block when it did not. The line of a fix runs on until something breaks it, and stops there. The story is visible without reading: A goes clean through everything planned and stops in the search, while B reaches the end.

The same drawing is the board of the home page, the branching view of the evidence, and the picture that grows in the replay and in a live run. Left to right is the order of the work and not a time scale, and the legend says so.

**The replay.** "Play the run" turns the first screen into a film of the recorded events. The lines go back to the start and grow again in the recorded order while the upper half explains each moment. It is described below.

**Told, stored, checked.** Every test shows what buyers were told (one mark for each request), what the database says (the shelf, stock left, charges) and the verdict. The gap between the first two is where the bug lives.

**The mark.** One saved box, two branches: one carries on past the edge, one stops at a red square. It holds no letters, so a new name does not touch it. It is drawn in `components/glyphs.tsx` and `app/icon.svg`, on whole pixels at 16 and 32.

**The name.** `apps/web/src/lib/brand.ts` holds the product name and the line under it. The titles, the header, the social card and the tests read it from there. Nothing else in the interface spells it out. After a change, run `node brand/render.mjs` for the card. `node brand/readme.mjs` draws the README's banner, story and steps, and takes the numbers in the story from the measured grid. The other pictures there are a real rehearsal.

## The replay

`lib/replay.ts` turns the event list into frames. It adds nothing and reorders nothing: each recorded event is one frame, and only the waiting between two events is changed. A test holds it to that. A scene exists only when its event does, so a run without a counterexample has no such scene.

- The clock shows the true time since the approved work started, taken from the event.
- Pause, step, skip, and a button for each chapter. Everything works from the keyboard and the focus stays on the button that was pressed.
- It takes about 40 seconds with one fix, 50 with two and 56 with three. The picture, the controls and the lines keep their places from the first scene to the last, at every size that was checked.
- On a phone the lines are a small strip under the controls, so what is explained and what it did to the lines are on one screen.
- With reduced motion, playing goes from one finished picture to the next every five seconds.
- The recorded-run bar and the rehearsal label stay in view the whole time.

## Try to break it

`components/break-it.tsx` lets a visitor choose what the shop has to go through and see which fixes are left. It stands on the public page after the decision, or under the slogan when nothing has been published, and `/#break` leads to it.

- It opens on a crash in the middle of a payment, because that is the shortest version of the whole idea: one fix passes the plain rush and loses the last item here. Both results stand next to each other in every row, so nobody has to remember the first one.
- The unfixed shop and the four prepared fixes keep their places, whatever is chosen. They carry names and no letters, because the letters belong to the fixes of a run and those can be different ones.
- A row is one button. It opens the trials, the settings, the patch and the command for exactly that result.
- The shortcuts are checked against the measurements when the page is drawn. One whose promise does not hold is not shown.
- Everything comes from `src/data/grid.json`, which `python -m lastfix.grid measure` writes and nobody edits. The page says that it was measured ahead of time and that nothing runs on a click. A result that could not be measured says so, and a pair that the evaluator cannot judge fairly is crossed out with the reason below it.

## Numbers and their evidence

A measured number leads to what is behind it: units sold and response times to the test, lines changed to the patch, tests passed to the table of tests. In a sentence or a note such a link has the usual quiet underline. On a large figure or a bold name the line appears when it is pointed at. The page of a test holds the raw evidence of each trial and the command that runs the tests again.

## The system

Small on purpose. All of it is in `apps/web/src/app/globals.css`, and the defaults of Tailwind for size and colour are switched off, so a size or colour outside this list does not compile.

**Type.** Three sizes for text, five for headings and figures.

| Token | Size | For |
| --- | --- | --- |
| `text-note` | 13 / 20 | captions, secondary facts, code |
| `text-body` | 15 / 24 | everything that is read |
| `text-lead` | 18 / 28 | the paragraph under a large heading |
| `text-head-s` | 24 | the result of a lane, a box title |
| `text-head-m` | 32 | page titles inside the evidence, section titles |
| `text-head-l` | 44 | a decision, a measured figure |
| `text-head-xl` | 68 | one moment of the replay |
| `text-head-2xl` | 96, or 80 on a low screen | the first sentence of the site |

B612 for text, Barlow Condensed for headings and measured figures, JetBrains Mono for code and identifiers, without ligatures. Round brackets come from JetBrains Mono everywhere, because the ones in B612 look square. All are bundled, since the server allows no outside host.

**Space.** 4, 8, 12, 16, 24, 40, 64, 96. Inside a thing 4 to 12, between things 16 and 24, between sections 40 and 64, between the parts of the home page 96.

**Colour.** One job each.

| Job | Colour | Second cue |
| --- | --- | --- |
| Page, panel, raised | `#0f141c`, `#161d28`, `#1e2734` | |
| Lines between things, borders of controls | `#2d3848`, `#738197` | |
| Text, secondary text | `#ece8dd`, `#a9b3c1` | |
| The saved computer and everything taken from it | `#ece8dd` | frame, thin line |
| Timeline 0, no fix | `#93a1b5` | letter 0, solid line |
| Timeline A | `#58a6e0` | letter A, solid line |
| Timeline B | `#845cd4` | letter B, dashed line |
| Timeline C | `#d077b8` | letter C, dotted line |
| Pass | `#62c48a` | tick in a circle, word |
| Not known, could not run, rehearsal | `#e3b24d` | its own shape, word |
| Fail | `#f5735f`, on `#3a1a1b` | cross in a square, word |
| Lines added, lines removed | `#14301f`, `#38191b` | plus, minus |

`test/contrast.test.ts` computes the contrast of each pair from the stylesheet: 4.5 for text, 3 for marks and control borders. A and C are close for people with deuteranopia, so the letter and the line pattern are required, not decoration.

**Lanes.** A timeline looks the same everywhere: its letter in a frame, its line, one column for each test. A pass is a quiet tick in the colour of the lane. A failure is a red block, one bar for each trial. A test that could not run is hollow and yellow. The line of a fix stops at the test that broke it. What ran after that is grey, and hollow where it failed. A test that never ran is a short dash. A ring is a fresh fork. `components/lines/` draws all of it: the branching view, the board of the home page, the phone version, and the strips in the list of experiments.

**States.** A result carries its verdict glyph and no box. An error is a glyph, a sentence and a red rule above it. An empty place is plain text. The only boxed panels are the approval, because it lets money be spent, and the saved computer, because it is a box. A coloured edge means a timeline or the chosen row and nothing else.

**Motion.** Something moves only when something happened: a line grows to the test that just finished, a mark lands where its result belongs. 200 to 700 ms, no bounce, nothing that loops except the head of a line whose fork is working right now. With reduced motion everything is simply there.

**Shape.** Square corners, no shadows, no gradients. Lines separate things before boxes do. Controls are 44 pixels high, links that stand alone too.

## Honesty rules in the interface

- **Rehearsal.** The label says "Rehearsal: these fixes were prepared in advance, not written during this run.", or "Rehearsal: fixes prepared in advance" on a phone. It appears when the planner model starts with `rehearsal`, when a patch is `test_only` or when an agent is `fake`. It sits in the bar that stays on top of the public pages and of the owner's experiment page, and as one word beside each such run in the list. `lib/provenance.ts` decides, in one place. The word "Rehearsal:" in front of each fix is then left out, since the page already says it. The approval of a rehearsal says that no coding agent runs.
- **What the agents could see.** A local run says that the evaluator is a separate program and that local copies are not isolated from each other. Only a run on Sprites may say that the fork of an agent never held the evaluator.
- **The search.** It runs scenarios that the plan left out, chosen from what was tested so far. It never looks at a patch, and the page says no more than that.
- **Speed.** With fewer than three trials there is no speed ranking, and the page says why.
- A patch says which agent wrote it only when `origin` is `coding_agent`.
- Where it ran is spelled out: Fly.io Sprites, local copies on one machine, or test double. The word Sprite is never used about a local run. A test checks every scene for that.
- "Who did what" on the public page names who reported the bug, wrote the fixes, judged them and approved the plan, and where it ran.
- A missing value is "Not measured". It is never zero and never blank.
- Timeline 0 is the comparison, not a contestant. Its outcome is stated as what it is, "Fails 10 of 13. The bug, before any fix", and never as a rejection.
- "Never changed" at the end of the first line stands there only if the fingerprints before and after the run are the same.
- A test that never ran is "Not run". One that could not run is said to be that, and counts neither as a pass nor as a failure.
- Units sold come from the orders in the database multiplied by the quantity in the test.
- "Recommended" comes only from `decision.outcome`. No component ranks anything. The plain summary is put together from recorded results, and the evaluator's own words are one click away, unchanged.
- The search names a test after everything in it, which can take a whole line. `caseName` makes a short name from the same parameters, and the full one is on the test's own page.
- Response times show every request as its own mark and every trial as its own row. When the trials of two qualified fixes overlap, the chart says that they count as even.
- If results do not share a workload, data set and seed, the page says they should not be compared.

## Pages

| Address | For | Holds |
| --- | --- | --- |
| `/` | everyone | the result, the replay, the two moments that matter, the decision, the patch, Try to break it, who did what |
| `/evidence?tab=&case=&fix=` | everyone | tests, multiverse, comparison with the full patches, plan, log |
| `/workspace` | owner | experiments, new plan, connections |
| `/experiment?id=&tab=&case=` | owner | the same five views, live, with approve, start and cancel |
| `/memory` | owner | every recorded failure, and a search |

The tab called Tests is `tab=replay` in the address. It was called Replay until the public page got a real one.

On a phone the answer comes before the evidence in each test, and buyers and database sit side by side. The home page keeps one row for each fork. The branching view turns: the saved computer is at the top, the lines run down the page, and the name of each test stands beside its marks, since there is no pointer to ask with.

The drawing needs 1144 pixels. Below that the home page shows rows and the branching view stands upright. On a screen lower than 800 pixels the same drawing uses less height, so that the first screen of a laptop still shows it. A list with the same facts is one press away, and each line also carries one sentence for people who listen to the page.

## Sample data

`apps/web/fixtures/` is typed against the contract and marked mode `fake`. Its test names, answers, counts and events follow what the evaluator produced in a local run on December 30, 2026. The numbers are still invented. Only `npm run build:fixtures` can reach it, and that build carries a yellow "Sample data" banner on every page. Nothing in `src/` imports it, and `test/build/production.test.ts` searches the production output for it. Open the banner, or add `?sample=win`, `three`, `single`, `mixed`, `no-winner`, `tie`, `inconclusive`, `running`, `approval`, `cancelled`, `failed`, `empty`, `error` or `offline`. `single` is one fix written on its own. `mixed` is the hard case: a refused patch, a fork that stopped answering, and long titles.
