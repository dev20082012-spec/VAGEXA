"""IBM synthetic slices become statements without a laundering label."""

from pathlib import Path

from vagexa.synthetic.ibm_aml import cases_from_slice, fixture_csv, read_transfers, statements_for


def test_ibm_slice_drops_the_laundering_column(tmp_path: Path) -> None:
    path = tmp_path / "slice.csv"
    path.write_bytes(fixture_csv())
    transfers = read_transfers(path)
    assert len(transfers) == 3
    blob = " ".join(item.source_id + item.payment_format for item in transfers).lower()
    assert "laundering" not in blob
    cases = cases_from_slice(path, count=1)
    assert cases
    statements = statements_for(cases[0])
    joined = b"\n".join(payload for _account, _ifsc, _name, payload in statements).decode()
    assert "Is Laundering" not in joined
    assert "laundering" not in joined.lower()
    assert cases[0].seed_source_id.encode() in joined.encode()
    assert "USD" in joined
