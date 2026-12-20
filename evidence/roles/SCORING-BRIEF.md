# /roles: what the four seats are scoring

Commit `ac9781a8`, branch `lane/roles`, base `ba83b0b2`. Every frame is stamped with its commit.

## What the frames are, before anyone scores them

**Every frame in this pack was rendered by the harness** - a vite build of the page's real components,
served from `page.html` with fixture answers for `/api/v1/roles` and `/api/v1/permissions`. **It is not
`next build` served by `next start`.** The bundle is a production-mode React build (`react-dom` is the
production build, not the development one) and the stylesheet is the app's own `globals.css` compiled by
the app's own postcss config, but the server behind it is the harness's fetch stub, not the API. A seat
that needs the API's own answers should say so and the lane will re-shoot against the real stack.

**Full viewport, uncropped, 1:1**: 1440x1000 and 390x844. Light and dark. Nine states, 36 frames.

**The pointer caveat, because it applies to every number**: the harness browser reports no pointer at all,
so a capture at 390 is a **mouse** measurement at a phone's width. The 44px touch floor is proven only in
the target-size gate's emulated `pointer: coarse` mode, never in a frame.

## The states, and the frame that carries each

| state | file (light) | what it is |
|---|---|---|
| resting manager view | `R1populated-roles-desktop-light.png`, `...-narrow-light.png` | built-in role as grants, custom role as rows, Save disabled |
| a viewer | `R2viewer-roles-viewer-desktop-light.png` | no `settings.users`: both roles read-only, no create form |
| empty | `R3empty-roles-narrow-light.png` | no roles at all |
| failed read | `R4error-roles-narrow-light.png` | the read failed and the screen says so, with a retry |
| removal confirmed | `R5confirm-roles-deletable-desktop-light.png` | the dialog, naming the role |
| create refused | `R6createfail-roles-create-fails-scroll-to-narrow-light.png` | a 409, with the server's own Arabic refusal |
| create form at rest | `R7emptyform-roles-narrow-light.png` | Create disabled until both fields carry text |
| read that never answers | `R8loading-roles-desktop-light.png` | a spinner, not an empty list |
| **the screen at its real size** | `R9dense-roles-all-permissions-desktop-light.png`, `...-narrow-light.png` | **54 permission codes, 17 groups** - the fixture's eight is a sample |

## What each seat is asked

**Seat 1, visual and design.** Does the screen read as one thing? Is the hierarchy right - role, code,
badge, count, then its grants? At 54 codes, does the density hold at 1440 and is the phone's single column
usable? Does the dark theme carry the same hierarchy as the light one, or does a state expressed as a fill
disappear? **Score what is in the frames.**

**Seat 2, UX and flow.** Can a manager do the four jobs - read what a role grants, change a grant, create a
role, remove one nobody holds - without meeting a dead end or a control whose only outcome is nothing? Does
every state tell the truth: does the empty state read as empty, the failure as a failure, the loading as
loading, and the refusal as the thing the server actually said?

**Seat 3, accessibility, RTL and Arabic.** Is every pressable thing a target a thumb can hit (the column is
in `target-size-raw.json`)? Do the permission codes stay LTR inside an RTL row without dragging the Arabic
with them? Is the Arabic copy the register the rest of the product uses? Do the chips and the rows keep
their contrast in both themes?

**Seat 4, independent score.** One number out of 10, the sentence that justifies it, and **the single
finding that would move it most** - named with its frame and its commit, so the lane can fix that one thing
rather than argue with the number.

## What the seats should not score

- **The shell.** The tab strip, the header, the rail and the menu belong to the shell lane; the duplicate
  scan flags «الرئيسية» twice on every screen for that reason and it is declared in every state.
- **The word collision.** The page title «الأدوار والصلاحيات» and the label of the `settings.roles`
  permission are the same words. The permission that opens a page is named after the page; declared, not
  renamed, on the parent's ruling.
- **The fixture's eight codes.** `R9dense` is the screen's real size. A score taken on `R1populated` alone
  is a score of a sample.
