"""THE SHIM MUST BE INSTALLED IN THE QA DATABASE, AND ITS WORLD MUST REACH A CONNECTION.

test_qa_shim_is_qa_only.py proves the production migration set never installs the shim. Nothing
proved the QA set did: a shim that was never installed and a shim that grants permissively look
identical from the outside - both leave every user with exactly the branches the test granted, and
a run in the permissive world would report that as "the shim is on" while measuring the real rule.

These two tests read the installed database, not the file that was supposed to install it, and they
read the setting off a connection the app opened - the same path the shim's trigger sees.
"""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import (
    _QA_PERMISSIVE_VALUE,
    _QA_STRICT_SETTING,
    _SHIM_TRIGGERS,
    _STRICT_BRANCH_MODE,
)


async def test_the_shim_function_and_its_triggers_are_installed(db_session: AsyncSession) -> None:
    # to_regprocedure ANSWERS WITH A regprocedure, and asyncpg hands that back as its TEXT form -
    # 'qa_grant_user_branches()' - not as the oid integer `pg_proc.oid` is compared against. Binding
    # that text made the query raise DataError ("an integer is required") on the runner, so the
    # comparison is done in SQL, where the cast happens on the database's own terms.
    body = (
        await db_session.execute(
            text("SELECT prosrc FROM pg_proc WHERE oid = to_regprocedure(:name)"),
            {"name": "qa_grant_user_branches()"},
        )
    ).scalar()
    assert body is not None, (
        "the QA branch-membership shim is not installed in this database: the session fixture "
        "that installs it did not run, or ran against another database"
    )
    assert _QA_STRICT_SETTING in body, (
        "the installed shim body does not read the QA setting, so it is an older copy that cannot "
        "be switched off"
    )
    rows = (
        (
            await db_session.execute(
                text(
                    "SELECT tgname FROM pg_trigger WHERE NOT tgisinternal AND tgname = ANY(:names)"
                ),
                {"names": list(_SHIM_TRIGGERS)},
            )
        )
        .scalars()
        .all()
    )
    assert set(rows) == set(
        _SHIM_TRIGGERS
    ), f"the shim's triggers are not all installed (present: {sorted(rows)})"


async def test_a_connection_carries_the_world_this_run_measures(
    db_session: AsyncSession,
) -> None:
    value = (
        await db_session.execute(text(f"SELECT current_setting('{_QA_STRICT_SETTING}', true)"))
    ).scalar()
    if _STRICT_BRANCH_MODE:
        assert value != _QA_PERMISSIVE_VALUE, (
            f"a connection reads {_QA_STRICT_SETTING}={value!r} while the run says STRICT: the "
            "shim's grants would fire and every user would hold every branch"
        )
    else:
        assert value == _QA_PERMISSIVE_VALUE, (
            f"a connection reads {_QA_STRICT_SETTING}={value!r} while the run says PERMISSIVE: the "
            "shim's grants would not fire and the legacy tests would measure the real rule"
        )
