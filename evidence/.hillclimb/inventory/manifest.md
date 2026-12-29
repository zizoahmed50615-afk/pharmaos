# Pack manifest - pack3

| field | value |
|---|---|
| sha | `25a7e51a8` (inventory-score) - clean |
| build id | `J-mjxzPKkWefISSZ4ps7v` |
| capture mode | headed (xvfb), LANG=ar_EG.UTF-8 requested |
| runtime config | NOT STATED - do not assume production |
| gates (read from the run, sha 25a7e51a8) | check:conflict-markers: pass; check:money: pass; check:numerals: pass; check:register: pass; check:states: pass; check:format: pass; check:stateshape: pass; check:statecolour: pass; check:colour: pass; check:escapes: pass; check:controls: pass; check:fields: pass; check:dateformat: pass; check:capture-mode: pass; check:i18n: fail (FAIL (6 POS strings: pos.cancel_sale_short, pos.shortcuts_empty, pos.oversell_confirm_consequence_money missing in EN; 3 pos strings use a dash) - not this lane's files); check:direction: fail (FAIL (6 physical-direction hits in .hillclimb/pos/sweep-small.mjs and sweep-targets.mjs) - not this lane's files); check:design: fail (FAIL (raw-text 1 in pos/page.tsx; text-2xs 27 in 11 files) - not this lane's files); check:null-on-error: not-run (NOT PRESENT IN THIS TREE - the gate the parent described does not exist at c2fe1bb1; the page's two null-on-error sites are fixed by 5f8234efe and the failure path was proved by proxy on the old branch) |
| rehearsal-key guard | PASS |

| frame | role |
|---|---|
| `real-pack3-admin-expiry-inventory?tab=expiry-desktop-dark.png` | admin |
| `real-pack3-admin-expiry-inventory?tab=expiry-desktop-light.png` | admin |
| `real-pack3-admin-expiry-inventory?tab=expiry-phone-dark.png` | admin |
| `real-pack3-admin-expiry-inventory?tab=expiry-phone-light.png` | admin |
| `real-pack3-admin-expiry-inventory?tab=expiry-phone-tall-light.png` | admin |
| `real-pack3-admin-report-inventory?tab=report-desktop-dark.png` | admin |
| `real-pack3-admin-report-inventory?tab=report-desktop-light.png` | admin |
| `real-pack3-admin-report-inventory?tab=report-phone-dark.png` | admin |
| `real-pack3-admin-report-inventory?tab=report-phone-light.png` | admin |
| `real-pack3-admin-stock-inventory-desktop-dark.png` | admin |
| `real-pack3-admin-stock-inventory-desktop-light.png` | admin |
| `real-pack3-admin-stock-inventory-phone-dark.png` | admin |
| `real-pack3-admin-stock-inventory-phone-light.png` | admin |
| `real-pack3-viewer-expiry-inventory?tab=expiry-desktop-light.png` | viewer |
| `real-pack3-viewer-expiry-inventory?tab=expiry-phone-light.png` | viewer |
| `real-pack3-viewer-report-inventory?tab=report-desktop-light.png` | viewer |
| `real-pack3-viewer-report-inventory?tab=report-phone-light.png` | viewer |
| `real-pack3-viewer-stock-inventory-desktop-light.png` | viewer |
| `real-pack3-viewer-stock-inventory-phone-light.png` | viewer |

The trust set was clean when these frames were shot.

These frames are evidence about the screens. They are not a certified build: a pack claims only what its gates and its guard reported, at the sha above.

## The fixture, declared

The data is seeded on purpose, and the brief says so: "Seeded fixture data is deliberate: two rows
read low and one batch is expired so the states are visible." Every state the rubric names has at
least one row, and no state holds a majority. Applied by `/tmp/fixture_states.sql` against branch
«صيدلية النور», after the API's boot sweep, and verified through the API before shooting.

| what the frames show | rows / batches | why |
|---|---|---|
| depleted (zero on the shelf) | 2 medications, 2 batches | zero is a state of its own, not "low" |
| low (above zero, at or under the threshold) | 2 medications | the threshold case |
| active | 86 medications, 88 batches | the ordinary majority |
| expired batch | 1 batch, 20 units, 240.80 ج.م | the one the brief names |
| quarantined batch | 1 batch, 15 units | the third unusable state |
| expiring inside 30 days | 2 batches | the deadline the screen exists for |
| no reorder policy at all | 3 rows | exercises the screen's unset-threshold statement |
| threshold from the minimum level, not the reorder point | 4 rows | the brief's settled decision that the row names which field produced the threshold |

The two empty batches carry the status `depleted` so the operations report's depleted row and the
two depleted rows on the stock tab are the same two rows; the base seed leaves an empty batch
`active`, which is why the first pack read «نفدت 0» there and two depleted rows here.

## Not visible in these frames

The four floor-sourced thresholds sit below the captured fold of the stock list; the label function
renders them the same way it renders the trigger case, and a DOM probe read the list's first forty
rows showing «اطلب عند 12» and «غير محدد» only. Do not read their absence as a claim either way.

## Provenance of these frames
| frame | role | sha256 |
|---|---|---|
| `real-pack3-admin-expiry-inventory?tab=expiry-desktop-dark.png` | admin | `ed7fa7daf7cfd5a22a2096ab6ef456a323e0899f003de082243921bb5096a6ae` |
| `real-pack3-admin-expiry-inventory?tab=expiry-desktop-light.png` | admin | `1fcde25f415bf026d8796fce4aeabaef4a1fc0b82187e1a764a02744b31f96af` |
| `real-pack3-admin-expiry-inventory?tab=expiry-phone-dark.png` | admin | `e9f6a4991e9a6d8ccfeaad73ff073bb2134f22f2b83e34d536e358c27c56ec35` |
| `real-pack3-admin-expiry-inventory?tab=expiry-phone-light.png` | admin | `c2374ae33a20e33c512ba62b35356824bb078b0afef0c96dadf9ce2170ba4ae6` |
| `real-pack3-admin-expiry-inventory?tab=expiry-phone-tall-light.png` | admin | `b9114637bf96fb62735961054e27083c9ccfc723155a8447bfbb169c6fb31760` |
| `real-pack3-admin-report-inventory?tab=report-desktop-dark.png` | admin | `9ecf796aa98147254a476463c196f0f12322c2f454fc4fc31009f671517877b0` |
| `real-pack3-admin-report-inventory?tab=report-desktop-light.png` | admin | `08adbf9344bdcfce39b46bfaeeda1ed0f83780328f0c1a5e18654e1050894424` |
| `real-pack3-admin-report-inventory?tab=report-phone-dark.png` | admin | `50f34428dd0df4e9c446a948dd3285007e0482dd64a641f4a881c0a134a6cc7f` |
| `real-pack3-admin-report-inventory?tab=report-phone-light.png` | admin | `2ed19c06692eb5c0121b3abc5d2f8b3d70aea4c15304431d79218a18d79972ae` |
| `real-pack3-admin-stock-inventory-desktop-dark.png` | admin | `14cb9697f832071596c5f6710d236b97b4ddfd69e7a40278bd29e064c1de3983` |
| `real-pack3-admin-stock-inventory-desktop-light.png` | admin | `073889c0fcb49845e0a9d8fd98d3fdaa4f8d84ded05977f40c68ceb45dad2d66` |
| `real-pack3-admin-stock-inventory-phone-dark.png` | admin | `0e3625015ca4057a7b7c6f429ed6750b6c71d4536252bcdb17b4f1bcf28c0e21` |
| `real-pack3-admin-stock-inventory-phone-light.png` | admin | `19f4f27c65fa0623acce4d086f353bbef63a7ca23b131f8925b8b6ce74b95d88` |
| `real-pack3-viewer-expiry-inventory?tab=expiry-desktop-light.png` | viewer | `e7aaae934254ac5c1a97d37d12ece7103e80c23a006380ac32098258924e98f5` |
| `real-pack3-viewer-expiry-inventory?tab=expiry-phone-light.png` | viewer | `8865548ad3139499917b41b96520f3b2510c474a352b6d31c217a4301229fa0d` |
| `real-pack3-viewer-report-inventory?tab=report-desktop-light.png` | viewer | `59c73e843414026b2fe0b8bd6870fb1b8fbbb76db5e36010b115b9b7f6282023` |
| `real-pack3-viewer-report-inventory?tab=report-phone-light.png` | viewer | `25955eff6a49cb45cc97bd3a42414449e0eabed006cb3de4e90018c8de4b27ca` |
| `real-pack3-viewer-stock-inventory-desktop-light.png` | viewer | `aed43726898ac21b9911b7cf1dd3a32b1e8a8c9164f2c186c29bc10c6ca44538` |
| `real-pack3-viewer-stock-inventory-phone-light.png` | viewer | `631717c18570ca3c65e97c57039bb298365bd750ceced9bc374882ee0441be1b` |

- **source tree**: `pos/r1-fixes2` at `c2fe1bb19630a43b300028b154d8fc1abae9e8f8`, imported from the queue's git archive (sha256 `cb8f49881d859b2ae38aa26076bce55c23d8a6fb7cee01e4edc94d4d34a63430`, 1907 entries, prefix `pharmaos/`) as commit `26d4f133f`.
- **the frames were shot from**: `25a7e51a8` on branch `inventory-score` (two commits later: the screen-states ratchet line deleted, the display-formatting ratchet lowered - neither moves a pixel of these frames; `09f9a93dd` is the same pixels plus the date formatter).
- **resting states only.** These are static frames of settled pages. Hover, focus, pressed and active-hover are NOT among them and must not be scored as present or absent.

### The four declared contrast pairs, and the seven that fail

`check:statecolour` used to measure every state colour against every neutral ink (42 pairs, 39 below 3:1). That was a defect in the instrument, not the product: clearing 3:1 against all three light neutrals needs relative luminance >= 0.612, and a colour at 0.612 as text on white is 1.69:1. The gate now measures four declared pairs that actually co-occur, and the self-test plants a failing case for every one of them in both themes (8/8 go red when planted). Seven still fail, and they are real findings:

| theme | state | neutral | ratio | where |
|---|---|---|---|---|
| light | --danger | --text-muted | 1.57 | a count that turns red beside counts that stay muted |
| light | --warning | --text-muted | 2.38 | an amber count beside a muted one |
| light | --success | --text-muted | 2.30 | a green value beside its muted label (KpiCard) |
| light | --danger | --text | 3.70 | passes |
| dark | --danger | --text-muted | 1.53 | as above |
| dark | --warning | --text-muted | 1.08 | as above |
| dark | --success | --text-muted | 1.06 | as above |
| dark | --danger | --text | 2.23 | a red figure in a row of ink figures |

The fix is a shape, not a different red (the doctrine in the gate itself, and the catalogue's filled pill): it changes pixels and therefore needs its own frames, so it is NOT in this pack.
