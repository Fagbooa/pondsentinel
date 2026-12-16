"""
End-to-end Layer 1: audio and water in, alert decisions out.

This is the whole of what runs on the pond-side node. It must work with no
network, on a board costing a few thousand naira, and it must be explainable
to the person whose pond it is watching.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict

import numpy as np

from . import alert as alert_mod
from . import baseline as baseline_mod
from . import water as water_mod
from .features import FeatureVector, extract

LEARN_DAYS = 8          # baseline-only period before any alert can fire
ALERT_SIGMA = 2.5       # deviation at which a recording is flagged
SUSTAIN_NEED = 2        # flagged recordings required within the day window


@dataclass
class Observation:
    day: int
    hour: int
    features: FeatureVector
    water: water_mod.WaterReading
    deviation: baseline_mod.Deviation
    water_verdict: water_mod.WaterVerdict
    alert: alert_mod.Alert

    def to_row(self) -> dict:
        return {
            "day": self.day,
            "hour": self.hour,
            "score": round(self.deviation.score, 3),
            "level": self.alert.level,
            "water_status": self.water_verdict.status,
            "do_mg_l": round(self.water.do_mg_l, 2),
            "nh3_mg_l": round(self.water_verdict.nh3_mg_l, 4),
            "driver": self.alert.driver,
            "reasons": self.alert.reasons,
            "action": self.alert.action,
            "features": self.features.to_dict(),
        }


class PondMonitor:
    """Stateful monitor for a single pond."""

    def __init__(self, pond_id: str, species: str = "catfish", learn_days: int = LEARN_DAYS):
        self.pond_id = pond_id
        self.species = species
        self.learn_days = learn_days
        self.baseline = baseline_mod.PondBaseline(pond_id=pond_id)
        self.recent_flags: list[tuple[int, bool]] = []   # (day, flagged)
        self.observations: list[Observation] = []

    def _sustained_days(self, day: int) -> int:
        """Consecutive days, ending today, with at least one flagged recording."""
        flagged_days = {d for d, f in self.recent_flags if f}
        count = 0
        probe = day
        while probe in flagged_days:
            count += 1
            probe -= 1
        return count

    def submit(
        self,
        audio: np.ndarray,
        sr: int,
        day: int,
        hour: int,
        water_reading: water_mod.WaterReading,
    ) -> Observation:
        fv = extract(audio, sr)
        dev = baseline_mod.score(self.baseline, fv, hour)
        verdict = water_mod.assess(water_reading, species=self.species)

        learning = day < self.learn_days
        flagged = bool(dev.ready and not learning and dev.score >= ALERT_SIGMA)
        self.recent_flags.append((day, flagged))

        sustained = self._sustained_days(day) if flagged else 0

        if learning:
            a = alert_mod.Alert(
                pond_id=self.pond_id, day=day, hour=hour, level=alert_mod.GREEN,
                score=dev.score, reasons=["baseline learning period"],
                driver=None, action="No action - learning this pond.", question=None,
            )
        else:
            a = alert_mod.decide(
                pond_id=self.pond_id, day=day, hour=hour,
                deviation_score=dev.score,
                acoustic_flag=flagged,
                sustained_days=sustained,
                water_status=verdict.status,
                water_reasons=verdict.reasons,
                water_explains=verdict.explains_acoustic,
                driver=dev.top_driver(),
            )

        # A recording only joins the baseline if it was unremarkable. Feeding
        # an ongoing outbreak back into "normal" would let the system quietly
        # redefine a sick pond as healthy - the classic failure mode of
        # rolling-window anomaly detection in a slowly degrading system.
        if not flagged and verdict.status == "ok":
            self.baseline.observe(fv, hour)

        obs = Observation(
            day=day, hour=hour, features=fv, water=water_reading,
            deviation=dev, water_verdict=verdict, alert=a,
        )
        self.observations.append(obs)
        return obs

    def first_alert(self, levels: tuple[str, ...]) -> Observation | None:
        for o in self.observations:
            if o.alert.level in levels:
                return o
        return None
