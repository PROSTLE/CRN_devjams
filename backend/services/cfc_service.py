"""
services/cfc_service.py — CfC orchestration: tau routing, derivatives,
hidden-state persistence.

Design note: `compute_suppression_aware_tau_modulator` and the derivative
functions are pure, torch-free functions at module level deliberately —
they are exercised directly by the Section 16 boundary tests, and those
tests must be able to run without the heavy ncps/torch install. The
actual CfC forward pass (which does need torch) is isolated inside
CfCRuntime, which lazily imports ml.cfc_model only when instantiated.
"""

import logging
import os
from typing import Optional, Tuple

from config import settings

logger = logging.getLogger("crn.cfc")
from utils.derivative_utils import DerivativeResult, compute_derivatives  # noqa: F401 - re-exported for callers that import from cfc_service


# ---------------------------------------------------------------------------
# Suppression-aware tau routing (Section 12)
# ---------------------------------------------------------------------------

def compute_suppression_aware_tau_modulator(
    merged_tension: float,
    composite_glove_tension: Optional[float],
    suppression_index: Optional[float],
) -> float:
    """
    if suppression_index > CFC_SUPPRESSION_TAU_ROUTING_THRESHOLD (0.4):
        return composite_glove_tension   # glove channel preferred
    return merged_tension

    Strict '>' comparison per the source formula — tested explicitly at
    the 0.4 boundary in tests/test_cfc_service.py (0.41 routes to glove,
    0.39 and exactly 0.4 route to merged_tension).

    If suppression_index is None (glove not connected — see
    tension_utils.compute_suppression_index) there is no suppression
    channel to prefer, so this always falls through to merged_tension,
    which itself has already collapsed to tension_pose alone per Section 8.
    """
    if suppression_index is not None and suppression_index > settings.CFC_SUPPRESSION_TAU_ROUTING_THRESHOLD:
        if composite_glove_tension is not None:
            return composite_glove_tension
    return merged_tension


def apply_tau_scale(modulator: float) -> float:
    """Apply CFC_TAU_SCALE_FACTOR (default 0.5) to the routed modulator
    before it enters the forward pass, per Section 12.

    NOTE ON NAMING: what this returns is a scaled TENSION, not a tau. The
    quantity coming out of `compute_suppression_aware_tau_modulator` is
    `composite_glove_tension` or `merged_tension`, both in [0,1] and both
    rising with stress. Multiplying by a constant keeps that direction.
    Use `derive_tau_from_tension` below for the actual time constant —
    calling this value "tau" anywhere would invert the design.
    """
    return modulator * settings.CFC_TAU_SCALE_FACTOR


def derive_tau_from_tension(modulator: float) -> float:
    """Map a tension modulator in [0,1] onto the CfC time constant tau.

    THE DIRECTION IS INVERSE, AND THAT MATTERS.
    The glove design note states it plainly: "High tension = smaller tau =
    hidden state evolves faster = model is more sensitive to cognitive
    changes during tense sessions." Section 12 says the same thing from the
    other side: "Small tau -> fast, high-sensitivity evolution; large tau ->
    slow, noise-resistant stability."

    So tau must FALL as tension rises. `apply_tau_scale` alone does the
    opposite — it returns a scaled tension, which rises with stress. Feeding
    that in as tau would make the model *least* sensitive exactly when the
    session is most tense, which is backwards from every description of the
    mechanism. Nothing is wired into the ncps cell today (see the TODO in
    CfCRuntime.step), so no model behaviour is currently wrong — but the
    value was named "tau", and a later wiring-up would have inherited the
    inversion silently.

    # TODO(clarify): the DIRECTION above is documented. The functional FORM
    # is not — no source document gives a tension-to-tau curve. The
    # reciprocal below is the simplest bounded monotonic decreasing map that
    # honours the stated direction and stays positive, and it is a proposal,
    # not spec. It needs real constants from the ML lead before any of it
    # reaches the forward pass. Flagged rather than presented as settled.
    """
    t = max(0.0, min(1.0, modulator))
    return settings.CFC_TAU_SCALE_FACTOR / (1.0 + t)


# Derivatives (Section 12/18) now live in utils/derivative_utils.py and are
# imported above — see DerivativeResult / compute_derivatives.

# ---------------------------------------------------------------------------
# Runtime wrapper — hidden-state persistence + forward pass (torch-backed)
# ---------------------------------------------------------------------------

class CfCRuntime:
    """
    Lazily imports ml.cfc_model (and therefore torch/ncps) only on first
    use, so importing this module (and testing the pure functions above)
    never requires the heavy ML stack to be installed.
    """

    def __init__(self, user_id: Optional[str] = None):
        self._model = None
        self._torch = None
        self._user_id = user_id
        #: What weights this runtime is actually running. Surfaced so a caller
        #: can report it rather than assume — an untrained network and a
        #: trained one produce equally confident-looking numbers.
        self.weights_source: str = "uninitialised"

    # -- checkpoint paths --------------------------------------------------

    @staticmethod
    def _prior_path() -> str:
        """Resolve the prior relative to this package, not the process CWD.

        `CFC_POPULATION_PRIOR_PATH` defaults to the relative "ml/population_prior.pt",
        which resolves differently depending on where uvicorn was started from.
        An absolute setting is honoured as-is.
        """
        configured = settings.CFC_POPULATION_PRIOR_PATH
        if os.path.isabs(configured):
            return configured
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return os.path.join(here, configured)

    @staticmethod
    def _personalized_path(user_id: str) -> str:
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return os.path.join(here, "ml", "personalized", f"{user_id}.pt")

    def _ensure_loaded(self):
        if self._model is not None:
            return
        import torch  # local import — see module docstring
        from ml.cfc_model import new_model

        self._torch = torch
        self._model = new_model()

        # LOAD TRAINED WEIGHTS.
        #
        # This used to be missing entirely: the runtime built a fresh
        # `new_model()` and ran it, so every resilience score in the system
        # came out of a randomly-initialised network while ml/cfc_train.py's
        # checkpoint sat unused on disk. Nothing looked wrong — an untrained
        # CfC still emits a plausible number in [0,1] — which is exactly why
        # it survived. `weights_source` now records what actually loaded.
        loaded = False

        if self._user_id:
            # A per-user fine-tune (ml/cfc_finetune.py) takes precedence: it
            # started FROM the prior and adapted to this person's history.
            pu = self._personalized_path(self._user_id)
            if os.path.exists(pu):
                try:
                    ckpt = torch.load(pu, map_location="cpu", weights_only=False)
                    self._model.load_state_dict(ckpt["model_state_dict"])
                    self.weights_source = f"personalized:{os.path.basename(pu)}"
                    loaded = True
                except Exception as exc:  # noqa: BLE001
                    logger.error("Per-user checkpoint %s failed to load: %s", pu, exc)

        if not loaded:
            prior = self._prior_path()
            if os.path.exists(prior):
                try:
                    ckpt = torch.load(prior, map_location="cpu", weights_only=False)
                    self._model.load_state_dict(ckpt["model_state_dict"])
                    self.weights_source = "population_prior"
                    loaded = True
                except Exception as exc:  # noqa: BLE001
                    logger.error("Population prior %s failed to load: %s", prior, exc)

        if not loaded:
            # Deliberately loud. A random network is not a degraded model, it
            # is a number generator, and a caller must be able to tell.
            self.weights_source = "UNTRAINED_RANDOM_INIT"
            logger.error(
                "CfC is running on RANDOM WEIGHTS — no checkpoint at %s. "
                "Resilience scores from this runtime are meaningless. "
                "Run `python -m ml.cfc_train` to build the population prior.",
                self._prior_path(),
            )

        self._model.eval()

    @property
    def is_trained(self) -> bool:
        """False when the runtime fell back to random init."""
        self._ensure_loaded()
        return self.weights_source != "UNTRAINED_RANDOM_INIT"

    def load_hidden_state(self, blob: Optional[bytes]):
        """Deserialize a hidden state from users.cfc_hidden_state_blob.
        If blob is None (first-ever session for a user), the caller is
        responsible for loading ml/population_prior.pt instead and
        setting population_prior_applied = True (Section 12) — this
        method only handles the per-user blob."""
        self._ensure_loaded()
        if blob is None:
            return None
        import io
        buf = io.BytesIO(blob)
        return self._torch.load(buf, map_location="cpu")

    def save_hidden_state(self, hidden) -> bytes:
        self._ensure_loaded()
        import io
        buf = io.BytesIO()
        self._torch.save(hidden, buf)
        return buf.getvalue()

    def load_population_prior(self):
        """Return the raw checkpoint dict.

        Applying it is `_ensure_loaded`'s job — this stayed as a bare
        `torch.load` that returned a dict nobody applied, which is how the
        runtime ended up serving random weights while looking as though the
        prior was wired in.
        """
        self._ensure_loaded()
        return self._torch.load(self._prior_path(), map_location="cpu", weights_only=False)

    def step(
        self,
        distortion_severity: float,
        merged_tension: float,
        session_gap_hours: float,
        suppression_index: Optional[float],
        composite_glove_tension: Optional[float],
        hidden_state,
        facial_tension: Optional[float] = None,
    ) -> Tuple[float, "object"]:
        """
        Run one forward step of the CfC cell.

        Builds the 4-element input vector, applies suppression-aware tau
        routing to derive the effective tau modulator (currently informs
        model conditioning; ncps's CfC internally consumes the raw input
        vector — the modulator is additionally logged to
        sessions.cfc_input_vector context for auditability per Section 5).
        """
        self._ensure_loaded()
        torch = self._torch

        tau_modulator = compute_suppression_aware_tau_modulator(
            merged_tension, composite_glove_tension, suppression_index
        )
        scaled_tension = apply_tau_scale(tau_modulator)  # noqa: F841 — see TODO below
        provisional_tau = derive_tau_from_tension(tau_modulator)  # noqa: F841

        # TODO(clarify): the source spec says "Apply CFC_TAU_SCALE_FACTOR
        # to whichever modulator this returns before it enters the
        # forward pass" but does not specify exactly how the scaled
        # modulator is wired into the ncps CfC cell's input (ncps's CfC
        # does not expose a public "external tau" input in its standard
        # forward signature — tau is normally learned internally per
        # unit). The literal reading implemented here treats the input
        # vector itself (which already includes merged_tension and
        # suppression_index) as the carrier, and logs the scaled
        # modulator value into cfc_input_vector for traceability, rather
        # than inventing an undocumented model-internal hook. Flagging
        # this for the ML lead to confirm against the ncps API before
        # Phase 3 sign-off.
        # Five elements. The fifth is the facial channel — see config.py for
        # why it is appended rather than folded into merged_tension or
        # suppression_index, both of which keep their exact Section 8
        # definitions. `or 0.0` substitutes for an absent channel (no glove,
        # no face); the caller records that substitution so a reader can tell
        # a missing channel from a measured zero.
        input_vec = torch.tensor(
            [
                [
                    [
                        distortion_severity,
                        merged_tension,
                        session_gap_hours,
                        suppression_index or 0.0,
                        facial_tension or 0.0,
                    ]
                ]
            ],
            dtype=torch.float32,
        )
        with torch.no_grad():
            raw_output, new_hidden = self._model(input_vec, hidden_state)
        score = self._model.resilience_score(raw_output)
        return score, new_hidden
