"""
Synthetic pond soundscapes for testing the pipeline without a pond.

READ THIS BEFORE QUOTING ANY NUMBER PRODUCED BY THIS MODULE.

Nothing here is a recording. These are signals built from a hand-written
model of what an earthen catfish pond is expected to sound like: an aerator
tone with harmonics, broadband water and wind noise, bursts of body movement,
feeding clicks whose rate follows a diurnal pattern, and insects after dark.
The model was written to exercise the code, not validated against field data,
because no field data exists yet.

What the simulation can honestly show: that the pipeline runs end to end, that
the baseline separates a diurnal pattern from a genuine excursion, and that
the water-quality logic suppresses the alert it is supposed to suppress.

What it cannot show: that real diseased ponds sound like this, what the real
false-alarm rate would be, or how much warning the system would really give.
Those are empirical questions and the pilot exists to answer them. Any lead
time reported from this script is a property of the scenario it was handed,
not a finding.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .water import WaterReading

SR = 8000           # Hz. Cheap piezo hydrophones have little useful output above 4 kHz.
CLIP_SECONDS = 60
BIN_HOURS = (3, 9, 15, 21)


@dataclass
class ScenarioDay:
    day: int
    activity: dict[int, float]        # hour -> behavioural activity, 0..1
    water: dict[int, WaterReading]
    note: str = ""


def pond_clip(
    activity: float,
    hour: int,
    rng: np.random.Generator,
    seconds: int = CLIP_SECONDS,
    sr: int = SR,
) -> np.ndarray:
    """Synthesise one pond recording at a given behavioural activity level."""
    n = seconds * sr
    t = np.arange(n) / sr
    x = np.zeros(n)

    # --- Aerator: tonal fundamental plus harmonics, running by day only.
    aerator_on = 6 <= hour < 20
    if aerator_on:
        f0 = 118.0 + rng.normal(0, 1.5)
        for k, amp in enumerate([0.055, 0.022, 0.011, 0.005], start=1):
            drift = 1.0 + 0.002 * np.sin(2 * np.pi * 0.05 * t + rng.uniform(0, 6))
            x += amp * np.sin(2 * np.pi * f0 * k * t * drift)

    # --- Broadband water and wind, pink-ish.
    white = rng.normal(0, 1.0, n)
    b = np.array([0.049922, -0.095993, 0.050612, -0.004408])
    a = np.array([1.0, -2.494956, 2.017265, -0.522189])
    from scipy import signal as _sig
    pink = _sig.lfilter(b, a, white)
    pink /= (np.std(pink) + 1e-12)
    x += 0.030 * pink

    # --- Fish body movement: short low-frequency bursts, rate scales with activity.
    n_bursts = rng.poisson(max(0.0, 42.0 * activity * seconds / 60.0))
    for _ in range(n_bursts):
        start = rng.integers(0, max(1, n - sr // 2))
        dur = int(rng.uniform(0.08, 0.30) * sr)
        env = np.hanning(dur)
        fc = rng.uniform(320, 1100)
        burst = env * np.sin(2 * np.pi * fc * np.arange(dur) / sr + rng.uniform(0, 6))
        burst += 0.6 * env * rng.normal(0, 1, dur)
        x[start:start + dur] += 0.045 * rng.uniform(0.5, 1.5) * burst

    # --- Feeding clicks: sharp transients, strongly tied to feed times.
    feeding = 1.0 if hour in (9, 15) else 0.15
    n_clicks = rng.poisson(max(0.0, 150.0 * activity * feeding * seconds / 60.0))
    for _ in range(n_clicks):
        start = rng.integers(0, max(1, n - sr // 20))
        dur = int(rng.uniform(0.004, 0.015) * sr)
        env = np.exp(-np.linspace(0, 6, dur))
        fc = rng.uniform(1400, 3200)
        click = env * np.sin(2 * np.pi * fc * np.arange(dur) / sr)
        x[start:start + dur] += 0.085 * rng.uniform(0.4, 1.4) * click

    # --- Night insects: narrowband, independent of fish condition. Present to
    # confirm the baseline does not read a nightly chorus as an anomaly.
    if hour in (21, 3):
        chirp_f = rng.uniform(2600, 3400)
        amp = 0.012 * (0.6 + 0.4 * np.sin(2 * np.pi * 0.7 * t))
        x += amp * np.sin(2 * np.pi * chirp_f * t)

    return x.astype(np.float32)


def default_scenario(rng: np.random.Generator, days: int = 21) -> list[ScenarioDay]:
    """A 21-day scenario containing one water event and one slow decline.

    Day 9, hour 3: dissolved oxygen crash before dawn. The pond goes quiet.
    The correct behaviour is a water alert telling the farmer to aerate, NOT a
    disease alert sending them to collect samples.

    Days 13-18: feeding response falls away gradually while every water
    parameter stays in range. This is the shape a developing infection is
    expected to take. Day 18 is set as the day a farmer would notice unaided.
    """
    scenario: list[ScenarioDay] = []

    for d in range(days):
        activity: dict[int, float] = {}
        water: dict[int, WaterReading] = {}
        note = ""

        for h in BIN_HOURS:
            base = {3: 0.45, 9: 0.92, 15: 0.85, 21: 0.55}[h]
            a = base * rng.uniform(0.92, 1.08)

            do = {3: 4.2, 9: 6.1, 15: 7.4, 21: 5.3}[h] + rng.normal(0, 0.3)
            temp = {3: 25.5, 9: 27.0, 15: 30.5, 21: 28.0}[h] + rng.normal(0, 0.5)
            ph = {3: 7.1, 9: 7.4, 15: 8.1, 21: 7.6}[h] + rng.normal(0, 0.1)
            tan = 0.45 + rng.normal(0, 0.08)

            # Water event
            if d == 9 and h == 3:
                a *= 0.30
                do = 1.2
                note = "simulated dissolved-oxygen crash"

            # Slow biological decline, water untouched
            if 13 <= d <= 18:
                decline = 1.0 - 0.13 * (d - 12)
                a *= max(0.35, decline)
                if d == 18:
                    note = "simulated day a farmer would notice unaided"
                elif not note:
                    note = "simulated feeding decline, water normal"

            if d > 18:
                a *= 0.40
                note = "simulated established outbreak"

            activity[h] = float(np.clip(a, 0.05, 1.3))
            water[h] = WaterReading(
                do_mg_l=float(do), temp_c=float(temp),
                ph=float(ph), tan_mg_l=float(max(0.05, tan)),
            )

        scenario.append(ScenarioDay(day=d, activity=activity, water=water, note=note))

    return scenario
