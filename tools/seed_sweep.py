#!/usr/bin/env python3
"""
Seed sweep: does the demo result survive a different roll of the dice?

run_demo.py reports one random seed. One seed is an anecdote. This runs the
same 21-day scenario across many seeds and writes whatever comes out,
including the seeds where the system does badly.

The decline scenario has only five healthy days in which a false alarm could
happen, which flatters the system. So each seed also runs a control: a pond
where nothing ever goes wrong, for 60 days. Every biological alert in the
control is false.

It is still SIMULATED INPUT. The spread across seeds is the spread of the
generator's own noise, not of real ponds, so none of these are field
false-alarm or detection rates.

    python tools/seed_sweep.py              # 200 seeds, several minutes
    python tools/seed_sweep.py --seeds 40

Output: examples/seed_sweep.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pondsentinel import alert as alert_mod
from pondsentinel.pipeline import PondMonitor
from pondsentinel.simulate import SR, BIN_HOURS, default_scenario, pond_clip

BIO = (alert_mod.AMBER_BIO, alert_mod.RED_BIO)
DEMO_SEED = 20261217
LAST_HEALTHY_DAY = 12      # the decline starts on day 13
CRASH = (9, 3)
NOTICE_DAY = 18            # the day the scenario says a farmer would notice
CONTROL_DAYS = 60


def run_seed(seed: int) -> dict:
    rng = np.random.default_rng(seed)
    monitor = PondMonitor(pond_id="OY-01")
    for sd in default_scenario(rng):
        for hour in BIN_HOURS:
            clip = pond_clip(sd.activity[hour], hour, rng, sr=SR)
            monitor.submit(clip, SR, sd.day, hour, sd.water[hour])

    obs = monitor.observations
    bio = [o for o in obs if o.alert.level in BIO]
    true_bio = [o for o in bio if o.day > LAST_HEALTHY_DAY]
    crash = next(o for o in obs if (o.day, o.hour) == CRASH)
    first = true_bio[0].day if true_bio else None
    first_red = next((o.day for o in true_bio if o.alert.level == alert_mod.RED_BIO), None)
    return {
        "seed": seed,
        "false_bio_alerts_healthy_days": len(bio) - len(true_bio),
        # First alert once the decline has begun, so that a false alarm in the
        # healthy stretch cannot pass for early detection.
        "first_bio_alert_day": first,
        "lead_days": None if first is None else NOTICE_DAY - first,
        "first_red_alert_day": first_red,
        "crash_classified_as_water": crash.alert.level == alert_mod.AMBER_WATER,
        "crash_heard_acoustically": crash.deviation.score >= 2.5,
        "decline_missed": first is None,
        "sms_sent": sum(1 for o in obs if o.notify),
    }


def run_control(seed: int) -> dict:
    """A pond that stays healthy throughout."""
    rng = np.random.default_rng(seed)
    monitor = PondMonitor(pond_id="OY-01")
    healthy = []
    while len(healthy) < CONTROL_DAYS:
        healthy += default_scenario(rng, days=9)     # nothing happens before day 9
    for day, sd in enumerate(healthy[:CONTROL_DAYS]):
        for hour in BIN_HOURS:
            clip = pond_clip(sd.activity[hour], hour, rng, sr=SR)
            monitor.submit(clip, SR, day, hour, sd.water[hour])
    bio = [o for o in monitor.observations if o.alert.level in BIO]
    return {
        "seed": seed,
        "false_bio_alerts": len(bio),
        "false_bio_sms": sum(o.notify for o in bio),
        "false_red_alerts": sum(o.alert.level == alert_mod.RED_BIO for o in bio),
        "first_false_bio_alert_day": bio[0].day if bio else None,
    }


def aggregate_control(runs: list[dict]) -> dict:
    days = CONTROL_DAYS - 8
    sms = sum(r["false_bio_sms"] for r in runs)
    return {
        "seeds": len(runs),
        "monitored_days_per_seed": days,
        "seeds_with_a_false_bio_alert": sum(1 for r in runs if r["false_bio_alerts"]),
        "seeds_with_a_false_bio_alert_by_day_20": sum(
            1 for r in runs if r["false_bio_alerts"] and r["first_false_bio_alert_day"] <= 20),
        "seeds_with_a_false_red_alert": sum(1 for r in runs if r["false_red_alerts"]),
        "false_bio_alerts_total": sum(r["false_bio_alerts"] for r in runs),
        "false_bio_sms_total": sms,
        "false_bio_sms_per_pond_per_30_days": round(sms / (len(runs) * days) * 30, 2),
        "false_bio_sms_worst_seed": max(r["false_bio_sms"] for r in runs),
    }


def aggregate(runs: list[dict]) -> dict:
    n = len(runs)
    first = [r["first_bio_alert_day"] for r in runs if r["first_bio_alert_day"] is not None]
    false = [r["false_bio_alerts_healthy_days"] for r in runs]
    return {
        "seeds": n,
        "seeds_with_a_false_bio_alert": sum(1 for f in false if f),
        "false_bio_alerts_total": sum(false),
        "healthy_days_monitored_per_seed": LAST_HEALTHY_DAY - 8 + 1,
        "crash_classified_as_water": sum(r["crash_classified_as_water"] for r in runs),
        "crash_heard_acoustically": sum(r["crash_heard_acoustically"] for r in runs),
        "declines_missed_entirely": sum(r["decline_missed"] for r in runs),
        "declines_caught_before_notice_day": sum(1 for d in first if d < NOTICE_DAY),
        "first_bio_alert_day_min": min(first) if first else None,
        "first_bio_alert_day_median": float(np.median(first)) if first else None,
        "first_bio_alert_day_max": max(first) if first else None,
        "first_bio_alert_day_counts": {str(k): v for k, v in sorted(Counter(first).items())},
        "never_reached_red": sum(r["first_red_alert_day"] is None for r in runs),
        "sms_sent_median": float(np.median([r["sms_sent"] for r in runs])),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=200)
    args = ap.parse_args()

    # Seeds are 0, 1, 2, ... plus the demo seed: not chosen after looking.
    seeds = [DEMO_SEED] + list(range(args.seeds - 1))
    with ProcessPoolExecutor() as pool:
        runs = list(pool.map(run_seed, seeds))
        control = list(pool.map(run_control, seeds))

    out = {
        "warning": "SIMULATED INPUT. Spread across seeds is the generator's noise, "
                   "not the variation of real ponds. These are not field error rates.",
        "scenario": {"learning_days": 8, "oxygen_crash_day": 9, "decline_days": [13, 18],
                     "unaided_notice_day": NOTICE_DAY, "demo_seed": DEMO_SEED},
        "aggregate": aggregate(runs),
        "healthy_control_aggregate": aggregate_control(control),
        "runs": runs,
        "healthy_control_runs": control,
    }
    path = os.path.join(ROOT, "examples", "seed_sweep.json")
    with open(path, "w") as f:
        json.dump(out, f, indent=2)
    print(json.dumps(out["aggregate"], indent=2))
    print("healthy control:", json.dumps(out["healthy_control_aggregate"], indent=2))
    print("wrote", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
