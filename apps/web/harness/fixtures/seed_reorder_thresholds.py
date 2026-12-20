#!/usr/bin/env python3
"""Scenario seed: inventory threshold labels

The low-stock threshold on the server is one value: reorder_point when it is set, else
min_stock_level, else 0 (inventory_service.LOW_STOCK_THRESHOLD_SQL, imported by the alerts
engine). Zero means "not set" on both fields - the column default for min_stock_level IS
zero, which is why a count of non-null rows said "set on 3 of 3" while nothing in the branch
had a threshold at all.

So the row has three honest labels, and a frame that only ever draws one of them proves
nothing. This seed sets the awkward cases rather than the typical one:

    split   A  reorder_point 100, min 0     -> «حد إعادة الطلب 100»   (trigger only)
            B  reorder_point NULL, min 2000 -> «الحد الأدنى 2000»     (floor only, and LOW)
            C  reorder_point NULL, min 0    -> «غير محدد»             (neither)
    both    A  reorder_point 100, min 10    -> «حد إعادة الطلب 100»   (both set; trigger wins)

Run inside the shoot:

    REAL_PRE='python3 apps/web/harness/fixtures/seed_reorder_thresholds.py split'

Teardown: `... seed_reorder_thresholds.py clear` puts every row back to reorder NULL, min 0.
"""
import os
import subprocess
import sys

# Connection: the rehearsal stack now serves TCP on 127.0.0.1:5433 (pgserver's own
# socket path died with the old sandbox). Override with PHARMAOS_PG_HOST/PORT.
PG_HOST = os.environ.get("PHARMAOS_PG_HOST", "127.0.0.1")
PG_PORT = os.environ.get("PHARMAOS_PG_PORT", "5433")

# Picked by name so the seed does not depend on row order.
TRIGGER_ONLY = "سيفيكسيم تجريبي ٢٠٠"   # on hand 61
FLOOR_ONLY = "بنادول تجريبي ٥٠٠"       # on hand 1410
NEITHER = "كلاريثروميسين اختبار الانتهاء فقط ٢٥٠"  # on hand 0


def psql(statement):
    out = subprocess.run(
        ["psql", "-h", PG_HOST, "-p", PG_PORT, "-U", "postgres", "-d", "pharmaos", "-At", "-c", statement],
        capture_output=True,
        text=True,
    )
    if out.returncode != 0:
        print("seed: psql failed:", out.stderr.strip()[:300])
    return out.stdout.strip()


def set_thresholds(name, reorder, floor):
    # NULLIF semantics: the server treats 0 as "not set", so a floor of 0 is written as 0.
    psql(
        "UPDATE branch_inventory bi SET reorder_point = {r}, min_stock_level = {f} "
        "FROM medications m "
        "WHERE m.id = bi.medication_id AND bi.is_deleted = FALSE AND m.trade_name_ar = '{n}'".format(
            r="NULL" if reorder is None else reorder, f=floor, n=name.replace("'", "''")
        )
    )


def show():
    print("seed: branch_inventory thresholds (reorder | min | on hand | low by the server's own COALESCE)")
    print(
        psql(
            "SELECT m.trade_name_ar, COALESCE(bi.reorder_point::text,'NULL'), bi.min_stock_level, "
            "bi.cached_quantity, "
            "(COALESCE(NULLIF(bi.reorder_point,0), NULLIF(bi.min_stock_level,0), 0) > 0 "
            " AND bi.cached_quantity <= COALESCE(NULLIF(bi.reorder_point,0), NULLIF(bi.min_stock_level,0), 0)) "
            "FROM branch_inventory bi JOIN medications m ON m.id = bi.medication_id "
            "WHERE NOT bi.is_deleted ORDER BY 1"
        )
    )


def main():
    mode = (sys.argv[1] if len(sys.argv) > 1 else "split").lower()
    if mode == "clear":
        psql("UPDATE branch_inventory SET reorder_point = NULL, min_stock_level = 0 WHERE NOT is_deleted")
        show()
        return 0
    if mode == "split":
        set_thresholds(TRIGGER_ONLY, 100, 0)
        set_thresholds(FLOOR_ONLY, None, 2000)
        set_thresholds(NEITHER, None, 0)
    elif mode == "both":
        set_thresholds(TRIGGER_ONLY, 100, 10)
        set_thresholds(FLOOR_ONLY, None, 2000)
        set_thresholds(NEITHER, None, 0)
    else:
        print(f"seed: unknown mode {mode!r} (split | both | clear)")
        return 2
    show()
    return 0


if __name__ == "__main__":
    sys.exit(main())
