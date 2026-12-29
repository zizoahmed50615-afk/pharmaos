"""EDA Track & Trace PORT/ADAPTER (P2-M11).

Same compliance gate as ETA: the queue/build/report logic is complete and
tested against a LOCAL SIMULATOR. Real EDA reporting needs facility
registration + the approved reporting channel (portal/app/provider — decree
475/2025), which is not provisioned here, so:

  - The DEFAULT adapter is the local simulator: it "reports" an event and
    returns a synthetic report reference.
  - The real HTTP adapter is a stub that raises until the channel is wired.
  - get_adapter() returns the simulator unless a real endpoint is configured.

⚠️ No real EDA acceptance is claimed without a real channel (pending).
"""

import uuid
from dataclasses import dataclass

from pharmaos_api.services.compliance.eta_adapter import AdapterState


@dataclass(frozen=True)
class TtReportResult:
    report_id: str
    reported: bool


class EdaTtAdapterError(Exception):
    """Raised when an event cannot be reported (worker marks it failed)."""


class LocalSimulatorEdaTtAdapter:
    """Offline stand-in for the EDA track & trace reporting channel."""

    is_simulator = True
    #: The stand-in reports nothing anywhere. Both adapters answer this, so the classifier can
    #: ask one question of whichever it got instead of testing the type.
    can_report = False

    def report(self, *, payload: dict[str, object]) -> TtReportResult:
        # A real adapter would POST the event to the national system here.
        seed = f"tt:{payload.get('event_type', '')}:{payload.get('serial_number', '')}"
        report_id = str(uuid.uuid5(uuid.NAMESPACE_URL, seed))
        return TtReportResult(report_id=report_id, reported=True)


class HttpEdaTtAdapter:
    """Real EDA adapter — not wired until the reporting channel exists (pending)."""

    is_simulator = False

    #: The transport is not written yet: report() raises whatever the settings say, so a
    #: configured endpoint is not a working channel and must never be reported as one.
    can_report = False

    def report(self, *, payload: dict[str, object]) -> TtReportResult:  # pragma: no cover
        raise EdaTtAdapterError("EDA track & trace channel is not configured — pending.")


def adapter_is_simulated() -> bool:
    """True: no configuration selects the EDA HTTP adapter today.

    This read `getattr(settings, "eda_tt_api_base", None)` against a field Settings never
    declared, so the "configured" branch could never be reached and the guard could never fire -
    a setting that looked configurable and was not. There is no endpoint to configure yet, so the
    honest form of the same answer is to say the simulator runs, and the day a real endpoint
    arrives it arrives as a declared field that this reads directly.
    """
    return True


def get_adapter() -> LocalSimulatorEdaTtAdapter | HttpEdaTtAdapter:
    return LocalSimulatorEdaTtAdapter() if adapter_is_simulated() else HttpEdaTtAdapter()


EDA_SIMULATOR = "simulator"
EDA_CONFIGURED = "channel_configured"
EDA_UNCONFIGURED = "unconfigured"
# The two details this adapter can report, as codes the screen translates. The sentences they stand
# for keep the fact and are not softened: the transport is not written, every event is refused, the
# events stay queued, and the owner's action is to reach the supplier.
EDA_DETAIL_SIMULATOR = "eda_simulator_enabled"
EDA_DETAIL_NOT_WRITTEN = "eda_transport_not_written"


def adapter_state() -> AdapterState:
    """Which EDA adapter would run, and whether it can report anything at all.

    The same shape and the same three words as the ETA port (eta_adapter.AdapterState), because
    the system-health screen and the readiness report show both services side by side: one state
    cannot say "configured" in one place and "not configured" in the other.
    """
    adapter = get_adapter()
    if adapter.is_simulator:
        return AdapterState(
            EDA_SIMULATOR,
            False,
            # A CODE, NOT A SENTENCE. This reason reaches an Arabic screen through the readiness
            # facts, and a sentence written here is a sentence no translator can reach: measured
            # 28 Dec 2026, the English text rendered verbatim on the compliance page of an Arabic
            # pharmacy. The screen has translated codes since the database_* ones; these are the
            # same shape. The sentence each code stands for is in apps/web/src/lib/i18n.ts under
            # compliance.service_detail.<code>, in both locales.
            EDA_DETAIL_SIMULATOR,
            fail_closed=True,
        )
    if adapter.can_report:
        return AdapterState(EDA_CONFIGURED, True, None)
    return AdapterState(
        EDA_UNCONFIGURED,
        False,
        EDA_DETAIL_NOT_WRITTEN,
        fail_closed=False,
    )
