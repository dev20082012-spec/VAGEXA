"""Practice-library fixtures stay synthetic and do not carry a guilt label."""

from vagexa.synthetic.library import cases, ground_truth, statements_for


def test_library_references_are_unique_and_synthetic() -> None:
    refs = [item.reference for item in cases()]
    assert len(refs) == len(set(refs))
    assert "SYN-FAN" in refs
    assert "SYN-SHARE-A" in refs and "SYN-SHARE-B" in refs
    truth = ground_truth()
    assert truth["data_classification"] == "synthetic"
    assert truth["ibm_public_source"]["used_as_case_evidence"] is True
    assert "laundering column is dropped" in str(truth["ibm_public_source"]["reason"])
    blob = " ".join(item.title + item.complaint_narrative for item in cases()).lower()
    assert "guilty" not in blob
    assert "mule" not in blob
    assert "laundering" not in blob


def test_each_library_case_has_a_seed_statement() -> None:
    for spec in cases():
        files = statements_for(spec)
        assert files
        joined = b"\n".join(payload for _subject, _name, payload in files)
        assert spec.seed_source_id.encode() in joined


def test_gap_case_omits_the_onward_statement() -> None:
    spec = next(item for item in cases() if item.reference == "SYN-GAP")
    subjects = {subject for subject, _name, _payload in statements_for(spec)}
    assert "310000000411" in subjects
    assert "310000000412" not in subjects


def test_share_cases_use_the_same_account() -> None:
    left = next(item for item in cases() if item.reference == "SYN-SHARE-A")
    right = next(item for item in cases() if item.reference == "SYN-SHARE-B")
    assert any(row.destination == "310000000088" or row.source == "310000000088" for row in left.transfers)
    assert any(row.destination == "310000000088" or row.source == "310000000088" for row in right.transfers)
