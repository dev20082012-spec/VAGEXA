"""Synthetic ring-01 statements. Ground truth is not loaded through ingest."""

from vagexa.synthetic.datasets import IFSC, SEED, _leg, statement_csv

GENERATOR_VERSION = "ring01.v1"
DISTINCTIVE_NARRATION = "RINGNARRSECRET"


ACCOUNTS = {
    "va": "200000000001",
    "vb": "200000000002",
    "vc": "200000000003",
    "l1": "200000000011",
    "c1": "200000000041",
    "l2a": "200000000051",
    "l2b": "200000000052",
    "l2c": "200000000053",
    "l2d": "200000000054",
    "l3": "200000000061",
    "salary": "200000000099",
    "noise_from": "200000000071",
    "noise_to": "200000000072",
}


def statements() -> list[tuple[str, str, bytes]]:
    chain = {
        ACCOUNTS["va"]: [
            {
                **_leg(1, "2026-02-01", "09:00:00", "debit", "40000.0000", ACCOUNTS["l1"], "RINGA", "R-VA"),
                "narration": DISTINCTIVE_NARRATION,
            }
        ],
        ACCOUNTS["vb"]: [
            _leg(1, "2026-02-01", "09:05:00", "debit", "60000.0000", ACCOUNTS["l1"], "RINGB", "R-VB")
        ],
        ACCOUNTS["vc"]: [
            _leg(1, "2026-02-01", "09:10:00", "debit", "25000.0000", ACCOUNTS["c1"], "RINGC", "R-VC")
        ],
        ACCOUNTS["l1"]: [
            _leg(1, "2026-02-01", "09:01:00", "credit", "40000.0000", ACCOUNTS["va"], "RINGA", "R-L1-A"),
            _leg(2, "2026-02-01", "09:06:00", "credit", "60000.0000", ACCOUNTS["vb"], "RINGB", "R-L1-B"),
            _leg(
                3, "2026-02-01", "08:00:00", "credit", "5000.0000", ACCOUNTS["salary"], "SALARY", "R-L1-SAL"
            ),
            _leg(4, "2026-02-01", "10:00:00", "debit", "25000.0000", ACCOUNTS["l2a"], "SPL1", "R-L1-S1"),
            _leg(5, "2026-02-01", "10:05:00", "debit", "25000.0000", ACCOUNTS["l2b"], "SPL2", "R-L1-S2"),
            _leg(6, "2026-02-01", "10:10:00", "debit", "25000.0000", ACCOUNTS["l2c"], "SPL3", "R-L1-S3"),
            _leg(7, "2026-02-01", "10:15:00", "debit", "25000.0000", ACCOUNTS["l2d"], "SPL4", "R-L1-S4"),
        ],
        ACCOUNTS["c1"]: [
            _leg(1, "2026-02-01", "09:11:00", "credit", "25000.0000", ACCOUNTS["vc"], "RINGC", "R-C1")
        ],
        ACCOUNTS["l2a"]: [
            _leg(1, "2026-02-01", "10:01:00", "credit", "25000.0000", ACCOUNTS["l1"], "SPL1", "R-L2A-IN"),
            _leg(2, "2026-02-01", "11:00:00", "debit", "25000.0000", ACCOUNTS["l3"], "MRG1", "R-L2A-OUT"),
        ],
        ACCOUNTS["l2b"]: [
            _leg(1, "2026-02-01", "10:06:00", "credit", "25000.0000", ACCOUNTS["l1"], "SPL2", "R-L2B-IN"),
            _leg(2, "2026-02-01", "11:05:00", "debit", "25000.0000", ACCOUNTS["l3"], "MRG2", "R-L2B-OUT"),
        ],
        ACCOUNTS["l2d"]: [
            _leg(1, "2026-02-01", "10:16:00", "credit", "25000.0000", ACCOUNTS["l1"], "SPL4", "R-L2D-IN")
        ],
        ACCOUNTS["l3"]: [
            _leg(1, "2026-02-01", "11:01:00", "credit", "25000.0000", ACCOUNTS["l2a"], "MRG1", "R-L3-A"),
            _leg(2, "2026-02-01", "11:06:00", "credit", "25000.0000", ACCOUNTS["l2b"], "MRG2", "R-L3-B"),
        ],
        ACCOUNTS["noise_from"]: [
            _leg(1, "2026-02-02", "12:00:00", "debit", "1000.0000", ACCOUNTS["noise_to"], "NOISE", "R-N1")
        ],
        ACCOUNTS["noise_to"]: [
            _leg(1, "2026-02-02", "12:01:00", "credit", "1000.0000", ACCOUNTS["noise_from"], "NOISE", "R-N2")
        ],
    }
    return [(subject, f"{subject}.csv", statement_csv(rows)) for subject, rows in chain.items()]


def ground_truth() -> dict[str, object]:
    return {
        "data_classification": "synthetic",
        "note": "Ground truth for tests. Not a finding and not discovered intelligence.",
        "ifsc": IFSC,
        "shared_layer1_tail": "0011",
        "complaint_c_layer1_tail": "0041",
        "merge_tail": "0061",
        "no_onward_tail": "0053",
        "noise_tail": "0071",
        "domain": "syn-ring.test",
        "address": "203.0.113.50",
        "horizon": 3,
        "complaint_a_amount": "40000.0000",
        "complaint_b_amount": "60000.0000",
        "complaint_c_amount": "25000.0000",
        "generator_seed": SEED,
        "generator_version": GENERATOR_VERSION,
        "overlap_domain": "syn-ring-b.test",
    }
