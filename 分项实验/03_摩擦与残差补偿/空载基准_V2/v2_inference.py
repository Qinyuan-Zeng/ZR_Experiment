"""V2.0 mechanism and causal cruise anchor. R1 residual is supplied by the caller."""
from dataclasses import dataclass
from enum import Enum, auto
import math

import numpy as np


class AnchorState(Enum):
    WAITING = auto()
    ANCHORING = auto()
    FROZEN = auto()


@dataclass
class CruiseAnchor:
    alpha: float
    bias_raw: float = 0.0

    def __post_init__(self):
        if not 0 < self.alpha <= 1 or not math.isfinite(self.bias_raw):
            raise ValueError("Invalid anchor configuration")
        self.begin_trial()

    def begin_trial(self):
        self.state = AnchorState.WAITING
        self.streak = 0

    def step(self, speed_pulse_s, prediction_raw, feedback_raw, *,
             cruise_allowed, braking, contact_risk):
        """Return the bias available before this frame; update for the next frame."""
        previous = self.bias_raw
        if braking or contact_risk:
            self.state = AnchorState.FROZEN
        if self.state is AnchorState.FROZEN:
            return previous
        speed = abs(speed_pulse_s)
        eligible = cruise_allowed and all(
            math.isfinite(v) for v in (speed, prediction_raw, feedback_raw)
        )
        if not eligible or speed < 1600:
            self.begin_trial()
            return previous
        if self.state is AnchorState.WAITING:
            self.streak = self.streak + 1 if speed >= 2000 else 0
            if self.streak < 5:
                return previous
            self.state = AnchorState.ANCHORING
        self.bias_raw += self.alpha * (feedback_raw - prediction_raw - self.bias_raw)
        return previous


def mechanism_current(position, alpha, friction, *, x_encoder_pulse, v_pulse_s,
                      a_pulse_s2, direction_memory):
    """Return (mechanism_raw, strict_sliding_domain); NaN outside V2 work domain."""
    x = x_encoder_pulse
    if not all(math.isfinite(v) for v in (x, v_pulse_s, a_pulse_s2)):
        return math.nan, False
    speed = abs(v_pulse_s)
    if not (10000 <= x <= 22000 and speed <= 20000
            and position["range_pulse"][0] <= x <= position["range_pulse"][1]):
        return math.nan, False
    ip = float(np.interp(x, position["node_pulse"], position["current_raw"]))
    direction = (1 if v_pulse_s > 0 else -1) if speed > 500 else direction_memory
    intercept, slope = friction[str(direction)]
    q = min(speed / 2000, 1.0)
    return ip + alpha * a_pulse_s2 + q*q*(3-2*q)*(intercept+slope*speed/1000), speed >= 2000


class ZRA_BaseModel_V2:
    """Compose the mechanism with a separately provided causal residual in raw."""
    def __init__(self, position, alpha, friction, anchor_alpha, session_bias_raw=0.0):
        self.position, self.alpha, self.friction = position, alpha, friction
        self.anchor = CruiseAnchor(anchor_alpha, session_bias_raw)

    def begin_trial(self):
        self.anchor.begin_trial()

    def step(self, *, x_encoder_pulse, v_pulse_s, a_pulse_s2, direction_memory,
             residual_raw, feedback_raw, cruise_allowed, braking, contact_risk):
        mech, strict = mechanism_current(
            self.position, self.alpha, self.friction, x_encoder_pulse=x_encoder_pulse,
            v_pulse_s=v_pulse_s, a_pulse_s2=a_pulse_s2, direction_memory=direction_memory
        )
        unanchored = mech + residual_raw
        bias = self.anchor.step(v_pulse_s, unanchored, feedback_raw,
                                cruise_allowed=cruise_allowed, braking=braking, contact_risk=contact_risk)
        return dict(mechanism_raw=mech, residual_raw=residual_raw, bias_raw=bias,
                    prediction_raw=unanchored + bias, strict_sliding_domain=strict)

