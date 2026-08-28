# CRN v2.0 — Master Build Prompt

> Preserved verbatim per Section 3 ("Copy the five source documents here
> verbatim for reference"). Only this single, already-consolidated
> prompt was provided to the coding agent — the five underlying source
> documents it was synthesized from were not supplied separately. See
> `BUILD_SUMMARY.md` in the repo root for how this implementation maps
> to each section below, what was verified by actually running code,
> and what remains unverified pending real hardware/API credentials.

---

## 0. Read this section first — the grounding rule

CRN is a mental-health-adjacent system. Every number it shows a patient, a clinician, or an emergency contact must trace back to a real, timestamped sensor reading or a real transcript segment. This is the single most important constraint on this build, and it overrides convenience, demo polish, and "looks more finished" instincts every time.

Concretely, this means:

1. **Never fabricate a sensor value.** If the CRN Glove is disconnected, `glove_connected = FALSE` and every glove-derived field (`hrv_tension`, `clench_score`, `fidget_score`, `composite_glove_tension`, `bpm`, `sdnn`, `suppression_index`) is `NULL` for that session — not a plausible-looking placeholder, not the last known good value carried forward indefinitely, not a randomly jittered number for demo smoothness. `merged_tension` falls back to `tension_pose` alone, exactly as specified in Section 8.
2. **Never let the LLM invent evidence.** `evidence_quote` in Agent A's output must be a literal, verifiable substring of the actual Whisper transcript for that utterance. Write a validation step that rejects (or re-prompts) any Agent A response whose `evidence_quote` does not appear verbatim in the transcript buffer. This is not in the original schema as an explicit backend check, but it is required here because it is the only way to keep the stated design goal — "grounded in verbatim substrings, not paraphrase" — actually true at runtime.
3. **Never blend synthetic data with real data.** The CfC network's Phase-1 synthetic pretraining set (four trajectory archetypes, used only to warm-start `population_prior.pt` before any real user has a hidden-state history) must live in its own directory (`ml/synthetic/`), must never be written into `sessions`, `glove_ticks`, `tension_ticks`, `session_events`, or `cfc_trajectory_log`, and must never appear in a clinician-facing PDF. If a demo needs to show what the system looks like with data, generate that demo data by actually running a real session (glove or pose or both) rather than by writing fake rows into the production schema.
4. **Never round up a clinical claim.** The four "novel technical claims" in Section 15 of the source documents are the team's own positioning, not verified against a systematic literature search. Do not add citations, benchmark comparisons, or "validated against published work" language anywhere in the codebase, UI copy, or generated PDF that isn't already in the source documents. If the user wants stronger claims later, that's a conversation to have with them directly, not something to infer and add.
5. **Never let a threshold drift.** Every numeric threshold in this document (0.70 for clench, 0.65 for HRV tension, -0.15/hr² for the trajectory check, and so on) is a specific design decision from the source documents. Implement them as named constants in one config module (see Section 4), sourced from that config everywhere, so a future recalibration is a one-line change and never a silent guess embedded in a conditional somewhere in the codebase.
6. **When a value is missing, say so — don't interpolate.** Journal views, clinician dashboards, and the clinical PDF must render "not available" / "glove not connected this session" rather than silently omitting the field or filling it with an average. A clinician reading a report needs to know the difference between "suppression index was 0.0" and "suppression index was not measured."

If at any point the source documents are ambiguous or silent on a design detail, do not fill the gap with an invented number — implement the best-supported interpretation, add a `# TODO(clarify):` comment explaining the ambiguity, and surface it in your final summary to the user. Section 17 has more detail on how to handle this.

---

## 1. What you are building

CRN (Cognitive Resilience Nexus) is a local-first, multimodal clinical decision-support system — not a wellness chatbot. It runs a daily 10–15 minute structured check-in with a patient, capturing three simultaneous input streams — speech, skeletal posture, and physiological tension via a purpose-built hardware glove — and feeds them into a continuous-time neural network that maintains a longitudinal model of the patient's cognitive trajectory across sessions (never resetting). It surfaces structured, evidence-grounded reports to a clinician between appointments, and it has a deterministic (non-LLM) safety gate that can escalate to an emergency contact via SMS.

The system does **not** diagnose, does **not** treat, and is **not** a medical device. It observes, structures, and communicates. Every UI surface and every generated document must reflect that framing plainly — this is both a legal positioning decision the team has already made and a genuine safety property of the design (the LLM is explicitly kept out of the crisis-detection loop).

The core novel signal is the **suppression index**: the divergence between what a webcam-based pose estimator reads as postural tension and what a wearable glove reads as physiological tension (heart-rate variability, finger clench, hand fidget). A patient who is composed on camera but physiologically activated under the table is a suppression pattern no single-channel system can see. That divergence, and only that divergence — never an LLM's impression of "does this person seem like they're holding back" — is what drives the suppression signal in this build.

The motivating context, as documented by the project team and reproduced here without embellishment: India has roughly 0.3 psychiatrists per 100,000 people (WHO, 2021), and standard clinical care — a 45–60 minute session once a week — covers less than 0.6% of a patient's waking hours. The system exists to give a clinician structured, evidence-grounded signal about the remaining 99.4% of that week, without asking the patient to self-report from memory and without asking the clinician to trust an unstructured AI impression. Keep these figures exactly as cited if they appear anywhere in the UI or documentation you generate (attribute them to WHO 2021) — do not round them, restate them more dramatically, or add further statistics that aren't already in the source material.

---

## 2. Scope, roles, and non-goals

**Three user roles:**
- **Patient** — runs the daily check-in, optionally wearing the CRN Glove, sees a post-session journal (never live scores during the session itself, to avoid observer-effect bias).
- **Clinician** — views a longitudinal dashboard for consented patients and exports a four-page clinical PDF.
- **Emergency contact** — receives an SMS only when the deterministic safety gate fires; has no platform login.

**Explicit non-goals** — do not build these, and do not let scope creep add them later without the user asking:
- No diagnosis output of any kind (no "this looks like GAD," no severity labels beyond the 12 CBT distortion categories used for classification).
- No mobile app in this phase — web browser (Chrome 89+, ideally Chrome 110+ for full WASM SIMD + Web Serial support) plus a USB-connected glove only.
- No cloud-hosted LLM inference for the core loop — Ollama + Llama-3-8B locally. ElevenLabs is the one explicit exception (demo-only TTS convenience; production TTS is Coqui, fully local).
- No raw audio, raw video, or raw glove serial stream persisted anywhere, ever. Only derived floats.
- No autonomous crisis response — the system alerts a human; it never contacts emergency services directly.

---

## 3. Repository layout and environment

Scaffold two top-level packages plus a firmware directory:

```
crn/
├── frontend/                 # React 18 + Vite + Tailwind CSS
│   ├── src/
│   │   ├── hooks/useGlove.ts        # Web Serial reader worker
│   │   ├── hooks/usePose.ts         # MediaPipe WASM worker
│   │   ├── hooks/useAudio.ts        # AudioContext + mic capture
│   │   ├── components/
│   │   ├── pages/
│   │   └── lib/websocket.ts
│   └── package.json
├── backend/                  # Python 3.11+, FastAPI (async), uvicorn
│   ├── main.py
│   ├── config.py             # ALL thresholds and weights live here, nowhere else
│   ├── database.py
│   ├── middleware/safety_gate.py
│   ├── routers/{auth,session,websocket,journal,clinician,export,emergency}.py
│   ├── services/{tts,whisper,ollama,cfc,safety_gate,twilio,pdf,pattern,suppression}_service.py
│   ├── models/{db_models,pydantic_schemas}.py
│   ├── ml/{cfc_model,cfc_train,tension_utils,crisis_lexicon}.py
│   ├── ml/synthetic/            # Phase-1 synthetic pretraining ONLY — never touches prod tables
│   └── utils/{auth_utils,derivative_utils,greeting_utils}.py
├── firmware/
│   └── crn_glove/crn_glove.ino
└── docs/                      # Copy the five source documents here verbatim for reference
```

Set up SQLite + `aiosqlite` for local dev with a clean migration path to Supabase PostgreSQL (Row Level Security) for anything resembling production. Use Supabase Auth (JWT) with roles `patient | clinician | admin`. Do not implement a custom auth system — the source documents specify Supabase Auth throughout, and inventing an alternative would be exactly the kind of unrequested addition Section 0 warns against.

---

## 4. Technology stack — implement exactly this, nothing substituted silently

| Layer | Technology | Notes |
|---|---|---|
| Frontend | React 18 (Vite) + Tailwind CSS | Deliberately non-clinical UI — reads as a journaling app |
| Backend | Python FastAPI (async) + uvicorn | Async throughout; safety gate must never queue behind a slow LLM call |
| WebSocket | FastAPI native WebSocket | Single bidirectional stream per session |
| Glove interface | Web Serial API (Chrome 89+) | Browser-side only; no drivers, no Bluetooth, no Python serial daemon |
| Glove MCU | Arduino Nano/Uno, USB, 9600 baud | |
| PPG/HRV sensor | MAX30102 | |
| IMU sensor | MPU6050 (6-axis) | |
| Clench sensors | 4x 2.2" resistive flex sensors | |
| Pose estimation | MediaPipe Pose (WASM, browser worker thread) | 33 landmarks, ~30 FPS, hidden 1×1px canvas |
| Speech-to-text | OpenAI Whisper tiny/base, local subprocess | 5-second chunks, never persists raw audio |
| LLM inference | Ollama + Llama-3-8B, local | Two isolated calls per tick — see Section 11 |
| Temporal model | `ncps` (Neural Circuit Policies, MIT CSAIL) CfC network, PyTorch backend | 32-unit hidden state, 4-element input |
| TTS (demo) | ElevenLabs API | |
| TTS (production) | Coqui TTS, local | |
| Database (dev) | SQLite + aiosqlite | |
| Database (prod) | Supabase PostgreSQL + Row Level Security | |
| Auth | Supabase Auth (JWT) | |
| Emergency alert | Twilio SMS API | The only data permitted to leave the device |
| PDF export | ReportLab (Python) | |

Put every numeric constant from this document — the sensor-fusion weights, the four suppression conditions, the two crisis thresholds, the suppression co-occurrence threshold, the tau-routing threshold, all latency targets — into `backend/config.py` as a single `Settings` object read from environment variables with the documented defaults. Nothing in `services/` or `middleware/` should hard-code a magic number that also appears in this document.

---

## 5. Database schema

*(Full table-by-table field list as implemented in `backend/models/db_models.py` and `docs/schema.sql` — see those files for the authoritative, exact field set: `users`, `clinician_patient_links`, `sessions`, `session_events`, `tension_ticks`, `glove_ticks`, `crisis_events`, `cfc_trajectory_log`, `clinical_reports`, `pattern_summaries`, plus indexes and the RLS policy shape.)*

---

## 6. Hardware layer — the CRN Glove

*(Full BOM, firmware protocol — 200ms/5Hz CSV emission, calibration line, formulas for HRV/Fidget/Clench/Composite, noise mitigation — and browser-side Web Serial reader contract, as implemented in `firmware/crn_glove/crn_glove.ino`, `docs/BOM.md`, and `frontend/src/hooks/useGlove.ts`.)*

---

## 7. Frontend build

*(Full screen-by-screen spec — Start screen, Live session screen with ambient glow and no visible scores, Journal/post-session view, Emergency screen with forced routing, Clinician dashboard — as implemented in `frontend/src/pages/` and `frontend/src/hooks/`.)*

---

## 8. Dual-channel tension architecture and the suppression index

*(Exact formulas for `tension_pose`, `composite_glove_tension`, `merged_tension`, `suppression_index`, and the four-condition suppression event conjunction, as implemented in `backend/ml/tension_utils.py` and tested in `backend/tests/test_tension_utils.py`.)*

---

## 9. WebSocket protocol and the per-tick runtime loop

*(Exact client/server message shapes and the seven-step ordered per-tick sequence, as implemented in `backend/models/pydantic_schemas.py` and `backend/routers/websocket.py`.)*

---

## 10. Safety gate — deterministic, LLM excluded, three checks

*(Check A lexical/negation-aware, Check B trajectory `delta2_R < -0.15/hr²`, Check C suppression co-occurrence, and the seven-step crisis response sequence, as implemented in `backend/services/safety_gate_service.py`, `backend/middleware/safety_gate.py`, `backend/ml/crisis_lexicon.py`, and tested in `backend/tests/test_safety_gate.py` / `test_safety_gate_latency.py`.)*

---

## 11. Multi-agent CBT pipeline — epistemic isolation is an implementation constraint, not a suggestion

*(Agent A classifier schema/validation, Agent B Socratic question generator, the DB-commit epistemic boundary, as implemented in `backend/services/ollama_service.py` and tested in `backend/tests/test_ollama_service.py`.)*

---

## 12. CfC temporal model

*(32-unit hidden state / 4-element input, suppression-aware tau routing, derivative formulas, hidden-state persistence, synthetic Phase-1 pretraining, as implemented in `backend/ml/cfc_model.py`, `backend/services/cfc_service.py`, `backend/utils/derivative_utils.py`, `backend/ml/synthetic/generate_archetypes.py`, `backend/ml/cfc_train.py`.)*

---

## 13. Clinical PDF export

*(Four-page ReportLab spec — executive summary, session heatmap, evidence quotes/suppression events with the two verbatim disclaimer sentences, trajectory graph — as implemented in `backend/services/pdf_service.py` and tested in `backend/tests/test_pdf_disclaimers.py`.)*

---

## 14. Privacy and regulatory framing

*(Hard architectural privacy constraints — no raw audio/video/serial persistence, all-local inference except Twilio — and the SaMD-adjacent regulatory framing caveat, as implemented throughout `backend/services/whisper_service.py`, `useAudio.ts`, `useGlove.ts`, and reflected in UI copy.)*

---

## 15. Phased delivery plan and acceptance criteria

*(Five phases — pipes, brain, liquid state, safety gate, clinical export — each with a concrete testable deliverable. See `BUILD_SUMMARY.md` for phase-by-phase status of this implementation.)*

---

## 16. Testing protocol

*(The exact boundary-condition test cases — suppression event positive/negative, merged-tension fallback, tau-routing boundary, lexical negation, trajectory boundary, suppression co-occurrence, evidence-quote grounding, epistemic isolation, glove-disconnect mid-session — as implemented in `backend/tests/`.)*

---

## 17. When the source documents don't specify something

*(The `TODO(clarify)` convention used throughout this codebase whenever a design detail was unspecified — conservative literal reading, flagged reasoning, no invented numbers presented as spec, no unrequested scope creep, stop-and-ask for load-bearing gaps like real credentials.)*

---

## 18. Reference glossary

*(CfC, dR/dt, d²R/dt², Tension Index (Pose), Composite Glove Tension, Merged Tension, Suppression Index, Suppression Event, HRV Tension, Clench Score, Fidget Score, Observer Effect, SaMD, Epistemic Isolation — used consistently as variable/function names and docstring terms throughout the codebase.)*

---

## 19. Definition of done

*(See `BUILD_SUMMARY.md` for the item-by-item status of this checklist against the actual implementation.)*
