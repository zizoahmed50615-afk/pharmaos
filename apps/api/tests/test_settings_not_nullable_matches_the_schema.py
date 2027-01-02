"""NOT_NULLABLE must equal the form fields the settings row cannot hold NULL for.

`lib/settings-patch.ts` keeps a hand-written set of the form fields that cannot be cleared, because
the API answers a null on those with a 422 naming the field. Nothing ties that set to the model, so
the day somebody adds a non-nullable column the set drifts and the original defect comes back for
one field.

The two directions fail differently and the messages say which is which:

- a name in the set that is not a non-nullable form field is a DEAD ENTRY: the screen sends a raw
value where it could send null, and that one field will not clear; - a non-nullable form field
missing from the set is the DANGEROUS one: the screen sends null, the API correctly refuses, and the
manager meets a required field that will not accept being emptied.

The comparison is over the intersection with the form's own keys: the row also carries non-nullable
columns that are not form fields at all (branch_id, created_by, the id), so exact equality would
fail on a correct tree.
"""

import pathlib
import re

from pharmaos_api.models import Settings

WEB = pathlib.Path(__file__).resolve().parents[3] / "apps" / "web" / "src"
PATCH = WEB / "lib" / "settings-patch.ts"
API = WEB / "lib" / "api.ts"


def _form_keys() -> set[str]:
    source = API.read_text(encoding="utf-8")
    start = source.index("export interface BranchSettings {")
    body = source[start : source.index("}", start)]
    keys = set(re.findall(r"^\s{2}(\w+)\??:", body, re.M))
    assert keys, "could not read BranchSettings; the gate is blind"
    # SettingsForm omits these and adds the discount rate as text.
    keys -= {"id", "branch_id", "max_discount_percent"}
    keys.add("max_discount_percent")
    return keys


def _declared_not_nullable() -> set[str]:
    source = PATCH.read_text(encoding="utf-8")
    start = source.index("const NOT_NULLABLE = new Set<keyof SettingsForm>([")
    body = source[start : source.index("]);", start)]
    names = set(re.findall(r"'([a-z_]+)'", body))
    assert names, "could not read NOT_NULLABLE; the gate is blind"
    return names


def _model_not_nullable() -> set[str]:
    return {
        column.name
        for column in Settings.__table__.columns
        if not column.nullable and not column.primary_key
    }


def test_the_set_matches_the_schema_over_the_form_fields() -> None:
    form = _form_keys()
    declared = _declared_not_nullable()
    model = _model_not_nullable()

    dead = sorted(declared - (model & form))
    assert not dead, (
        "dead entries in NOT_NULLABLE: "
        f"{dead}. Either the column is now nullable, or it is not a form field at all."
    )

    missing = sorted((model & form) - declared)
    assert not missing, (
        "non-nullable form fields missing from NOT_NULLABLE: "
        f"{missing}. The screen will send null for these, the API will refuse with a 422, and the field "  # noqa: E501 - string or docstring content that must stay character-for-character; wrapping it would change the value
        "will read as one that cannot be cleared."
    )
