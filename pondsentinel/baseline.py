"""
Per-pond acoustic baseline and deviation scoring.

Two design decisions carry most of the weight here.

First, every pond is its own reference. There is no population model and no
cross-farm threshold. A pond with a paddle aerator beside a road sounds
nothing like a quiet earthen pond at the back of a compound, and a model
trained on one would flag the other as permanently abnormal. The system
learns what normal means for this pond, on this farm.

Second, comparisons are made hour against hour. A pond soundscape is strongly
diurnal: fish feed at set times, aerators run on a schedule, insects start at
dusk, rain falls in the afternoon. Comparing a 06:00 recording against the
daily average would flag the dawn feed as an anomaly every single morning.
Recordings are therefore binned by time of day and each bin keeps its own
baseline.

Robust statistics throughout - median and median absolute deviation rather
than mean and standard deviation - because the training window will contain
outliers nobody removed: a storm, a harvest, a generator, a child throwing
stones.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .features import FEATURE_NAMES, FeatureVector

# Features where only a fall is of interest. A pond that suddenly becomes
# more active is rarely a disease signal; a pond that goes quiet may be.
# Scoring these one-sided roughly halves the false-alarm rate on rain and
# on boat traffic, both of which raise levels.
LOWER_ONLY = {"transient_rate", "activity_duty", "motion_ratio", "b_motion_db"}

MIN_OBSERVATIONS = 5   # per time-of-day bin before that bin will score
DEFAULT_BINS = 4       # 00-06, 06-12, 12-18, 18-24


@dataclass
class PondBaseline:
    """Rolling robust baseline for one pond, split by time of day."""

    pond_id: str
    n_bins: int = DEFAULT_BINS
    window: int = 21                      # observations retained per bin
    history: dict[int, list[np.ndarray]] = field(default_factory=dict)

    def _bin_of(self, hour: int) -> int:
        return int(hour) % 24 * self.n_bins // 24

    def observe(self, fv: FeatureVector, hour: int) -> None:
        """Add a recording to the baseline for its time-of-day bin."""
        b = self._bin_of(hour)
        series = self.history.setdefault(b, [])
        series.append(fv.as_array())
        if len(series) > self.window:
            del series[0]

    def ready(self, hour: int) -> bool:
        return len(self.history.get(self._bin_of(hour), [])) >= MIN_OBSERVATIONS

    def _stats(self, hour: int) -> tuple[np.ndarray, np.ndarray]:
        arr = np.vstack(self.history[self._bin_of(hour)])
        med = np.median(arr, axis=0)
        mad = np.median(np.abs(arr - med), axis=0)
        # 1.4826 scales MAD to a standard-deviation equivalent for normal data.
        scale = 1.4826 * mad
        # Floor the scale so a bin that happened to be very steady does not
        # produce enormous scores from trivial drift.
        floor = np.maximum(np.abs(med) * 0.02, 1e-3)
        return med, np.maximum(scale, floor)


@dataclass
class Deviation:
    """How far one recording sits from its pond's own normal."""

    score: float                       # aggregate, roughly in robust sigmas
    per_feature: dict[str, float]
    ready: bool
    drivers: list[tuple[str, float]]   # the features doing the work, ranked

    def top_driver(self) -> str | None:
        return self.drivers[0][0] if self.drivers else None


def score(baseline: PondBaseline, fv: FeatureVector, hour: int) -> Deviation:
    """Score a recording against the pond's baseline for that hour."""
    if not baseline.ready(hour):
        return Deviation(score=0.0, per_feature={}, ready=False, drivers=[])

    med, scale = baseline._stats(hour)
    z = (fv.as_array() - med) / scale

    per_feature: dict[str, float] = {}
    for name, value in zip(FEATURE_NAMES, z):
        if name in LOWER_ONLY:
            value = min(value, 0.0)   # only a drop counts
        per_feature[name] = float(value)

    vals = np.array(list(per_feature.values()))
    # Root mean square of the three largest absolute deviations. A single
    # noisy feature should not trigger an alert on its own, but a coherent
    # shift across several should not be diluted by the features that did
    # not move either.
    top3 = np.sort(np.abs(vals))[-3:]
    aggregate = float(np.sqrt((top3 ** 2).mean()))

    drivers = sorted(
        ((k, v) for k, v in per_feature.items() if abs(v) > 1.0),
        key=lambda kv: -abs(kv[1]),
    )

    return Deviation(
        score=aggregate,
        per_feature=per_feature,
        ready=True,
        drivers=drivers,
    )


def persistence(scores: list[float], threshold: float, need: int) -> bool:
    """True when at least `need` recordings in the window passed are flagged.

    The caller passes the scores from the last day (pipeline.SUSTAIN_WINDOW_HOURS).
    A single unusual recording never raises a biological alert. A passing
    boat, one heavy rain, a net haul - all produce one bad window. Disease
    progresses, so the signal that matters is the one still there later.

    The flagged recordings need not be adjacent: a sick pond can look ordinary
    at 03:00, when a healthy pond is quiet too, and that must not reset it.

    Water alarms do not pass through here. Suffocation does not wait for a
    second recording.
    """
    return sum(1 for s in scores if s >= threshold) >= need
