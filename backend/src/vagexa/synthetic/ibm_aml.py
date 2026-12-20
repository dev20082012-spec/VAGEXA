"""Convert a bounded IBM synthetic AML slice into VAGEXA statements.

The public IBM rows are synthetic. The laundering column is dropped. It is not
a finding, and it is not stored on the case.
"""

from __future__ import annotations

import csv
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from io import StringIO
from pathlib import Path

from vagexa.synthetic.datasets import _leg, statement_csv

GENERATOR_VERSION = "ibm-aml.v1"
SOURCE_NAME = "IBM Transactions for Anti Money Laundering HI-Small"
SOURCE_LICENCE = "CDLA-Sharing-1.0"
SLICE_NAME = "HI-Small_Trans.head.csv"

RAIL = {
    "cheque": "cheque",
    "credit card": "card",
    "cash": "cash",
    "reinvestment": "internal",
    "ach": "unknown",
    "wire": "unknown",
    "bitcoin": "unknown",
}
CURRENCY = {
    "us dollar": "USD",
    "euro": "EUR",
    "uk pound": "GBP",
    "yen": "JPY",
    "yuan": "CNY",
    "rupee": "INR",
    "canadian dollar": "CAD",
    "australian dollar": "AUD",
    "swiss franc": "CHF",
}


@dataclass(frozen=True)
class IbmTransfer:
    source_id: str
    source_bank: str
    source_account: str
    dest_bank: str
    dest_account: str
    amount: str
    currency: str
    day: str
    clock: str
    rail: str
    payment_format: str

    @property
    def source_key(self) -> str:
        return account_key(self.source_bank, self.source_account)

    @property
    def dest_key(self) -> str:
        return account_key(self.dest_bank, self.dest_account)

    @property
    def self_transfer(self) -> bool:
        return self.source_key == self.dest_key


@dataclass(frozen=True)
class IbmCase:
    reference: str
    title: str
    opened_on: str
    complaint_reference: str
    complaint_narrative: str
    seed_source_id: str
    window_start: date
    window_end: date
    transfers: tuple[IbmTransfer, ...]


def account_key(bank: str, account: str) -> str:
    bank_id = bank.strip().lstrip("0") or "0"
    return f"{bank_id}-{account.strip()}"


def synthetic_ifsc(bank: str) -> str:
    digits = "".join(char for char in bank if char.isdigit()).zfill(6)[-6:]
    return f"SYNB0{digits}"


def default_slice_path() -> Path:
    return Path(__file__).resolve().parents[4] / "var" / "ibm-aml" / SLICE_NAME


def _amount(raw: str) -> str | None:
    text = raw.strip().replace(",", "")
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError):
        return None
    if value <= 0:
        return None
    exponent = value.as_tuple().exponent
    if not isinstance(exponent, int) or exponent < -4:
        return None
    return f"{value:.4f}"


def _when(raw: str) -> tuple[str, str] | None:
    try:
        parsed = datetime.strptime(raw.strip(), "%Y/%m/%d %H:%M")
    except ValueError:
        return None
    return parsed.date().isoformat(), parsed.strftime("%H:%M:%S")


def read_transfers(path: Path) -> list[IbmTransfer]:
    transfers: list[IbmTransfer] = []
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        header = next(reader, None)
        if header is None:
            return []
        for index, row in enumerate(reader, start=1):
            if len(row) < 10:
                continue
            stamp = _when(row[0])
            amount = _amount(row[7] or row[5])
            currency = CURRENCY.get(row[8].strip().lower()) or CURRENCY.get(row[6].strip().lower())
            rail = RAIL.get(row[9].strip().lower(), "unknown")
            if stamp is None or amount is None or currency is None:
                continue
            transfers.append(
                IbmTransfer(
                    source_id=f"IBM-{index}",
                    source_bank=row[1].strip(),
                    source_account=row[2].strip(),
                    dest_bank=row[3].strip(),
                    dest_account=row[4].strip(),
                    amount=amount,
                    currency=currency,
                    day=stamp[0],
                    clock=stamp[1],
                    rail=rail,
                    payment_format=row[9].strip(),
                )
            )
    return transfers


def _neighbours(transfers: list[IbmTransfer]) -> dict[str, set[str]]:
    graph: dict[str, set[str]] = defaultdict(set)
    for item in transfers:
        if item.self_transfer:
            continue
        graph[item.source_key].add(item.dest_key)
        graph[item.dest_key].add(item.source_key)
    return graph


def bounded_case(
    transfers: list[IbmTransfer],
    *,
    reference: str,
    seed_index: int,
    hop_limit: int = 2,
    account_limit: int = 24,
    transfer_limit: int = 80,
) -> IbmCase | None:
    seeds = [item for item in transfers if not item.self_transfer and Decimal(item.amount) >= Decimal("100")]
    if seed_index >= len(seeds):
        return None
    seed = seeds[seed_index]
    graph = _neighbours(transfers)
    keep = {seed.source_key, seed.dest_key}
    queue: deque[tuple[str, int]] = deque([(seed.source_key, 0), (seed.dest_key, 0)])
    while queue and len(keep) < account_limit:
        node, depth = queue.popleft()
        if depth >= hop_limit:
            continue
        for nxt in sorted(graph.get(node, ())):
            if nxt in keep:
                continue
            keep.add(nxt)
            queue.append((nxt, depth + 1))
            if len(keep) >= account_limit:
                break
    chosen = [item for item in transfers if item.source_key in keep and item.dest_key in keep]
    if seed not in chosen:
        chosen.insert(0, seed)
    if len(chosen) > transfer_limit:
        rest = [item for item in chosen if item.source_id != seed.source_id][: transfer_limit - 1]
        chosen = [seed, *rest]
    if not chosen:
        return None
    days = [date.fromisoformat(item.day) for item in chosen]
    seed_row = next((item for item in chosen if item.source_id == seed.source_id), chosen[0])
    return IbmCase(
        reference=reference,
        title=f"Inspect {reference} from the public IBM synthetic transaction sample",
        opened_on=min(days).isoformat(),
        complaint_reference=f"{reference}-1",
        complaint_narrative=(
            "Synthetic complaint: this training case uses a bounded slice of the public IBM "
            "synthetic transaction sample. The IBM laundering label is not stored. These rows "
            "are not official records."
        ),
        seed_source_id=seed_row.source_id,
        window_start=min(days),
        window_end=max(days),
        transfers=tuple(chosen),
    )


def cases_from_slice(
    path: Path,
    count: int = 4,
    *,
    min_transfers: int = 1,
    min_accounts: int = 2,
) -> list[IbmCase]:
    transfers = read_transfers(path)
    found: list[IbmCase] = []
    seed_index = 0
    limit = max(400, count * 80)
    while len(found) < count and seed_index < limit:
        spec = bounded_case(transfers, reference=f"SYN-IBM-{len(found) + 1:02d}", seed_index=seed_index)
        seed_index += 17
        if spec is None:
            continue
        accounts = {item.source_key for item in spec.transfers} | {item.dest_key for item in spec.transfers}
        if len(spec.transfers) < min_transfers or len(accounts) < min_accounts:
            continue
        if any(existing.seed_source_id == spec.seed_source_id for existing in found):
            continue
        found.append(spec)
    return found


def statements_for(case: IbmCase) -> list[tuple[str, str, str, bytes]]:
    rows: dict[tuple[str, str], list[dict[str, str]]] = {}
    counters: dict[tuple[str, str], int] = {}
    for item in case.transfers:
        source = (item.source_key, synthetic_ifsc(item.source_bank))
        dest = (item.dest_key, synthetic_ifsc(item.dest_bank))
        counters[source] = counters.get(source, 0) + 1
        debit = _leg(
            counters[source],
            item.day,
            item.clock,
            "debit",
            item.amount,
            item.dest_key,
            item.source_id,
            item.source_id,
        )
        debit["currency"] = item.currency
        debit["rail"] = item.rail
        debit["counterparty_ifsc"] = dest[1]
        debit["narration"] = f"IBM synthetic {item.payment_format}"
        rows.setdefault(source, []).append(debit)
        counters[dest] = counters.get(dest, 0) + 1
        credit = _leg(
            counters[dest],
            item.day,
            item.clock,
            "credit",
            item.amount,
            item.source_key,
            item.source_id,
            f"{item.source_id}-IN",
        )
        credit["currency"] = item.currency
        credit["rail"] = item.rail
        credit["counterparty_ifsc"] = source[1]
        credit["narration"] = f"IBM synthetic {item.payment_format}"
        rows.setdefault(dest, []).append(credit)
    return [
        (account, ifsc, f"{account}.csv", statement_csv(subject_rows))
        for (account, ifsc), subject_rows in rows.items()
    ]


def fixture_csv() -> bytes:
    buffer = StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(
        [
            "Timestamp",
            "From Bank",
            "Account",
            "To Bank",
            "Account",
            "Amount Received",
            "Receiving Currency",
            "Amount Paid",
            "Payment Currency",
            "Payment Format",
            "Is Laundering",
        ]
    )
    writer.writerow(
        [
            "2022/09/01 00:20",
            "010",
            "8000EBD30",
            "03208",
            "8000F4580",
            "1500.00",
            "US Dollar",
            "1500.00",
            "US Dollar",
            "ACH",
            "1",
        ]
    )
    writer.writerow(
        [
            "2022/09/01 01:10",
            "03208",
            "8000F4580",
            "001",
            "8000F5340",
            "900.00",
            "US Dollar",
            "900.00",
            "US Dollar",
            "Wire",
            "1",
        ]
    )
    writer.writerow(
        [
            "2022/09/01 02:00",
            "001",
            "8000F5340",
            "001",
            "8000F5340",
            "10.00",
            "US Dollar",
            "10.00",
            "US Dollar",
            "Reinvestment",
            "0",
        ]
    )
    return buffer.getvalue().encode("utf-8")
