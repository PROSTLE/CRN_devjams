# CRN — Cognitive Resilience Nexus (v2.0)

Local-first, multimodal clinical decision-support system. CRN observes,
structures, and communicates — it does not diagnose, does not treat, and
is not a medical device. See `docs/MASTER_BUILD_PROMPT.md` for the full
specification this was built against.

**Start here:** [`BUILD_SUMMARY.md`](./BUILD_SUMMARY.md) — what was
actually run and verified, what remains unverified pending real hardware/
credentials, run instructions, and the full list of design decisions
flagged back for review rather than silently guessed.

## Layout

```
crn/
├── frontend/     React 18 + Vite + Tailwind — patient/clinician UI, 3D glove view
├── backend/      FastAPI — the per-tick loop, safety gate, CfC model, PDF export
├── firmware/     Arduino sketch for the CRN Glove
└── docs/         Schema DDL, BOM, the master build prompt
```

## Running it

```bash
cd backend && pip install -r requirements.txt && uvicorn main:app --reload
```

```bash
cd frontend && npm install && npm run dev
```

Then open http://localhost:5173.

## Live mode and demo mode

The header carries a **Live / Demo** switch. They are different data
paths, not a display flag:

- **Live** — Web Serial talks to the real CRN Glove; MediaPipe reads the
  real webcam. With no glove attached, `glove_connected` is `FALSE`,
  every physiological field stays `NULL`, and `merged_tension` collapses
  to `tension_pose` alone. It does **not** quietly fall back to demo
  signal.
- **Demo** — `WS /demo/stream` serves simulated telemetry so the system
  can be shown with no hardware present. Every frame is marked
  `synthetic: true`, nothing is persisted, and `routers/demo.py` has no
  database access at all. The suppression detector and the CfC model
  running over those signals are the real ones — only the inputs are
  simulated.

Demo mode covers the **sensor pipeline only**. It runs no transcript, no
LLM agents and no safety gate, because faking a distress utterance would
mean staging a fake crisis alert. The check-in flow and the clinician
dashboard both say so in demo mode rather than showing simulated
patient-shaped data.

## Training the model

```bash
cd backend
python -m ml.synthetic.generate_archetypes   # synthetic archetypes
python -m ml.cfc_train                       # -> ml/population_prior.pt
```

This trains the **population-level prior** on synthetic archetypes only
(Section 12). Held-out metrics land in `ml/population_prior_metrics.json`
next to the checkpoint. They are metrics against synthetic data — they
show the network can fit the generator, and nothing more. They are not
clinical validation.

To adapt the model to a real user's real sessions:

```bash
python -m ml.cfc_finetune --user-id <uuid> --target self_supervised
```

`--target` has no default on purpose. Real sessions carry no ground-truth
resilience label, so there is a real decision to make about what the model
is being trained against — `ml/cfc_finetune.py`'s docstring lays out both
supported answers and why the obvious third option (fit the model to its
own past output) is circular and unavailable.

## Safety notes

`backend/ml/crisis_lexicon.py` is an engineering-draft crisis-detection
wordlist, not a clinically validated one — see `BUILD_SUMMARY.md` item 1.
The emergency helpline number in `pages/EmergencyMode.tsx` is a marked
placeholder and must be replaced with a real, locale-appropriate line.
Do not deploy this system against real patients before both are reviewed.
