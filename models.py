"""Small, explicit records shared by extraction, rules, and the interface."""
from dataclasses import dataclass, field
from datetime import date
import re


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


@dataclass
class Identity:
    name: str = ""
    dob: str = ""
    mrn: str = ""


@dataclass
class Page:
    number: int
    text: str
    identity: Identity = field(default_factory=Identity)
    identity_status: str = "unverified"
    document_date: date | None = None
    readable: bool = True


@dataclass
class Evidence:
    source_id: str
    filename: str
    page: int
    quote: str
    document_date: date | None


@dataclass
class Flag:
    kind: str
    message: str
    evidence: list[Evidence] = field(default_factory=list)


@dataclass
class Packet:
    source_id: str
    filename: str
    pages: list[Page]
    identity: Identity
    flags: list[Flag] = field(default_factory=list)
    error: str = ""


@dataclass
class Recommendation:
    destination: str
    urgency: str
    reason: str
    next_step: str
    rule_id: str
    evidence: list[Evidence]


@dataclass
class Result:
    packet: Packet
    recommendations: list[Recommendation]
    flags: list[Flag]
    requested_priority: str
    assessment_date: date
    evidence_adequacy: str = "Provisional — clinician confirmation required"

    @property
    def overall_urgency(self) -> str:
        rank = {"routine": 0, "urgent": 1, "emergent": 2}
        return max((r.urgency for r in self.recommendations), key=rank.get, default="Undetermined")


def cite(packet: Packet, page: Page, quote: str) -> Evidence:
    quote = normalize(quote)
    if not quote or quote not in normalize(page.text):
        raise ValueError("Evidence must exist on its cited PDF page")
    return Evidence(packet.source_id, packet.filename, page.number, quote, page.document_date)
