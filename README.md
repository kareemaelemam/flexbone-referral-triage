# Referral Triage Project

A local intake review prototype for Blue Clinic (Cardiology), Red Clinic (Orthopedics), Green Clinic (Neurology), emergency evaluation, and return to the referring provider. It supports multiple destinations and shows supporting source excerpts and physical PDF page numbers.

**Prototype requiring clinician review. Not clinically validated.** It proposes routing; it does not diagnose, prescribe, order imaging, clear surgery, contact anyone, or establish that recommended care occurred. All supplied patient data is synthetic.

## How to run

Tested on Windows with Python 3.11.9. Use Python 3.11 or newer; only 3.11 was tested. From this repository's root:

Windows PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

If the Python launcher `py` is unavailable, use your installed Python 3.11 executable for the first command. The existing development environment can be launched directly with the last command; no activation is required.

macOS/Linux (commands provided, not tested here):

```bash
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m streamlit run app.py
```

Open <http://127.0.0.1:8501>. Stop with Ctrl+C. The included Streamlit configuration binds the server to localhost and disables usage telemetry. A browser and ordinary CPU are sufficient; no API key, hosted service, model download, GPU, authentication or database is needed. Internet is needed to install packages, but analysis uses local code and works without internet afterward.

Choose **Upload PDFs** and add searchable PDF packets you are authorized to use. Alternatively, place authorized patient PDFs in the repository root locally and choose **Local sample PDFs**. No supplied packets are included in the public repository: the brief confirms synthetic data but does not explicitly permit redistribution. All PDFs, the supplied project brief/template and packet-derived analysis/validation notes are excluded from Git. Obtain the original packets directly from the challenge organizer; do not upload real patient records or commit local packets. The tests generate their own fictional cases without needing the supplied PDFs.

Select a packet, inspect Recommendations, Issues to resolve, and Source pages. Evidence captions use 1-based PDF pages including cover sheets. Check the original rendered page before confirming a clinical action.

Limits: 25 MB and 150 pages per packet. Locked, malformed and empty files return a review hold. Unreadable, image-only or inadequately identified pages are excluded and flagged. OCR is not included; obtain a searchable copy or inspect those pages manually. A mixed packet can still show recommendations from verified readable pages, with an incomplete-evidence warning.

Run the tests:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pip check
```

## Demo video

**Not yet recorded.** Add a publicly viewable 90-second to 2-minute video link here before final submission. Use independently authored fictional demonstration cases, or obtain permission before showing supplied packet contents in a public recording.

Suggested recording: show a routine neurology referral and its contrast safety issue; show an emergency override from a later telephone note; show a patient with two destinations and an excluded foreign-patient page; upload an unfamiliar synthetic packet; finish by explaining that PDF extraction and evidence-backed rules run locally and need clinician confirmation. The recording does not replace the required live demo.

## How it works

The application has five small modules:

| Module | Responsibility |
|---|---|
| [app.py](./app.py) | Streamlit upload/selection, urgency summary, recommendations, issue list and source-page viewer |
| [pdf_reader.py](./pdf_reader.py) | PDF limits/errors, embedded-text extraction, page dates and identity checks, on-demand rendering |
| [models.py](./models.py) | Dataclasses for pages, facts, warnings and recommendations; whitespace-normalized citation validation |
| [extraction.py](./extraction.py) | Conservative phrase matching with negation, instruction and family-history checks |
| [triage.py](./triage.py) | Named clinical routing rules, multiple destinations, emergency precedence and uncertainty overlays |

The pipeline is PDF bytes → page text/identity/date → candidate evidence → rule recommendations → clinician-facing review. A SHA-256 content hash identifies a source independently of its filename. Each decision retains a filename for display, content identifier, PDF page, exact whitespace-normalized source excerpt and recognized document date.

The most frequent consistent name and DOB (or MRN when DOB is absent) establishes a candidate patient identity. Referral/registration identity must not disagree with that candidate. At least two comparable patient identifiers must match for a page to enter clinical rules; any explicit mismatch excludes it. Identity ties and conflicting referral anchors require manual reconciliation. This conservative policy can exclude valid pages and does not solve every identity problem.

Uploaded bytes/results remain in server memory for the browser session. There is no deliberate persistence of uploads, external processing, shared patient cache or database. This is not a production privacy/security system; do not use it with real patient information without appropriate review. Closing the session does not guarantee immediate memory erasure.

## Technology and design decisions

| Component | Choice and rationale | Alternative considered |
|---|---|---|
| PDF reading | PyMuPDF extracts embedded text and renders original pages locally; page provenance is preserved | A hand-written PDF parser is unsuitable for arbitrary PDFs; OCR requires more installation and validation |
| Information extraction | Small, readable phrase rules with context checks; repeatable and inspectable within the time budget | LLM extraction can cover more language but may omit symptoms, confuse subjects and invent facts; local models add hardware/download costs |
| Decision logic | Named rules, independent active problems, emergency-first ordering and review holds | Opaque weighted scores can hide a decisive red flag; model-only triage is harder to audit |
| Interface | Streamlit provides an interactive local workflow with minimal infrastructure | A custom frontend/backend would take time away from safety and evidence handling |
| Checking work | pytest with newly generated PDFs, provenance invariants, all supplied PDFs and Streamlit AppTest | Sample-only checks would not exercise unfamiliar wording, identity contamination or input errors |

The extraction/rule boundary allows a future schema-constrained model extractor, but that would need separate validation and must retain source verification and deterministic safety gates. A validated hybrid might generalize better; no comparative accuracy benchmark has been performed. The current version uses **no runtime AI model**.

Dependencies are pinned to the versions actually installed and tested. PyMuPDF has AGPL/commercial licensing; review its [official licensing information](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright) before repurposing this prototype. See the [PyMuPDF text documentation](https://pymupdf.readthedocs.io/en/latest/recipes-text.html) and [Streamlit AppTest documentation](https://docs.streamlit.io/develop/api-reference/app-testing/st.testing.v1.apptest) for the underlying APIs.

## Rubric

[RUBRIC.md](./RUBRIC.md) was written before application implementation. It defines extracted information, clinical relevance, likely sources, missing/conflicting/outdated handling, urgency/action meanings and deliberate exclusions. Executable rules reference its stable identifiers, such as E1 (coronary emergency concern), E2 (acute neurologic concern), C1 (cardiac triage), O1/O2 (orthopedic pathways), N1 (non-emergency migraine) and X1 (out-of-scope inflammatory arthritis).

The code implements a limited recognizable subset of this specification. It does not execute Markdown or provide comprehensive clinical coverage. Unsupported syndromes remain unclassified and require review.

## How the tool decides

It validates pages and patient identity first, then checks for emergency evidence. Rest/prolonged chest pressure, sudden focal neurologic findings and recognized current instability take precedence over requested routine appointments. A later normal examination or old normal test cannot erase a credible acute history.

Independent cardiac and orthopedic problems can create separate recommendations. Chronic localized degenerative joint disease differs from a persistent inflammatory small-joint pattern; the latter prompts return to the referrer for rheumatology, which these clinics do not provide. A possible occult wrist injury is not cleared by a negative initial X-ray. Historical adverse reactions remain relevant to proposed procedures.

Each recommendation shows destination, urgency, next action, rule ID and supporting excerpts. Emergent means immediate clinician escalation; urgent means same-day clinician triage and expedited assessment; routine means normal scheduling after review. These are prototype workflow meanings, not validated universal appointment deadlines. Emergency evaluation happens before secondary clinic follow-up.

There is no summed risk score or confidence percentage. Recommendations are always provisional. No recognized rule means **undetermined**, not routine and not automatically outside scope. Medication changes and contrast decisions remain a clinician's responsibility.

## Evidence and uncertainty

Every decision has supporting evidence. The citation constructor checks that each quote occurs in the normalized text of its cited PDF page. This verifies textual provenance, not the truth or clinical interpretation of the record. Rendered pages allow the reviewer to check layout and context. Filenames, patient names and fixed page positions never choose a clinical result.

Issues include wrong-patient pages, missing identity/dates/allergy information, unreadable pages, inconsistent insurance IDs, uncertain wording, differing symptom accounts, older medication lists, historical records and unknown current disposition. Positive and negative accounts may reflect progression, resolution, separate events or a documentation conflict; both remain visible.

The assessment date excludes future-dated clinical statements. The most recent matched record anchors the last-known packet state; aging alone does not turn unresolved danger into routine care. Records older than a year and packet status older than seven days receive **display warnings**, not automatic clinical expiration. No date means chronology is unknown. Historical facts can still influence review, which may cause conservative over-triage when resolution is not understood.

Important limitations:

- English phrase rules are not general clinical language understanding. Synonyms, abbreviations, unusual wording and complex negation/subject attribution can be missed or misread. A new packet being accepted is not proof its clinical content was understood.
- Sentence boundaries and PDF reading order are imperfect. Tables and repeated headers can mix context. Scanned body detection uses a text/image coverage heuristic, not validated OCR quality assessment.
- Dates are recognized mainly as ISO dates and DOBs also as numeric US dates. Relative dates, within-note timelines, same-day timestamp conflicts, duplicate records and evidence of completed outside care are not fully reconciled.
- The tool flags a medication change but does not establish adherence, perform complete medication reconciliation, determine causality or choose treatment.
- A contrast reaction must occur in a recognizable contrast-related statement; spread-out or unfamiliar descriptions may be missed. Not every allergy omission is automatically reconciled.
- Identity is based on extracted identifiers, not authoritative identity verification. Aliases, name changes, extraction errors and duplicated wrong identifiers require human review.
- Reassuring findings are not a clinical rule-out. All pages not used by a rule remain available for review. False positives and false negatives are possible, and there is no calibrated clinical accuracy estimate.

## Handling new packets

Use the uploader; no code changes, patient registration, filename convention or precomputed result is needed. New PDFs follow the same reader, identity checks, extractor and rules. The local sample selector simply discovers PDFs in the repository directory; it is not a clinical lookup table. The project brief is not a patient record and produces an identity/review hold.

Use the unfamiliar synthetic tests as examples of supported phrasing, not as a claim of comprehensive generalization. For new syndromes or poorly extracted records, the tool must abstain and a clinician must review the original. OCR and broader model-assisted extraction would be follow-up work.

## Where I invested, and what I skipped

Prioritized page-level identity, exact evidence, emergency overrides, multi-destination output, explicit review holds and clinically meaningful tests. The application was deliberately kept as a local Python workbench with a small dependency list and standard dataclasses.

Skipped hosted/local model integration, integrated OCR installation, elaborate NLP, treatment selection, numerical scoring, authentication, databases, deployment, automated messaging and scheduling, and visual decoration. The original packet-specific analysis and validation notes remain local because packet redistribution permission was not established. No demo video has been recorded.

Development validation on December 1, 2026 passed 55 tests before publication preparation. All six supplied patient packets (63 pages) ran through both the pipeline and Streamlit's simulated UI workflow. The suite also generates new PDFs to check independent clinical scenarios, negation, family history, instructions, differing accounts, identity contamination, altered identities/filenames, reordered pages, historical reactions, future dates, multi-destination output, rendering and unsupported inputs. The live localhost server started and its health endpoint returned `ok`. The user reports all manual application tests passed. These are authored software tests and manual review, not independent clinical validation or a sensitivity/specificity study.

Publication preparation separates the empty-interface smoke test from the optional packet workflow. In a fresh public clone, two optional sample tests explicitly skip until authorized copies of all six original packets are added locally; all generated-case tests remain runnable. See [PUBLICATION_REVIEW.md](./PUBLICATION_REVIEW.md) for the final audit and test results.

## AI tools used

OpenAI Codex assisted with requirements and packet review, rubric drafting, implementation, generated test cases, debugging and documentation. Python/PyMuPDF and pytest were used to check actual runtime behavior. No patient content is sent to an AI API by the application. The runtime is deterministic Python code; AI-assisted development does not establish clinical correctness. The developer should review the code and be able to explain each rule and limitation before presenting it.

## What I would not trust this system to decide on its own

A clinician must confirm current symptoms, reconcile identities and medication records, interpret uncertain or conflicting evidence, and determine the actual disposition. I would not trust this prototype to exclude an emergency, diagnose disease, attribute syncope to a drug or rhythm, choose contrast/premedication, stop anticoagulation, clear surgery, or declare that an unfamiliar packet is safe because no rule fired. It is a way to organize evidence and surface concerns for review.
