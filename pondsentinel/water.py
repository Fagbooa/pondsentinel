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
"""

from __future__ import annotations

from dataclasses import dataclass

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


@dataclass
class WaterReading:
    """One set of probe readings. Total ammonia nitrogen in mg/L as N."""

    do_mg_l: float
    temp_c: float
    ph: float
    tan_mg_l: float = 0.0
    turbidity_ntu: float | None = None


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
    status: str              # "ok" | "watch" | "alarm"
    nh3_mg_l: float
    reasons: list[str]
    explains_acoustic: bool  # may this excursion account for a quiet pond?

    @property
    def is_alarm(self) -> bool:
        return self.status == "alarm"


def assess(reading: WaterReading, species: str = "catfish") -> WaterVerdict:
    """Classify one water reading and say whether it could mask a pond."""
    t = THRESHOLDS.get(species, THRESHOLDS["catfish"])
    nh3 = unionised_ammonia(reading.tan_mg_l, reading.ph, reading.temp_c)

    reasons: list[str] = []
    status = "ok"
    explains = False

    def escalate(level: str) -> None:
        nonlocal status
        order = {"ok": 0, "watch": 1, "alarm": 2}
        if order[level] > order[status]:
            status = level

    if reading.do_mg_l <= t["do_critical"]:
        reasons.append(f"dissolved oxygen critical at {reading.do_mg_l:.1f} mg/L")
        escalate("alarm")
        explains = True
    elif reading.do_mg_l <= t["do_low"]:
        reasons.append(f"dissolved oxygen low at {reading.do_mg_l:.1f} mg/L")
        escalate("watch")
        explains = True

    if nh3 >= t["nh3_critical"]:
        reasons.append(f"un-ionised ammonia critical at {nh3:.3f} mg/L")
        escalate("alarm")
        explains = True
    elif nh3 >= t["nh3_high"]:
        reasons.append(f"un-ionised ammonia high at {nh3:.3f} mg/L")
        escalate("watch")
        explains = True

    if reading.temp_c >= t["temp_high"]:
        reasons.append(f"water temperature high at {reading.temp_c:.1f} C")
        escalate("watch")
        explains = True
    elif reading.temp_c <= t["temp_low"]:
        reasons.append(f"water temperature low at {reading.temp_c:.1f} C")
        escalate("watch")
        explains = True

    if reading.ph >= t["ph_high"] or reading.ph <= t["ph_low"]:
        reasons.append(f"pH out of range at {reading.ph:.1f}")
        escalate("watch")
        explains = True

    return WaterVerdict(
        status=status,
        nh3_mg_l=nh3,
        reasons=reasons,
        explains_acoustic=explains,
    )


def rolling_change(series: list[float], window: int = 3) -> float:
    """Change in a parameter against its preceding window.

    A pond trending the wrong way matters before it crosses a threshold.
    """
    arr = np.asarray(series, dtype=float)
    if arr.size < window + 1:
        return 0.0
    return float(arr[-1] - np.median(arr[-(window + 1):-1]))
