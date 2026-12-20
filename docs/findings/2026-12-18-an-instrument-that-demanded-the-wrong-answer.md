# An instrument that demanded the wrong answer

**18 December 2026. Branch `guard/rtl-states-format-numerals`, commit a77a8e47.**

Tonight's collection has two species in it. One is an instrument that measured nothing: nine gates written and
invoked by nothing, a gate that read a comment, a probe that read its own comment. This is the other, and it is
worse.

`apps/api/tests/licensing/test_license_rotation.py` asserted that the production trust set contained a
**development** keypair. The suite therefore required the defect. Fixing the defect turned the suite red, and a
red suite is the last thing anyone argues with - so the bug had a witness willing to testify that it was
intended behaviour.

## Before

```python
def test_baked_build_trusts_the_development_kid_and_reports_it() -> None:
    ring = vendor_key_ring()
    assert "2b5c2c97" in ring
    assert vendor_accepted_kids() == ring.kids()


def test_a_licence_signed_by_the_baked_development_key_still_opens() -> None:
    """The dev keypair is the only one baked today. Its files must keep working —
    that is the 'existing customer' case for the rehearsal device."""
    ring = vendor_key_ring()
    dev_key = Ed25519PrivateKey.generate()  # stand-in: we only prove the wiring
    raw = sign_payload(_fixed_payload(), private_key=dev_key, kid="2b5c2c97")
    # the stand-in key is not the baked one, so this file must be refused as a
    # signature failure, never as unknown_kid: the kid is trusted, the key is not.
    with pytest.raises(LicensingError) as excinfo:
        parse_license_file(raw, keys=ring)
    assert excinfo.value.reason == "bad_signature"
```

Read the docstring in the second one: _"The dev keypair is the only one baked today"_, and it asserts
`bad_signature` rather than `unknown_kid` - which is only reachable if the kid is trusted. Both tests fail
against a correct tree. Both would have been quoted as proof that the behaviour was intended.

## After

```python
def test_a_build_with_no_vendor_key_refuses_to_verify() -> None:
    assert vendor_key.VENDOR_LICENSE_PUBLIC_KEYS == {}
    assert vendor_accepted_kids() == ()
    with pytest.raises(Exception):
        vendor_key_ring()


def test_the_development_key_is_declared_dev_only() -> None:
    assert set(DEV_LICENSE_PUBLIC_KEYS) == {"2b5c2c97"}
    assert set(DEV_LICENSE_PUBLIC_KEYS) <= OUR_KIDS
    assert not set(DEV_LICENSE_PUBLIC_KEYS) & set(vendor_key.VENDOR_LICENSE_PUBLIC_KEYS)
```

## How far it reaches

Every one of the 29 remote branches carries the same file with the same assertion, because the licensing work
has one ancestor and nobody has had a reason to touch these two tests since:

```
origin/arch/function-dependencies      origin/gate/empty-input-refusals
origin/cert/merge-2acf602e             origin/design/primitives
origin/fold/one-transaction-onto-ui-pos-rounds  origin/ui-pos-rounds   ... 29 in all
```

The fix is on this branch. The other branches inherit it when the certified tip reaches them, not before.

## The rule this adds

A test is an instrument, and an instrument can hold a defect in place. Three shapes to look for, all present
here:

1. **It names a specific key, kid or account as required.** `assert "2b5c2c97" in ring` is a test asserting
   that a particular piece of production state exists. If that state is wrong, the test is wrong in the same
   direction.
2. **It asserts a count instead of an identity.** "Exactly one key" was my own first assertion, and it passes a
   one-entry ring holding a development key - which was the actual state of the tree. A count cannot tell the
   vendor's key from ours.
3. **It asserts the fallback.** Any test whose name or docstring contains "fallback", "still works", "keeps
   working" or "the only one baked today" is describing a compromise, and the compromise may be the bug.

The detector, when it is built, must fail on the property and not on the vocabulary - a rename dodges a word
list. The property is: _a test asserts that production trusts a key the repo can sign with._ That is checkable
against the same `OUR_KIDS` set the startup assertion uses, and it needs its own plant, because a guard on
tests is exactly the kind of guard that passes by finding nothing.

## One thing the instruction got wrong, and the shape that is better

The brief for this work said the dev keys move to `licensing/dev_keys.py` and nothing in the production import
graph reaches it. Taken literally, the startup assertion could not name the dev kids: importing them to refuse
them would put `dev_keys` in the production graph, and the import-graph check - correctly - fails on that. That
is what happened on the first run.

The answer is `licensing/known_ours.py`: the two kids as **IDs only, no key material**, imported by both the
assertion (to refuse them) and `dev_keys` (to declare them). The production graph can know which keys it must
not trust without carrying their PEMs. The refusal is a property of a list of names, not of the module that
holds the secrets.

## What is still unproven

`tests/test_vendor_key_trust.py` writes six cases for the startup assertion and **has not been run**: this
environment has no pydantic, so the assertion is proven by its shape here and by nothing else. Six cases
written and none executed is the same standing as nine gates written and none invoked. The API suite owns that
proof, and until it runs, the assertion is a claim with a test file next to it.
