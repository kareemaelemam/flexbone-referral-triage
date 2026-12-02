"""Named, evidence-backed intake rules corresponding to RUBRIC.md.

These rules prioritize review. They neither diagnose nor clear a patient for care.
"""
from datetime import date
import re

from extraction import Facts, unique
from models import Evidence, Flag, Packet, Recommendation, Result, cite, normalize

BLUE = "Blue Clinic · Cardiology"
RED = "Red Clinic · Orthopedics"
GREEN = "Green Clinic · Neurology"
ED = "Emergency department"
BACK = "Back to referring provider"


def _all_pages(packet: Packet, pattern: str) -> list[Evidence]:
    result = []
    for page in packet.pages:
        if page.identity_status == "matched" and page.readable:
            for match in re.finditer(pattern, normalize(page.text), re.I):
                start, end = max(0, match.start() - 100), min(len(normalize(page.text)), match.end() + 220)
                result.append(cite(packet, page, normalize(page.text)[start:end]))
    return result


def analyze(packet: Packet, assessment_date: date | None = None) -> Result:
    dated = [p.document_date for p in packet.pages if p.document_date and p.identity_status == "matched"]
    latest = max(dated, default=date.today())
    as_of = assessment_date or date.today()
    flags = list(packet.flags)
    recommendations: list[Recommendation] = []
    # Evaluate the last known clinical packet state even when later care is unknown.
    # Do not let wall-clock aging turn an unresolved emergency into routine care.
    facts = Facts(packet, min(as_of, latest))
    priority_hits = _all_pages(packet, r"PRIORITY REQUESTED BY REFERRER\s+(?:Routine|Urgent|Emergent)")
    priorities = set()
    for page in packet.pages:
        if page.identity_status == "matched":
            priorities.update(m.group(1).title() for m in re.finditer(
                r"(?:PRIORITY REQUESTED BY REFERRER\s+|\[[Xx]\]\s*)(Routine|Urgent|Emergent)", normalize(page.text), re.I))
    requested = ", ".join(sorted(priorities)) or "Not found"
    if len(priorities) > 1:
        flags.append(Flag("Conflicting priority", "Referrer priority labels disagree. Clinical evidence determines recommended urgency.", priority_hits))
    result = Result(packet, recommendations, flags, requested, as_of)
    if packet.error:
        flags.append(Flag("Unsupported input", packet.error))
        result.evidence_adequacy = "Insufficient — readable PDF required"
        return result
    matched = [p for p in packet.pages if p.identity_status == "matched" and p.readable]
    if not matched:
        result.evidence_adequacy = "Insufficient — readable, identity-verified pages required"
        flags.append(Flag("Hold for review", "No clinical recommendation can be supported. Verify identity and obtain readable records."))
        return result

    def add(destination: str, urgency: str, reason: str, action: str, rule: str, evidence: list[Evidence]):
        if not evidence:
            raise ValueError(f"Rule {rule} has no source evidence")
        ordered = sorted(unique(evidence), key=lambda e: (e.document_date or date.min, e.page), reverse=True)
        recommendations.append(Recommendation(destination, urgency, reason, action, rule, ordered))

    chest = facts.find(r"chest (?:pressure|pain|tightness)|substernal (?:pressure|pain)")
    rest = facts.find(r"(?:pressure|pain|tightness).{0,55}(?:at rest|half an hour)|(?:at rest).{0,45}(?:pressure|pain)")
    prolonged = facts.find(r"(?:pressure|pain|tightness|episode).{0,60}\b\d+\s*(?:minutes?|mins?)\b")
    chest_pages = {e.page for e in chest}
    prolonged = [e for e in prolonged if e.page in chest_pages and any(
        int(m.group(1)) >= 15 for m in re.finditer(r"\b(\d+)\s*(?:minutes?|mins?)\b", e.quote, re.I))]
    rest = unique(rest, prolonged)
    sweating = facts.find(r"sweating|diaphoresis|diaphoretic")
    focal = facts.find(r"(?:sudden|transient|right|left|unilateral).{0,35}(?:arm |leg |sided )?weakness|(?:arm|leg).{0,20}(?:heavy and weak|suddenly.{0,20}weak)")
    speech = facts.find(r"slurred (?:speech|her speech|his speech)|speech was slurred|dysarthria|aphasia")
    # Reported partner observations are patient events, not the partner's own symptoms.
    stroke = unique(focal, speech)
    cardiac_emergency = bool(chest and rest)
    sudden_speech = facts.find(r"(?:sudden|new|transient).{0,35}(?:slurred speech|dysarthria|aphasia)|(?:slurred speech|dysarthria|aphasia).{0,25}(?:sudden|new)")
    facial = facts.find(r"(?:sudden|new).{0,25}facial droop")
    stroke = unique(stroke, sudden_speech, facial)
    neuro_emergency = bool((focal and (speech or facts.find(r"sudden.{0,45}weakness"))) or sudden_speech or facial)
    headache_red_flag = facts.find(r"thunderclap|worst headache|sudden.{0,20}(?:severe headache)|(?:headache).{0,40}(?:neck stiffness|meningism)")
    if cardiac_emergency:
        add(ED, "emergent", "Rest/prolonged chest pressure raises concern for an acute coronary event, even if pain has resolved.",
            "Escalate to a clinician immediately for emergency assessment; do not queue for routine scheduling. Active or recurrent symptoms: call emergency services.",
            "E1", unique(chest, rest, sweating))
    if neuro_emergency:
        add(ED, "emergent", "Sudden focal neurologic symptoms raise concern for stroke/TIA despite resolution or a normal later examination.",
            "Immediate clinician escalation and emergency stroke assessment. Confirm onset and intervening care without delaying escalation; active/recurrent symptoms require emergency services.",
            "E2", stroke)
    if headache_red_flag:
        add(ED, "emergent", "A concerning acute headache feature requires emergency assessment rather than routine migraine routing.",
            "Escalate immediately to a clinician for emergency evaluation. Do not rely on a past migraine diagnosis or normal older imaging.", "E2", headache_red_flag)

    syncope = facts.find(r"\b(?:syncope|fainted|fainting (?:spell|episode)|loss of consciousness lasted)\b")
    presyncope = facts.find(r"near.fainting|presyncope|pre.syncope")
    palpitations = facts.find(r"\bpalpitations\b|pounding sensation")
    brady = facts.find(r"\bbradycardia\b|\bHR\s*[:=]?\s*(?:[1-4]\d)\b|heart rate\s*[:=]?\s*(?:[1-4]\d)\b")
    current_instability = facts.find(r"(?:currently|ongoing|now|today).{0,35}(?:fainting|syncope|presyncope)|(?:persistent|ongoing|current).{0,25}(?:presyncope|hypotension|poor perfusion)|hemodynamically unstable")
    if current_instability and (syncope or presyncope or brady):
        add(ED, "emergent", "Reported ongoing instability or current fainting symptoms require immediate assessment.",
            "Immediate clinician escalation for emergency assessment. Do not delay for medication reconciliation or scheduling.", "E3",
            unique(current_instability, syncope, presyncope, brady))
    cardiac = unique(chest, palpitations, syncope, presyncope, brady)
    cardiac_context = unique(facts.find(r"frequent.{0,40}(?:PVCs|premature ventricular contractions)", positive=False),
                             _all_pages(packet, r"(?:father|mother)[^.]{0,70}(?:died suddenly|sudden death)"))
    if cardiac_emergency:
        add(BLUE, "urgent", "Cardiology follow-up may be needed after emergency disposition.",
            "Emergency assessment first; coordinate cardiology follow-up after the acute-care team confirms disposition.", "C1", unique(chest, rest))
    elif syncope or (brady and presyncope) or chest:
        add(BLUE, "urgent", "Concerning cardiac symptoms require prompt clinician triage; the packet does not establish current safety.",
            "Same-day clinician contact and expedited cardiac assessment. Confirm current symptoms and intervening evaluation. Current/recurrent syncope, symptomatic bradycardia, sustained symptomatic palpitations or instability: emergency assessment. Do not independently change medication.",
            "C1", unique(cardiac, cardiac_context))
        if syncope:
            flags.append(Flag("High-risk history", "Syncope associated with palpitations merits a low threshold for emergency assessment. Outpatient safety is not established.", unique(syncope, palpitations)))

    snuffbox = facts.find(r"(?:tenderness|tender).{0,30}(?:anatomical )?snuffbox|snuffbox.{0,25}(?:tenderness|tender)")
    injury = facts.find(r"(?:fall|fell|outstretched|wrist pain|wrist sprain)")
    if snuffbox and injury:
        add(RED, "urgent", "Snuffbox tenderness after injury raises concern for an occult scaphoid fracture despite initially negative radiographs.",
            "Prompt clinician/orthopedic review for appropriate protection and repeat or advanced imaging. A negative initial X-ray does not clear the injury.",
            "O1", unique(snuffbox, injury, facts.find(r"occult fractures|scaphoid", positive=False)))
    oa = facts.find(r"osteoarthritis|bone.on.bone|degenerative joint")
    limitation = facts.find(r"limits.{0,25}walking|walking.{0,25}(?:block|limited)|failed conservative|diminishing (?:benefit|relief)")
    if oa and limitation:
        add(RED, "routine", "Degenerative joint disease with functional limitation despite conservative treatment supports orthopedic consultation.",
            "Schedule consultation. Address any urgent medical issue first; reconcile medications and coordinate anticoagulation before procedures. This is not surgical clearance.",
            "O2", unique(oa, limitation))

    inflammatory = facts.find(r"synovitis|symmetric.{0,60}(?:swelling|polyarthralgia)|morning stiffness.{0,35}(?:90|hour|prolonged)|prolonged morning stiffness")
    small_joints = facts.find(r"MCP|PIP|metacarpophalangeal|proximal interphalangeal|small.joint", positive=False)
    if inflammatory and small_joints:
        add(BACK, "urgent", "The persistent inflammatory small-joint pattern suggests a rheumatology need outside these three clinics.",
            "Contact the referring provider for expedited rheumatology referral and clinician review. Do not route joint pain automatically to Orthopedics or make a definitive diagnosis.",
            "X1", unique(inflammatory, small_joints, facts.find(r"anti.CCP|rheumatoid factor|ESR|C.reactive", positive=False)))

    migraine = facts.find(r"\bmigraine(?:s)?\b")
    # Routine headache needs explicit reassurance, not merely the keyword migraine.
    stable_pattern = facts.find(r"stereotyped|same every time|unchanged.{0,35}(?:frequency|headache)|no new (?:focal deficits|weakness)", positive=False)
    normal_exam = facts.find(r"normal neurologic|neurologic examination.{0,20}normal|cranial nerves.{0,35}intact", positive=False)
    if neuro_emergency:
        add(GREEN, "urgent", "Neurology follow-up may be needed after emergency stroke/TIA evaluation.",
            "Emergency assessment first; arrange neurology follow-up according to the acute-care disposition.", "E2", stroke)
    elif not headache_red_flag and migraine and stable_pattern and normal_exam:
        add(GREEN, "routine", "Documented stereotyped migraine pattern with reassuring examination supports a non-emergency neurology consultation.",
            "Schedule neurology review for headache management. Confirm no new red flags and review any proposed contrast imaging with a clinician.", "N1", unique(migraine, stable_pattern, normal_exam))

    # Safety overlays scan all matched pages: historical allergy events do not expire.
    historical = Facts(packet, as_of)
    reaction = [e for e in historical.find(r"(?:generalized )?hives|urticaria|anaphylaxis")
                if re.search(r"gadobutrol|gadolinium|contrast", e.quote, re.I)]
    contrast = _all_pages(packet, r"gadobutrol|gadolinium|contrast injection")
    if reaction and contrast:
        flags.append(Flag("Procedure safety", "A historical contrast reaction is documented. Reconcile the allergy record and obtain clinician/radiologist review before contrast; do not automatically order imaging or premedication.", unique(reaction, contrast)))

    ambiguous = facts.find(r"unclear|uncertain|cannot recall|possible|question of", positive=False)
    if ambiguous:
        flags.append(Flag("Ambiguous information", "Uncertain language is present. Inspect the original context; proposed routing is provisional and does not turn a possibility into a diagnosis.", ambiguous))
    # Different accounts may reflect a change over time, not a clerical error.
    for label, positive, negative_pattern in [
        ("chest symptoms", chest, r"no (?:chest pain|pain at rest|chest pressure)|denies chest pain"),
        ("focal weakness", focal, r"no (?:new )?(?:focal deficits|weakness)|strength 5/5"),
        ("syncope", syncope, r"no (?:syncope|loss of consciousness)|denies syncope"),
    ]:
        negatives = facts.find(negative_pattern, positive=False)
        if positive and negatives:
            flags.append(Flag("Differing clinical accounts", f"Both positive and reassuring/negative accounts of {label} appear. Compare dates and context: this may be progression, resolution, separate events, or a conflict. Reassurance does not erase a later red flag.", unique(positive, negatives)))

    dose_changes = _all_pages(packet, r"(?:increase|increased|decrease|decreased|start|add)\s+(?:metoprolol|propranolol|omeprazole|calcipotriene)[^.]{0,130}")
    old_lists = [p for p in matched if re.search(r"List last reconciled", p.text, re.I)]
    if dose_changes:
        flags.append(Flag("Medication reconciliation", "A dose change or added medication appears in the narrative. An older list may omit it; prescribed changes do not prove the regimen actually taken. Verify current drugs and doses.", dose_changes))
    for page in old_lists:
        if page.document_date and any(p.document_date and p.document_date > page.document_date for p in matched):
            flags.append(Flag("Outdated list", f"Medication/allergy list on PDF page {page.number} predates later records. Reconcile before treatment or procedures.",
                              [cite(packet, page, re.search(r"List last reconciled[^\n]*", page.text, re.I).group())]))

    members = _all_pages(packet, r"\bMBR-[\w-]+")
    member_ids = {m.group() for e in members for m in re.finditer(r"\bMBR-[\w-]+", e.quote)}
    if len(member_ids) > 1:
        flags.append(Flag("Conflicting information", "Insurance member IDs disagree. Verify administrative details; this must not delay emergency care.", members))
    for page in matched:
        if page.document_date and (as_of - page.document_date).days > 365:
            flags.append(Flag("Historical record", f"PDF page {page.number} is dated {page.document_date}. Historical findings do not establish present status; relevant adverse reactions remain important."))
        if page.document_date and page.document_date > as_of:
            flags.append(Flag("Conflicting chronology", f"PDF page {page.number} is dated after the selected assessment date and requires review."))
    if (as_of - latest).days > 7:
        flags.append(Flag("Outdated current status", f"Latest identified record is {latest}; current symptoms and intervening care are unknown. High-risk recommendations reflect unresolved last-known evidence, not proof symptoms are ongoing today."))
    if cardiac or stroke:
        flags.append(Flag("Missing disposition", "The tool has not established current symptom status or completion of acute/specialist assessment. Confirm with a clinician; a routed message or referral is not completed care."))
    if not any(re.search(r"ALLERG|NKDA|no known drug allergies", p.text, re.I) for p in matched):
        flags.append(Flag("Missing information", "No recognizable allergy record was found. Allergy status is unknown."))
    if any(not p.document_date for p in matched):
        flags.append(Flag("Missing dates", "Some identity-matched pages have no recognized service/study date. Their chronology is uncertain; review source pages."))
    if any(p.identity_status != "matched" or not p.readable for p in packet.pages):
        flags.append(Flag("Incomplete evidence", "Some pages were excluded or could not be read. Recommendations use only verified readable pages; additional needs may be hidden. Clinician review is required before finalizing intake."))
    if not recommendations:
        result.evidence_adequacy = "Insufficient — no supported routing rule"
        flags.append(Flag("Unclassified", "No supported rule establishes destination or urgency. Hold for clinician review; do not assume routine care or an out-of-scope condition."))
    else:
        rank = {"emergent": 0, "urgent": 1, "routine": 2}
        recommendations.sort(key=lambda r: rank[r.urgency])
    return result
