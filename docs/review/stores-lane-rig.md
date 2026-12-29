# Stores lane: the rig behind the inventory frames

Written to live in the branch rather than in `/tmp`, which does not survive between runs.
No credentials here: the local rehearsal users and their passwords are in the lane's notes, and
the push token is read from the vault at push time, never from a file in this repo.

## What has to be running

| Piece      | How                                                                                                                      | Notes                                                                                                                                                                                                          |
| ---------- | ------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Postgres   | PG 16.2 from the zonky binaries at `/tmp/pgz/bin`, data `/tmp/rehearsal`, port 5433, db `pharmaos`, user `postgres`      | pgserver's own PG has no `pgcrypto`; the zonky build does. Clients from pgserver's `pginstall/bin`.                                                                                                            |
| Migrations | `python tools/apply-migrations.py`                                                                                       | 155 on this tree.                                                                                                                                                                                              |
| API        | `PYTHONPATH=apps/api/src DATABASE_URL=postgresql+asyncpg://… setsid /tmp/api-venv/bin/python /tmp/api-launch.py` on 8000 | **The venv has `asyncpg`, not psycopg.** `+psycopg` fails with `ModuleNotFoundError` and `+psycopg2` fails with "requires an async driver". This cost half an hour and two wrong frames.                       |
| Licence    | `pharmaos_license_cli issue …` then `POST /api/v1/license/activate` with the raw file body                               | The launcher trusts the rehearsal key plus a locally generated issuer key (kid `60ffd149`).                                                                                                                    |
| Web        | `PHARMAOS_API_INTERNAL_URL=http://127.0.0.1:8000 npx next start -p 3100`                                                 | A server already bound to 3100 keeps serving its **own** build: kill it before every shoot, or the frames silently come from the previous commit. `BUILD_ID` ending `-dirty` means the tree is not the commit. |

## Failure rig

API on 8001 plus a proxy on 8000 failing one path, so every other route answers and only the read
under test fails. The screen must then be judged on its own error branch, not on a dead stack.
**A frame shot against a stack that is down is a frame of the rig, not of the product, and it must
not be sent.**

## Fixture

400 demo medications (`tools/dev-seed/seed_demo_catalog.py`), 356 stock rows all received through the
product's own `receive_batch`, 8 batches back-dated past their date: 6 swept, **2 left unswept and
active** (the state between a batch expiring and somebody pressing the sweep). Pin it for the whole
pack: a sweep or a date boundary mid-run makes every frame-to-frame comparison unsound.

## Frames

The instrument drives CDP against the running server and writes a `.png` plus a `.json` sidecar.
The commit, tree and build id are read **by the script** from `git rev-parse` and `.next/BUILD_ID` at
the moment of the shoot, so a provenance line cannot be typed from memory. Every target figure is an
`elementFromPoint` hit test at that scroll position; a sidecar's `under44` counts DOM controls, which
is not the same number and is not the one to quote.

## Open

- The load-failure frames (generic 500 and one server message that names a field) were not shot
  because the API came back with `E-LIC-008` on every authed call and activation answered a generic
  system error. If that reproduces on a healthy stack it is a defect on the first-run path.
- Not shot: the batches drawer, the dialogs, the viewer failure frame.

## The licence, and the chain-writer credential (found 2026-12-19, 22:02)

`POST /api/v1/license/activate` needs a **chain-writer** credential. The serving process is not
allowed to write the audit chain it is audited by, so the append runs as a `chain_writer` login that
can `INSERT` on `license_clock_events` and nothing else. Without it, activation raises

    no chain-writer credential on this device: run migrate so role provisioning can create the
    chain_writer login (migration 20261212002100)

and answers a generic `E-SYS-001` to the client. `config.resolved_chain_writer_url` reads
`PHARMAOS_CHAIN_WRITER_URL` as an explicit override, which is how the rig gets one:

    PHARMAOS_CHAIN_WRITER_URL=postgresql+asyncpg://chain_writer:<pw>@127.0.0.1:5433/pharmaos

The credential is otherwise meant to come from role provisioning at migrate time and be held in the
device keystore, which on a bare sandbox is unavailable ("OS keyring unavailable while reading
TILL_GATEWAY_TOKEN"). **Whether a first install at a pharmacy is expected to have this credential is
the open question, and if the answer is no then the setup wizard's licence step is missing a step.**

### What happens after a failed activation

On this rig the licence state file under `apps/api/license-state/` was missing, and the next
activation appended two `rollback_detected` events (`statefile:mac`, `statefile:wiped`) and a
`state_changed → tamper` to `license_clock_events`, then returned `status: tamper`. Every authed call
after that answers `E-LIC-006 "License integrity check failed"`, and nothing in the UI offers a way
back. The state file was gone because of the sandbox, so this is **not** claimed as a product defect
— but the behaviour is worth a deliberate test on a healthy install: a missing or rolled-back state
file locks the till with no in-product recovery.

## Two traps that bite every lane, both found the hard way

1. **Launch the API from the repo root and its licence state lands at the repo root.** `apps/api/license-state/`
   is ignored; `license-state/` was not, so a device's licence high-water mark got tracked and would have been
   committed into the product repo. `.gitignore` now covers both. **A licence artefact in a source tree is worse
   than an untidy tree: an install that inherits one inherits somebody else's clock, and its tamper check can
   then fire on a device that did nothing.**
2. **A server already bound to 3100 keeps serving its own build.** Kill it before every shoot, or the frames
   silently come from the previous commit and the sidecar names the commit you think you are on. `BUILD_ID`
   ending `-dirty` is the build telling you the tree is not the commit - and it goes `-dirty` whenever a
   tracked runtime file (the high-water mark) has been rewritten since the last checkout.

## The LTR rule, as a rule rather than three fixes

**A value that must read as written gets its own LTR run.** It has three members on this screen and
the fourth case will not look like any of them:

- **signed days-left**: the string is `-45` and an RTL cell renders `45-`, which reads as a range or a
  stray hyphen;
- **ISO dates**: the same `2026-11-30` rendered as `30-11-2026` in one place and as written in another,
  two shapes for one fact;
- **arithmetic in a parenthetical**: «كمية الطلب المقترحة 30 (0 – 30)» is the string `(30 − 0)` reordered
  by bidi, so a subtraction reads as a range with a cap the product does not have. **A frame can only
  show what the algorithm did; only the source says what was meant**, which is why this one survived
  a seat reading the pixels correctly.

The test is not "does it look wrong in Arabic" - all three looked plausible. The test is **"is this
value a token the reader must transcribe exactly"**, and if it is, it gets the LTR run.

## A dialog that "cannot be submitted" that can be

Three readings of the same receive dialog at 390, and only the third survived measurement:

1. **"The buttons are outside the panel."** They are outside the _panel's_ box at scroll top, and the
   panel's own `scrollHeight == clientHeight`, so scrolling the panel does nothing. **The scroller is
   one level in**: `Modal` renders `ScrollBody` with an inner `min-h-0 flex-1 overflow-y-auto` div,
   measured at **scrollHeight 968 / clientHeight 623**. Scrolling _that_ puts «إلغاء» and
   «استلام مخزون» at y 711–755, inside a panel whose bottom is 781, inside an 844 viewport.
   **Reachable.** The lesson: identify the scroll container by name before concluding a control is
   unreachable, and never scroll the panel and call it the body.
2. **"A fade mask is dimming the footer."** Plausible, and the `VerticalFade` in `ScrollBody` is real.
   Not the cause here.
3. **"The primary is disabled."** `disabled: true`, `color: rgb(91,102,117)`, white background — the
   submit of an empty form. **The 1.58:1 the seat measured is a disabled control**, and the finding
   that survives is the one the programme already has a class for: **a disabled control with no stated
   reason.**

**What is left is discoverability, not reachability**: the dialog opens at scroll top with its actions
below the fold, and the actions are not sticky. The panel's own comment says the sticky action row is
the point of the composition; on this dialog it is not sticky.
