"""
tests/test_cfc_runtime_integrity.py — the CfC actually runs the model it
claims to run.

These guard four bugs that all shipped together and all looked fine from the
outside, because an untrained CfC emits a perfectly plausible number in
[0, 1] and a reset hidden state produces a perfectly plausible trajectory:

  1. the trained checkpoint was never loaded — `_ensure_loaded` built a fresh
     `new_model()` and ran that
  2. a new runtime was constructed per tick, so the hidden state carried
     between ticks was fed to a different random network each time
  3. `users.cfc_hidden_state_blob` was never read or written, so the
     "never resetting" longitudinal model reset every session
  4. per-user fine-tuned checkpoints were never loaded

Nothing in the output would have told you. That is the reason these are
tests and not a code comment.
"""

import os

import pytest
import torch

from ml.cfc_model import new_model
from services.cfc_service import CfCRuntime


def _prior_exists() -> bool:
    return os.path.exists(CfCRuntime._prior_path())


# ---------------------------------------------------------------------------
# 1 — trained weights are loaded
# ---------------------------------------------------------------------------


def test_runtime_loads_the_trained_prior_not_random_weights():
    if not _prior_exists():
        pytest.skip("population_prior.pt not built — run `python -m ml.cfc_train`")
    r = CfCRuntime()
    r._ensure_loaded()
    assert r.weights_source == "population_prior"
    assert r.is_trained is True


def test_loaded_weights_differ_from_a_fresh_random_model():
    """The strongest available check that something was actually loaded: a
    trained state dict must not equal a freshly initialised one."""
    if not _prior_exists():
        pytest.skip("population_prior.pt not built")
    r = CfCRuntime()
    r._ensure_loaded()
    fresh = new_model().state_dict()
    loaded = r._model.state_dict()
    assert set(fresh) == set(loaded)
    assert not all(torch.equal(fresh[k], loaded[k]) for k in fresh), (
        "runtime weights are identical to a random init — the checkpoint did not load"
    )


def test_untrained_state_is_reported_not_hidden(monkeypatch, tmp_path):
    """If no checkpoint exists the runtime must say so loudly. A random
    network is not a degraded model, it is a number generator, and a caller
    has to be able to tell the difference."""
    monkeypatch.setattr(CfCRuntime, "_prior_path", staticmethod(lambda: str(tmp_path / "nope.pt")))
    r = CfCRuntime()
    r._ensure_loaded()
    assert r.weights_source == "UNTRAINED_RANDOM_INIT"
    assert r.is_trained is False


def test_prior_path_does_not_depend_on_the_process_working_directory():
    """The configured path is relative, so resolving it against the CWD made
    loading succeed or fail depending on where uvicorn was started."""
    resolved = CfCRuntime._prior_path()
    assert os.path.isabs(resolved)
    cwd_before = os.getcwd()
    try:
        os.chdir(os.path.expanduser("~"))
        assert CfCRuntime._prior_path() == resolved
    finally:
        os.chdir(cwd_before)


# ---------------------------------------------------------------------------
# 2 — determinism, which a per-tick random model would destroy
# ---------------------------------------------------------------------------


def test_same_inputs_and_hidden_state_give_the_same_score():
    """Two runtimes over the same checkpoint must agree. When each tick built
    its own random model this failed silently — every tick scored the same
    input differently and it just looked like natural variation."""
    if not _prior_exists():
        pytest.skip("population_prior.pt not built")
    a, b = CfCRuntime(), CfCRuntime()
    args = dict(
        distortion_severity=0.42,
        merged_tension=0.55,
        session_gap_hours=24.0,
        suppression_index=0.3,
        composite_glove_tension=0.6,
        facial_tension=0.35,
    )
    sa, _ = a.step(hidden_state=None, **args)
    sb, _ = b.step(hidden_state=None, **args)
    assert sa == pytest.approx(sb, abs=1e-6)


def test_hidden_state_actually_changes_the_next_score():
    """If the hidden state were being discarded, or fed to a different
    network each tick, history would have no effect on the next output."""
    if not _prior_exists():
        pytest.skip("population_prior.pt not built")
    r = CfCRuntime()
    args = dict(
        distortion_severity=0.4,
        merged_tension=0.5,
        session_gap_hours=24.0,
        suppression_index=0.2,
        composite_glove_tension=0.5,
        facial_tension=0.3,
    )
    first, h1 = r.step(hidden_state=None, **args)
    second, _ = r.step(hidden_state=h1, **args)
    assert first != pytest.approx(second, abs=1e-9), "identical input twice gave an identical score — the hidden state is not being carried"


# ---------------------------------------------------------------------------
# 3 — hidden-state round trip
# ---------------------------------------------------------------------------


def test_hidden_state_survives_a_save_load_round_trip():
    """The blob written at the end of one session has to reconstruct the
    exact tensor the next session resumes from."""
    if not _prior_exists():
        pytest.skip("population_prior.pt not built")
    r = CfCRuntime()
    _, hidden = r.step(
        distortion_severity=0.5,
        merged_tension=0.5,
        session_gap_hours=24.0,
        suppression_index=0.1,
        composite_glove_tension=0.4,
        hidden_state=None,
        facial_tension=0.2,
    )
    blob = r.save_hidden_state(hidden)
    assert isinstance(blob, (bytes, bytearray)) and len(blob) > 0
    restored = r.load_hidden_state(blob)
    assert torch.allclose(hidden, restored)


def test_resuming_from_a_saved_state_continues_the_trajectory():
    """A resumed session must score as though it never stopped. This is the
    Section 12 'never resetting' claim, expressed as an assertion."""
    if not _prior_exists():
        pytest.skip("population_prior.pt not built")
    args = dict(
        distortion_severity=0.45,
        merged_tension=0.6,
        session_gap_hours=24.0,
        suppression_index=0.25,
        composite_glove_tension=0.55,
        facial_tension=0.4,
    )
    unbroken = CfCRuntime()
    _, h = unbroken.step(hidden_state=None, **args)
    continuous, _ = unbroken.step(hidden_state=h, **args)

    # Same history, but round-tripped through the blob a session boundary
    # would have written.
    saver = CfCRuntime()
    _, h2 = saver.step(hidden_state=None, **args)
    blob = saver.save_hidden_state(h2)

    resumed = CfCRuntime()
    after_resume, _ = resumed.step(hidden_state=resumed.load_hidden_state(blob), **args)

    assert after_resume == pytest.approx(continuous, abs=1e-6)


def test_a_fresh_state_scores_differently_from_a_resumed_one():
    """Guards the failure the persistence bug actually caused: every session
    silently starting from zero while still producing plausible numbers."""
    if not _prior_exists():
        pytest.skip("population_prior.pt not built")
    args = dict(
        distortion_severity=0.45,
        merged_tension=0.6,
        session_gap_hours=24.0,
        suppression_index=0.25,
        composite_glove_tension=0.55,
        facial_tension=0.4,
    )
    r = CfCRuntime()
    _, h = r.step(hidden_state=None, **args)
    resumed, _ = r.step(hidden_state=h, **args)
    from_scratch, _ = r.step(hidden_state=None, **args)
    assert resumed != pytest.approx(from_scratch, abs=1e-9)


# ---------------------------------------------------------------------------
# 4 — per-user checkpoints take precedence
# ---------------------------------------------------------------------------


def test_personalized_checkpoint_is_preferred_over_the_prior(tmp_path, monkeypatch):
    if not _prior_exists():
        pytest.skip("population_prior.pt not built")
    user = "user-under-test"
    target = tmp_path / f"{user}.pt"
    # A checkpoint whose weights are deliberately not the prior's.
    m = new_model()
    with torch.no_grad():
        for param in m.parameters():
            param.add_(0.05)
    torch.save({"model_state_dict": m.state_dict()}, target)

    monkeypatch.setattr(CfCRuntime, "_personalized_path", staticmethod(lambda uid: str(target)))
    r = CfCRuntime(user_id=user)
    r._ensure_loaded()
    assert r.weights_source.startswith("personalized:")
    loaded = r._model.state_dict()
    assert all(torch.equal(loaded[k], m.state_dict()[k]) for k in loaded)


def test_missing_personalized_checkpoint_falls_back_to_the_prior(tmp_path, monkeypatch):
    if not _prior_exists():
        pytest.skip("population_prior.pt not built")
    monkeypatch.setattr(
        CfCRuntime, "_personalized_path", staticmethod(lambda uid: str(tmp_path / "absent.pt"))
    )
    r = CfCRuntime(user_id="nobody")
    r._ensure_loaded()
    assert r.weights_source == "population_prior"
