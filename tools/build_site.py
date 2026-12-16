#!/usr/bin/env python3
"""Build the public site in docs/ from a real run of the pipeline.

Every alert and message on the landing page is produced by the engine here, at
build time, so the page cannot claim behaviour the code does not have.

    python tools/build_site.py
    python tools/build_site.py --repo https://github.com/ORG/pondsentinel \\
        --email someone@example.org --site https://ORG.github.io/pondsentinel/

Links to the repository, the contact address and the social preview image are
left out until those values are given, rather than published as dead links.
"""

import argparse
import html
import json
import os
import re
import subprocess
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pondsentinel.features import read_wav, write_wav  # noqa: E402
from pondsentinel.pipeline import PondMonitor  # noqa: E402
from pondsentinel.simulate import BIN_HOURS, SR, default_scenario, pond_clip  # noqa: E402
from pondsentinel.water import WaterReading  # noqa: E402

SEED = 20261217
LANGS = ("en", "pcm", "yo")
NOMINAL = WaterReading(do_mg_l=6.0, temp_c=27.0, ph=7.4, tan_mg_l=0.4)

# hardware/BILL_OF_MATERIALS.md, largest first. Must sum to the published total.
PARTS = [
    ("Dissolved-oxygen probe", 80.0),
    ("pH probe and board", 25.0),
    ("Solar panel and charge controller", 18.0),
    ("Enclosure, float and mounting", 12.0),
    ("Turbidity sensor", 10.0),
    ("Batteries, holder and protection", 9.0),
    ("Processor, ESP32-S3", 8.0),
    ("Memory card and module", 7.0),
    ("Hydrophone: piezo disc, cable and potting", 7.5),
    ("Mobile network module", 6.0),
    ("Fixings and consumables", 5.0),
    ("Preamplifier", 3.0),
    ("Temperature sensor", 3.0),
]
assert abs(sum(c for _, c in PARTS) - 193.5) < 1e-9


def season(see_water, sms):
    """One simulated season. Identical sound either way; only sight of the water differs."""
    rng = np.random.default_rng(SEED)
    monitor = PondMonitor(pond_id="OY-01")
    rows = []
    for sd in default_scenario(rng):
        for hour in BIN_HOURS:
            clip = pond_clip(sd.activity[hour], hour, rng, sr=SR)
            reading = sd.water[hour]
            obs = monitor.submit(clip, SR, sd.day, hour, reading if see_water else NOMINAL)
            key = None
            if obs.notify:
                texts = {lang: monitor.render_message(obs, lang) for lang in LANGS}
                key = next((k for k, v in sms.items() if v == texts), None)
                if key is None:
                    key = "m%d" % (len(sms) + 1)
                    sms[key] = texts
            rows.append({"d": sd.day, "h": hour, "s": round(obs.deviation.score, 2),
                         "l": obs.alert.level, "o": round(reading.do_mg_l, 1), "m": key})
    return rows


def optional(page, name, value):
    """Fill {{NAME}} and keep its <!--name--> blocks, or drop them when unset."""
    tag = name.lower()
    if not value:
        return re.sub(r"<!--%s-->.*?<!--/%s-->" % (tag, tag), "", page, flags=re.S)
    page = page.replace("<!--%s-->" % tag, "").replace("<!--/%s-->" % tag, "")
    return page.replace("{{%s}}" % name, html.escape(value, quote=True))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", default=os.environ.get("SITE_REPO", ""))
    ap.add_argument("--email", default=os.environ.get("SITE_EMAIL", ""))
    ap.add_argument("--site", default=os.environ.get("SITE_URL", ""))
    args = ap.parse_args()
    site = args.site.rstrip("/") + "/" if args.site else ""

    docs = os.path.join(ROOT, "docs")
    os.makedirs(os.path.join(docs, "audio"), exist_ok=True)

    sms = {}
    on, off = season(True, sms), season(False, sms)
    at = {(r["d"], r["h"]): i for i, r in enumerate(on)}
    first = next((i for i, r in enumerate(on) if r["l"] in ("amber_bio", "red_bio")), None)
    worst = next((i for i, r in enumerate(on) if r["l"] == "red_bio"), None)
    jumps = [("Healthy morning", at[(10, 9)]), ("Oxygen crash", at[(9, 3)])]
    if first is not None:
        jumps.append(("First sign of trouble", first))
    if worst is not None:
        jumps.append(("Lasting for days", worst))

    with open(os.path.join(ROOT, "examples", "seed_sweep.json")) as f:
        sweep = json.load(f)
    a, h = sweep["aggregate"], sweep["healthy_control_aggregate"]
    odds = [
        ("%d of %d" % (a["crash_classified_as_water"], a["seeds"]),
         "oxygen crashes reported as a water problem, not a disease"),
        ("%d of %d" % (a["declines_caught_before_notice_day"], a["seeds"]),
         "slow declines raised an alert before the day we assume a farmer would notice"),
        ("%d of %d" % (h["seeds_with_a_false_bio_alert"], h["seeds"]),
         "healthy ponds got at least one false disease alert in %d days" % h["monitored_days_per_seed"]),
    ]

    data = {"odds": odds, "on": on, "off": off, "sms": sms, "crash": at[(9, 3)], "parts": PARTS,
            "jumps": [{"t": t, "i": i} for t, i in jumps]}
    with open(os.path.join(ROOT, "tools", "landing.template.html"), encoding="utf-8") as f:
        page = f.read()
    blob = json.dumps(data, separators=(",", ":")).replace("</", "<\\/")
    page = page.replace("/*__DATA__*/null", blob)
    for name, value in (("REPO", args.repo), ("EMAIL", args.email), ("SITE", site)):
        page = optional(page, name, value)
    with open(os.path.join(docs, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)

    # Ten seconds is enough to hear the difference, and cheap on a 2G connection.
    for src, dst in (("example_01_baseline_morning_feed.wav", "healthy_morning.wav"),
                     ("example_04_established_outbreak.wav", "outbreak_morning.wav")):
        x, sr = read_wav(os.path.join(ROOT, "examples", src))
        write_wav(os.path.join(docs, "audio", dst), x[20 * sr:30 * sr], sr)

    open(os.path.join(docs, ".nojekyll"), "w").close()
    for tool in ("build_architecture.py", "build_demo_page.py"):
        subprocess.run([sys.executable, os.path.join(ROOT, "tools", tool)], check=True)

    crash = at[(9, 3)]
    print("crash: with water", on[crash]["l"], "| sound only", off[crash]["l"])
    print("messages sent: with water", sum(bool(r["m"]) for r in on),
          "| sound only", sum(bool(r["m"]) for r in off))
    for name, value in (("--repo", args.repo), ("--email", args.email), ("--site", site)):
        if not value:
            print("note: %s not given, so its links are left out" % name)


if __name__ == "__main__":
    main()
