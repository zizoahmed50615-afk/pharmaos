"""The staging cluster must not depend on one fixed port.

Run 49365051225, step 9 (sha a04a817, after the schema-version fix):

  owner restore rejected: pg_ctl start failed (rc=1) - see
  ...\\pharmaos-pg-staging.log: could not bind IPv4 address "127.0.0.1":
  Only one usage of each socket address (protocol/network address/port) is
  normally permitted. HINT: Is another postmaster already running on port 55433?

Something held 55433, so the restore could not build its staging cluster and the
owner got a bare 422. Two rules follow, and these tests hold them:

1. The staging cluster takes a free loopback port, so a squatter - a staging
   postmaster leaked by an interrupted restore, or anything else on the device -
   cannot block every future restore.
2. A staging cluster an interrupted restore left behind is swept up before the
   next attempt, so the leak does not survive.
"""

import socket
from pathlib import Path

from pharmaos_api.services import backup_service


def test_free_staging_port_is_actually_free() -> None:
    port = backup_service._free_staging_port()
    assert isinstance(port, int)
    assert port > 0
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", port))  # nothing is listening there
    assert backup_service._port_is_free(port)


def test_port_is_free_reports_a_bound_port() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        held = int(sock.getsockname()[1])
        assert not backup_service._port_is_free(held)


def test_sweep_removes_a_staging_cluster_left_by_an_interrupted_restore(
    tmp_path: Path,
) -> None:
    pgdata = tmp_path / "pgdata"
    pgdata.mkdir()
    (pgdata / "PG_VERSION").write_text("17\n", encoding="utf-8")
    leftover = pgdata / f"{backup_service._STAGING_PREFIX}deadbeef"
    leftover.mkdir()
    unrelated = pgdata / "base"
    unrelated.mkdir()

    backup_service._sweep_stale_staging(pgdata)

    assert not leftover.exists(), "a leftover staging cluster must not survive the sweep"
    assert (pgdata / "PG_VERSION").is_file()
    assert unrelated.is_dir(), "the sweep must touch only staging directories"
