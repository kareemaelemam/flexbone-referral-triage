"""New clinical fixtures and invariants; no lookup table of sample patients."""
from datetime import date
from pathlib import Path

import pymupdf
import pytest

from extraction import asserted
from models import normalize
from pdf_reader import read_packet, render_page
from triage import BACK, BLUE, ED, GREEN, RED, analyze

AS_OF = date(2026, 11, 12)
IDENTITY = "PATIENT: Jordan Example\nDOB: 1980-02-03 MRN: A981"


def make_pdf(bodies, identities=None, dates=None):
    """Create PDFs at test time, independent of any sample layout or filename."""
    doc = pymupdf.open()
    for index, body in enumerate(bodies):
        page = doc.new_page()
        identity = identities[index] if identities else IDENTITY
        when = dates[index] if dates else "2026-11-11"
        text = f"{identity}\nDate of service: {when}\nOFFICE NOTE\n{body}"
        spare = page.insert_textbox(pymupdf.Rect(40, 40, 570, 750), text, fontsize=10)
        assert spare >= 0, "Test fixture must fit on the page"
    data = doc.tobytes()
    doc.close()
    return data


def run(*bodies, identities=None, filename="unseen-upload.pdf", dates=None):
    return analyze(read_packet(make_pdf(bodies, identities, dates), filename), AS_OF)


def destinations(result):
    return {(r.destination, r.urgency) for r in result.recommendations}


def verify_citations(result):
    for rec in result.recommendations:
        assert rec.evidence
        for item in rec.evidence:
            page = result.packet.pages[item.page - 1]
            assert page.identity_status == "matched"
            assert page.readable
            assert item.quote in normalize(page.text)
            assert item.source_id == result.packet.source_id
            assert item.filename == result.packet.filename


@pytest.mark.parametrize("text, expected", [
    ("Patient fainted while seated.", True),
    ("No syncope.", False),
    ("Patient denies syncope.", False),
    ("Call 911 if syncope recurs.", False),
    ("Father had syncope.", False),
    ("Mother fainted yesterday.", False),
    ("Patient has palpitations without syncope.", False),
    ("Syncope is absent.", False),
    ("No syncope, but the patient fainted today.", True),
])
def test_assertion_context(text, expected):
    assert asserted(text, r"syncope|fainted") is expected


@pytest.mark.parametrize("body, expected", [
    ("New chest pressure now occurs at rest. An episode lasted 30 minutes with sweating and nausea. PRIORITY REQUESTED BY REFERRER Routine", (ED, "emergent")),
    ("Sudden right arm weakness and slurred speech lasted 20 minutes and resolved. Examination normal today.", (ED, "emergent")),
    ("Palpitations were followed by syncope while seated. Father died suddenly at age 50.", (BLUE, "urgent")),
    ("Three near-fainting episodes this week. ECG shows sinus bradycardia at 46 bpm.", (BLUE, "urgent")),
    ("Right knee osteoarthritis limits walking to one block despite physical therapy. Bone-on-bone changes.", (RED, "routine")),
    ("Fall on outstretched hand. Anatomical snuffbox tenderness. Initial wrist radiographs show no fracture.", (RED, "urgent")),
    ("Persistent synovitis of the MCP and PIP joints. Prolonged morning stiffness. Anti-CCP elevated.", (BACK, "urgent")),
    ("Migraine with stereotyped visual aura. No new weakness. Normal neurologic examination.", (GREEN, "routine")),
    ("History of migraine. New thunderclap headache. Normal neurologic examination.", (ED, "emergent")),
])
def test_unfamiliar_clinical_cases(body, expected):
    result = run(body)
    assert expected in destinations(result)
    verify_citations(result)


def test_multiple_destinations_and_emergency_priority():
    result = run("Chest pressure at rest for 30 minutes with sweating.",
                 "Fall onto outstretched hand. Anatomical snuffbox tenderness.")
    assert {(ED, "emergent"), (RED, "urgent")} <= destinations(result)
    assert result.recommendations[0].destination == ED
    assert result.overall_urgency == "emergent"


def test_referrer_label_does_not_determine_urgency():
    result = run("PRIORITY REQUESTED BY REFERRER Routine\nChest pressure at rest for 30 minutes.")
    assert result.requested_priority == "Routine"
    assert result.overall_urgency == "emergent"


def test_prolonged_duration_is_not_specific_to_sample_value():
    result = run("Substernal chest pressure lasted 25 minutes with sweating. Pain free now.")
    assert (ED, "emergent") in destinations(result)


def test_brief_exertional_pressure_is_urgent_without_emergency_trigger():
    result = run("Chest pressure with walking uphill lasts 3 minutes and resolves with rest. No pain at rest.")
    assert (BLUE, "urgent") in destinations(result)
    assert ED not in {r.destination for r in result.recommendations}


@pytest.mark.parametrize("text", [
    "No chest pressure at rest. No syncope. No weakness.",
    "Father had chest pressure at rest with sweating. Patient feels well.",
    "Call 911 if chest pressure at rest occurs. Patient currently feels well.",
    "Palpitations occasionally. No syncope. No chest pain.",
    "No thunderclap headache. No focal weakness.",
])
def test_negative_hypothetical_and_family_events_do_not_trigger_emergency(text):
    assert ED not in {r.destination for r in run(text).recommendations}


def test_wrong_patient_excluded_and_valid_risk_preserved():
    other = "PATIENT: Avery Different\nDOB: 1950-04-05 MRN: ZZ200"
    result = run("Normal review. No symptoms.", "Chest pressure at rest for 30 minutes.",
                 "Fall onto outstretched hand. Snuffbox tenderness.", identities=[IDENTITY, other, IDENTITY])
    assert result.packet.pages[1].identity_status == "excluded"
    assert ED not in {r.destination for r in result.recommendations}
    assert (RED, "urgent") in destinations(result)
    assert any(f.kind == "Wrong-patient record" for f in result.flags)
    verify_citations(result)


def test_same_name_different_dob_is_not_merged():
    wrong = IDENTITY.replace("1980-02-03", "1999-01-01")
    result = run("Well patient.", "Well patient.", "Chest pressure at rest.", identities=[IDENTITY, IDENTITY, wrong])
    assert result.packet.pages[2].identity_status == "excluded"
    assert result.overall_urgency == "Undetermined"


def test_identity_tie_holds_all_decisions():
    other = "PATIENT: Avery Different\nDOB: 1950-04-05 MRN: ZZ200"
    result = run("Normal examination.", "Chest pressure at rest.", identities=[IDENTITY, other])
    assert not result.recommendations
    assert all(p.identity_status != "matched" for p in result.packet.pages)


def test_missing_identity_is_not_assumed():
    result = run("Chest pressure at rest for 30 minutes.", identities=[""])
    assert not result.recommendations
    assert result.overall_urgency == "Undetermined"


def test_single_page_identity_mismatch_does_not_enter_other_pages():
    wrong = IDENTITY.replace("A981", "B982")
    result = run("Well.", "Well.", "Chest pressure at rest.", identities=[IDENTITY, IDENTITY, wrong])
    assert result.packet.pages[-1].identity_status == "excluded"
    assert not result.recommendations


def test_identity_and_filename_do_not_control_clinical_output():
    body = "Sudden right arm weakness with slurred speech for 20 minutes, now resolved."
    a = run(body, filename="random-a.pdf")
    alternate = "PATIENT: Morgan Another\nDOB: 1963-06-09 MRN: C734"
    b = run(body, identities=[alternate], filename="totally-different.pdf")
    assert destinations(a) == destinations(b)
    assert [(r.rule_id, r.reason) for r in a.recommendations] == [(r.rule_id, r.reason) for r in b.recommendations]


def test_reordered_pages_keep_decisions_and_update_citations():
    bodies = ["No symptoms. Normal examination.", "Chest pressure at rest for 30 minutes with sweating."]
    first = run(*bodies)
    second = run(*reversed(bodies))
    assert destinations(first) == destinations(second)
    assert {e.page for r in first.recommendations for e in r.evidence} == {2}
    assert {e.page for r in second.recommendations for e in r.evidence} == {1}
    verify_citations(second)


def test_prior_denial_cannot_cancel_later_positive():
    result = run("No chest pain at rest. No syncope.", "Chest pressure now occurs at rest and lasts 30 minutes with sweating.")
    assert (ED, "emergent") in destinations(result)
    assert any(f.kind == "Differing clinical accounts" for f in result.flags)


def test_remote_normal_imaging_cannot_clear_new_focal_event():
    old = "Date of study: 2020-02-01\nMRI normal. No acute infarct."
    result = run(old, "Sudden left arm weakness and dysarthria lasting 10 minutes, now resolved.", dates=["2020-02-01", "2026-11-11"])
    assert (ED, "emergent") in destinations(result)
    assert all(e.page != 1 for r in result.recommendations for e in r.evidence)


def test_historical_contrast_reaction_remains_relevant():
    result = run("Date of study: 2015-04-01\nAfter gadolinium contrast injection, generalized hives occurred.",
                 "Migraine with stereotyped aura. Normal neurologic examination. MRI contrast requested.", dates=["2015-04-01", "2026-11-11"])
    assert any(f.kind == "Procedure safety" for f in result.flags)


def test_no_contrast_reaction_does_not_create_an_allergy():
    result = run("No hives after gadolinium contrast injection. No respiratory symptoms.")
    assert not any(f.kind == "Procedure safety" for f in result.flags)


def test_referral_identity_overrides_wrong_majority_by_holding():
    other = "PATIENT: Avery Different\nDOB: 1950-04-05 MRN: ZZ200"
    result = run("REASON FOR REFERRAL\nPlease evaluate headaches.",
                 "Chest pressure at rest.", "Chest pressure at rest.", identities=[IDENTITY, other, other])
    assert not result.recommendations
    assert any(f.kind == "Ambiguous identity" for f in result.flags)


def test_scanned_body_with_searchable_header_is_flagged():
    scan = render_page(make_pdf(["Chest pressure at rest for 30 minutes."]), 1)
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((40, 30), IDENTITY, fontsize=10)
    page.insert_image(pymupdf.Rect(40, 100, 550, 780), stream=scan)
    packet = read_packet(doc.tobytes(), "mixed-layer.pdf")
    doc.close()
    assert not packet.pages[0].readable
    assert not analyze(packet, AS_OF).recommendations


def test_future_events_not_used_for_past_assessment():
    result = run("No concerns.", "Chest pressure at rest for 30 minutes.", dates=["2026-11-11", "2026-12-20"])
    assert not result.recommendations
    assert any(f.kind == "Conflicting chronology" for f in result.flags)


def test_ambiguous_language_is_exposed():
    result = run("Possible chest pressure at rest for 30 minutes. Timing is uncertain.")
    assert any(f.kind == "Ambiguous information" for f in result.flags)
    assert result.evidence_adequacy.startswith("Provisional")


def test_isolated_sudden_speech_change_is_an_emergency():
    assert (ED, "emergent") in destinations(run("Sudden slurred speech for 20 minutes, now resolved."))


def test_current_presyncope_and_bradycardia_escalate():
    result = run("Ongoing presyncope today. Sinus bradycardia at 42 bpm.")
    assert (ED, "emergent") in destinations(result)


def test_cover_priority_is_recognized_without_letter():
    result = run("PRIORITY: [X] Urgent [ ] Routine\nIntermittent palpitations.")
    assert result.requested_priority == "Urgent"


def test_unsupported_syndrome_abstains():
    result = run("Persistent abdominal discomfort. Please evaluate.")
    assert not result.recommendations
    assert any(f.kind == "Unclassified" for f in result.flags)


def test_blank_and_image_only_pages_hold():
    doc = pymupdf.open()
    doc.new_page()
    page = doc.new_page()
    page.draw_rect(pymupdf.Rect(30, 30, 150, 150), fill=(0.1, 0.1, 0.1))
    packet = read_packet(doc.tobytes(), "scan.pdf")
    doc.close()
    result = analyze(packet, AS_OF)
    assert not result.recommendations
    assert all(not p.readable for p in packet.pages)
    assert len([f for f in result.flags if f.kind == "Unreadable page"]) == 2


@pytest.mark.parametrize("data", [b"", b"not a pdf", b"%PDF-1.7 corrupt"])
def test_malformed_files(data):
    result = analyze(read_packet(data, "anything.pdf"), AS_OF)
    assert result.packet.error
    assert not result.recommendations


def test_encrypted_pdf():
    doc = pymupdf.open()
    doc.new_page()
    data = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="locked")
    doc.close()
    packet = read_packet(data, "locked.pdf")
    assert "Password" in packet.error


def test_rendering_and_citation_pages():
    data = make_pdf(["Chest pressure at rest for 30 minutes with sweating."])
    assert render_page(data, 1).startswith(b"\x89PNG")
    verify_citations(analyze(read_packet(data, "novel.pdf"), AS_OF))


def test_medication_change_and_insurance_conflict_flags():
    result = run("List last reconciled: 2026-09-01\nMetoprolol 50 mg daily. Insurance MBR-111.",
                 "Increase metoprolol from 50 mg to 100 mg daily. Insurance MBR-222.")
    assert any(f.kind == "Medication reconciliation" for f in result.flags)
    assert any(f.kind == "Conflicting information" for f in result.flags)


def test_all_supplied_patient_pdfs_and_rubric_links():
    root = Path(__file__).resolve().parents[1]
    rubric = (root / "RUBRIC.md").read_text(encoding="utf-8")
    packets = []
    for path in sorted(root.glob("*.pdf")):
        packet = read_packet(path.read_bytes(), path.name)
        if packet.identity.name:
            packets.append(packet)
            result = analyze(packet, AS_OF)
            assert result.recommendations, path.name
            verify_citations(result)
            for rec in result.recommendations:
                assert rec.rule_id in rubric
    if not packets:
        pytest.skip("Supplied packets are intentionally not distributed. Add authorized patient PDFs locally to run sample regression.")
    assert len(packets) == 6
    assert sum(len(p.pages) for p in packets) == 63
    assert sum(p.identity_status == "excluded" for q in packets for p in q.pages) == 1
