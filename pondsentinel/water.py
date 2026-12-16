"""
Water quality interpretation.

This module exists to stop PondSentinel crying wolf.

A pond that has gone quiet has usually not gone sick. Far more often the
dissolved oxygen has fallen, or the water has turned over after rain, or the
ammonia has climbed after a heavy feed. Fish respond to all of these by moving
and feeding less - the same acoustic change a disease would produce. If the
system cannot tell those apart it will generate alerts the farmer learns to
ignore, and an ignored alert is worse than no alert.

So water chemistry is read first, and it can explain away an acoustic anomaly.
It can also raise an alarm of its own, with a different and more urgent action.

A probe that is missing, dead or reading nonsense is reported as unknown, never
as fine. Galvanic oxygen probes drift and fail, and "the water tests are fine"
is a sentence this system may only say when the oxygen was actually measured.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

# Thresholds for African catfish (Clarias gariepinus) and Nile tilapia
# (Oreochromis niloticus) in earthen ponds. Catfish are air-breathers and far
# more hypoxia-tolerant than tilapia, which is why the oxygen limits are split.
# PILOT FARMERS AND THE PROJECT VET MUST CONFIRM THESE BEFORE FIELD USE.
THRESHOLDS = {
    "catfish": {
        "do_critical": 1.5,     # mg/L - distress even for an air-breather
        "do_low": 3.0,
        "temp_low": 22.0,       # degC
        "temp_high": 33.0,
        "ph_low": 6.0,
        "ph_high": 9.0,
        "nh3_high": 0.10,       # mg/L un-ionised ammonia (NH3-N)
        "nh3_critical": 0.25,
    },
    "tilapia": {
        "do_critical": 2.0,
        "do_low": 4.0,
        "temp_low": 20.0,
        "temp_high": 34.0,
        "ph_low": 6.0,
        "ph_high": 9.0,
        "nh3_high": 0.05,
        "nh3_critical": 0.15,
    },
}


# What a working probe can physically report in a pond. Outside this the
# reading says something about the probe, not about the water.
PLAUSIBLE = {
    "do_mg_l": (0.0, 30.0),    # afternoon algal blooms do supersaturate
    "temp_c": (0.0, 50.0),
    "ph": (2.0, 12.0),
    "tan_mg_l": (0.0, 100.0),
}

# A probe in water with no oxygen at all can sit a little below zero through
# calibration offset. That is an emergency, not a broken probe, so it is read
# as zero rather than discarded.
DO_ZERO_OFFSET = 0.3


@dataclass
class WaterReading:
    """One set of probe readings. Total ammonia nitrogen in mg/L as N.

    None means not measured. NaN and impossible values are treated the same.
    """

    do_mg_l: float | None = None
    temp_c: float | None = None
    ph: float | None = None
    tan_mg_l: float | None = None
    turbidity_ntu: float | None = None

    def measured(self, name: str) -> float | None:
        """The value if it was measured and is physically possible, else None."""
        value = getattr(self, name)
        if value is None:
            return None
        value = float(value)
        if name == "do_mg_l" and -DO_ZERO_OFFSET <= value < 0.0:
            return 0.0
        lo, hi = PLAUSIBLE[name]
        return value if lo <= value <= hi else None   # NaN fails both


def unionised_ammonia(tan_mg_l: float, ph: float, temp_c: float) -> float:
    """Un-ionised ammonia (NH3-N, mg/L) from total ammonia nitrogen.

    Only the un-ionised fraction is appreciably toxic, and that fraction rises
    steeply with pH and temperature. A pond can hold a TAN that looks harmless
    on the meter and still be poisoning fish on a hot afternoon when pH climbs
    with photosynthesis. Reporting TAN alone is a common and costly mistake.

    Dissociation constant after Emerson et al. (1975).
    """
    t_kelvin = temp_c + 273.15
    pka = 0.09018 + 2729.92 / t_kelvin
    fraction = 1.0 / (1.0 + 10.0 ** (pka - ph))
    return float(tan_mg_l * fraction)


@dataclass
class WaterVerdict:
    # "ok" | "unknown" | "watch" | "alarm". "unknown" means oxygen was not
    # measured and nothing that was measured is out of range.
    status: str
    nh3_mg_l: float | None   # None when it could not be computed
    reasons: list[str]
    explains_acoustic: bool  # may this excursion account for a quiet pond?
    missing: list[str] = field(default_factory=list)  # "oxygen", "ammonia", ...

    @property
    def is_alarm(self) -> bool:
        return self.status == "alarm"


def assess(reading: WaterReading, species: str = "catfish") -> WaterVerdict:
    """Classify one water reading and say whether it could mask a pond."""
    t = THRESHOLDS.get(species, THRESHOLDS["catfish"])
    do = reading.measured("do_mg_l")
    temp = reading.measured("temp_c")
    ph = reading.measured("ph")
    tan = reading.measured("tan_mg_l")
    nh3 = None
    if tan is not None and ph is not None and temp is not None:
        nh3 = unionised_ammonia(tan, ph, temp)

    missing = [name for name, value in (
        ("oxygen", do), ("ammonia", nh3), ("temperature", temp), ("pH", ph),
    ) if value is None]

    reasons: list[str] = []
    # Only oxygen decides "unknown". It is the parameter that separates a
    # suffocating pond from a sick one; ammonia is a sachet test done on a
    # round, so a gap there is disclosed in the message rather than blocking.
    status = "unknown" if do is None else "ok"
    explains = False

    def escalate(level: str) -> None:
        nonlocal status
        order = {"ok": 0, "unknown": 1, "watch": 2, "alarm": 3}
        if order[level] > order[status]:
            status = level

    if do is None:
        pass
    elif do <= t["do_critical"]:
        reasons.append(f"dissolved oxygen critical at {do:.1f} mg/L")
        escalate("alarm")
        explains = True
    elif do <= t["do_low"]:
        reasons.append(f"dissolved oxygen low at {do:.1f} mg/L")
        escalate("watch")
        explains = True

    if nh3 is None:
        pass
    elif nh3 >= t["nh3_critical"]:
        reasons.append(f"un-ionised ammonia critical at {nh3:.3f} mg/L")
        escalate("alarm")
        explains = True
    elif nh3 >= t["nh3_high"]:
        reasons.append(f"un-ionised ammonia high at {nh3:.3f} mg/L")
        escalate("watch")
        explains = True

    if temp is None:
        pass
    elif temp >= t["temp_high"]:
        reasons.append(f"water temperature high at {temp:.1f} C")
        escalate("watch")
        explains = True
    elif temp <= t["temp_low"]:
        reasons.append(f"water temperature low at {temp:.1f} C")
        escalate("watch")
        explains = True

    if ph is not None and (ph >= t["ph_high"] or ph <= t["ph_low"]):
        reasons.append(f"pH out of range at {ph:.1f}")
        escalate("watch")
        explains = True

    return WaterVerdict(
        status=status,
        nh3_mg_l=nh3,
        reasons=reasons,
        explains_acoustic=explains,
        missing=missing,
    )


def rolling_change(series: list[float], window: int = 3) -> float:
    """Change in a parameter against its preceding window.

    A pond trending the wrong way matters before it crosses a threshold.
    """
    arr = np.asarray(series, dtype=float)
    if arr.size < window + 1:
        return 0.0
    return float(arr[-1] - np.median(arr[-(window + 1):-1]))
