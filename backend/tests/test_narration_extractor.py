from vagexa.intelligence.financial.narration_extractor import extract_narration


def test_one_vpa_is_extracted() -> None:
    result = extract_narration("paid to Shop@oksbi")
    assert result.vpa == "shop@oksbi"
    assert result.utr is None
    assert result.method_version == "narration_extractor.v1"


def test_two_vpas_stay_unresolved() -> None:
    result = extract_narration("paid shop@oksbi then other@ybl")
    assert result.vpa is None


def test_labelled_utr_is_extracted_and_a_bare_digit_run_is_not() -> None:
    labelled = extract_narration("UTR ABCDEF123456 posted")
    assert labelled.utr == "ABCDEF123456"
    bare = extract_narration("reference 123456789012")
    assert bare.utr is None
    assert bare.vpa is None
