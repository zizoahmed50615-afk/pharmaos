import asyncio, os, uuid, datetime as dt
import datetime as _dtmod
if not hasattr(_dtmod, 'UTC'):
    _dtmod.UTC = _dtmod.timezone.utc
from decimal import Decimal
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy import text
import sys
sys.path.insert(0, '/tmp/work/apps/api/src')

DDL = """
create table if not exists medications (id uuid primary key, trade_name text, trade_name_ar text, is_deleted boolean default false);
create table if not exists medication_batches (id uuid primary key, branch_id uuid, medication_id uuid, batch_number text, expiry_date date, status text, quantity numeric, is_deleted boolean default false);
create table if not exists data_subjects (id uuid primary key, full_name text);
create table if not exists customers (id uuid primary key, subject_id uuid);
create table if not exists invoices (id uuid primary key, branch_id uuid, invoice_number text, business_day date, created_at timestamptz, status text, customer_id uuid, is_deleted boolean default false);
create table if not exists invoice_items (id uuid primary key, invoice_id uuid, medication_id uuid, batch_id uuid, quantity numeric, qty_smallest numeric);
"""

async def main():
    uri = open('/tmp/pguri.txt').read().strip().replace('postgresql://', 'postgresql+asyncpg://')
    eng = create_async_engine(uri)
    S = async_sessionmaker(eng, expire_on_commit=False)
    b1, med, ds, cust = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    batch_a, batch_b = uuid.uuid4(), uuid.uuid4()
    inv1, inv2, inv3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with S() as s:
        for stmt in DDL.split(';'):
            if stmt.strip(): await s.execute(text(stmt))
        await s.execute(text("insert into medications values (:i,'Amoxi','أموكسيسيلين',false)"), {'i': med})
        await s.execute(text("insert into data_subjects values (:i,'سارة أحمد')"), {'i': ds})
        await s.execute(text("insert into customers values (:i,:s)"), {'i': cust, 's': ds})
        # TWO DELIVERIES OF THE SAME LOT
        await s.execute(text("insert into medication_batches values (:i,:b,:m,'LOT-9','2026-06-01','active',10,false)"), {'i': batch_a, 'b': b1, 'm': med})
        await s.execute(text("insert into medication_batches values (:i,:b,:m,'LOT-9','2026-09-01','active',5,false)"), {'i': batch_b, 'b': b1, 'm': med})
        # THREE INVOICES: one walk-in from batch A, one customer from batch B, ONE THAT CARRIED BOTH (split line)
        await s.execute(text("insert into invoices values (:i,:b,'INV-1','2026-12-01',now(),'completed',null,false)"), {'i': inv1, 'b': b1})
        await s.execute(text("insert into invoices values (:i,:b,'INV-2','2026-12-02',now(),'completed',:c,false)"), {'i': inv2, 'b': b1, 'c': cust})
        await s.execute(text("insert into invoices values (:i,:b,'INV-3','2026-12-03',now(),'completed',null,false)"), {'i': inv3, 'b': b1})
        for inv, bat, q in ((inv1, batch_a, '2'), (inv2, batch_b, '1'), (inv3, batch_a, '1'), (inv3, batch_b, '3')):
            await s.execute(text("insert into invoice_items values (:i,:v,:m,:bt,:q,:q)"), {'i': uuid.uuid4(), 'v': inv, 'm': med, 'bt': bat, 'q': Decimal(q)})
        await s.commit()

        from pharmaos_api.services.inventory_service import trace_lot_forward, trace_batch_forward
        lot = await trace_lot_forward(s, branch_id=b1, batch_number='LOT-9')
        print('LOT TRACE batches:', lot['totals']['batches'], 'invoices:', lot['totals']['invoices'],
              'with_customer:', lot['totals']['with_customer'], 'walk_in:', lot['totals']['walk_in'])
        for i in lot['invoices']:
            print('  ', i['invoice_number'], 'qty', i['quantity'], 'customer', i['customer_name'])
        by_batch = await trace_batch_forward(s, branch_id=b1, batch_id=batch_a)
        print('BATCH TRACE invoices:', by_batch['totals']['invoices'], 'walk_in:', by_batch['totals']['walk_in'])
        missing = await trace_lot_forward(s, branch_id=b1, batch_number='NOPE')
        print('UNKNOWN LOT ->', missing)
asyncio.run(main())
