# Design

Forkcast should read as a laboratory record, not a dashboard. The page has one job: show the same workload hitting the unfixed shop and every fix, and let the reader check the result.

## What carries the idea

**The shelf.** A frame holds exactly as many slots as the shop had units. Each sold unit goes into a slot. A unit that was sold but never existed has no slot, so it lands outside the frame in red. "Sold 20 of 1" is the caption for a picture that already says it. Red appears for failures and nothing else, which is why it works.

**Told, stored, checked.** Every timeline shows what buyers were told (one mark for each request, by HTTP answer), what the database says (the shelf, stock left, charges) and the verdict. The gap between the first two is where the bug lives.

**The noise band.** In the comparison, the range the plan calls even is shaded on the axis. A tie looks like a tie.

**The mark.** One saved point, three branches, one gate. One branch gets through. It is drawn in `components/glyphs.tsx` and `app/icon.svg`.

## Tokens

All tokens are in `apps/web/src/app/globals.css`.

| Use | Colour | Second cue |
| --- | --- | --- |
| Page, panel, raised | `#0f141c`, `#161d28`, `#1e2734` | |
| Text, secondary text | `#ece8dd`, `#a9b3c1` | |
| Timeline 0 (no fix) | `#93a1b5` | letter 0, solid line |
| Timeline A | `#58a6e0` | letter A, solid line |
| Timeline B | `#845cd4` | letter B, dashed line |
| Timeline C | `#d077b8` | letter C, dotted line |
| Pass | `#62c48a` | tick in a circle, word |
| Unknown, not supported, could not run | `#e3b24d` | its own shape, word |
| Fail | `#f5735f` | cross in a square, word |

A timeline keeps its letter and line on every screen. `test/contrast.test.ts` computes the contrast of each pair from the stylesheet: 4.5 for text, 3 for marks and control borders. The timeline colours were also run through a colour-blindness check. A and C are close for people with deuteranopia, so the letter and line pattern are required, not decoration.

Type: B612 for text and B612 Mono for identifiers, both drawn for cockpit displays, and Barlow Condensed for headings and measured figures. All are bundled through Fontsource because the server allows no outside host.

Corners are square, there are no shadows or gradients, and lines separate things before boxes do. The only boxed panel is the approval, because it is the one that lets money be spent.

## Motion

Playing a case moves the requests in, then the sold units, then the verdict, in about 1.3 seconds. Working timelines pulse. All of it sits inside `prefers-reduced-motion: no-preference`, and the resting state is the finished picture, so nothing depends on an animation having run. The marks are grouped by answer and the page says so, because request timing is not recorded.

## Honesty rules in the interface

- A missing value is "Not measured". It is never zero and never blank.
- Units sold come from the orders in the database multiplied by the quantity in the case.
- The word "Recommended" comes only from `decision.outcome`. No component ranks anything.
- The mode is spelled out: Real Fly.io Sprites, Local machine with no isolation, or Test double. On public pages it stays at the top beside the recording date.
- A patch says a coding agent wrote it only when `origin` is `coding_agent`.
- A test fork is drawn as a fork of the saved computer, with the patch arriving on a separate dotted line, because that is what happens.
- If results do not share a workload, data set and seed, the replay says they should not be compared.

## Pages

| Address | For | Holds |
| --- | --- | --- |
| `/` | everyone | the recorded run in short |
| `/evidence?tab=&case=` | everyone | replay, multiverse, comparison, plan, log |
| `/workspace` | owner | experiments, new plan, connections |
| `/experiment?id=&tab=&case=` | owner | the same five views, live, with approve, start and cancel |
| `/memory` | owner | search of recorded failures |

Below 1024 pixels the multiverse is a list. Above it, the reader can switch between map and list. Tables become one block for each timeline below 768 pixels.

## Sample data

`apps/web/fixtures/` is typed against the contract and marked mode `fake`. Only `npm run build:fixtures` can reach it, and that build carries a yellow "Sample data" banner on every page. Nothing in `src/` imports it, and `test/build/production.test.ts` searches the production output for it. Add `?sample=win`, `no-winner`, `tie`, `inconclusive`, `running`, `approval`, `cancelled`, `failed`, `empty`, `error` or `offline` to choose a state.
