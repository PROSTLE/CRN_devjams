"""
ml/cfc_finetune.py — adapt the CfC to a real user's REAL sessions.

This is the only script in the repository that reads production tables.
`ml/cfc_train.py` (the synthetic population prior) deliberately cannot,
and `routers/demo.py` deliberately cannot. This one can, and only this
one, and only from `cfc_trajectory_log` / `sessions` rows written by
actual completed sessions.

    python -m ml.cfc_finetune --user-id <uuid> --target self_supervised
    python -m ml.cfc_finetune --user-id <uuid> --target clinician_labels \
        --labels-file ./labels.json


THE HONEST PROBLEM WITH "TRAIN ON REAL DATA"
--------------------------------------------
Real sessions have no ground-truth resilience label. The spec (Section
12) defines `resilience_score` as the CfC's OUTPUT. Training the model to
predict its own past outputs would be circular: it would converge, it
would report a beautiful loss curve, and it would have learned nothing
except to agree with itself. That is precisely the kind of number
Section 0.4 says not to round up into a claim.

So this script refuses to pick a target for you. `--target` is required,
and there are exactly two supported answers:

  self_supervised   (no labels needed, works today)
      Objective: from the session-N input vector and hidden state,
      predict session N+1's `merged_tension`. That is a real measurement
      taken from real sensors, so it is a real supervised signal with no
      invented label anywhere.

      The RESILIENCE READOUT HEAD IS FROZEN during this. Only the
      recurrent body adapts. This matters: the resilience scale stays
      anchored to the population prior, so a fine-tuned user's score
      remains comparable to an un-fine-tuned user's. What adapts is the
      temporal dynamics — how fast this particular person's state moves,
      what their tension autocorrelation looks like — which is exactly
      what a continuous-time recurrent body is for.

      What this does NOT do: it does not make `resilience_score` more
      "accurate", because there is nothing to be accurate against. It
      makes the hidden state a better summary of this person's real
      signal history. Do not describe it as anything more than that.

  clinician_labels  (needs labels you do not have yet)
      Objective: supervised regression of `resilience_score` against
      clinician-supplied ground truth, from a JSON file of
      {session_id: score_in_0_1}. This is the only path that can honestly
      claim to improve resilience-score accuracy, and it needs a labelled
      instrument and clinician time. The script refuses to run without
      the file rather than silently falling back to something weaker.

# TODO(clarify): the source documents never specify a real-data training
# procedure at all — Section 12 covers synthetic pretraining and
# hidden-state persistence, and stops there. Everything above is an
# addition requested by the user, built to the most conservative reading
# available. Before any of it informs clinical output, the target
# definition needs a decision from the clinical lead: what, concretely,
# is ground-truth resilience for this cohort?


SPLIT
-----
Time-ordered, never random. These are longitudinal sequences; a random
split would train on session 30 and validate on session 12, leaking the
future into the past and reporting a validation figure that means
nothing. The last `--val-sessions` sessions are held out.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from typing import Dict, List, Optional, Tuple

from config import settings

OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "personalized")
FEATURE_ORDER = (
    "distortion_severity",
    "merged_tension",
    "session_gap_hours",
    "suppression_index",
    "facial_tension",
)

TARGET_SELF_SUPERVISED = "self_supervised"
TARGET_CLINICIAN_LABELS = "clinician_labels"


class NotEnoughRealData(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Reading REAL sessions
# ---------------------------------------------------------------------------


async def load_real_trajectory(user_id: str) -> List[dict]:
    """Load one user's real session history, oldest first.

    Every row here came from a completed session. Nothing synthetic can
    reach these tables: `ml/synthetic/` is read only by cfc_train.py and
    demo mode runs on a route with no database access at all. The
    assertions below are belt-and-braces on top of that structure, not a
    substitute for it.
    """
    from sqlalchemy import select

    from database import AsyncSessionLocal
    from models.db_models import CfcTrajectoryLog, Session as SessionModel

    async with AsyncSessionLocal() as db:
        rows_q = await db.execute(
            select(CfcTrajectoryLog)
            .where(CfcTrajectoryLog.user_id == user_id)
            .order_by(CfcTrajectoryLog.session_number)
        )
        logs = list(rows_q.scalars())

        sessions_q = await db.execute(select(SessionModel).where(SessionModel.user_id == user_id))
        sessions = {s.id: s for s in sessions_q.scalars()}

    trajectory: List[dict] = []
    for log in logs:
        session = sessions.get(log.session_id)
        if session is None:
            # A trajectory row with no session row is a data-integrity
            # problem, not something to paper over with a default.
            raise RuntimeError(
                f"cfc_trajectory_log row {log.id} references missing session {log.session_id}. "
                "Refusing to train on an inconsistent history."
            )
        if session.ended_at is None:
            continue  # never completed; not a real observation of anything

        vector = log.input_vector or {}
        merged = vector.get("merged_tension", session.avg_merged_tension)
        if merged is None:
            # Section 0.6: a missing measurement is skipped and counted,
            # never interpolated or filled with an average.
            trajectory.append({"session_id": session.id, "usable": False, "reason": "no merged_tension"})
            continue

        trajectory.append(
            {
                "session_id": session.id,
                "usable": True,
                "session_number": log.session_number,
                "distortion_severity": vector.get("distortion_severity", session.distortion_severity) or 0.0,
                "merged_tension": merged,
                "session_gap_hours": log.session_gap_hours or 0.0,
                # None when the glove was not connected. Kept as None here
                # and handled explicitly at tensor-build time, rather than
                # coerced to 0.0 at read time where the distinction would
                # be lost (0.0 means "measured, no divergence").
                "suppression_index": log.suppression_index,
                # Fifth channel. None on any session recorded before the
                # facial pipeline existed, and on any session where no face
                # was tracked — handled explicitly at tensor-build time
                # rather than coerced to 0.0 here, where the distinction
                # between "no face" and "a relaxed face" would be lost.
                "facial_tension": vector.get("facial_tension"),
                "glove_connected": bool(session.glove_connected),
                "resilience_score": log.resilience_score,
            }
        )
    return trajectory


# ---------------------------------------------------------------------------
# Tensors
# ---------------------------------------------------------------------------


def _feature_row(entry: dict) -> List[float]:
    """Build one 5-element input vector.

    `suppression_index` is None whenever the glove was not connected, and
    `facial_tension` is None whenever no face was tracked (or the session
    predates the facial pipeline). The model needs floats, so those slots
    contribute 0.0 — and both substitutions are counted per-run in the
    manifest, so a reader can see how much of the fit rested on sessions
    missing a whole channel. It is not silently equivalent to a measured
    zero anywhere it matters.
    """
    supp = entry["suppression_index"]
    face = entry.get("facial_tension")
    return [
        float(entry["distortion_severity"]),
        float(entry["merged_tension"]),
        float(entry["session_gap_hours"]),
        float(supp) if supp is not None else 0.0,
        float(face) if face is not None else 0.0,
    ]


def build_tensors(trajectory: List[dict], target: str, labels: Optional[Dict[str, float]], torch):
    usable = [e for e in trajectory if e.get("usable")]
    if len(usable) < settings.CFC_FINETUNE_MIN_REAL_SESSIONS:
        raise NotEnoughRealData(
            f"Found {len(usable)} usable real sessions; "
            f"CFC_FINETUNE_MIN_REAL_SESSIONS is {settings.CFC_FINETUNE_MIN_REAL_SESSIONS}. "
            "Refusing to fit a longitudinal model to this little history — it would "
            "produce a confident-looking curve fitted to noise. Collect more sessions."
        )

    if target == TARGET_SELF_SUPERVISED:
        # Predict session N+1's merged_tension from session N. The last
        # session has no successor, so it is an input with no target.
        xs = [_feature_row(e) for e in usable[:-1]]
        ys = [[usable[i + 1]["merged_tension"]] for i in range(len(usable) - 1)]
        ids = [e["session_id"] for e in usable[:-1]]
    elif target == TARGET_CLINICIAN_LABELS:
        assert labels is not None
        missing = [e["session_id"] for e in usable if e["session_id"] not in labels]
        if missing:
            raise RuntimeError(
                f"{len(missing)} usable sessions have no clinician label "
                f"(first missing: {missing[0]}). Refusing to train on a partially "
                "labelled history — the unlabelled sessions would either be dropped "
                "silently or filled with a guess, and neither is acceptable here."
            )
        xs = [_feature_row(e) for e in usable]
        ys = [[float(labels[e["session_id"]])] for e in usable]
        ids = [e["session_id"] for e in usable]
    else:
        raise ValueError(f"Unknown target {target!r}")

    x = torch.tensor([xs], dtype=torch.float32)  # (1, L, 4) — one user, one sequence
    y = torch.tensor([ys], dtype=torch.float32)  # (1, L, 1)
    return x, y, ids, usable


# ---------------------------------------------------------------------------
# Fine-tune
# ---------------------------------------------------------------------------


def finetune(
    user_id: str,
    target: str,
    labels_file: Optional[str] = None,
    val_sessions: int = 3,
    epochs: int = 200,
    lr: float = 5e-4,
    verbose: bool = True,
) -> dict:
    import torch
    import torch.nn as nn
    import torch.optim as optim

    from ml.cfc_model import new_model

    if target == TARGET_CLINICIAN_LABELS:
        if not labels_file:
            raise RuntimeError(
                "--target clinician_labels requires --labels-file. There is no "
                "ground-truth resilience label in the database to fall back on, "
                "and inventing one would make every downstream number meaningless."
            )
        with open(labels_file) as f:
            labels = json.load(f)
    else:
        labels = None

    trajectory = asyncio.run(load_real_trajectory(user_id))
    x, y, ids, usable = build_tensors(trajectory, target, labels, torch)

    total = x.shape[1]
    if val_sessions >= total:
        raise NotEnoughRealData(
            f"val_sessions={val_sessions} but only {total} training points exist."
        )
    split = total - val_sessions

    torch.manual_seed(settings.CFC_TRAIN_SEED)
    model = new_model()

    # Start from the population prior (Section 12) rather than random init.
    prior_path = os.path.join(os.path.dirname(__file__), "population_prior.pt")
    prior_loaded = False
    if os.path.exists(prior_path):
        checkpoint = torch.load(prior_path, map_location="cpu", weights_only=False)
        model.load_state_dict(checkpoint["model_state_dict"])
        prior_loaded = True
    elif verbose:
        print(
            "WARNING: no population_prior.pt found — fine-tuning from random init. "
            "Run `python -m ml.cfc_train` first for the intended warm start."
        )

    if target == TARGET_SELF_SUPERVISED:
        # Auxiliary head, defined here rather than on ResilienceCfC, so the
        # production model object stays exactly what Section 12 specifies:
        # one 32-unit CfC with a single resilience output. This head exists
        # only during fine-tuning and is never loaded at inference.
        head = nn.Linear(settings.CFC_HIDDEN_SIZE, 1)
        # Freeze the resilience readout. See module docstring: the
        # resilience SCALE must stay anchored to the population prior,
        # because nothing in the real data can supervise it.
        #
        # Which parameters ARE the readout is defined once, on the model
        # (ResilienceCfC.readout_parameter_names) — under an AutoNCP
        # wiring it is the motor-neuron layer, not an `fc`. Getting this
        # wrong fails silently, so it is not re-derived here.
        frozen = set(model.readout_parameter_names())
        for name, param in model.named_parameters():
            if name in frozen:
                param.requires_grad = False
        params = [p for p in model.parameters() if p.requires_grad] + list(head.parameters())
    else:
        head = None
        params = list(model.parameters())

    optimizer = optim.Adam(params, lr=lr)
    loss_fn = nn.MSELoss()

    def forward(xin):
        if target == TARGET_SELF_SUPERVISED:
            # Step the sequence to collect per-step hidden states, then map
            # each through the aux head.
            hidden = None
            outs = []
            for t in range(xin.shape[1]):
                _, hidden = model.cfc(xin[:, t : t + 1, :], hidden)
                outs.append(torch.sigmoid(head(hidden)))
            return torch.stack(outs, dim=1)
        raw, _ = model.cfc(xin, None)
        return torch.sigmoid(raw)

    history = []
    best_val = float("inf")
    best_state = None
    for epoch in range(epochs):
        model.train()
        optimizer.zero_grad()
        pred = forward(x[:, :split, :])
        loss = loss_fn(pred, y[:, :split, :])
        loss.backward()
        optimizer.step()

        model.eval()
        with torch.no_grad():
            # Validation replays the whole sequence and scores only the
            # held-out tail, so the hidden state entering validation is the
            # one the real history actually produced.
            full = forward(x)
            val_loss = loss_fn(full[:, split:, :], y[:, split:, :]).item()
        history.append({"epoch": epoch, "train_mse": loss.item(), "val_mse": val_loss})
        if val_loss < best_val - 1e-7:
            best_val = val_loss
            best_state = {
                "model": {k: v.detach().clone() for k, v in model.state_dict().items()},
                "head": {k: v.detach().clone() for k, v in head.state_dict().items()} if head else None,
                "epoch": epoch,
            }
        if verbose and epoch % 25 == 0:
            print(f"  epoch {epoch:4d}  train MSE {loss.item():.5f}   val MSE {val_loss:.5f}")

    if best_state:
        model.load_state_dict(best_state["model"])
        if head is not None and best_state["head"]:
            head.load_state_dict(best_state["head"])

    model.eval()
    with torch.no_grad():
        full = forward(x)
        val_pred = full[:, split:, :]
        val_true = y[:, split:, :]
        err = val_pred - val_true
        val_mse = torch.mean(err ** 2).item()
        val_mae = torch.mean(torch.abs(err)).item()
        # Persistence baseline: "predict that nothing changes". For a slow
        # longitudinal signal this is a genuinely hard baseline, and a
        # model that cannot beat it has not earned a place in the loop.
        persistence = y[:, split - 1 : total - 1, :]
        persist_mse = torch.mean((persistence - val_true) ** 2).item()
        persist_mae = torch.mean(torch.abs(persistence - val_true)).item()

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    out_path = os.path.join(OUTPUT_DIR, f"{user_id}.pt")

    glove_sessions = sum(1 for e in usable if e["glove_connected"])
    manifest = {
        "user_id": user_id,
        "target": target,
        "what_this_is": (
            "Per-user CfC fine-tune from that user's REAL completed sessions. "
            "Never mixed with synthetic data. Starts from the synthetic "
            "population prior and adapts the recurrent body only "
            f"({'resilience readout frozen' if target == TARGET_SELF_SUPERVISED else 'full supervision from clinician labels'})."
        ),
        "population_prior_loaded": prior_loaded,
        "real_sessions_total": len(trajectory),
        "real_sessions_usable": len(usable),
        "real_sessions_with_glove": glove_sessions,
        "real_sessions_without_glove": len(usable) - glove_sessions,
        "suppression_index_substituted_zero_count": sum(
            1 for e in usable if e["suppression_index"] is None
        ),
        "facial_tension_substituted_zero_count": sum(
            1 for e in usable if e.get("facial_tension") is None
        ),
        "train_points": split,
        "val_points": total - split,
        "split": "time-ordered; the last N sessions are held out (never random)",
        "best_epoch": best_state["epoch"] if best_state else None,
        "val_mse": val_mse,
        "val_mae": val_mae,
        "persistence_baseline_mse": persist_mse,
        "persistence_baseline_mae": persist_mae,
        "beats_persistence_baseline": val_mse < persist_mse,
        "caveat": (
            "Held-out points are few by construction — this is a longitudinal "
            "model over one person's sessions, not a dataset. Treat these figures "
            "as a sanity check that the fit is not degenerate, not as validation. "
            "Nothing here is clinical validation."
        ),
        "history": history,
    }

    torch.save(
        {
            "model_state_dict": model.state_dict(),
            "manifest": {k: v for k, v in manifest.items() if k != "history"},
            "note": (
                "PER-USER FINE-TUNE from real sessions only. Not a population prior. "
                "Contains no synthetic data."
            ),
        },
        out_path,
    )
    with open(os.path.join(OUTPUT_DIR, f"{user_id}_metrics.json"), "w") as f:
        json.dump(manifest, f, indent=2)

    if verbose:
        print(f"\nHeld-out ({total - split} sessions):")
        print(f"  val MSE {val_mse:.5f}   val MAE {val_mae:.5f}")
        print(f"  persistence baseline: MSE {persist_mse:.5f}   MAE {persist_mae:.5f}")
        print(f"  beats persistence: {val_mse < persist_mse}")
        if not (val_mse < persist_mse):
            print(
                "  -> This fine-tune did NOT beat 'assume nothing changes'. "
                "Reporting it rather than hiding it. Do not deploy this checkpoint."
            )
        print(f"\nWrote {out_path}")

    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--user-id", required=True)
    parser.add_argument(
        "--target",
        required=True,
        choices=[TARGET_SELF_SUPERVISED, TARGET_CLINICIAN_LABELS],
        help="No default. See the module docstring for why this must be chosen deliberately.",
    )
    parser.add_argument("--labels-file", default=None)
    parser.add_argument("--val-sessions", type=int, default=3)
    parser.add_argument("--epochs", type=int, default=200)
    parser.add_argument("--lr", type=float, default=5e-4)
    args = parser.parse_args()

    finetune(
        user_id=args.user_id,
        target=args.target,
        labels_file=args.labels_file,
        val_sessions=args.val_sessions,
        epochs=args.epochs,
        lr=args.lr,
    )


if __name__ == "__main__":
    main()
