# What a field may carry

Four rules, each learned from a defect that shipped tonight, each cheap to check and expensive to find.
They are about the boundary between the API and a screen, which is where the same class of defect keeps
arriving in a new costume.

## 1. A field the screen renders is a code or a number, never a sentence

`operational_health.service_state()` built `configured_detail` as an English sentence - "Real ETA
credentials are configured." - and the ETA and EDA rows rendered it straight through, on an Arabic page,
where it cannot be translated, cannot be styled, and reads as a bug.

The API cannot know the reader's language. It sends the code (`eta: "credentials_configured"`); the
dictionary composes the sentence, which is the only layer that knows whether the reader is reading Arabic
or English, and the only layer that can be changed without a deploy.

## 2. A name is resolved by the server

Three fields now, and the reason is the same each time:

- `created_by_name` on a parked sale
- `closed_by_name` on a cash session
- `medication_name` on a shortage row

**A till cannot resolve a uuid.** `/api/v1/users` needs `settings.users`, which a cashier does not hold, so
a client-side lookup fails for exactly the person standing at the counter. The server has the name and
sends it beside the id; the screen prints it.

If a screen needs a human-readable fact about another record, the API sends it. A screen that would have
to open a second endpoint to name something is a screen that will fail for the role that needs it most.

## 3. A closed set is an enum on the server and a union on the client

`ReadinessCheck.action` was `string | null`, so `satisfies SetupReadiness` could not reject an action the
server has no way to send - and a fixture carried `action: 'printer.test'` for as long as it existed.
There is no such action; `printer.test_printed` is an AUDIT event name. The harness drew a button the
product cannot produce, through a typecheck.

`ReadinessAction` is now the ten `ACTION_*` constants from `services/first_run_readiness.py`, one for one.
A new action on the server is a line in the union, and a check that offers one the server does not have is
a compile error rather than a frame nobody shot.

## 4. A fixture is typed from the API's own signature

Three fixtures tonight modelled something the API cannot produce: a DDI route that returned a bare body
where the other 41 return an envelope; a readiness fixture carrying no `tax_credentials` check, so
`setup/page.tsx:722` never rendered the tax row in any frame; and product names in an alert type that has
none.

A fixture that invents a field makes a screen look right for a reason the product cannot reproduce, and
the assertion passes on a payload the server will never send. `satisfies <ApiType>` on the entry is the
guard - and it only guards the fields the type actually narrows, which is why rule 3 exists.

**The rule that covers all four:** type the fixture from the API's own signature, not from what the screen
appears to read. Where the screen reads a field the signature does not narrow, narrow the signature.

## 5. A name that claims provenance must have it

A `.orig` file beside the file it is the pre-merge copy of (tracked, 257 lines against the merged 403,
no conflict markers, greps first); a build id stamped `-dirty`; a database field re-stamped with the
current time; a filename carrying a short sha that is not the commit it was produced from.

All four are one mistake: **a name asserting where a thing came from, when it came from somewhere else.**
The artefact answers a question about a tree it was not built from, and the answer is more convincing than
no answer at all, which is why it costs more time than the absence would.

The cure is the same in every case: derive the name from the thing itself, and refuse to write one you
cannot read back.

## 6. A handler that catches a database error must not roll back a transaction it does not own

`cashier_service` caught the unique violation on `uq_cash_sessions_open_per_till` and called
`session.rollback()` - which destroyed the caller's whole transaction and left the pooled connection
mid-abort. The result was a 500 where the code intended a 409 naming the drawer, and a connection that
failed the next request on that pool slot.

A savepoint is the boundary: `async with session.begin_nested()` around the INSERT, so the refusal undoes
its own statement and nothing else. The pre-check is not a substitute - it loses a race with the
constraint it is checking - so the constraint is the authority and the savepoint is what makes catching it
safe.

## 7. A field the service returns must be declared by the route's response model

FastAPI answers with the response model, not with the dict the handler returned: a key the model does not
declare is dropped, silently, with a 200. Twice on 2026-12-25. `till_day_report` computed a
`supplier_payments` block and `TillDayReportData` did not declare it, so the counter's card could never
print a supplier line while the API looked healthy. Hours later a `signing_kid` was added to the licence
state and to `public_view`, and `LicenseStatusData` did not declare it either.

The contract gate cannot see this, and that is the point: `check-api-contract.mjs` builds the contract
from `app.openapi()`, which is derived from the models, so a contract built from the models can never
disagree with them. The comparison has to happen at the boundary, and now does:
`apps/api/tests/test_response_model_covers_service_keys.py` reads each route's response model and the dict
its service returns and fails naming the route and the dropped keys. It prints how many routes it
compared and how many it could not resolve, so a green says what it measured.

So: **a new field on a route means the model declares it, in the same commit.** The test is the check; this
paragraph is the reason it exists.
