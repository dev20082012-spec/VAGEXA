"""Synthetic practice cases. Ground truth stays out of the API. Not investigative evidence."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from vagexa.synthetic import ring01
from vagexa.synthetic.datasets import IFSC, SEED, _leg, statement_csv

GENERATOR_VERSION = "library.v1"


@dataclass(frozen=True)
class Transfer:
    source_id: str
    source: str
    destination: str
    amount: str
    day: str
    clock: str
    reference: str


@dataclass(frozen=True)
class LibraryCase:
    reference: str
    title: str
    opened_on: str
    scenario_key: str
    complaint_reference: str
    complaint_narrative: str
    complaint_amount: str
    seed_source_id: str
    window_start: date
    window_end: date
    transfers: tuple[Transfer, ...]
    dns: tuple[dict[str, str], ...] = ()
    hosting: tuple[dict[str, str], ...] = ()
    extra_statements: tuple[tuple[str, str, bytes], ...] = field(default_factory=tuple)


def _statements(transfers: tuple[Transfer, ...]) -> list[tuple[str, str, bytes]]:
    rows: dict[str, list[dict[str, str]]] = {}
    counters: dict[str, int] = {}
    for item in transfers:
        counters[item.source] = counters.get(item.source, 0) + 1
        rows.setdefault(item.source, []).append(
            _leg(
                counters[item.source],
                item.day,
                item.clock,
                "debit",
                item.amount,
                item.destination,
                item.reference,
                item.source_id,
            )
        )
        counters[item.destination] = counters.get(item.destination, 0) + 1
        credit_id = f"{item.source_id}-IN"
        rows.setdefault(item.destination, []).append(
            _leg(
                counters[item.destination],
                item.day,
                item.clock,
                "credit",
                item.amount,
                item.source,
                item.reference,
                credit_id,
            )
        )
    return [
        (subject, f"{subject}.csv", statement_csv(subject_rows)) for subject, subject_rows in rows.items()
    ]


def cases() -> tuple[LibraryCase, ...]:
    return (
        LibraryCase(
            reference="SYN-FAN",
            title="Follow a fictional collector that receives from three senders and pays four recipients",
            opened_on="2026-03-02",
            scenario_key="library-fan",
            complaint_reference="LIB-FAN-1",
            complaint_narrative=(
                "Synthetic complaint: three fictional payers report transfers that later sit on one "
                "demonstration collector. The names are training text, not an official record."
            ),
            complaint_amount="60000.0000",
            seed_source_id="FAN-1",
            window_start=date(2026, 3, 2),
            window_end=date(2026, 3, 3),
            transfers=(
                Transfer(
                    "FAN-1", "310000000001", "310000000030", "20000.0000", "2026-03-02", "09:00:00", "FAN1"
                ),
                Transfer(
                    "FAN-2", "310000000002", "310000000030", "20000.0000", "2026-03-02", "09:10:00", "FAN2"
                ),
                Transfer(
                    "FAN-3", "310000000003", "310000000030", "20000.0000", "2026-03-02", "09:20:00", "FAN3"
                ),
                Transfer(
                    "FAN-4", "310000000030", "310000000041", "15000.0000", "2026-03-03", "10:00:00", "FAN4"
                ),
                Transfer(
                    "FAN-5", "310000000030", "310000000042", "15000.0000", "2026-03-03", "10:05:00", "FAN5"
                ),
                Transfer(
                    "FAN-6", "310000000030", "310000000043", "15000.0000", "2026-03-03", "10:10:00", "FAN6"
                ),
                Transfer(
                    "FAN-7", "310000000030", "310000000044", "15000.0000", "2026-03-03", "10:15:00", "FAN7"
                ),
            ),
        ),
        LibraryCase(
            reference="SYN-LAYER",
            title="Trace a fictional four-hop chain and keep the last hop outside the horizon",
            opened_on="2026-03-04",
            scenario_key="library-layer",
            complaint_reference="LIB-LAYER-1",
            complaint_narrative=(
                "Synthetic complaint: a fictional payer reports one opening transfer that later moves "
                "through three further demonstration accounts."
            ),
            complaint_amount="80000.0000",
            seed_source_id="LAY-1",
            window_start=date(2026, 3, 4),
            window_end=date(2026, 3, 4),
            transfers=(
                Transfer(
                    "LAY-1", "310000000101", "310000000111", "80000.0000", "2026-03-04", "09:00:00", "LAY1"
                ),
                Transfer(
                    "LAY-2", "310000000111", "310000000112", "80000.0000", "2026-03-04", "09:20:00", "LAY2"
                ),
                Transfer(
                    "LAY-3", "310000000112", "310000000113", "80000.0000", "2026-03-04", "10:00:00", "LAY3"
                ),
                Transfer(
                    "LAY-4", "310000000113", "310000000114", "80000.0000", "2026-03-04", "11:00:00", "LAY4"
                ),
            ),
        ),
        LibraryCase(
            reference="SYN-SPLIT",
            title="Inspect a fictional payment that splits across four later accounts",
            opened_on="2026-03-05",
            scenario_key="library-split",
            complaint_reference="LIB-SPLIT-1",
            complaint_narrative=(
                "Synthetic complaint: a fictional payer reports one transfer that later divides "
                "across four demonstration accounts."
            ),
            complaint_amount="100000.0000",
            seed_source_id="SPL-1",
            window_start=date(2026, 3, 5),
            window_end=date(2026, 3, 5),
            transfers=(
                Transfer(
                    "SPL-1", "310000000201", "310000000211", "100000.0000", "2026-03-05", "09:00:00", "SPL1"
                ),
                Transfer(
                    "SPL-2", "310000000211", "310000000221", "25000.0000", "2026-03-05", "10:00:00", "SPL2"
                ),
                Transfer(
                    "SPL-3", "310000000211", "310000000222", "25000.0000", "2026-03-05", "10:05:00", "SPL3"
                ),
                Transfer(
                    "SPL-4", "310000000211", "310000000223", "25000.0000", "2026-03-05", "10:10:00", "SPL4"
                ),
                Transfer(
                    "SPL-5", "310000000211", "310000000224", "25000.0000", "2026-03-05", "10:15:00", "SPL5"
                ),
            ),
        ),
        LibraryCase(
            reference="SYN-PASS",
            title="Measure a fictional account that receives value and sends most of it onward the same day",
            opened_on="2026-03-06",
            scenario_key="library-pass",
            complaint_reference="LIB-PASS-1",
            complaint_narrative=(
                "Synthetic complaint: a fictional payer reports a transfer that later leaves the "
                "receiving demonstration account within a few hours."
            ),
            complaint_amount="50000.0000",
            seed_source_id="PAS-1",
            window_start=date(2026, 3, 6),
            window_end=date(2026, 3, 6),
            transfers=(
                Transfer(
                    "PAS-1", "310000000301", "310000000311", "50000.0000", "2026-03-06", "09:00:00", "PAS1"
                ),
                Transfer(
                    "PAS-2", "310000000311", "310000000312", "48000.0000", "2026-03-06", "11:00:00", "PAS2"
                ),
            ),
        ),
        LibraryCase(
            reference="SYN-GAP",
            title="Stop a fictional trace where the next statement was not supplied",
            opened_on="2026-03-07",
            scenario_key="library-gap",
            complaint_reference="LIB-GAP-1",
            complaint_narrative=(
                "Synthetic complaint: a fictional payer reports a transfer whose later recipient "
                "has no statement in this demonstration case."
            ),
            complaint_amount="30000.0000",
            seed_source_id="GAP-1",
            window_start=date(2026, 3, 7),
            window_end=date(2026, 3, 7),
            transfers=(
                Transfer(
                    "GAP-1", "310000000401", "310000000411", "30000.0000", "2026-03-07", "09:00:00", "GAP1"
                ),
                Transfer(
                    "GAP-2", "310000000411", "310000000412", "30000.0000", "2026-03-07", "10:00:00", "GAP2"
                ),
            ),
        ),
        LibraryCase(
            reference="SYN-SHARE-A",
            title="Hold one fictional account that also appears on SYN-SHARE-B",
            opened_on="2026-03-08",
            scenario_key="library-share-a",
            complaint_reference="LIB-SHARE-A",
            complaint_narrative=(
                "Synthetic complaint: a fictional payer names a demonstration account that is also "
                "cited on a second training case."
            ),
            complaint_amount="12000.0000",
            seed_source_id="SHA-1",
            window_start=date(2026, 3, 8),
            window_end=date(2026, 3, 8),
            transfers=(
                Transfer(
                    "SHA-1", "310000000501", "310000000088", "12000.0000", "2026-03-08", "09:00:00", "SHA1"
                ),
                Transfer(
                    "SHA-2", "310000000088", "310000000502", "12000.0000", "2026-03-08", "10:00:00", "SHA2"
                ),
            ),
        ),
        LibraryCase(
            reference="SYN-SHARE-B",
            title="Hold the same fictional account already cited on SYN-SHARE-A",
            opened_on="2026-03-09",
            scenario_key="library-share-b",
            complaint_reference="LIB-SHARE-B",
            complaint_narrative=(
                "Synthetic complaint: a second fictional report cites the same demonstration "
                "account ending 0088. This is training text, not an official record."
            ),
            complaint_amount="9000.0000",
            seed_source_id="SHB-1",
            window_start=date(2026, 3, 9),
            window_end=date(2026, 3, 9),
            transfers=(
                Transfer(
                    "SHB-1", "310000000601", "310000000088", "9000.0000", "2026-03-09", "09:00:00", "SHB1"
                ),
                Transfer(
                    "SHB-2", "310000000088", "310000000602", "9000.0000", "2026-03-09", "11:00:00", "SHB2"
                ),
            ),
        ),
        LibraryCase(
            reference="SYN-HOST",
            title="Compare two fictional domains that share one documentation address",
            opened_on="2026-03-10",
            scenario_key="library-host",
            complaint_reference="LIB-HOST-1",
            complaint_narrative=(
                "Synthetic complaint: a fictional report names syn-lib-a.test. A stored DNS row "
                "later shows the same documentation address as syn-lib-b.test."
            ),
            complaint_amount="5000.0000",
            seed_source_id="HST-1",
            window_start=date(2026, 3, 10),
            window_end=date(2026, 3, 10),
            transfers=(
                Transfer(
                    "HST-1", "310000000701", "310000000702", "5000.0000", "2026-03-10", "09:00:00", "HST1"
                ),
            ),
            dns=(
                {
                    "domain": "syn-lib-a.test",
                    "rrtype": "A",
                    "rdata": "203.0.113.90",
                    "observed_at": "2026-03-10T08:00:00+00:00",
                },
                {
                    "domain": "syn-lib-b.test",
                    "rrtype": "A",
                    "rdata": "203.0.113.90",
                    "observed_at": "2026-03-10T08:05:00+00:00",
                },
            ),
            hosting=(
                {
                    "ip": "203.0.113.90",
                    "provider_name": "Example Host",
                    "source_note": "Synthetic hosting note for the shared documentation address.",
                    "observed_at": "2026-03-10T08:10:00+00:00",
                },
            ),
        ),
        LibraryCase(
            reference="SYN-NOISE",
            title="Separate ordinary fictional salary rows from one later transfer path",
            opened_on="2026-03-11",
            scenario_key="library-noise",
            complaint_reference="LIB-NOISE-1",
            complaint_narrative=(
                "Synthetic complaint: a fictional payer reports one transfer. The same demonstration "
                "account also holds ordinary salary rows."
            ),
            complaint_amount="22000.0000",
            seed_source_id="NOI-1",
            window_start=date(2026, 3, 11),
            window_end=date(2026, 3, 11),
            transfers=(
                Transfer(
                    "NOI-S", "310000000899", "310000000811", "4000.0000", "2026-03-10", "08:00:00", "SAL"
                ),
                Transfer(
                    "NOI-1", "310000000801", "310000000811", "22000.0000", "2026-03-11", "09:00:00", "NOI1"
                ),
                Transfer(
                    "NOI-2", "310000000811", "310000000812", "22000.0000", "2026-03-11", "10:00:00", "NOI2"
                ),
            ),
        ),
        LibraryCase(
            reference="SYN-RETURN",
            title="Walk a fictional path that returns to an earlier account and stop there",
            opened_on="2026-03-12",
            scenario_key="library-return",
            complaint_reference="LIB-RETURN-1",
            complaint_narrative=(
                "Synthetic complaint: a fictional payer reports a transfer that later returns to "
                "the first receiving demonstration account."
            ),
            complaint_amount="7000.0000",
            seed_source_id="RET-1",
            window_start=date(2026, 3, 12),
            window_end=date(2026, 3, 12),
            transfers=(
                Transfer(
                    "RET-1", "310000000901", "310000000911", "7000.0000", "2026-03-12", "09:00:00", "RET1"
                ),
                Transfer(
                    "RET-2", "310000000911", "310000000912", "7000.0000", "2026-03-12", "10:00:00", "RET2"
                ),
                Transfer(
                    "RET-3", "310000000912", "310000000911", "7000.0000", "2026-03-12", "11:00:00", "RET3"
                ),
            ),
        ),
        LibraryCase(
            reference="SYN-RING",
            title="Practise the ring-01 split, merge, and missing onward statement",
            opened_on="2026-02-03",
            scenario_key="library-ring",
            complaint_reference="LIB-RING-1",
            complaint_narrative=(
                "Synthetic complaint: three fictional reports describe the ring-01 demonstration "
                "payments. The names and domains are fictional."
            ),
            complaint_amount="40000.0000",
            seed_source_id="R-VA",
            window_start=date(2026, 2, 1),
            window_end=date(2026, 2, 1),
            transfers=(),
            extra_statements=tuple(ring01.statements()),
        ),
    )


def statements_for(case: LibraryCase) -> list[tuple[str, str, bytes]]:
    if case.extra_statements:
        return list(case.extra_statements)
    rows = _statements(case.transfers)
    if case.reference == "SYN-GAP":
        rows = [item for item in rows if item[0] != "310000000412"]
    return rows


def ground_truth() -> dict[str, object]:
    return {
        "data_classification": "synthetic",
        "generator_seed": SEED,
        "generator_version": GENERATOR_VERSION,
        "ifsc": IFSC,
        "references": [item.reference for item in cases()],
        "shared_account_tail": "0088",
        "shared_address": "203.0.113.90",
        "note": "Practice cases for a synthetic deployment. Not official records and not findings.",
        "ibm_public_source": {
            "name": "IBM Transactions for Anti Money Laundering",
            "licence": "CDLA-Sharing-1.0",
            "used_as_case_evidence": True,
            "reason": (
                "Bounded public IBM synthetic rows become separate SYN-IBM case statements. "
                "The laundering column is dropped. VAGEXA stores case files and refuses a guilt flag."
            ),
        },
    }
