"""Making a customer in a test now takes two rows: the person, then the account on them.

Since PDPL (migration 20261220000400) the identifiers - name, phone, national ID, notes -
live on `data_subjects` and `customers.subject_id` points at them. A test that writes
`Customer(name=...)` is writing a column that no longer exists, so the fixtures go through
here instead: one place to change if the shape moves again.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from pharmaos_api.models import Customer, DataSubject


async def new_customer(
    session: AsyncSession,
    name: str,
    phone: str | None = None,
    **fields: object,
) -> Customer:
    """A person plus their account. Flushed so the caller has real ids to use."""
    subject = DataSubject(full_name=name, phone=phone)
    session.add(subject)
    await session.flush()
    customer = Customer(subject_id=subject.id, **fields)
    session.add(customer)
    await session.flush()
    return customer
