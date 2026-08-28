"""
ml/cfc_model.py — The CfC (Closed-form Continuous-time) temporal model.

Per Section 12: this must be a genuine ODE-governed recurrent cell from
`ncps` (Neural Circuit Policies, MIT CSAIL), not a discrete-time RNN
dressed up to look similar — the tau-modulation design in
services/cfc_service.py depends on continuous-time dynamics being real.

# ENVIRONMENT NOTE: `ncps` + its PyTorch backend are heavy ML dependencies.
# This module imports them lazily and raises a clear, actionable error if
# they're missing, rather than silently falling back to a fake
# implementation — a fallback here would be exactly the kind of
# fabrication Section 0 prohibits ("never let a threshold drift" extends
# to never letting an architecture drift). Install with:
#     pip install ncps torch --break-system-packages
# This file has NOT been exercised against a real forward/backward pass
# in the environment this scaffold was generated in (no GPU/heavy-torch
# install was attempted here) — treat it as unverified until run for real.
"""

from typing import Optional

import torch
import torch.nn as nn

try:
    from ncps.torch import CfC
    from ncps.wirings import AutoNCP
except ImportError as e:  # pragma: no cover - environment-dependent
    raise ImportError(
        "ncps is required for the CfC temporal model (Section 12). "
        "Install with: pip install ncps torch --break-system-packages"
    ) from e

from config import settings


class ResilienceCfC(nn.Module):
    """
    32-unit hidden state, 4-element input vector per tick:
        [distortion_severity, merged_tension, session_gap_hours, suppression_index]
    Output: resilience_score in [0.0, 1.0].

    The wiring is an AutoNCP over CFC_HIDDEN_SIZE units with a single
    output (resilience_score). `tau` scaling (Section 12) is applied to
    the modulator *before* it reaches this module — see
    services/cfc_service.py::compute_suppression_aware_tau_modulator — so
    this class stays a faithful CfC cell and does not itself encode the
    suppression-aware routing decision.
    """

    def __init__(
        self,
        input_size: Optional[int] = None,
        hidden_size: Optional[int] = None,
    ):
        super().__init__()
        input_size = input_size or settings.CFC_INPUT_SIZE
        hidden_size = hidden_size or settings.CFC_HIDDEN_SIZE

        wiring = AutoNCP(hidden_size, 1)  # 1 output unit: resilience_score
        self.cfc = CfC(input_size, wiring, batch_first=True)
        self.hidden_size = hidden_size
        self.input_size = input_size

    def forward(self, x: torch.Tensor, hidden: Optional[torch.Tensor] = None):
        """
        x: (batch, seq_len, input_size) — for the per-tick runtime loop,
           seq_len is typically 1 (single-tick online inference).
        hidden: (batch, hidden_size) previous hidden state, or None to
           let ncps initialize a zero state.

        Returns (output, new_hidden) where output is raw pre-clamp scores
        of shape (batch, seq_len, 1).
        """
        output, new_hidden = self.cfc(x, hidden)
        return output, new_hidden

    def readout_parameter_names(self) -> list:
        """Names of the parameters forming the resilience READOUT.

        Defined here, once, because two callers need to agree on it and
        getting it wrong is silent: `ml/cfc_finetune.py` freezes these
        during a real-data fine-tune so the resilience SCALE stays
        anchored to the population prior, and the test that guards that
        behaviour checks the same set.

        Under an `AutoNCP` wiring there is no `fc` readout — ncps builds a
        `WiredCfCCell` whose LAST layer is the motor-neuron layer, and
        that layer is the readout. It is identified structurally (highest
        `layer_N` index present in the state dict) rather than by a
        hard-coded name, so a wiring change cannot silently unfreeze it.
        """
        layer_indices = set()
        for name in self.state_dict():
            marker = "rnn_cell.layer_"
            if marker in name:
                tail = name.split(marker, 1)[1]
                idx = tail.split(".", 1)[0]
                if idx.isdigit():
                    layer_indices.add(int(idx))
        if not layer_indices:
            raise RuntimeError(
                "No wired CfC layers found in the state dict — the readout cannot be "
                "identified, so a fine-tune must not proceed rather than guess."
            )
        motor = max(layer_indices)
        prefix = f"cfc.rnn_cell.layer_{motor}."
        return [name for name in self.state_dict() if name.startswith(prefix)]

    def resilience_score(self, raw_output: torch.Tensor) -> float:
        """Clamp the raw CfC output to [0.0, 1.0] resilience_score."""
        val = torch.sigmoid(raw_output).item() if raw_output.numel() == 1 else torch.sigmoid(raw_output).mean().item()
        return max(0.0, min(1.0, val))


def new_model() -> ResilienceCfC:
    return ResilienceCfC()
