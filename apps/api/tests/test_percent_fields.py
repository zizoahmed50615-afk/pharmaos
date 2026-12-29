"""One type for a rate, everywhere, and this is what keeps it that way.

A percentage is a number on the wire. The two decimals a screen shows are the screen's, and the
two decimals a CSV carries are the CSV formatter's - an API that sends `"33.33"` has decided
something the client should decide, and every consumer then has to parse it back. That is not
theory: the web was calling `Number(margin_percent).toFixed(1)` in two places, undoing the string
the API had built for it.

The state this replaces had 27 rate fields on the wire, 16 of them strings and 11 numbers, with
three functions called `_pct` returning two different types. Nothing failed, because a string and a
number both render. So this test walks the response models and fails when a field whose NAME says
rate, percent, pct or ratio is declared as a string on the wire.

Money is not covered, on purpose: an amount stays a string, because a decimal amount that goes
through a float loses cents. The rule is about rates, and the name is what tells them apart.
"""

from __future__ import annotations

import re
import types
import typing
from typing import Any, get_args, get_origin

from pydantic import BaseModel

from pharmaos_api.harness_contract import iter_operations
from pharmaos_api.main import app

#: A field name that says "this is a rate". Anchored on the end so `rate_limit_per_minute` and
#: `duration` are not swept up - a name is only evidence when the word is the last one.
RATE_NAME = re.compile(r"(^|_)(pct|percent|rate|ratio)$", re.IGNORECASE)

#: Money that happens to sit beside a rate and is NOT covered: amounts stay strings.
_NOT_A_RATE = frozenset({"discount_amount", "discount_total", "manual_discount"})


def _string_annotations(annotation: Any) -> bool:
    """True when the annotation is `str` or a union whose only non-None member is `str`."""
    if annotation is str:
        return True
    members = (
        list(annotation.__args__)
        if isinstance(annotation, types.UnionType)
        else list(get_args(annotation)) if get_origin(annotation) is typing.Union else []
    )
    if not members:
        return False
    non_none = [member for member in members if member is not type(None)]
    return len(non_none) == 1 and non_none[0] is str


def _walk(model: Any, *, path: str, found: list[tuple[str, str]]) -> None:
    if isinstance(model, type) and issubclass(model, BaseModel):
        for name, info in model.model_fields.items():
            field_path = f"{path}.{name}" if path else name
            if (
                RATE_NAME.search(name)
                and name not in _NOT_A_RATE
                and _string_annotations(info.annotation)
            ):
                found.append((field_path, str(info.annotation)))
            _walk(info.annotation, path=field_path, found=found)
        return
    origin = get_origin(model)
    if origin is list:
        for arg in get_args(model):
            _walk(arg, path=path, found=found)
        return
    members = (
        list(model.__args__)
        if isinstance(model, types.UnionType)
        else list(get_args(model)) if origin is typing.Union else []
    )
    for member in members:
        _walk(member, path=path, found=found)


def test_no_response_model_declares_a_rate_as_a_string() -> None:
    offenders: list[str] = []
    checked = 0
    for operation in iter_operations(app):
        if not operation.declares_a_shape:
            continue
        checked += 1
        found: list[tuple[str, str]] = []
        _walk(operation.response_model, path="", found=found)
        for field_path, annotation in found:
            offenders.append(f"{operation.key}: {field_path} is {annotation}")
    assert (
        checked > 250
    ), f"only {checked} typed operations were walked - the surface walk is broken"
    assert not offenders, (
        "these response models declare a rate as a string. A rate is a number on the wire: the "
        "screen formats it with formatPercent and the CSV formatter formats its own columns to two "
        "decimals. If one of these is genuinely text, it is not a rate and should not be named "
        "like one:\n  " + "\n  ".join(offenders)
    )
