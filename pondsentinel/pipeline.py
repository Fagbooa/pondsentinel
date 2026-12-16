"""
End-to-end Layer 1: audio and water in, alert decisions out.

This is the whole of what runs on the pond-side node. It must work with no
network, on a board costing a few thousand naira, and it must be explainable
to the person whose pond it is watching.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import alert as alert_mod
from . import baseline as baseline_mod
from . import water as water_mod
from .features import FEATURE_NAMES, FeatureVector, extract

LEARN_DAYS = 8          # acoustics are muted this long; water alarms are not
ALERT_SIGMA = 2.5       # deviation at which a recording is flagged
SUSTAIN_NEED = 2        # flagged recordings required within the day window
SUSTAIN_WINDOW_HOURS = 24   # inclusive, so the same hour tomorrow counts

# Hours before the same message is sent again. A different message is never
# held back, so an escalation always goes out. Urgent alarms repeat at the
# interval the message asks for a re-test; everything else is once a day.
RESEND_HOURS_URGENT = 2
RESEND_HOURS = 24

STATE_VERSION = 1


@dataclass
class Observation:
    day: int
    hour: int
    features: FeatureVector
    water: water_mod.WaterReading
    deviation: baseline_mod.Deviation
    water_verdict: water_mod.WaterVerdict
    alert: alert_mod.Alert
    notify: bool = False        # should an SMS go out for this observation?
    sustained_days: int = 0     # days of unexplained change, ending today

    def to_row(self) -> dict:
        do = self.water.measured("do_mg_l")
        nh3 = self.water_verdict.nh3_mg_l
        return {
            "day": self.day,
            "hour": self.hour,
            "score": round(self.deviation.score, 3),
            "level": self.alert.level,
            "label": self.alert.label,
            "notify": self.notify,
            "water_status": self.water_verdict.status,
            "do_mg_l": None if do is None else round(do, 2),
            "nh3_mg_l": None if nh3 is None else round(nh3, 4),
            "water_missing": self.water_verdict.missing,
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
        # (day, hour, score) of recordings that were flagged while the water
        # was measured and in range. A flag the chemistry explains is not
        # evidence of disease, so it counts towards neither the second
        # recording nor the days in "this has lasted 3 days".
        self.unexplained: list[tuple[int, int, float]] = []
        self.last_sent: dict[str, int] = {}   # message key -> hour it last went out
        self.observations: list[Observation] = []

    def _sustained_days(self, day: int) -> int:
        """Consecutive days, ending today, with at least one unexplained flag."""
        flagged_days = {d for d, _, _ in self.unexplained}
        count = 0
        probe = day
        while probe in flagged_days:
            count += 1
            probe -= 1
        return count

    def _persistent(self, day: int, hour: int) -> bool:
        now = day * 24 + hour
        window = [
            s for d, h, s in self.unexplained
            if 0 <= now - (d * 24 + h) <= SUSTAIN_WINDOW_HOURS
        ]
        return baseline_mod.persistence(window, ALERT_SIGMA, SUSTAIN_NEED)

    def _should_notify(self, a: alert_mod.Alert) -> bool:
        """Decide whether this alert is worth a text, and remember it if so."""
        if not a.is_actionable:
            return False
        now = a.day * 24 + a.hour
        last = self.last_sent.get(a.message_key)
        if last is not None:
            limit = RESEND_HOURS_URGENT if a.urgent else RESEND_HOURS
            # A negative gap means the node's clock was reset by a power cut.
            # Send, rather than stay silent until the clock catches up.
            if 0 <= now - last < limit:
                return False
        self.last_sent[a.message_key] = now
        return True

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
        if flagged and verdict.status == "ok":
            self.unexplained.append((day, hour, dev.score))
        sustained = self._sustained_days(day) if flagged else 0

        # Runs while learning too, with the acoustic side muted: a pond can
        # suffocate in its first week.
        a = alert_mod.decide(
            pond_id=self.pond_id, day=day, hour=hour,
            deviation_score=dev.score,
            acoustic_flag=flagged,
            sustained_days=sustained,
            water_status=verdict.status,
            water_reasons=verdict.reasons,
            water_explains=verdict.explains_acoustic,
            driver=None if learning else dev.top_driver(),
            persistent=self._persistent(day, hour),
            water_missing=verdict.missing,
        )
        if learning and not a.is_actionable:
            a.reasons.insert(0, "baseline learning period")
            if verdict.status == "ok":
                a.action = "No action - learning this pond."

        # A recording only joins the baseline if it was unremarkable. Feeding
        # an ongoing outbreak back into "normal" would let the system quietly
        # redefine a sick pond as healthy - the classic failure mode of
        # rolling-window anomaly detection in a slowly degrading system.
        if not flagged and verdict.status == "ok":
            self.baseline.observe(fv, hour)

        obs = Observation(
            day=day, hour=hour, features=fv, water=water_reading,
            deviation=dev, water_verdict=verdict, alert=a,
            notify=self._should_notify(a), sustained_days=sustained,
        )
        self.observations.append(obs)
        return obs

    def first_alert(self, levels: tuple[str, ...]) -> Observation | None:
        for o in self.observations:
            if o.alert.level in levels:
                return o
        return None

    @staticmethod
    def render_message(obs: Observation, lang: str = "en") -> str:
        """The SMS body for an observation. '' when there is nothing to say."""
        return alert_mod.render(obs.alert, lang, days=obs.sustained_days)

    # --- Surviving a power cut -------------------------------------------
    # A node that forgets its pond on every restart never finishes learning.
    # Everything a future decision depends on is here. Past observations are
    # not: they are a log, and belong in storage rather than in node memory.

    def to_state(self) -> dict:
        return {
            "version": STATE_VERSION,
            "pond_id": self.pond_id,
            "species": self.species,
            "learn_days": self.learn_days,
            "baseline": {
                "n_bins": self.baseline.n_bins,
                "window": self.baseline.window,
                "feature_names": list(FEATURE_NAMES),
                "history": {
                    str(b): [[float(v) for v in row] for row in rows]
                    for b, rows in self.baseline.history.items()
                },
            },
            "unexplained": [[int(d), int(h), float(s)] for d, h, s in self.unexplained],
            "last_sent": {k: int(v) for k, v in self.last_sent.items()},
        }

    @classmethod
    def from_state(cls, state: dict) -> "PondMonitor":
        if state.get("version") != STATE_VERSION:
            raise ValueError(f"unsupported monitor state version {state.get('version')!r}")
        base = state["baseline"]
        if base["feature_names"] != list(FEATURE_NAMES):
            # Old numbers read under new names would score nonsense silently.
            raise ValueError("saved baseline uses a different feature set")
        m = cls(state["pond_id"], species=state["species"], learn_days=state["learn_days"])
        m.baseline.n_bins = base["n_bins"]
        m.baseline.window = base["window"]
        m.baseline.history = {
            int(b): [np.array(row, dtype=float) for row in rows]
            for b, rows in base["history"].items()
        }
        m.unexplained = [(int(d), int(h), float(s)) for d, h, s in state["unexplained"]]
        m.last_sent = dict(state["last_sent"])
        return m
