"""narration_extractor.v1. One unambiguous VPA or a labelled UTR. Nothing else."""

from __future__ import annotations

import re
from dataclasses import dataclass

from vagexa.intelligence.financial.canonical import normalise_vpa

METHOD_VERSION = "narration_extractor.v1"
_VPA = re.compile(r"(?<![A-Za-z0-9._-])([A-Za-z0-9._-]{2,256}@[A-Za-z][A-Za-z0-9]{1,63})(?![A-Za-z0-9._-])")
_UTR = re.compile(
    r"(?:UTR|RRN|UPI\s*Ref)\s*[:#-]?\s*([A-Za-z0-9]{12,22})",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ExtractResult:
    vpa: str | None
    utr: str | None
    method_version: str = METHOD_VERSION


def extract_narration(narration: str) -> ExtractResult:
    text = narration or ""
    found = []
    seen: set[str] = set()
    for match in _VPA.findall(text):
        value = normalise_vpa(match)
        if value and value not in seen:
            seen.add(value)
            found.append(value)
    vpa = found[0] if len(found) == 1 else None
    labelled = [item.upper() for item in _UTR.findall(text)]
    unique_utr = []
    for item in labelled:
        if item not in unique_utr:
            unique_utr.append(item)
    utr = unique_utr[0] if len(unique_utr) == 1 else None
    return ExtractResult(vpa=vpa, utr=utr)
