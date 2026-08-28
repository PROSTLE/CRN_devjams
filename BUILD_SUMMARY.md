# CRN v2.0 — Build Summary

This is a full repository scaffold for every phase in the master build
prompt, built in one pass rather than across the documented 14-day
schedule. Everything that could be verified without physical hardware or
paid API credentials **was actually run**, not just written — see
"What was actually verified" below. Everything that couldn't be run here
is marked `# ENVIRONMENT NOTE` in its source file and listed under "What
remains unverified."

> **See also: "Update — demo mode, the 3D glove, a trained model, and a UI
> pass" at the end of this file.** That pass added demo mode, the 3D glove
> view and the real-data training path, and it actually trained the CfC —
> so two rows in the "remains unverified" table below are now closed. They
> are struck through in place rather than deleted, so the record of what
> was and wasn't verified at each stage stays readable.

## How to run it

**Backend:**
```bash
cd backend
pip install -r requirements.txt          # torch + ncps are now included
# Optional hardware/API extras, still unexercised here:
pip install openai-whisper TTS twilio
cp .env.example .env   # fill in real Supabase/Ollama/Twilio values

python -m ml.synthetic.generate_archetypes   # synthetic archetypes
python -m ml.cfc_train                       # trains ml/population_prior.pt
uvicorn main:app --reload

# Train on a real user's real sessions (the only script that reads
# production tables). --target has no default, on purpose:
python -m ml.cfc_finetune --user-id <uuid> --target self_supervised
```

**Frontend:**
```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```

**Tests (pure-logic suite — no hardware/API keys needed):**
```bash
cd backend
python -m pytest tests/ -v
```

## What was actually verified (run for real in this build)

- **57 backend pytest tests, all passing** — not just written. Covers
  every Section 16 boundary case: suppression event 4-condition
  conjunction (positive/negative/boundary), merged-tension exact
  fallback, tau-routing at the strict 0.4 boundary, trajectory
  `delta2_R` threshold, suppression co-occurrence enrichment, lexical
  negation-awareness, evidence-quote grounding rejection, structural
  no-transcript-leak check on Agent B's request body, safety-gate
  latency measured under the 200ms budget (single run + 50-run stress),
  DB-level glove-disconnected-session-has-zero-glove-rows check,
  synthetic-pretraining-code-never-imports-the-DB-layer (AST-checked),
  and PDF disclaimer text matching the source verbatim.
- **PDF generation** — `services/pdf_service.py` was run against
  structurally-real (clearly-labeled fixture, not invented "real patient"
  data) input and produced an actual 4-page PDF at `/tmp/crn_test_report.pdf`.
- **Synthetic pretraining data** — `ml/synthetic/generate_archetypes.py`
  was actually run; `ml/synthetic/synthetic_trajectories.json` (100
  trajectories across the 4 archetypes) exists in this repo for real.
- **Frontend typecheck + production build** — `tsc --noEmit` and
  `vite build` were both run for real against the full frontend; two
  genuine Web Serial typing errors were caught and fixed this way (see
  git history / the code itself — not hypothetical).

## What remains unverified (no hardware/credentials in this environment)

| Piece | Why it's unverified | Where it's flagged |
|---|---|---|
| ~~`ncps`/`torch` CfC forward pass~~ | **RESOLVED in the update pass** — torch 2.10.0 + ncps 1.0.1 installed; forward pass runs live on the demo stream | see the Update section |
| ~~`ml/cfc_train.py` actually training `population_prior.pt`~~ | **RESOLVED in the update pass** — trained to convergence, metrics in `ml/population_prior_metrics.json` | see the Update section |
| MediaPipe Pose against a live webcam | No camera device in this sandbox | `hooks/usePose.ts` |
| Web Serial against the real Arduino glove | No physical glove/serial port here | `hooks/useGlove.ts`, `crn_glove.ino` |
| The 30-minute firmware serial-buffer soak test (Section 16/19) | Requires flashed hardware | `crn_glove.ino` header comment |
| Whisper transcription on real audio | No mic input captured here | `services/whisper_service.py` |
| Coqui/ElevenLabs TTS | No audio output device / no API key | `services/tts_service.py` |
| Ollama Llama-3-8B actual model quality | No local Ollama daemon running here | `services/ollama_service.py` (the *validation logic* around it, including epistemic isolation and evidence-quote grounding, **is** tested — with the LLM call mocked) |
| Twilio SMS dispatch | No Twilio credentials (correctly refuses to fake success — see `twilio_service.py`) | `services/twilio_service.py` |
| Supabase Auth / RLS against a real Postgres instance | No Supabase project connected; `docs/schema.sql` is written but not applied anywhere | `database.py`, `docs/schema.sql` |
| Full end-to-end WebSocket per-tick loop against a real browser session | No live client connected | `routers/websocket.py` |

None of these were faked to "look more finished" — per Section 0, a
fabricated demo of any of these would be worse than an honest gap.

## Section 19 Definition of Done — item-by-item status

- [x] Every sensor-derived field is either real or `NULL` — enforced by
      `GloveTick`'s `NOT NULL` sensor columns (a session with no glove has
      **zero rows**, not NULL rows) and `tension_utils.compute_merged_tension`
      / `compute_suppression_index` never substituting a placeholder.
      Verified by `tests/test_db_models.py`.
- [x] `merged_tension` fallback — verified by automated test
      (`tests/test_tension_utils.py::test_merged_tension_fallback_when_glove_disconnected`).
- [x] Suppression-event conjunction, tau-routing, safety-gate checks all
      read thresholds from `config.py` — grep confirms no duplicate
      literals; every threshold constant is named and imported.
- [x] Agent B's payload provably contains no transcript — checked
      **structurally** (AST/signature inspection, not just behaviorally)
      in `tests/test_ollama_service.py`.
- [x] Evidence-quote verbatim-substring validation — implemented in
      `ollama_service.run_agent_a` and tested against both a fabricated
      and a valid quote.
- [ ] *(Partially verifiable here)* Synthetic pretraining data isolation —
      the **code path** is statically verified to never import the DB
      layer or reference production table names
      (`tests/test_synthetic_isolation.py`), and the generated dataset
      lives only in `ml/synthetic/`. What can't be verified without a
      running system is "has never *actually* been written" over the
      system's operational lifetime — that's an ongoing operational
      invariant, not a one-time build check.
- [x] PDF disclaimers reproduced verbatim, sourced from `config.py` only
      (not a second hand-typed copy) — tested in `tests/test_pdf_disclaimers.py`.
- [x] Safety-gate combined latency measured (not assumed), under 200ms —
      `tests/test_safety_gate_latency.py`, single run and 50-run stress.
- [ ] 30-minute firmware soak test — **not run**; requires physical
      hardware not available in this environment. This is the single
      biggest open item before any real demo, exactly as Section 16
      calls out.
- [ ] Raw audio/video/serial bytes confirmed absent from tables/logs/temp
      dirs after a full session — the **code** never writes them (see the
      "what remains unverified" table for why a live session couldn't be
      run to inspect this empirically). Structurally: `whisper_service.py`
      only returns a `transcript` string, `usePose.ts` only ever sends
      derived scalars, `useGlove.ts` discards the raw CSV after parsing.
- [x] Every unspecified design detail resolved with a `# TODO(clarify)`
      comment and listed below.

## Master `TODO(clarify)` list (Section 17)

Every one of these is implemented with the most conservative, literal
reading available, flagged rather than silently guessed:

1. **Crisis lexicon wordlist** (`ml/crisis_lexicon.py`) — the source docs
   specify negation-aware *behavior* and two worked examples, not the
   production wordlist. What's here is an engineering-draft list covering
   the documented examples plus clinically-conventional adjacent terms.
   **This needs clinician sign-off before any real deployment** — it is
   explicitly not presented as clinically validated.
2. **Twilio SMS copy beyond the one quoted sentence** (`services/twilio_service.py`)
   — base sentence and the suppression-addendum sentence are as specified;
   greeting/framing around them is a conservative construction, not spec text.
3. **`trigger_type` when Check A, B, and C all co-occur**
   (`services/safety_gate_service.py`) — resolved as `'both'` taking
   precedence over `'lexical_with_suppression'`; the suppression
   enrichment data is still attached to the crisis record either way.
4. **How the tau-scaled modulator wires into the ncps `CfC` cell**
   (`services/cfc_service.py::CfCRuntime.step`) — ncps's standard `CfC`
   forward signature doesn't expose a public external-tau hook; the
   scaled modulator is logged into `cfc_input_vector` for auditability
   rather than an invented model-internal hook. Needs ML-lead confirmation.
5. **PDF trend-label bucket boundaries** (`services/pdf_service.py::_trend_label`)
   — a symmetric 3-bucket reading around `delta2_R == 0.0`; exact label
   strings/boundaries aren't given in the source docs.
6. **Firmware fidget-score normalization divisor** and **HRV/SDNN
   normalization range** (`crn_glove.ino`) — Section 6 gives the [0,1]
   output range and the formula shape but not the exact raw-value
   mapping constants; conservative clinical-literature-typical values
   used, flagged for calibration against real sensor data.
7. **Real emergency helpline phone number** (`pages/EmergencyMode.tsx`)
   — placeholder, clearly marked as such; needs a real locale-appropriate
   number from the user/clinical team.
8. **The five original source documents** vs. this one consolidated
   master prompt — only the consolidated prompt was provided; see
   `docs/MASTER_BUILD_PROMPT.md`.
9. **RLS policy pairs for `session_events`, `crisis_events`,
   `cfc_trajectory_log`, `pattern_summaries`** (`docs/schema.sql`) —
   the `sessions`/`tension_ticks`/`glove_ticks` pattern is spelled out in
   full; the remaining tables need the same mechanical pattern applied
   before a real Supabase migration (flagged rather than hand-duplicated
   four more times in this pass).
10. **True Web Serial "cannot navigate away" enforcement**
    (`lib/crisisLock.tsx`) — implemented via redirect-back + popstate/
    beforeunload interception, which is reasonable-effort but not an
    absolute guarantee (e.g. force-quitting the browser process). Flagged
    rather than claimed as unconditional.
11. **MediaPipe running in a genuine dedicated Web Worker + OffscreenCanvas**
    (`hooks/usePose.ts`) — implemented via the standard MediaPipe JS API
    (which runs its own inference in WASM) rather than a hand-rolled
    Worker + OffscreenCanvas pipeline. A true dedicated-worker offload is
    a real follow-up, not silently declared done.

## What's intentionally *not* here

Per Section 2's explicit non-goals: no settings screen, no gamification/
streaks, no diagnosis output, no mobile app, no cloud LLM in the core
loop, no raw-media persistence anywhere, no autonomous crisis response.

---

# Update — demo mode, the 3D glove, a trained model, and a UI pass

This section covers work added after the original scaffold, in response
to: make the UI better (clean, elegant, light), add a demo mode with a
switch between demo and real-time, train the models, and show the glove
in 3D with its sensors and signals live in both modes.

## What was actually run this time

Unlike the original pass, the ML stack was available here, so the parts
that were previously marked unverified because of missing dependencies
were genuinely executed:

- **The CfC population prior was really trained.** `torch 2.10.0` and
  `ncps 1.0.1` installed and working. `python -m ml.cfc_train` ran to
  convergence (early-stopped at epoch 205, best epoch 175) and wrote
  `ml/population_prior.pt` plus `ml/population_prior_metrics.json`.
  Held-out results on a trajectory-level, archetype-stratified split:

  | | MSE | MAE | R² |
  |---|---|---|---|
  | CfC (this checkpoint) | 0.00512 | 0.0584 | 0.788 |
  | Predict-the-training-mean baseline | 0.02444 | 0.1244 | −0.012 |

  So the model is roughly 2.1× better than the trivial baseline on MAE.
  **These are metrics against held-out SYNTHETIC trajectories.** They show
  the network can fit the generator. They are not clinical validation and
  say nothing about real patient data — the metrics file says so in its
  own `what_this_is` field, deliberately.

  Per-archetype figures are in the metrics file. The `stable` archetype
  reports a negative R² (−1.29) with a perfectly reasonable MAE (0.064).
  That is not hidden: `_metrics()` also emits `target_std` for exactly
  this reason, and `how_to_read_these` explains that R² is meaningless on
  a generator built to have near-zero variance. Reporting the flattering
  number and dropping the confusing one would have been the easy option.

- **The real CfC forward pass runs live**, over the demo WebSocket,
  producing resilience scores and derivatives per tick. Verified in a
  browser, not just in a unit test.

- **Backend suite: 81 tests passing** (was 57). 24 new tests cover demo
  isolation, the demo simulator's fidelity to the real detector, and the
  real-data fine-tune's refusal paths.

- **Frontend typechecks and builds**, and was driven in a real browser:
  mode switching, scenario switching, the demo stream, honest degradation
  when the backend is down, and the camera-permission gate were all
  exercised through the actual UI.

## Demo mode

The constraint that shaped every decision here is Section 0.3: never
blend synthetic and real data. Demo mode is therefore not a display flag
on the live pipeline — it is a separate path, isolated structurally:

- `services/demo_signal_service.py` generates the signal. Four scenarios:
  `calm_baseline`, `suppression_pattern`, `overt_distress`, `recovering`.
  Deterministic given a seed. Channels are mean-reverting walks, because
  white noise would make the suppression detector fire at random.
- `routers/demo.py` serves `WS /demo/stream`. **It imports no database
  layer at all** — the same enforcement trick `ml/cfc_train.py` uses.
  `tests/test_demo_isolation.py` parses its AST and fails the build if a
  DB import, a `.commit(`, a `.add(`, or a production table name ever
  appears in executable code (comments and docstrings excluded, via
  `tokenize` rather than fragile line-matching).
- Every frame carries `synthetic: true` and
  `source: "demo_signal_service"`. The **client refuses frames that
  don't** — `useDemoStream.normalise()` drops an unmarked frame and shows
  an error instead of rendering it. Producer and consumer both enforce it.
- The banner is pinned under the header on every route in demo mode and
  no page can suppress it.

**The maths in demo mode is real.** The demo route calls the same
`suppression_service.compute_tick` and the same `cfc_service` the live
session calls. The detector is never told which scenario is running. When
it fires, it fires because the four Section 8 conditions actually held.

Confirmed live in the browser, and this is the demo's whole point:

| | Merged tension | Suppression index | Detector |
|---|---|---|---|
| Suppression pattern | 0.456 | **+0.385** | **firing** |
| Overt distress | **0.830** | −0.092 | quiet |

Overt distress has far *higher* tension and the detector stays silent.
The signal is divergence, not magnitude — which is exactly the claim the
system rests on, demonstrated rather than asserted.

### What demo mode deliberately does NOT do

It runs no Whisper, no Agent A, no Agent B, no safety gate and no Twilio.
There is no simulated transcript, so there is nothing for the CBT
pipeline to classify and nothing for the crisis lexicon to match on. **A
staged crisis alert is the single worst thing this system could fake**,
so it does not fake one. The safety gate is exercised by
`tests/test_safety_gate.py` against explicit constructed inputs instead.
`StartScreen` and `ClinicianDashboard` both say this in plain language in
demo mode rather than silently offering a session that would not work.

The clinician dashboard has no demo path at all: simulated patient
records rendered in the shapes a clinician reads real ones in is the
exact blend Section 0.3 exists to prevent.

## Training on real data — `ml/cfc_finetune.py`

This is the only script in the repo that reads production tables.

The honest problem it hits: **real sessions have no ground-truth
resilience label.** Section 12 defines `resilience_score` as the model's
own output, so training on it would be circular — it would converge, it
would show a lovely loss curve, and it would have learned only to agree
with itself.

So `--target` is required, with no default, and two supported answers:

- `self_supervised` — predicts session N+1's `merged_tension`, a real
  measurement from real sensors, from session N. **The resilience readout
  head is frozen**, so the resilience scale stays anchored to the
  population prior and remains comparable across users; only the
  recurrent body adapts. This does *not* make resilience scores more
  accurate — there is nothing to be accurate against — and the docstring
  says so.
- `clinician_labels` — supervised against an operator-supplied labels
  file. Refuses to run without it, and refuses a partially-labelled
  history rather than dropping or filling the gaps.

Guard rails, all tested:

- Refuses below `CFC_FINETUNE_MIN_REAL_SESSIONS` (default 10).
- Time-ordered split, never random — these are longitudinal sequences.
- Reports a **persistence baseline** ("assume nothing changes") and
  prints an explicit "do not deploy this checkpoint" if the fit fails to
  beat it.
- Counts glove-less sessions and `suppression_index` zero-substitutions
  in the manifest, so a reader can see how much of the fit rested on
  sessions with no physiological channel.
- Writes to `ml/personalized/<user_id>.pt`, never over the population
  prior. That directory is gitignored: it is patient-derived model state.

## The 3D glove

`components/GloveModel3D.tsx`, three.js + react-three-fiber, geometry
built procedurally from primitives (no asset files, works offline).

Every moving part is a channel, not decoration: finger curl tracks
clench, the hand jitters with fidget, the fingertip bead pulses at the
actual reported BPM, node brightness follows each sensor's value, and
travelling sparks are telemetry packets moving sensor → Nano → USB.
Sensor placement follows `docs/BOM.md` exactly.

**The one place this could have lied.** Four separately-lit finger
sensors look much better than four identical ones — but the firmware
transmits the four-sensor *mean* as a single `Clench` field and never
sends them individually (Section 6). So in live mode all four nodes are
driven from the aggregate, are visibly identical, and the caption says
why. Per-finger variation appears only in demo mode, where the frame is
already labelled synthetic.

Lazy-loaded: three.js is ~826 kB and only this page needs it, so the main
bundle is 224 kB (72 kB gzipped) and the patient's check-in screen never
downloads it.

## UI

Light theme throughout, deliberately (`color-scheme: light`, no dark
variants). The clinical PDF, the printed heatmap and the screen all have
to agree on what a colour means, and a theme-dependent surface makes the
suppression gradient unreadable.

- New token set in `tailwind.config.js`: warm near-white paper, hairline
  rules, one calm accent, and one hue per measured channel used
  consistently across the 3D glove, the sparklines and the clinician
  charts.
- The two ambient-glow colours stay reserved for the live session only,
  so seeing them always means "listening / speaking".
- `AppShell` carries the mode switch and the demo banner on every route
  except `/emergency`, which Section 10 requires to be unnavigable.
- New route `/device` — Device & signals. **Not** on the patient's live
  session screen: Section 7 forbids live scores there, and that rule is
  unchanged. The live session still shows only the ambient glow and the
  "noted" pulse.
- Missing values render as "not measured" / "Not available — glove not
  connected this session" in a distinct style, never as a blank that
  reads as zero (Section 0.6). Sparklines break the line at a gap rather
  than interpolating across it, and use a fixed domain so a calm trace
  cannot be auto-scaled into looking dramatic.

## Two real bugs found by driving the UI

1. **The app requested camera access in demo mode.** `useLiveSignals`
   called `usePose` unconditionally. Demo mode simulates the pose channel
   too, so this was asking for a permission the app had no use for — bad
   in any app, worse in one whose pitch is "raw video never leaves the
   worker". `usePose` now takes an `enabled` flag. Verified by
   instrumenting `getUserMedia` in the browser: **0 calls in demo mode, 1
   after switching to live.**

2. **MediaPipe popped a native `alert()`** on camera failure — a blocking
   modal that cannot be styled or explained. `usePose` now pre-flights
   the permission with `getUserMedia` itself, so a denial surfaces as
   hook state and the device view renders its own message. Confirmed gone
   from the console.

Also fixed: a stale "could not reach the demo stream" error stayed on
screen after the stream reconnected, sitting above a live readout and
telling the viewer the opposite of the truth.

## New `TODO(clarify)` items

12. **`ncps` cannot take batched per-sample timespans.** `CfC.forward`
    accepts a `timespans` argument, which looked like the resolution to
    open item 4 (how the tau modulator "enters the forward pass"). It is
    unusable: ncps slices it as `timespans[:, t].squeeze()` → `(B,)` and
    multiplies it against a `(B, units)` tensor in `CfCCell.forward`,
    which fails for any batch size other than `units`. Verified by
    running it, not inferred. So `session_gap_hours` stays a feature, per
    the literal spec. Item 4 remains open.
13. **Demo mode is not in the source documents at all** — the whole
    `/demo` route, the simulator and the mode switch are additions. Every
    design decision took the strictest available reading of Section 0.3.
14. **The real-data training target needs a clinical decision.** What is
    ground-truth resilience for this cohort? Until that is answered,
    `self_supervised` adapts dynamics only and cannot honestly claim to
    improve resilience-score accuracy.
15. **Demo display mappings are simulator conveniences, not calibrations**
    — `DEMO_BPM_RANGE`, `DEMO_SDNN_RANGE_MS`, and the nominal 24 h
    `DEMO_NOMINAL_SESSION_GAP_HOURS` stand-in for the CfC input vector's
    third element. All flagged in `config.py` and surfaced in the UI.
16. **The 3D glove was never seen rendering.** The scene mounts, the
    WebGLRenderer is constructed at the correct size
    (`data-engine="three.js r169"`, 694×475 backing store), WebGL is
    available and no console errors are thrown — but this environment's
    browser pane does not composite, so `requestAnimationFrame` is
    paused and no screenshot could be taken. The animation loop is
    therefore **unverified visually**. It needs one look in a real
    browser before any demo.

## Still unverified, unchanged from the original pass

Whisper on real audio, Ollama/Llama-3-8B output quality, Coqui/ElevenLabs
TTS, Twilio dispatch, Supabase Auth/RLS against real Postgres, MediaPipe
against a live webcam, Web Serial against the real Arduino glove, and the
30-minute firmware serial-buffer soak test. None of these were faked to
look more finished.

---

# Update 2 — demo mode everywhere, the landing page, and Vision Mode

## Demo mode extended to check-in and clinician

The first pass deliberately refused these two surfaces on Section 0.3
grounds. The user overruled that, which is their call; it is recorded
here so the reasoning is not lost.

What was kept, because it is what actually protects anyone:

- **Nothing synthetic reaches a database.** `routers/demo.py` still
  imports no DB layer, and `tests/test_demo_isolation.py` still fails the
  build if that changes. Demo content comes from
  `services/demo_narrative_service.py`.
- **No simulated alert ever dispatches.** The scripted check-in contains
  no crisis utterance, so nothing can drive the safety gate. The
  emergency screen is reachable only at `/emergency?preview=1`, is
  labelled "Preview" on screen, runs no countdown, and touches no Twilio
  code path.
- **Evidence quotes are still verbatim.** `_assert_quotes_are_verbatim()`
  runs at import and raises if any scripted `evidence_quote` is not a
  literal substring of its own transcript line. A demo that showed a
  quote which was not in the text above it would teach viewers to trust
  the exact thing the real validator exists to catch.
- **Demo patients are named for what they demonstrate** — "Demo ·
  deteriorating trajectory" — not given human names. One of the three
  exists specifically to show what a glove-less session gap looks like.
- **PDF export is disabled in demo mode.** A clinical report is a file
  that outlives the screen it was labelled on.

Verified in the browser: at t=42s the scripted turn "I don't want to make
it into a whole thing" is classified `emotional_reasoning` at confidence
0.52 (below the 0.6 threshold, so `uncertain`, and Agent B is not
invoked) while the glove channel reads clench 0.941 / HRV 0.810 / fidget
0.117 against pose 0.179, suppression index +0.504. Calm words, unsure
classifier, and the physiological channel well over the conjunction —
which is the entire thesis, on screen, from the real detector.

## Layout and colour

- Containers went from `max-w-6xl` (1152 px) to `max-w-[1680px]`. On a
  1900 px display the old layout left ~700 px of margin while content
  scrolled off the bottom. The device view is now three columns.
- **The channel palette failed the data-viz validator and was replaced.**
  The old composite-green and fidget-teal sat ΔE 7.5 apart in normal
  vision (floor is 15 — hard to tell apart even with full colour vision),
  and the old pose grey was under the chroma floor. Re-derived by the job
  each colour does: the three physical sensors take the validated
  categorical trio (all-pairs PASS, worst normal-vision ΔE 31.3);
  composite takes the sequential blue; pose is neutral ink as a lone
  series; and the suppression index is now **diverging** — warm above
  zero, cool below, grey at the midpoint — because it is a signed
  difference and a single hue was throwing the sign away.

## Landing page (`/`)

Check-in moved to `/checkin`, linked directly from the header on every
screen so a returning patient never scrolls a marketing page to start a
session.

A pinned scroll scene drives a six-beat sequence from one `progress`
value. The payoff at beat 5 is not an "AI magic" flourish: the posture
overlay and the fingertip nodes converge into a single point, which is
`suppression_index = composite_glove_tension − tension_pose` drawn
literally, in the same diverging colours the app uses for that value
everywhere else.

Honest by construction:

- The figure is an abstract dark silhouette with landmark points, not a
  rendered person. Two reasons: there is no real person's likeness to
  use, and CRN never persists raw video — a page implying a camera is
  watching someone's actual face would misrepresent the privacy model.
- `prefers-reduced-motion` and missing WebGL both fall back to the same
  six beats as static text — the whole sequence, not a degraded teaser.
- Each beat has an `aria-live` text alternative, since a `<canvas>` is
  invisible to a screen reader.
- Scroll is native sticky positioning, not a scroll-hijacking library.
  **This deviates from the spec's `drei/ScrollControls` recommendation**:
  ScrollControls owns its own scroll container, which fights DOM copy
  overlays. Flagged rather than silently substituted.

## Vision Mode (`/vision`)

A separate, opt-in route. **The patient check-in is untouched** — still a
hidden 1×1 canvas, still no overlay, still no live numbers. The screen
says why, so the two do not read as an inconsistency.

- Face landmarks + blendshapes via MediaPipe Tasks Vision, pose via the
  existing Pose solution, both over **one** camera stream.
- Pose maths was extracted to `lib/poseMath.ts` and is now imported by
  both `usePose` (session path) and the panel. The spec warned against a
  second client-side implementation drifting out of sync; there is only
  one. Weights still come from `/config/client`, not a local copy.
- **No combined facial-tension score exists anywhere in this build**, and
  the face channel does not enter `merged_tension`, `suppression_index`,
  the CfC input vector or the PDF. Pose and glove each have a documented
  weighted formula; facial data has none, and a made-up one sitting next
  to two real ones would look equally official. Raw named blendshapes
  only, no emotion labels.
- Landmark geometry, not facial recognition: no embeddings, no identity
  matching.
- `face_ticks` persistence was **not** built. The spec frames it as an
  optional extension with conditional acceptance criteria, and it needs a
  DB table, a WS message and RLS policies that are only worth adding once
  someone wants the data.

### A bug this found

Sustained pose-`send()` failures were being swallowed entirely, so a
completely broken pose channel looked identical to "nobody is in frame" —
the panel would report "No body detected" forever while the real problem
was that the model never loaded. It now counts consecutive failures and
surfaces the real error after 30.

## What could not be verified here

- **The overlay has never been checked against a real face.** The
  headless harness uses Chrome's synthetic green test device, which
  contains no face or body — so "No face detected" was correct, but the
  spec's manual check ("landmark points visibly line up with the actual
  eyes, brows, mouth and shoulders") still needs one look through a real
  webcam.
- **Frame rate is unmeasured on real hardware.** `requestAnimationFrame`
  runs at ~5.5 fps in this headless context (11 frames in 2 s, measured),
  so the fps counters read 0. Pacing was added to hold pose at a 30 fps
  ceiling instead of running once per animation frame, but the real
  sustained rate with both detectors running is still unknown.
- **No mid-range mobile testing.** Both the scroll scene and the dual
  detectors are GPU-heavy and the spec explicitly calls for it.
- **`prefers-reduced-motion` was implemented but not verified by actually
  toggling the OS setting** — the spec asks for that specifically.

## Content still needed before the landing page ships

Deliberately left as gaps rather than filled with plausible placeholders:

1. **Final title / tagline.** Current hero uses the product name and a
   headline built from the WHO-cited figure already in the spec.
2. **Target audience.** Undecided, so all three CTAs are presented
   neutrally rather than one being promoted on a guess.
3. **Achievements.** The module is *absent*, not stubbed. No user counts,
   no accuracy numbers, no "validated by" claims.
4. **"Additional materials".** Not built; no placeholder shipped.
5. **Routing.** Landing at `/` with check-in at `/checkin` is the spec's
   stated default. Keeping the landing page on a separate marketing
   subdomain instead is a two-line change.

---

# Update 3 — checked against the CRN Glove design note

The glove summary was reviewed against what is built. Three things came out
of it.

## 1. The tau direction was backwards (fixed)

The design note states it plainly: *"High tension = smaller tau = hidden
state evolves faster = model is more sensitive to cognitive changes during
tense sessions."* Section 12 says the same thing from the other side —
small tau means fast, high-sensitivity evolution.

`apply_tau_scale()` returned `modulator * CFC_TAU_SCALE_FACTOR`, and the
modulator *is* the tension (`composite_glove_tension` or `merged_tension`,
both rising with stress). So the value rose with tension. Anything
downstream treating it as tau would have made the model **least** sensitive
exactly when a session was most tense.

No model behaviour was actually wrong, because nothing is wired into the
ncps cell yet (open item 4). But the quantity was named "tau", was surfaced
in the UI as "τ routing", and a later wiring-up would have inherited the
inversion silently.

Fixed by separating the two quantities:

- `apply_tau_scale()` keeps the spec's literal instruction and is now
  documented as returning a scaled **tension**, not a tau.
- `derive_tau_from_tension()` is new and encodes the documented inverse
  direction.
- Three tests now pin it: tau falls as tension rises, tau is monotonic and
  clamps out-of-range inputs, and `apply_tau_scale` is asserted *not* to
  behave like a tau.

**# TODO(clarify):** the direction is documented; the functional form is
not. The reciprocal used is the simplest bounded monotonic decreasing map
that honours the stated direction, and it is a proposal, not spec. It needs
real constants before it reaches the forward pass.

## 2. The presenter demo needed a mode that did not exist

The note's demo framing is: *"Have the presenter wear the glove while
walking through a scripted 'bad day' scenario. Judges watch the tension
vector on screen respond in real time."*

Nothing served that. The demo check-in paired a scripted transcript with
**simulated** signals; the device view showed **real** glove signals with no
transcript; and the live check-in deliberately shows the patient no numbers
at all.

The check-in walkthrough now has a signal-source switch:

- **Simulated signals** — unchanged, no hardware needed.
- **Live glove** — the real glove over Web Serial plus the real camera for
  the pose channel, so the suppression index on screen is a genuine
  cross-modal measurement while the conversation stays scripted.

Mixing the two is acceptable only because each half is labelled: a banner
reads "Transcript scripted · signals live", and the readout column is
tagged LIVE or SIMULATED. With no glove attached the channels read "—" and
say so — *not a zero, and not a fallback to the simulator*.

Selecting "Simulated" never opens the camera.

## 3. The shell banner contradicted the page (fixed)

With the live-glove source selected, the demo banner still said "Every
signal on screen is simulated by demo_signal_service.py" while the page
below it said the signals were live. A banner that is wrong about
provenance is worse than no banner — it is the one thing a viewer should be
able to trust without reading further.

`ModeContext` now carries `demoSignalsAreLive`, the walkthrough sets it
(and clears it on unmount, so no other screen inherits the claim), and the
banner switches wording accordingly.

## Confirmed unchanged

- `docs/BOM.md` matches the note line for line, including the ~₹900 total.
- Sensor placement in the 3D model matches: MAX30102 at the fingertip,
  MPU6050 and the Nano in the wrist pocket, flex sensors on the dorsal
  finger surface.
- The CSV protocol matches: `HRV,Fidget,Clench,Composite,BPM,SDNN` every
  200 ms at 9600 baud, USB only.
- The note describes suppression as three conditions (low fidget, high
  clench, high HRV tension) because that is all the glove can see. The
  implementation keeps the **four**-condition conjunction from Section 8,
  which adds `tension_pose < 0.40` — the cross-modal half. These are
  consistent, not conflicting: the note is scoped to the glove.
- The "novel claim" wording in the note is not reproduced anywhere in the
  UI or docs as a validated result, per Section 0.4.

---

# Update 4 — the facial channel

The model considered posture and physiology and ignored the face entirely.
It now has a fifth input.

## What was added, and what was refused

Built, because each is a measurement:

| Quantity | What it actually is |
|---|---|
| `gaze_on_camera` | angular distance of the head-and-eye axis from the camera axis, through a configurable cone |
| `smile` | mean of the model's own `mouthSmileLeft/Right` coefficients |
| `eye_openness` | `1 − mean(eyeBlinkLeft, eyeBlinkRight)` |
| `blink_rate` | blinks/min, counted from threshold crossings with a refractory window |
| `facial_tension` | **provisional** weighted composite of brow / eye-squint / mouth-press groups |

**Not built: a confidence score.** It was asked for and it is the one thing
here with nothing behind it. There is no validated mapping from facial
geometry to confidence; producing one would put an invented number beside two
documented formulas, looking equally official, in a tool where a clinician
might act on it. The observable correlates people usually mean by "looks
confident" — gaze, smile, blink rate, brow tension — are all surfaced
individually, and the inference is left to a person.
`tests/test_facial_utils.py` asserts no symbol or field in the module
contains "confidence", "emotion" or "mood", so this cannot be quietly added
back later because it demoed well.

## The fifth input

`CFC_INPUT_SIZE` went 4 → 5. The facial channel is **appended**, so the four
documented inputs keep their meanings and positions, and `merged_tension` and
`suppression_index` keep their exact Section 8 definitions — the face enters
neither.

Changing the input size invalidated the trained checkpoint, so the synthetic
archetypes were regenerated with a facial channel (correlated with severity,
and in the deteriorating archetype with suppression, since a suppressing
person tends to hold the face still) and `ml/population_prior.pt` was
retrained.

### Does the channel earn its place?

Retraining on changed data and comparing headline numbers would measure the
data change, not the channel. So `ml/cfc_train.py` gained an `--ablate` flag
that zeroes one input column and reports without writing a checkpoint:

| | MAE | R² |
|---|---|---|
| 5 inputs | 0.0554 | 0.808 |
| `--ablate facial_tension` | 0.0574 | 0.798 |

A small, real improvement — the network can use the channel. **That is all it
shows.** These are synthetic trajectories whose facial channel I designed to
correlate with suppression, so the gain partly reflects the generator's own
construction. It is not evidence that facial data helps on real people.

## Wiring

The backend accepted a `face_landmarks` message that nothing sent, which
would have left the model never seeing a face in a real session. Closed:
`usePose` now exposes its hidden video element, `useFaceChannel` attaches the
Face Landmarker to that **same** stream (one camera per session, not two),
and `LiveSession` sends the derived scalars at the 1000 ms cadence the other
channels use.

Nothing about this is rendered during a check-in. Section 7 is about what the
patient can see, not about what is computed — the session screen still has no
overlay and no numbers.

Only derived scalars go on the socket. No landmark array and no frame, the
same rule pose and glove already follow.

## A bug the tests caught

`BlinkCounter.last_blink_at` initialised to `0.0`, which reads as "a blink
just happened at t=0", so the refractory check swallowed the **first** blink
of every session. A silent off-by-one that would only ever show up as a rate
reading slightly low, forever. Now `-inf`.

## Caveats carried on every surface

- **"Toward camera" is not eye contact.** It measures orientation relative to
  the camera, which sits above or beside the screen the other person's face
  is on — someone looking directly at their interviewer measures as slightly
  off-axis. Every label says "toward the camera" for this reason.
- **`facial_tension` weights are proposed, not spec.** Pose (0.40/0.35/0.25)
  and glove (0.40/0.35/0.25) come from the source documents. Nothing
  equivalent exists for facial data. The UI tags the number "proposed,
  unvalidated" and shows its three components so it is not one figure to
  trust on faith.
- **The eye-rotation constants in `gazeAngleDeg` are geometry estimates**, not
  calibrated against this camera or model. They set the falloff rate.
- **A model version that renames a category is surfaced**, not silently
  absorbed: a missing group makes the composite report unavailable rather
  than recomputing over what is left and shifting every dependent number.

---

# Update 5 — model audit, real-data calibration, and six bugs

Every model was gone through and tested. Six bugs were found; all six shared
a shape, which is why they survived: **the code ran, the numbers looked
plausible, and nothing raised.**

Test count went 100 → 146.

## The bugs

### 1. The trained model was never loaded (critical)

`CfCRuntime._ensure_loaded()` called `new_model()` and ran it.
`ml/population_prior.pt` — the checkpoint everything had been trained into —
was never opened. **Every resilience score in the system came out of a
randomly-initialised network.**

Nothing looked wrong, because an untrained CfC still emits a well-behaved
number in [0, 1].

Now: the runtime loads a per-user fine-tune if one exists, otherwise the
population prior, otherwise logs an error and reports
`weights_source = "UNTRAINED_RANDOM_INIT"`. The demo stream reports its
`weights_source` too. Also fixed: the configured path was relative, so
whether the prior loaded at all depended on the directory uvicorn was started
from.

### 2. A new model per tick (critical)

`CfCRuntime()` was constructed *inside* the per-tick handler. So the hidden
state carried between ticks was being fed into a **different random network
each time** — the entire continuous-time premise was a no-op.

Now: one runtime per session, held on the session state.

### 3. The hidden state never persisted (critical)

`users.cfc_hidden_state_blob` was in the schema, had `save_hidden_state` and
`load_hidden_state` helpers written for it, and was **read and written by
nothing.** Section 12's "never resetting" longitudinal model reset on every
session.

Now: loaded at session start, written when the socket closes, with a loud log
if a corrupt blob forces a fresh start — because starting fresh changes what
every subsequent score means.

### 4. The trajectory safety check could never fire (critical)

The call site passed a literal `delta2_R=None`, with a comment saying it
would be populated later. It never was. **Check B — the predictive half of
the safety gate, the one that can fire before the patient says anything
alarming — had never fired and could not.**

Every unit test on the check itself passed. They tested the function, not the
wiring.

Now: the state carries the latest second derivative, and it is seeded at
session start from the last `cfc_trajectory_log` row so the check is armed on
the first tick rather than only after two have elapsed inside a session.

### 5. Six session columns were read but never written

`sessions.cfc_output`, `delta_R`, `delta2_R`, `cfc_input_vector`,
`primary_distortion`, `distortion_severity` — read in four places, assigned
in none. Visible symptoms: every trajectory row recorded resilience 0.0, the
patient journal showed a null score, the clinician graph was empty, and Check
B had nothing to seed from.

Now written per tick (not at session end — `POST /session/end` reads them and
the client calls it before the socket finishes closing).

### 6. The first blink of every session was swallowed

`BlinkCounter.last_blink_at` initialised to `0.0`, which reads as "a blink
just happened at t=0", so the refractory check ate the first one. Would only
ever have shown as a rate reading permanently slightly low.

## Cross-runtime parity

The pose and facial formulas exist twice — Python for the session path,
TypeScript because the browser needs them at frame rate. Two implementations
of one formula is drift with no natural alarm: the panel would keep showing
confident numbers that quietly disagreed with what the model was fed.

`tests/test_frontend_backend_parity.py` bundles the real TypeScript with
esbuild, runs both over identical vectors, and asserts agreement to 1e-9.
They currently agree exactly.

## Real-data calibration

No sensor is available, so the physiological constants were checked against
real recordings: PhysioNet's *RR interval time series from healthy subjects*,
30-second non-overlapping windows, SDNN and heart rate computed exactly as
Section 6 specifies the firmware computes them.
`backend/ml/validation/hrv_reference.py`, reproducible.

**Cohort selection mattered, and the first pass got it wrong.** The dataset
spans "1 month to 55 years" and 137 of its 147 records are infants. Pooling
them gave a 50–166 bpm reference range that describes nobody, against which
the adult config looked badly wrong for the wrong reason. The script now uses
the dataset's own `patient-info.csv` to keep subjects aged ≥18, and reports
the exclusion rather than hiding it. Final reference: **9 adults aged 24–55,
21,592 windows.**

### What that changed

| Constant | Was | Now | Basis |
|---|---|---|---|
| Firmware `SDNN_LOW/HIGH` | 20–100 ms | **12–150 ms** | real adult p1–p99 |
| `DEMO_SDNN_RANGE_MS` | 18–92 ms | **12–150 ms** | same |
| `DEMO_BPM_RANGE` | 58–104 | **50–110** | real adult p1–p99 |

The old firmware range **clipped 13.61% of real adult readings to a rail** —
8.14% stuck at `hrv_tension = 1.0`, which is the worst place to lose
resolution, since low SDNN is the high-load state the system exists to
notice. The calibrated range clips 2.20%.

### The finding that is NOT fixed

Calibrating the normalisation exposed something bigger:

> Under the calibrated range, `hrv_tension >= 0.65` — the spec'd
> `SUPPRESSION_HRV_MIN` — corresponds to SDNN ≤ 60.3 ms, which is **75.2% of
> ordinary healthy-adult 30-second windows.**

The "high HRV tension" leg of the four-condition suppression conjunction is
satisfied by three quarters of ordinary resting physiology. It is close to
always-true and contributes almost nothing; the conjunction's specificity is
being carried by the other three conditions. It was 60.9% under the old
range, so calibration exposed this rather than causing it.

**The threshold was not changed.** It is spec'd (Section 8), and Section 0.5
is explicit that thresholds do not drift silently. Measured candidates are
recorded in `config.py` for whoever decides:

| Threshold | Selects |
|---|---|
| 0.877 | bottom 25% of SDNN |
| 0.933 | bottom 10% |
| 0.960 | bottom 5% |

Choosing among these is a clinical decision about how unusual a state should
be before it counts. `tests/test_hrv_calibration.py` pins the measurement so
it cannot be quietly forgotten, and fails if the threshold is changed to
something still undiscriminative.

### What the calibration does NOT establish

Healthy adults going about their day, not a labelled stress protocol. This
fixes the *ranges*. It says nothing about whether high `hrv_tension`
corresponds to psychological distress — that needs stress-labelled data and
clinician input, and the claim is not made anywhere.
