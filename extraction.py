"""Conservative, inspectable phrase extraction. This is not a clinical NLP model."""
from dataclasses import dataclass
from datetime import date
import re

from models import Evidence, Packet, Page, cite, normalize


@dataclass
class Statement:
    page: Page
    text: str


def statements(packet: Packet, as_of: date) -> list[Statement]:
    items = []
    for page in packet.pages:
        if page.identity_status != "matched" or not page.readable:
            continue
        # No global expiry: age alone cannot prove a concerning event was resolved.
        if page.document_date and page.document_date > as_of:
            continue
        # Preserve paragraph boundaries so a header or another section does not
        # become part of the patient's symptom statement. Quotes remain verbatim
        # after whitespace normalization; no rewritten clinical summaries.
        for paragraph in re.split(r"\n\s*\n", page.text):
            text = normalize(paragraph)
            for sentence in re.split(r"(?<=[.!?;])\s+(?=[A-Z0-9])", text):
                if sentence:
                    items.append(Statement(page, sentence))
    return items


def asserted(text: str, pattern: str) -> bool:
    """Require an affirmative patient statement, not negation/family history/advice.

    Deliberately bounded and conservative. Unsupported wording remains a limitation.
    """
    for match in re.finditer(pattern, text, re.I):
        prefix = text[:match.start()]
        # Sentence-level family and instruction context, with a clause boundary reset.
        clause = re.split(r"[.;:]|\bbut\b|\bhowever\b", prefix, flags=re.I)[-1]
        if re.search(r"\b(father|mother|wife|husband|sister|brother|family history)\b", clause, re.I):
            continue
        if re.search(r"\b(call|return|advised|counsel|precaution|if|denies|denied|without|no|not|never|negative for|resolved at follow.up)\b", clause, re.I):
            continue
        if re.search(r"\b(rule out|exclude|evaluate for|risk of)\s+(?:\w+\s+){0,3}$", prefix, re.I):
            continue
        items = text[match.end():match.end() + 35]
        if re.match(r"\s*(?:was |is |were )?(?:denied|absent|not present|negative)\b", items, re.I):
            continue
        return True
    return False


class Facts:
    def __init__(self, packet: Packet, as_of: date):
        self.packet = packet
        self.items = statements(packet, as_of)

    def find(self, pattern: str, *, positive: bool = True) -> list[Evidence]:
        result = []
        seen = set()
        for item in self.items:
            match = asserted(item.text, pattern) if positive else re.search(pattern, item.text, re.I)
            if match and (item.page.number, item.text) not in seen:
                result.append(cite(self.packet, item.page, item.text))
                seen.add((item.page.number, item.text))
        return result


def unique(*groups: list[Evidence]) -> list[Evidence]:
    result = []
    seen = set()
    for group in groups:
        for item in group:
            key = item.source_id, item.page, item.quote
            if key not in seen:
                result.append(item)
                seen.add(key)
    return result
