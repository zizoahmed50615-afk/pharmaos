"""A B2C receipt at or above the national-ID threshold must name the buyer.

ETA rejects a receipt for a person that carries no national ID once the total reaches its
threshold, so the refusal is what keeps a sale from being printed and then bounced. The figure
is a Settings field (`eta_national_id_threshold`) because ETA sets it, not this product: these
tests pin that the declared field decides, on both sides of the line, and that a named buyer is
carried through untouched.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from pharmaos_api.config import get_settings
from pharmaos_api.services.compliance import eta_adapter as port
from tests.test_eta_seller_block import PAYLOAD, SettingsRow


def _scaled(amount: str) -> dict:
    """The same receipt as PAYLOAD, with one line totalling `amount`."""
    line = dict(PAYLOAD["lines"][0], quantity="1.00", unit_price=amount, line_total=amount)
    return dict(
        PAYLOAD,
        lines=[line],
        totals={"net": amount, "tax": "0.00", "discount": "0.00", "total": amount},
    )


def _build(payload: dict | None = None) -> dict:
    seller = port.seller_from_settings(SettingsRow(), device_serial="HWID-1")
    return port.build_receipt(
        dict(payload or PAYLOAD, seller=seller), uuid="u" * 64, previous_uuid=""
    )


def test_the_declared_default_refuses_a_large_walk_in(monkeypatch: pytest.MonkeyPatch) -> None:
    """No override: the shipped 150000 EGP default is what decides, on both sides of it."""
    assert get_settings().eta_national_id_threshold == Decimal("150000")
    with pytest.raises(port.EtaAdapterError, match="national ID"):
        _build(_scaled("150000.00"))
    assert _build(_scaled("149999.99"))["buyer"] == {"type": "P"}


def test_a_configured_threshold_moves_the_refusal(monkeypatch: pytest.MonkeyPatch) -> None:
    """The figure is a setting, so a deployment can move it without a release."""
    monkeypatch.setattr(get_settings(), "eta_national_id_threshold", Decimal("100"))
    with pytest.raises(port.EtaAdapterError, match="national ID"):
        _build(_scaled("100.00"))
    assert _build(_scaled("99.99"))["buyer"] == {"type": "P"}


def test_a_named_buyer_is_carried_at_any_total() -> None:
    payload = _scaled("150000.00")
    payload["buyer"] = {"type": "P", "id": "29001011234567"}
    assert _build(payload)["buyer"]["id"] == "29001011234567"
