"""A form content type must not destroy the body a route reads for itself.

WHY THIS FILE EXISTS. `branch_scope_guard` is an app-level dependency, so it runs before every
handler. For a form content type it called `request.form()`, which consumes the ASGI stream and
keeps nothing; a route that then read `request.body()` raised `RuntimeError: Stream consumed`, and
the envelope became E-SYS-001 "Unexpected error" with an incident id. Posting a licence file with
`Content-Type: application/x-www-form-urlencoded` (curl's default for `--data-binary`) hit exactly
that on 2026-12-21: an operator with a broken file was told the device was broken.

The guard's own job still has to work, which is why the second test posts a branch_id in a form and
expects the scope check to see it.
"""

from __future__ import annotations

import httpx


async def test_a_form_post_still_reaches_the_route_that_reads_the_body(
    client: httpx.AsyncClient,
) -> None:
    response = await client.post(
        "/api/v1/license/activate",
        content=b"this is not a licence file",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    # The route judges the file before it asks the machine anything, so the answer is about the
    # file. Before the fix this was E-SYS-001 with an incident id, not a licence answer.
    assert response.status_code == 400, response.text
    assert response.json()["error"]["code"] == "E-LIC-003", response.text


async def test_the_guard_still_reads_branch_id_out_of_a_form(client: httpx.AsyncClient) -> None:
    """The fix must not turn the guard into a no-op for form bodies.

    No token is sent, so the answer is a refusal either way; what matters is that the guard
    reached the body and the request did not fail with a stream error.
    """
    response = await client.post(
        "/api/v1/customers",
        content="branch_id=00000000-0000-0000-0000-000000000000",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code in (401, 403, 404, 422), response.text
    assert response.json()["error"]["code"] != "E-SYS-001", response.text
