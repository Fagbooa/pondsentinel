#!/usr/bin/env python3
"""
Ablation: what happens if water chemistry is NOT consulted first?

The claim that checking water before calling anything biological is what keeps
the false-alarm rate down is easy to assert and worth measuring. This script
runs the same 21 simulated days twice - once with the water-quality gate, once
with it removed - and writes both tracks for the demo page.

Output: examples/ablation.json
"""

from __future__ import annotations

import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pondsentinel import alert as alert_mod
from pondsentinel.pipeline import PondMonitor
from pondsentinel.simulate import SR, BIN_HOURS, default_scenario, pond_clip
from pondsentinel.water import WaterReading


def run(gate_on: bool, seed: int = 20261217) -> list[dict]:
    rng = np.random.default_rng(seed)
    scenario = default_scenario(rng)
    monitor = PondMonitor(pond_id="OY-01")
    rows: list[dict] = []

    for sd in scenario:
        for hour in BIN_HOURS:
            clip = pond_clip(sd.activity[hour], hour, rng, sr=SR)
            reading = sd.water[hour]
            if not gate_on:
                # Blind the system to chemistry: feed it a reading that is
                # always nominal, so acoustics alone decide.
                reading_for_monitor = WaterReading(
                    do_mg_l=6.0, temp_c=27.0, ph=7.4, tan_mg_l=0.4
                )
            else:
                reading_for_monitor = reading

            obs = monitor.submit(clip, SR, sd.day, hour, reading_for_monitor)
            rows.append({
                "day": sd.day,
                "hour": hour,
                "t": sd.day + hour / 24.0,
                "score": round(obs.deviation.score, 3),
                "level": obs.alert.level,
                "notify": obs.notify,
                "do": round(reading.do_mg_l, 2),
                "note": sd.note,
                "driver": obs.alert.driver,
            })
    return rows


def summarise(rows: list[dict]) -> dict:
    bio = [r for r in rows if r["level"] in (alert_mod.AMBER_BIO, alert_mod.RED_BIO)]
    healthy_bio = [r for r in bio if r["day"] <= 12]
    first_bio = bio[0]["day"] if bio else None
    return {
        "bio_alerts": len(bio),
        "false_bio_alerts_healthy_period": len(healthy_bio),
        "first_bio_alert_day": first_bio,
        "water_alerts": sum(1 for r in rows if r["level"] == alert_mod.AMBER_WATER),
    }


def main() -> int:
    with_gate = run(True)
    without_gate = run(False)

    out = {
        "warning": "SIMULATED INPUT. See pondsentinel/simulate.py for what this does and does not show.",
        "scenario": {
            "learning_days": 8,
            "oxygen_crash_day": 9,
            "decline_days": [13, 18],
            "unaided_notice_day": 18,
        },
        "with_water_gate": {"rows": with_gate, "summary": summarise(with_gate)},
        "without_water_gate": {"rows": without_gate, "summary": summarise(without_gate)},
    }

    outdir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "examples")
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, "ablation.json")
    with open(path, "w") as f:
        json.dump(out, f, indent=2)

    print("with water gate:   ", out["with_water_gate"]["summary"])
    print("without water gate:", out["without_water_gate"]["summary"])
    print("wrote", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
