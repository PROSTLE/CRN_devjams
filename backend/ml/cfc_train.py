"""
ml/cfc_train.py — trains ml/population_prior.pt on the four synthetic
trajectory archetypes ONLY.

Section 12: "This training script lives in ml/cfc_train.py, reads only
from ml/synthetic/, and its output is a single prior checkpoint file — it
must never write to any of the production tables."

This script has NO database import, NO connection string, and NO
reference to any table in models/db_models.py. That omission is the
enforcement mechanism; tests/test_synthetic_isolation.py statically
asserts this file's source never imports `database` or `models.db_models`.

WHAT THIS CHECKPOINT IS
-----------------------
A POPULATION-LEVEL PRIOR. It warm-starts the CfC for a user who has no
hidden-state history yet (Section 12). It is trained entirely on
synthetic archetypes, so it encodes the shape of four hand-specified
trajectory families and nothing about any real person. It is not a
clinical model, it has not been validated against real patient data, and
the metrics it reports below are metrics against SYNTHETIC held-out
trajectories — they say the network can fit the generator, and that is
all they say.

To train on real data once real sessions exist, see ml/cfc_finetune.py,
which starts from this checkpoint and is the only script in the repo that
reads production tables.

MEASURED, NOT ASSUMED
---------------------
Accuracy claims here are computed on a held-out split and written to
ml/population_prior_metrics.json alongside the checkpoint, so the number
in any write-up traces to a file produced by this run:

  * trajectories are split by TRAJECTORY (never by tick), stratified
    across the four archetypes, so no trajectory contributes ticks to
    both train and validation
  * val MSE / MAE / R-squared are reported overall and per archetype
  * the checkpoint saved is the best-val-loss epoch, not the last one
"""

from __future__ import annotations

import json
import os
import random
from typing import Dict, List, Optional, Tuple

SYNTHETIC_DATA_PATH = os.path.join(os.path.dirname(__file__), "synthetic", "synthetic_trajectories.json")
OUTPUT_CHECKPOINT_PATH = os.path.join(os.path.dirname(__file__), "population_prior.pt")
OUTPUT_METRICS_PATH = os.path.join(os.path.dirname(__file__), "population_prior_metrics.json")

FEATURE_ORDER = (
    "distortion_severity",
    "merged_tension",
    "session_gap_hours",
    "suppression_index",
    "facial_tension",
)


def load_synthetic_dataset() -> dict:
    if not os.path.exists(SYNTHETIC_DATA_PATH):
        raise FileNotFoundError(
            f"{SYNTHETIC_DATA_PATH} not found. Run "
            "`python -m ml.synthetic.generate_archetypes` first."
        )
    with open(SYNTHETIC_DATA_PATH) as f:
        return json.load(f)


def _split_by_trajectory(
    dataset: dict, val_fraction: float, seed: int
) -> Tuple[List[Tuple[str, list]], List[Tuple[str, list]]]:
    """Stratified split, one archetype at a time, at TRAJECTORY level.

    Splitting at tick level would leak: ticks from the same trajectory
    share a generator draw and a hidden-state history, so a tick-level
    split would report a validation score the model has effectively
    already seen. Reported accuracy has to mean something.
    """
    rng = random.Random(seed)
    train: List[Tuple[str, list]] = []
    val: List[Tuple[str, list]] = []
    for archetype, trajectories in sorted(dataset["archetypes"].items()):
        shuffled = list(trajectories)
        rng.shuffle(shuffled)
        n_val = max(1, int(round(len(shuffled) * val_fraction)))
        for traj in shuffled[:n_val]:
            val.append((archetype, traj))
        for traj in shuffled[n_val:]:
            train.append((archetype, traj))
    return train, val


def _to_tensors(pairs: List[Tuple[str, list]], torch, ablate: Optional[str] = None):
    """(B, L, 4) inputs, (B, L, 1) targets.

    session_gap_hours travels as the third element of the 4-element input
    vector, exactly as Section 12 specifies, and nowhere else.

    # TODO(clarify): ncps's CfC.forward takes a `timespans` argument, which
    # is the natural ODE elapsed-time hook and looked like the resolution
    # to the open question of how the tau modulator "enters the forward
    # pass" (Section 12). It is NOT usable here. ncps slices it as
    # `timespans[:, t].squeeze()`, producing a (B,) tensor that is then
    # multiplied against a (B, units) tensor inside `CfCCell.forward`
    # (site-packages/ncps/torch/cfc_cell.py, `t_a * ts + t_b`). That
    # broadcast fails for any batch size other than `units`, so batched
    # per-sample timespans do not work in ncps 1.0.1 at all — verified by
    # running it, not inferred. Passing a scalar timespan would work only
    # while every sample in the batch shares one gap, which real data will
    # not. So the literal spec reading is what ships: the gap stays a
    # feature. Revisit if ncps fixes the broadcast, or if the ML lead wants
    # a forked cell. Flagged, not silently worked around.
    """
    # `ablate` zeroes one named feature column, keeping the tensor shape and
    # every other value identical. That is the only way to say whether a
    # channel earns its place: retraining on different data and comparing
    # headline numbers measures the data change, not the channel.
    ablate_idx = FEATURE_ORDER.index(ablate) if ablate else None
    xs, ys = [], []
    for _, traj in pairs:
        rows = [[tick[k] for k in FEATURE_ORDER] for tick in traj]
        if ablate_idx is not None:
            for r in rows:
                r[ablate_idx] = 0.0
        xs.append(rows)
        ys.append([[tick["resilience_target"]] for tick in traj])
    return (
        torch.tensor(xs, dtype=torch.float32),
        torch.tensor(ys, dtype=torch.float32),
    )


def _metrics(pred, target, torch) -> Dict[str, float]:
    """MSE / MAE / RMSE / R-squared, plus the target's own standard
    deviation.

    `target_std` is reported because R-squared is not comparable across
    the four archetypes and reporting it alone would be misleading. R2
    measures variance explained, so on a deliberately LOW-VARIANCE
    archetype (the `stable` generator oscillates inside about +/-0.03 of a
    set point) the denominator is near zero and R2 goes sharply negative
    for errors that are, in absolute terms, small. On that archetype MAE
    against target_std is the number that means something. Both are
    written out so a reader can see which case they are in rather than
    taking one headline figure on trust.
    """
    err = pred - target
    mse = torch.mean(err ** 2).item()
    mae = torch.mean(torch.abs(err)).item()
    ss_res = torch.sum(err ** 2).item()
    ss_tot = torch.sum((target - torch.mean(target)) ** 2).item()
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else float("nan")
    return {
        "mse": mse,
        "mae": mae,
        "rmse": mse ** 0.5,
        "r2": r2,
        "target_std": torch.std(target).item(),
    }


def train(verbose: bool = True, ablate: Optional[str] = None, save: bool = True) -> dict:
    import torch
    import torch.nn as nn
    import torch.optim as optim

    from config import settings
    from ml.cfc_model import new_model

    torch.manual_seed(settings.CFC_TRAIN_SEED)

    dataset = load_synthetic_dataset()
    train_pairs, val_pairs = _split_by_trajectory(
        dataset, settings.CFC_TRAIN_VAL_FRACTION, settings.CFC_TRAIN_SEED
    )

    x_tr, y_tr = _to_tensors(train_pairs, torch, ablate)
    x_va, y_va = _to_tensors(val_pairs, torch, ablate)

    model = new_model()
    optimizer = optim.Adam(model.parameters(), lr=settings.CFC_TRAIN_LR)
    loss_fn = nn.MSELoss()

    if verbose:
        print(
            f"POPULATION-LEVEL PRIOR — synthetic archetypes only, not patient data.\n"
            f"  train trajectories: {len(train_pairs)}  val trajectories: {len(val_pairs)}\n"
            f"  sequence length:    {x_tr.shape[1]} ticks   features: {x_tr.shape[2]}\n"
            f"  model parameters:   {sum(p.numel() for p in model.parameters())}\n"
            f"  epochs (max):       {settings.CFC_TRAIN_EPOCHS}  "
            f"batch: {settings.CFC_TRAIN_BATCH_SIZE}  lr: {settings.CFC_TRAIN_LR}"
        )

    best_val = float("inf")
    best_state = None
    best_epoch = -1
    patience_left = settings.CFC_TRAIN_EARLY_STOP_PATIENCE
    history: List[dict] = []

    n = x_tr.shape[0]
    batch_size = settings.CFC_TRAIN_BATCH_SIZE

    for epoch in range(settings.CFC_TRAIN_EPOCHS):
        model.train()
        perm = torch.randperm(n)
        epoch_loss = 0.0
        batches = 0
        for start in range(0, n, batch_size):
            idx = perm[start : start + batch_size]
            optimizer.zero_grad()
            raw, _ = model.cfc(x_tr[idx], None)
            pred = torch.sigmoid(raw)
            loss = loss_fn(pred, y_tr[idx])
            loss.backward()
            optimizer.step()
            epoch_loss += loss.item()
            batches += 1
        train_loss = epoch_loss / max(1, batches)

        model.eval()
        with torch.no_grad():
            raw_va, _ = model.cfc(x_va, None)
            pred_va = torch.sigmoid(raw_va)
            val_loss = loss_fn(pred_va, y_va).item()

        history.append({"epoch": epoch, "train_mse": train_loss, "val_mse": val_loss})

        if val_loss < best_val - 1e-6:
            best_val = val_loss
            best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
            best_epoch = epoch
            patience_left = settings.CFC_TRAIN_EARLY_STOP_PATIENCE
        else:
            patience_left -= 1

        if verbose and (epoch % 10 == 0 or epoch == settings.CFC_TRAIN_EPOCHS - 1 or patience_left == 0):
            print(f"  epoch {epoch:3d}  train MSE {train_loss:.5f}   val MSE {val_loss:.5f}")

        if patience_left <= 0:
            if verbose:
                print(f"  early stop at epoch {epoch} (best epoch {best_epoch}, val MSE {best_val:.5f})")
            break

    if best_state is not None:
        model.load_state_dict(best_state)

    # --- Held-out evaluation, overall and per archetype -------------------
    model.eval()
    with torch.no_grad():
        raw_va, _ = model.cfc(x_va, None)
        pred_va = torch.sigmoid(raw_va)
        overall = _metrics(pred_va, y_va, torch)

        per_archetype: Dict[str, dict] = {}
        for archetype in sorted({a for a, _ in val_pairs}):
            subset = [(a, t) for a, t in val_pairs if a == archetype]
            xs, ys = _to_tensors(subset, torch, ablate)
            raw_s, _ = model.cfc(xs, None)
            per_archetype[archetype] = _metrics(torch.sigmoid(raw_s), ys, torch)
            per_archetype[archetype]["val_trajectories"] = len(subset)

        # Baseline any honest report needs: what does predicting the
        # training-set mean for every tick score? A model that cannot beat
        # this has learned nothing, and R-squared alone can hide that.
        baseline_pred = torch.full_like(y_va, y_tr.mean().item())
        baseline = _metrics(baseline_pred, y_va, torch)

    metrics = {
        "checkpoint": os.path.basename(OUTPUT_CHECKPOINT_PATH),
        "what_this_is": (
            "POPULATION-LEVEL PRIOR trained on synthetic archetypes only. "
            "These metrics are against held-out SYNTHETIC trajectories: they "
            "show the network can fit the generator. They are not clinical "
            "validation and say nothing about real patient data."
        ),
        "trained_on": "ml/synthetic/synthetic_trajectories.json",
        "train_trajectories": len(train_pairs),
        "val_trajectories": len(val_pairs),
        "sequence_length": int(x_tr.shape[1]),
        "input_features": list(FEATURE_ORDER),
        "hidden_size": settings.CFC_HIDDEN_SIZE,
        "parameters": sum(p.numel() for p in model.parameters()),
        "best_epoch": best_epoch,
        "epochs_run": len(history),
        "seed": settings.CFC_TRAIN_SEED,
        "ablated_feature": ablate,
        "val_overall": overall,
        "val_per_archetype": per_archetype,
        "val_predict_train_mean_baseline": baseline,
        "how_to_read_these": (
            "Compare val_overall against val_predict_train_mean_baseline: a "
            "model that does not beat 'predict the training mean' has learned "
            "nothing. Per-archetype R-squared is NOT comparable across "
            "archetypes -- check target_std first. The 'stable' archetype is "
            "generated with near-zero variance by design, so its R-squared "
            "denominator is tiny and the figure goes negative on absolutely "
            "small errors; read its MAE against its target_std instead. None "
            "of these figures are clinical validation."
        ),
        "history": history,
    }

    if not save:
        if verbose:
            print(f"\nAblation run ({ablate} zeroed) — checkpoint NOT written.")
            print(f"  MSE {overall['mse']:.5f}   MAE {overall['mae']:.5f}   R2 {overall['r2']:.4f}")
        return metrics

    torch.save(
        {
            # A population prior conditions the model; it is NOT a hidden
            # state and must never be confused with one (Section 12).
            "hidden_state_init": None,
            "model_state_dict": model.state_dict(),
            "metrics": {k: v for k, v in metrics.items() if k != "history"},
            "note": "POPULATION-LEVEL PRIOR trained on synthetic archetypes only. Not patient data.",
        },
        OUTPUT_CHECKPOINT_PATH,
    )
    with open(OUTPUT_METRICS_PATH, "w") as f:
        json.dump(metrics, f, indent=2)

    if verbose:
        print(f"\nHeld-out (synthetic) validation:")
        print(f"  MSE {overall['mse']:.5f}   MAE {overall['mae']:.5f}   R2 {overall['r2']:.4f}")
        print(f"  predict-train-mean baseline: MSE {baseline['mse']:.5f}   R2 {baseline['r2']:.4f}")
        for name, m in per_archetype.items():
            print(f"    {name:>15}: MAE {m['mae']:.5f}  R2 {m['r2']:.4f}  (n={m['val_trajectories']})")
        print(f"\nWrote {OUTPUT_CHECKPOINT_PATH}")
        print(f"Wrote {OUTPUT_METRICS_PATH}")

    return metrics


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Train the CfC population prior.")
    ap.add_argument(
        "--ablate",
        default=None,
        choices=list(FEATURE_ORDER),
        help="Zero one input column and report the result WITHOUT writing a checkpoint. "
        "Use it to check whether a channel actually earns its place.",
    )
    args = ap.parse_args()
    train(ablate=args.ablate, save=args.ablate is None)
