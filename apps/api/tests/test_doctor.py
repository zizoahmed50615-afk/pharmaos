"""doctor answers the two questions the frozen build has to answer about itself.

The rehearsal runs the built exe and fails if the zone falls back or the zone data is not the bundled one;
a pharmacist on the phone runs the same command and pastes it. So the report is asserted here as a shape
and as an answer, and the fallback arm is proved by forcing it - a doctor that can only report success is
the kind of check this repository keeps finding.
"""

from __future__ import annotations

import json

from pharmaos_api import cli


def test_doctor_reports_the_zone_and_its_source(capsys) -> None:  # type: ignore[no-untyped-def]
    assert cli.main(["doctor"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["device_timezone"] == "Africa/Cairo"
    assert report["zoneinfo_source"] in {"system", "bundled"}
    assert report["fallback_taken"] is False


def test_doctor_reports_the_fallback_when_the_zone_cannot_be_resolved(monkeypatch, capsys) -> None:  # type: ignore[no-untyped-def]
    import zoneinfo

    real = zoneinfo.ZoneInfo

    def _refuse(key: str):  # type: ignore[no-untyped-def]
        raise zoneinfo.ZoneInfoNotFoundError(key)

    monkeypatch.setattr(zoneinfo, "ZoneInfo", _refuse)
    assert cli.main(["doctor"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["fallback_taken"] is True
    monkeypatch.setattr(zoneinfo, "ZoneInfo", real)


def test_doctor_prints_nothing_sensitive(capsys) -> None:  # type: ignore[no-untyped-def]
    assert cli.main(["doctor"]) == 0
    out = capsys.readouterr().out
    lowered = out.lower()
    for forbidden in ("password", "postgres", "database_url", "licence", "license", "secret"):
        assert forbidden not in lowered
    assert "/" not in json.loads(out)["device_timezone"].replace("Africa/Cairo", "")
