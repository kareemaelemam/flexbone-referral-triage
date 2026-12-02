"""Local PDF text extraction, page identity checks, and source preservation."""
from collections import Counter
from datetime import date
import hashlib
import re

import pymupdf

from models import Flag, Identity, Packet, Page, cite, normalize

MAX_BYTES = 25 * 1024 * 1024
MAX_PAGES = 150


def identity_from_text(text: str) -> Identity:
    name = re.search(r"(?im)\bPATIENT(?: NAME)?\s*:\s*([^\n]+?)(?=\s+\b(?:DOB|MRN)\s*:|\n|$)", text)
    if not name:
        name = re.search(r"(?im)(?:Referral:|RE:)\s*([^\n,]+),?\s*DOB", text)
    dob = re.search(r"(?i)(?:DOB|Date of birth)\s*:?\s*(\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4})", text)
    mrn = re.search(r"(?i)\bMRN\s*:?\s*([\w-]+)", text)
    birth = dob.group(1) if dob else ""
    if "/" in birth:
        month, day, year = map(int, birth.split("/"))
        try:
            birth = date(year, month, day).isoformat()
        except ValueError:
            birth = ""
    patient_name = name.group(1).strip() if name else ""
    patient_name = re.sub(r"(?i)^Referral:\s*", "", patient_name)
    patient_name = re.split(r"\s+(?:DOB|MRN)\s*:", patient_name, flags=re.I)[0].rstrip(", ")
    return Identity(patient_name, birth, mrn.group(1) if mrn else "")


def document_date(text: str) -> date | None:
    # A service/study date outranks repeated fax footer timestamps.
    patterns = [r"(?:Date of service|Date of study|Date and time|Collected|Date completed)\s*:?\s*(\d{4}-\d{2}-\d{2})",
                r"(?m)^Date\s*:\s*(\d{4}-\d{2}-\d{2})",
                r"List last reconciled\s*:\s*(\d{4}-\d{2}-\d{2})",
                r"\bDATE\s*:\s*(\d{4}-\d{2}-\d{2})"]
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            try:
                return date.fromisoformat(match.group(1))
            except ValueError:
                return None
    return None


def _key(value: str) -> str:
    return re.sub(r"[^\w]", "", value.casefold())


def read_packet(data: bytes, filename: str) -> Packet:
    packet = Packet(hashlib.sha256(data).hexdigest(), filename, [], Identity())
    if not data or len(data) > MAX_BYTES:
        packet.error = "Empty file or file exceeds the 25 MB per-packet limit."
        return packet
    if b"%PDF-" not in data[:1024]:
        packet.error = "This file does not have a recognizable PDF header."
        return packet
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass:
                packet.error = "Password-protected PDF. Upload an unlocked copy."
                return packet
            if not 0 < len(doc) <= MAX_PAGES:
                packet.error = "PDF must contain 1–150 pages. Split larger packets for manual review."
                return packet
            for index, pdf_page in enumerate(doc):
                try:
                    text = pdf_page.get_text("text", sort=True)
                    readable = len(re.findall(r"[A-Za-z]", text)) >= 30 and "\ufffd" not in text
                    area = max(1, pdf_page.rect.width * pdf_page.rect.height)
                    image_area = sum(pymupdf.Rect(image["bbox"]).get_area() for image in pdf_page.get_image_info())
                    if image_area / area > 0.4 and len(normalize(text)) < 300:
                        readable = False  # A searchable header is not OCR of a scanned clinical body.
                except Exception:
                    text, readable = "", False
                packet.pages.append(Page(index + 1, text, identity_from_text(text),
                                         document_date=document_date(text), readable=readable))
    except Exception:
        packet.error = "PDF could not be read. It may be damaged or unsupported; request a readable copy."
        return packet

    # Use the most frequent complete page identity, not filename or fixed page order.
    candidates = [p.identity for p in packet.pages if p.identity.name and (p.identity.dob or p.identity.mrn)]
    if candidates:
        counts = Counter((_key(i.name), i.dob or ("MRN:" + _key(i.mrn))) for i in candidates)
        winner, count = counts.most_common(1)[0]
        winners = [i for i in candidates if (_key(i.name), i.dob or ("MRN:" + _key(i.mrn))) == winner]
        mrns = Counter(i.mrn for i in winners if i.mrn)
        packet.identity = Identity(winners[0].name, winners[0].dob, mrns.most_common(1)[0][0] if mrns else "")
        # A two-page tie has no defensible dominant patient identity.
        if len(counts) > 1 and counts.most_common(2)[1][1] == count:
            packet.identity = Identity()
            packet.flags.append(Flag("Ambiguous identity", "No dominant patient identity. All clinical pages require manual identity review."))
        elif len(mrns) > 1 and mrns.most_common(2)[0][1] == mrns.most_common(2)[1][1]:
            packet.identity = Identity()
            packet.flags.append(Flag("Ambiguous identity", "Conflicting MRNs have no dominant value. Verify patient identity before triage."))
    else:
        packet.flags.append(Flag("Missing identity", "No reliable patient name plus DOB/MRN found. Clinical decisions are held for identity verification."))

    anchors = [p.identity for p in packet.pages if re.search(
        r"FACSIMILE TRANSMISSION|REASON FOR REFERRAL|PATIENT REGISTRATION", p.text, re.I)]
    if packet.identity.name and any(
        (i.name and _key(i.name) != _key(packet.identity.name)) or
        (i.dob and packet.identity.dob and i.dob != packet.identity.dob)
        for i in anchors
    ):
        packet.identity = Identity()
        packet.flags.append(Flag("Ambiguous identity", "Referral/registration identity disagrees with the dominant page identity. Hold all clinical routing for manual reconciliation."))

    for page in packet.pages:
        current, expected = page.identity, packet.identity
        comparisons = [(getattr(current, a), getattr(expected, a)) for a in ("name", "dob", "mrn")]
        comparable = [(a, b) for a, b in comparisons if a and b]
        if any(_key(a) != _key(b) for a, b in comparable):
            page.identity_status = "excluded"
            packet.flags.append(Flag("Wrong-patient record", f"PDF page {page.number} has conflicting patient identifiers and is excluded from clinical decisions.",
                                     [cite(packet, page, normalize(page.text)[:500])]))
        elif len(comparable) >= 2:
            page.identity_status = "matched"
        else:
            packet.flags.append(Flag("Unverified identity", f"PDF page {page.number}: fewer than two matching patient identifiers. Excluded pending review."))
        if not page.readable:
            packet.flags.append(Flag("Unreadable page", f"PDF page {page.number} has insufficient/replacement text. OCR is not installed; inspect the image and request a searchable copy."))

    for page in packet.pages:
        stated = re.search(r"(?i)PAGES\s*:\s*(\d+)", page.text)
        if stated and int(stated.group(1)) != len(packet.pages):
            packet.flags.append(Flag("Incomplete packet", f"Cover states {stated.group(1)} pages; PDF contains {len(packet.pages)}.", [cite(packet, page, stated.group())]))
    return packet


def render_page(data: bytes, page_number: int) -> bytes:
    """Render only the selected page; cap raster size for very large PDF pages."""
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        page = doc[page_number - 1]
        scale = min(1.4, 1600 / max(page.rect.width, page.rect.height, 1))
        return page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False).tobytes("png")
