"""Local referral intake workbench. Launch: python -m streamlit run app.py."""
from datetime import date
import hashlib
from pathlib import Path

import streamlit as st

from models import Evidence, Flag, Result
from pdf_reader import MAX_BYTES, read_packet, render_page
from triage import analyze


st.set_page_config(page_title="Referral Review", page_icon="🩺", layout="wide")
st.title("Referral Review")
st.caption("Evidence-led intake for Cardiology, Orthopedics and Neurology")
st.warning("PROTOTYPE · Requires clinician review. Recommendations are provisional; this tool does not diagnose, order treatment, contact patients, or confirm that care occurred.")


def evidence_view(items: list[Evidence]) -> None:
    for item in items:
        when = str(item.document_date) if item.document_date else "Date not established"
        st.caption(f"{item.filename} · PDF page {item.page} · {when}")
        st.text(item.quote)


def flag_view(flag: Flag) -> None:
    st.markdown(f"**{flag.kind}**")
    st.write(flag.message)
    if flag.evidence:
        evidence_view(flag.evidence)


def result_view(result: Result, data: bytes) -> None:
    packet = result.packet
    st.subheader(packet.identity.name or "Patient identity requires verification")
    st.caption(f"{packet.filename} · DOB {packet.identity.dob or 'unknown'} · MRN {packet.identity.mrn or 'unknown'}")
    columns = st.columns(3)
    columns[0].metric("Highest recommended urgency", result.overall_urgency.title())
    columns[1].metric("Referrer priority", result.requested_priority)
    columns[2].metric("Pages reviewed", f"{len(packet.pages)}")
    st.caption(f"{result.evidence_adequacy} · Assessment date: {result.assessment_date} · 'Reviewed' means text processed, not clinically verified.")
    if result.overall_urgency == "emergent":
        st.error("EMERGENCY REVIEW REQUIRED · Escalate to a clinician immediately. Emergency assessment takes priority over clinic scheduling and administrative tasks. Confirm present symptoms and intervening care.")
    for flag in result.flags:
        if flag.kind in {"Wrong-patient record", "Procedure safety", "Incomplete evidence", "Ambiguous identity"}:
            st.warning(f"{flag.kind}: {flag.message}")
    if packet.error:
        st.error(packet.error)
    tabs = st.tabs(["Recommendations", "Issues to resolve", "Source pages"])
    with tabs[0]:
        if not result.recommendations:
            st.info("Hold for clinician review. There is insufficient supported evidence to determine routing or urgency; this is not a routine clearance.")
        for rec in result.recommendations:
            with st.container(border=True):
                st.subheader(rec.destination)
                st.markdown(f"**{rec.urgency.upper()}** · Rule {rec.rule_id}")
                st.write(rec.reason)
                st.markdown("**Recommended next step**")
                st.write(rec.next_step)
                pages = sorted({e.page for e in rec.evidence})
                st.caption("Supporting PDF pages: " + ", ".join(map(str, pages)))
                with st.expander("Inspect supporting evidence", expanded=False):
                    evidence_view(rec.evidence)
        st.caption("Independent problems may need separate destinations. Routine consultations do not override urgent or emergency review.")
    with tabs[1]:
        st.write("These issues require a person to resolve. Historical findings are dated; an absent record is not a negative finding.")
        for flag in result.flags:
            with st.expander(flag.kind + " · " + flag.message[:100]):
                flag_view(flag)
        if not result.flags:
            st.info("No specific issues detected by the prototype. This does not establish completeness or clinical safety.")
    with tabs[2]:
        st.write("PDF numbering includes cover sheets. Excluded and unreadable pages remain available for inspection.")
        if packet.pages:
            selected = st.selectbox("PDF page", [p.number for p in packet.pages], key="source_page")
            page = packet.pages[selected - 1]
            st.caption(f"Identity: {page.identity_status} · Date: {page.document_date or 'unknown'} · Text: {'readable' if page.readable else 'needs manual review/OCR'}")
            if page.identity_status != "matched":
                st.error("This page was excluded from clinical decisions because its patient identity is conflicting or unverified.")
            with st.expander("Extracted page text", expanded=False):
                st.text(page.text or "No readable embedded text.")
            try:
                st.image(render_page(data, selected), caption=f"Original PDF page {selected}", width="stretch")
            except Exception:
                st.warning("This page could not be rendered. Open the original PDF with a local PDF viewer.")


with st.sidebar:
    st.header("Review a packet")
    source = st.radio("Packet source", ["Upload PDFs", "Local sample PDFs"])
    st.caption("Processing stays on this machine. No model, API key or internet connection is used for analysis.")
    review_date = st.date_input("Assessment date", value=date.today(), help="Shows the date of review. Unresolved last-known risks remain flagged even when records are old.")
    st.markdown("**Urgency guide**")
    st.write("Emergent: immediate clinician escalation.\n\nUrgent: same-day clinician triage.\n\nRoutine: normal scheduling after review.")

uploads: dict[str, bytes] = {}
if source == "Upload PDFs":
    files = st.file_uploader("Upload referral packets", type=["pdf"], accept_multiple_files=True,
                             help="Searchable PDFs, up to 25 MB and 150 pages each. Image-only pages require manual review; OCR is not included.")
    for index, file in enumerate(files):
        if file.size > MAX_BYTES:
            st.error(f"{file.name}: exceeds the 25 MB limit.")
            continue
        uploads[f"{index + 1}. {file.name}"] = file.getvalue()
else:
    # Directory discovery is display-only. Neither clinical rules nor identity use a filename.
    candidates = sorted(Path(__file__).parent.glob("*.pdf"))
    names = st.multiselect("Choose local PDFs", [p.name for p in candidates], help="Choose patient packets. The project brief is not a patient record and should yield a review hold.")
    for name in names:
        path = next(p for p in candidates if p.name == name)
        if path.stat().st_size <= MAX_BYTES:
            uploads[name] = path.read_bytes()

if not uploads:
    st.info("Upload a searchable PDF or choose local samples to begin. The original PDF, supporting evidence and unresolved issues will be available for review.")
else:
    label = st.selectbox("Packet to review", list(uploads))
    content = uploads[label]
    # Session-local result avoids shared/global caches of patient data.
    token = (hashlib.sha256(content).hexdigest(), label, str(review_date))
    if st.session_state.get("result_token") != token:
        with st.spinner("Reading every page and checking evidence…"):
            st.session_state["result"] = analyze(read_packet(content, label), review_date)
            st.session_state["result_token"] = token
        st.session_state.pop("source_page", None)
    result_view(st.session_state["result"], content)

with st.expander("How this prototype works and where it stops"):
    st.write("PyMuPDF reads embedded text. Conservative phrase rules extract evidence and check identity, context and dates. Named rules propose destinations and urgency. Citations are checked against the extracted page text. No language model is used.")
    st.write("Unfamiliar wording, scans, handwriting, complex tables, subtle negation and conflicting timelines may be missed. A recommendation is not a complete clinical assessment. A person must inspect evidence, verify current symptoms and confirm the disposition. Uploaded documents are held in this browser session's server memory; close the session when finished. Nothing is deliberately saved or sent to an external service.")
    st.markdown("Clinical specification and exclusions are documented in the local rubric.")
