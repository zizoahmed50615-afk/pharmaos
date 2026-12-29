"""No database, no fixtures: these tests exercise the resolver only.

They live here, not under apps/api/tests, because that conftest requires
TEST_DATABASE_URL and aborts the session without it. The resolver needs no
database, and a guard that cannot run is not a guard.
"""
