"""
tests/test_cfc_finetune.py — the real-data training path.

Two things are being checked here, and the first matters more than the
second:

1. The REFUSALS work. `ml/cfc_finetune.py` is the only script in the repo
   that reads production tables, and the thing most likely to go wrong
   with it is not a crash — it is running happily on four sessions, or on
   a half-labelled history, and emitting a confident checkpoint fitted to
   noise. Those refusals are the safety property.

2. The training loop actually runs and produces a checkpoint, measured
   against a persistence baseline.

The fixture below writes rows into a TEMPORARY sqlite file that is
deleted afterwards. That is a test fixture for the real-data code path,
not demo data and not a synthetic dataset: it never touches the dev or
production database, and nothing it creates outlives the test.
"""

import json
import os
import tempfile

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import ml.cfc_finetune as finetune_mod
from config import settings
from models.db_models import Base, CfcTrajectoryLog, Session as SessionModel, User

USER_ID = "11111111-1111-1111-1111-111111111111"


@pytest.fixture
def temp_db(monkeypatch):
    """A throwaway sqlite file with a realistic-shaped session history."""
    import asyncio
    from datetime import datetime, timedelta, timezone

    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    engine = create_async_engine(f"sqlite+aiosqlite:///{path}")
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def seed(n_sessions: int, with_glove: bool = True):
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with maker() as db:
            db.add(
                User(
                    id=USER_ID,
                    supabase_auth_id="auth-" + USER_ID,
                    name="Fixture Patient",
                    email="fixture@example.invalid",
                    role="patient",
                    cfc_session_count=n_sessions,
                )
            )
            start = datetime.now(timezone.utc) - timedelta(days=n_sessions)
            for i in range(n_sessions):
                session_id = f"sess-{i:03d}"
                # A slow downward tension trend, so there is a real signal
                # for the self-supervised objective to find. Values are a
                # deterministic ramp, not random noise, so the assertions
                # below are about the code path and not about luck.
                merged = 0.75 - 0.02 * i
                db.add(
                    SessionModel(
                        id=session_id,
                        user_id=USER_ID,
                        session_type="checkin",
                        started_at=start + timedelta(days=i),
                        ended_at=start + timedelta(days=i, minutes=12),
                        glove_connected=with_glove,
                        avg_merged_tension=merged,
                        distortion_severity=0.4,
                    )
                )
                db.add(
                    CfcTrajectoryLog(
                        id=f"traj-{i:03d}",
                        user_id=USER_ID,
                        session_id=session_id,
                        session_number=i + 1,
                        resilience_score=0.5,
                        session_gap_hours=24.0,
                        input_vector={
                            "distortion_severity": 0.4,
                            "merged_tension": merged,
                            "session_gap_hours": 24.0,
                            "suppression_index": 0.2 if with_glove else None,
                        },
                        suppression_index=0.2 if with_glove else None,
                    )
                )
            await db.commit()

    monkeypatch.setattr("database.AsyncSessionLocal", maker, raising=False)

    def _make(n_sessions: int, with_glove: bool = True):
        asyncio.run(seed(n_sessions, with_glove))
        return path

    yield _make

    asyncio.run(engine.dispose())
    try:
        os.remove(path)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# The refusals — the part that actually protects anyone
# ---------------------------------------------------------------------------


def test_refuses_to_train_below_the_minimum_real_session_count(temp_db, tmp_path, monkeypatch):
    """Four sessions is not a longitudinal history. Fitting one anyway
    would produce a confident curve over noise, which is exactly the kind
    of number Section 0.4 forbids."""
    temp_db(4)
    monkeypatch.setattr(finetune_mod, "OUTPUT_DIR", str(tmp_path))
    with pytest.raises(finetune_mod.NotEnoughRealData):
        finetune_mod.finetune(
            user_id=USER_ID, target=finetune_mod.TARGET_SELF_SUPERVISED, epochs=2, verbose=False
        )


def test_clinician_labels_target_refuses_without_a_labels_file(temp_db, tmp_path, monkeypatch):
    """There is no ground-truth resilience label in the database to fall
    back on, so this must refuse rather than quietly degrade to something
    weaker."""
    temp_db(20)
    monkeypatch.setattr(finetune_mod, "OUTPUT_DIR", str(tmp_path))
    with pytest.raises(RuntimeError, match="requires --labels-file"):
        finetune_mod.finetune(
            user_id=USER_ID, target=finetune_mod.TARGET_CLINICIAN_LABELS, epochs=2, verbose=False
        )


def test_clinician_labels_target_refuses_a_partially_labelled_history(temp_db, tmp_path, monkeypatch):
    temp_db(20)
    monkeypatch.setattr(finetune_mod, "OUTPUT_DIR", str(tmp_path))
    labels_path = tmp_path / "labels.json"
    labels_path.write_text(json.dumps({"sess-000": 0.5, "sess-001": 0.6}))  # only 2 of 20
    with pytest.raises(RuntimeError, match="no clinician label"):
        finetune_mod.finetune(
            user_id=USER_ID,
            target=finetune_mod.TARGET_CLINICIAN_LABELS,
            labels_file=str(labels_path),
            epochs=2,
            verbose=False,
        )


def test_unknown_target_is_rejected(temp_db, tmp_path, monkeypatch):
    temp_db(20)
    monkeypatch.setattr(finetune_mod, "OUTPUT_DIR", str(tmp_path))
    with pytest.raises(ValueError):
        finetune_mod.finetune(user_id=USER_ID, target="whatever_looks_best", epochs=2, verbose=False)


# ---------------------------------------------------------------------------
# The training path itself
# ---------------------------------------------------------------------------


def test_self_supervised_finetune_runs_and_writes_a_checkpoint(temp_db, tmp_path, monkeypatch):
    temp_db(24)
    monkeypatch.setattr(finetune_mod, "OUTPUT_DIR", str(tmp_path))
    manifest = finetune_mod.finetune(
        user_id=USER_ID,
        target=finetune_mod.TARGET_SELF_SUPERVISED,
        val_sessions=4,
        epochs=60,
        verbose=False,
    )
    assert (tmp_path / f"{USER_ID}.pt").exists()
    assert (tmp_path / f"{USER_ID}_metrics.json").exists()
    assert manifest["real_sessions_usable"] == 24
    assert manifest["val_points"] == 4
    assert manifest["target"] == "self_supervised"
    # The persistence baseline is reported whether or not the model beats
    # it — an honest manifest has to be able to say "this did not work".
    assert "persistence_baseline_mse" in manifest
    assert isinstance(manifest["beats_persistence_baseline"], bool)


def test_self_supervised_finetune_freezes_the_resilience_readout(temp_db, tmp_path, monkeypatch):
    """The resilience SCALE must stay anchored to the population prior:
    nothing in real data supervises it, so nothing in real data may move
    it. If this ever regresses, one user's resilience score silently stops
    being comparable to another's."""
    import torch

    from ml.cfc_model import new_model

    temp_db(24)
    monkeypatch.setattr(finetune_mod, "OUTPUT_DIR", str(tmp_path))

    prior_path = os.path.join(os.path.dirname(finetune_mod.__file__), "population_prior.pt")
    if not os.path.exists(prior_path):
        pytest.skip("population_prior.pt not built — run `python -m ml.cfc_train` first")

    before = new_model()
    before.load_state_dict(torch.load(prior_path, map_location="cpu", weights_only=False)["model_state_dict"])
    # The readout is defined once, on the model — under an AutoNCP wiring
    # it is the motor-neuron layer, not an `fc`. The test asks the model
    # rather than re-deriving it, so the two can never disagree.
    readout_names = before.readout_parameter_names()
    readout_before = {k: v.clone() for k, v in before.state_dict().items() if k in readout_names}
    assert readout_before, "expected a readout layer in the CfC state dict"

    finetune_mod.finetune(
        user_id=USER_ID,
        target=finetune_mod.TARGET_SELF_SUPERVISED,
        val_sessions=4,
        epochs=60,
        verbose=False,
    )
    after = torch.load(tmp_path / f"{USER_ID}.pt", map_location="cpu", weights_only=False)
    for key, original in readout_before.items():
        assert torch.equal(original, after["model_state_dict"][key]), (
            f"readout parameter {key} moved during a self-supervised fine-tune"
        )


def test_glove_less_sessions_are_counted_not_hidden(temp_db, tmp_path, monkeypatch):
    """Section 0.6: a missing physiological channel has to be visible in
    the manifest. A reader must be able to tell how much of the fit rested
    on sessions with no glove at all."""
    temp_db(24, with_glove=False)
    monkeypatch.setattr(finetune_mod, "OUTPUT_DIR", str(tmp_path))
    manifest = finetune_mod.finetune(
        user_id=USER_ID,
        target=finetune_mod.TARGET_SELF_SUPERVISED,
        val_sessions=4,
        epochs=20,
        verbose=False,
    )
    assert manifest["real_sessions_with_glove"] == 0
    assert manifest["real_sessions_without_glove"] == 24
    assert manifest["suppression_index_substituted_zero_count"] == 24


def test_finetune_output_never_overwrites_the_population_prior(temp_db, tmp_path, monkeypatch):
    """A per-user checkpoint and the population prior are different kinds
    of object and must never collide on disk."""
    temp_db(24)
    monkeypatch.setattr(finetune_mod, "OUTPUT_DIR", str(tmp_path))
    finetune_mod.finetune(
        user_id=USER_ID,
        target=finetune_mod.TARGET_SELF_SUPERVISED,
        val_sessions=4,
        epochs=10,
        verbose=False,
    )
    written = {p.name for p in tmp_path.iterdir()}
    assert "population_prior.pt" not in written
    assert f"{USER_ID}.pt" in written


def test_minimum_session_threshold_reads_from_config(temp_db, tmp_path, monkeypatch):
    """Section 0.5 — the threshold is a config value, not a literal buried
    in a conditional."""
    temp_db(12)
    monkeypatch.setattr(finetune_mod, "OUTPUT_DIR", str(tmp_path))
    original = settings.CFC_FINETUNE_MIN_REAL_SESSIONS
    try:
        settings.CFC_FINETUNE_MIN_REAL_SESSIONS = 50
        with pytest.raises(finetune_mod.NotEnoughRealData):
            finetune_mod.finetune(
                user_id=USER_ID, target=finetune_mod.TARGET_SELF_SUPERVISED, epochs=2, verbose=False
            )
    finally:
        settings.CFC_FINETUNE_MIN_REAL_SESSIONS = original
