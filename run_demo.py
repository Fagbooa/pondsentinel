#!/usr/bin/env python3
"""
PondSentinel Layer 1 demonstration.

Runs the full pipeline over 21 simulated days of one pond and prints what the
farmer would have received, in English, Nigerian Pidgin and Yoruba.

The input is SYNTHETIC. See pondsentinel/simulate.py for exactly what that
means and what may and may not be concluded from the output.

    python run_demo.py              # run and print
    python run_demo.py --write      # also write examples/ and a figure

Requires numpy, scipy (and matplotlib only for --write).
"""

from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

from pondsentinel import alert as alert_mod
from pondsentinel.features import write_wav
from pondsentinel.pipeline import PondMonitor
from pondsentinel.simulate import SR, BIN_HOURS, default_scenario, pond_clip

BANNER = """
================================================================
 PondSentinel Layer 1 - demonstration run
 INPUT IS SIMULATED. No pond has been recorded yet.
 This run shows that the pipeline works, not that the method does.
================================================================
"""

EXAMPLE_CLIPS = {
    (5, 9): "example_01_baseline_morning_feed.wav",
    (9, 3): "example_02_oxygen_crash_predawn.wav",
    (15, 9): "example_03_early_decline_morning.wav",
    (19, 9): "example_04_established_outbreak.wav",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="write examples/ and figure")
    ap.add_argument("--seed", type=int, default=20261217)
    args = ap.parse_args()

    print(BANNER)
    rng = np.random.default_rng(args.seed)
    scenario = default_scenario(rng)
    monitor = PondMonitor(pond_id="OY-01", species="catfish")

    outdir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "examples")
    if args.write:
        os.makedirs(outdir, exist_ok=True)

    sent: list[dict] = []

    for sd in scenario:
        for hour in BIN_HOURS:
            clip = pond_clip(sd.activity[hour], hour, rng, sr=SR)
            obs = monitor.submit(clip, SR, sd.day, hour, sd.water[hour])

            if args.write and (sd.day, hour) in EXAMPLE_CLIPS:
                write_wav(os.path.join(outdir, EXAMPLE_CLIPS[(sd.day, hour)]), clip, SR)

            if obs.alert.is_actionable:
                body_en = monitor.render_message(obs, "en")
                record = {
                    "day": sd.day,
                    "hour": hour,
                    "level": obs.alert.level,
                    "label": obs.alert.label,
                    "notify": obs.notify,
                    "score": round(obs.deviation.score, 2),
                    "scenario_note": sd.note,
                    "sms": {
                        "en": body_en,
                        "pcm": monitor.render_message(obs, "pcm"),
                        "yo": monitor.render_message(obs, "yo"),
                    },
                    "segments": alert_mod.sms_segments(body_en),
                }
                sent.append(record)
                print(f"  day {sd.day:>2} {hour:02d}:00  {obs.alert.label:<28}"
                      f" score {obs.deviation.score:>5.2f}"
                      f"  {'SMS' if obs.notify else ' - '}   {sd.note}")

    print("\n--- Messages the farmer would have received ---")
    seen: set[str] = set()
    for r in sent:
        if r["level"] in seen or not r["notify"]:
            continue
        seen.add(r["level"])
        print(f"\n[day {r['day']}] {r['label']}  ({r['segments']} SMS segment(s))")
        for lang, label in (("en", "English"), ("pcm", "Pidgin"), ("yo", "Yoruba")):
            print(f"  {label:<8} {r['sms'][lang]}")

    # --- Does the alert arrive before a farmer would have noticed unaided?
    first_bio = monitor.first_alert((alert_mod.AMBER_BIO, alert_mod.RED_BIO))
    noticed_day = next((s.day for s in scenario if "notice unaided" in s.note), None)
    summary = {
        "note": "ALL FIGURES BELOW COME FROM SIMULATED INPUT - see pondsentinel/simulate.py",
        "observations": len(monitor.observations),
        "alerts": len(sent),
        "sms_sent": sum(1 for r in sent if r["notify"]),
        "water_alerts": sum(1 for r in sent if r["level"] == alert_mod.AMBER_WATER),
        "bio_alerts": sum(1 for r in sent if r["level"] in (alert_mod.AMBER_BIO, alert_mod.RED_BIO)),
        "first_bio_alert_day": first_bio.day if first_bio else None,
        "scenario_unaided_notice_day": noticed_day,
    }
    if first_bio and noticed_day is not None:
        summary["lead_days_in_this_scenario"] = noticed_day - first_bio.day

    # False alarms = biological alerts raised during the stretch the scenario
    # defines as healthy. The oxygen crash is excluded: a water alert on day 9
    # is the correct answer, not a false one.
    healthy = set(range(0, 13))
    summary["bio_alerts_during_healthy_days"] = sum(
        1 for r in sent
        if r["level"] in (alert_mod.AMBER_BIO, alert_mod.RED_BIO) and r["day"] in healthy
    )
    summary["day9_classified_as_water_not_disease"] = any(
        r["day"] == 9 and r["level"] == alert_mod.AMBER_WATER for r in sent
    )

    print("\n--- Run summary (simulated input) ---")
    for k, v in summary.items():
        print(f"  {k}: {v}")

    if args.write:
        with open(os.path.join(outdir, "demo_run.json"), "w") as f:
            json.dump({"summary": summary, "alerts": sent,
                       "observations": [o.to_row() for o in monitor.observations]},
                      f, indent=2)
        _figure(monitor, scenario, outdir)
        print(f"\nWrote {outdir}")

    return 0


def _figure(monitor, scenario, outdir: str) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    days = [o.day + o.hour / 24.0 for o in monitor.observations]
    scores = [o.deviation.score for o in monitor.observations]
    colours = {
        alert_mod.GREEN: "#9aa5b1",
        alert_mod.CHECK_WATER: "#7a5fb0",
        alert_mod.AMBER_WATER: "#2f6fb3",
        alert_mod.AMBER_BIO: "#d98324",
        alert_mod.RED_BIO: "#b3322c",
    }
    pts = [colours[o.alert.level] for o in monitor.observations]

    fig, ax = plt.subplots(figsize=(10, 4.2), dpi=130)
    ax.plot(days, scores, color="#c9d1d9", lw=1.0, zorder=1)
    ax.scatter(days, scores, c=pts, s=26, zorder=2, edgecolor="white", linewidth=0.5)
    ax.axhline(2.5, color="#b3322c", ls="--", lw=1.0, alpha=0.7)
    ax.text(0.15, 2.62, "alert threshold", color="#b3322c", fontsize=8)
    ax.axvspan(0, 8, color="#000000", alpha=0.04)
    ax.text(0.2, ax.get_ylim()[1] * 0.92, "baseline learning", fontsize=8, color="#5b6670")
    ax.set_xlabel("day of deployment (simulated)")
    ax.set_ylabel("deviation from this pond's own\nbaseline (robust sigma)")
    ax.set_title("PondSentinel Layer 1 on simulated input - blue = water event, orange/red = biological", fontsize=9)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(os.path.join(outdir, "demo_timeline.png"))
    plt.close(fig)


if __name__ == "__main__":
    sys.exit(main())
