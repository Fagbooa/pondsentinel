"""
Tests for the properties that matter in the field.

These are not coverage tests. Each one encodes a failure that would cost a
farmer money or trust, written down so that a future change cannot
reintroduce it quietly.

Run with:  python -m pytest tests/ -v    (or: python tests/test_pipeline.py)
"""

from __future__ import annotations

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pondsentinel import alert as alert_mod
from pondsentinel.features import extract, read_wav, write_wav
from pondsentinel.pipeline import PondMonitor
from pondsentinel.simulate import SR, BIN_HOURS, default_scenario, pond_clip
from pondsentinel.water import WaterReading, assess, unionised_ammonia


def _run_scenario(seed: int = 20261217):
    rng = np.random.default_rng(seed)
    scenario = default_scenario(rng)
    monitor = PondMonitor(pond_id="TEST-01")
    for sd in scenario:
        for hour in BIN_HOURS:
            clip = pond_clip(sd.activity[hour], hour, rng, sr=SR)
            monitor.submit(clip, SR, sd.day, hour, sd.water[hour])
    return monitor, scenario


def test_unionised_ammonia_rises_with_ph():
    """The toxic fraction must climb with pH. A pond at pH 9 is a different
    place from the same pond at pH 7 with an identical meter reading."""
    low = unionised_ammonia(1.0, 7.0, 28.0)
    high = unionised_ammonia(1.0, 9.0, 28.0)
    assert high > low * 10, (low, high)
    assert 0.0 < low < 1.0 and 0.0 < high < 1.0


def test_oxygen_crash_is_a_water_alert_not_a_disease_alert():
    """The costliest confusion in the whole system. A hypoxic pond needs an
    aerator within the hour; sending that farmer to collect laboratory
    samples instead could lose the stock."""
    verdict = assess(WaterReading(do_mg_l=1.2, temp_c=26.0, ph=7.1, tan_mg_l=0.4))
    assert verdict.is_alarm
    assert verdict.explains_acoustic

    a = alert_mod.decide(
        pond_id="T", day=9, hour=3, deviation_score=3.1, acoustic_flag=True,
        sustained_days=1, water_status=verdict.status,
        water_reasons=verdict.reasons, water_explains=True, driver="activity_duty",
    )
    assert a.level == alert_mod.AMBER_WATER
    assert "not a disease" in alert_mod.render(a, "en").lower()


def test_no_biological_alerts_while_the_pond_is_healthy():
    """False alarms are the failure mode that kills adoption."""
    monitor, _ = _run_scenario()
    bio = [
        o for o in monitor.observations
        if o.alert.level in (alert_mod.AMBER_BIO, alert_mod.RED_BIO) and o.day <= 12
    ]
    assert bio == [], [(o.day, o.hour, round(o.deviation.score, 2)) for o in bio]


def test_decline_is_detected_and_escalates():
    monitor, _ = _run_scenario()
    first = monitor.first_alert((alert_mod.AMBER_BIO, alert_mod.RED_BIO))
    assert first is not None, "the simulated decline was missed entirely"
    assert first.day < 18, f"alert arrived on day {first.day}, too late to be useful"

    reds = [o for o in monitor.observations if o.alert.level == alert_mod.RED_BIO]
    assert reds, "sustained decline never escalated past amber"
    assert reds[0].day > first.day, "escalated to red without a sustained period"


def test_diurnal_pattern_is_not_an_anomaly():
    """Dawn is quieter than the morning feed every single day. If the
    baseline were not binned by hour, that alone would alert daily."""
    monitor, _ = _run_scenario()
    quiet_hours = [o for o in monitor.observations if o.hour == 3 and 8 <= o.day <= 12 and o.day != 9]
    assert quiet_hours
    assert all(o.alert.level == alert_mod.GREEN for o in quiet_hours)


def test_flagged_recordings_do_not_poison_the_baseline():
    """A rolling baseline that absorbs an outbreak will declare a sick pond
    normal within a fortnight."""
    monitor, _ = _run_scenario()
    late = [o for o in monitor.observations if o.day >= 19 and o.hour in (9, 15)]
    assert any(o.alert.level == alert_mod.RED_BIO for o in late), \
        "the system went quiet during an established outbreak"


def test_alerts_always_ask_the_farmer_something():
    """The reply is a training label. An alert that does not ask is a
    broadcast, and this project is not building a broadcast system."""
    for level in (alert_mod.AMBER_WATER, alert_mod.AMBER_BIO, alert_mod.RED_BIO):
        body = alert_mod.MESSAGES[level]["en"]
        assert "Reply 1" in body, level


def test_messages_are_translated_not_half_translated():
    """No English laboratory phrase should survive inside a Yoruba sentence."""
    verdict = assess(WaterReading(do_mg_l=1.2, temp_c=26.0, ph=7.1, tan_mg_l=0.4))
    a = alert_mod.decide(
        pond_id="T", day=9, hour=3, deviation_score=3.1, acoustic_flag=True,
        sustained_days=1, water_status=verdict.status,
        water_reasons=verdict.reasons, water_explains=True, driver=None,
    )
    for lang in ("yo", "pcm"):
        text = alert_mod.render(a, lang)
        assert "dissolved oxygen" not in text, (lang, text)


def test_sms_cost_is_bounded():
    """Three segments an alert, three alerts a week, fifteen ponds is a real
    line in a 25,000 dollar budget."""
    verdict = assess(WaterReading(do_mg_l=1.2, temp_c=26.0, ph=7.1, tan_mg_l=0.4))
    a = alert_mod.decide(
        pond_id="OY-01", day=9, hour=3, deviation_score=3.1, acoustic_flag=True,
        sustained_days=1, water_status=verdict.status,
        water_reasons=verdict.reasons, water_explains=True, driver=None,
    )
    for lang in ("en", "pcm", "yo"):
        text = alert_mod.render(a, lang)
        assert alert_mod.sms_segments(text) <= 3, (lang, len(text))


def test_wav_round_trip(tmp_path=None):
    """The field node writes WAVs with the standard library and reads them
    back with it. A silent dtype error here would corrupt a season of data."""
    import tempfile
    rng = np.random.default_rng(1)
    x = pond_clip(0.8, 9, rng, seconds=3, sr=SR)
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "t.wav")
        write_wav(p, x, SR)
        y, sr = read_wav(p)
    assert sr == SR and len(y) == len(x)
    assert np.max(np.abs(y - x)) < 1e-3

    fv = extract(y, sr)
    assert np.isfinite(fv.as_array()).all()


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"  PASS  {name}")
            except AssertionError as e:
                failures += 1
                print(f"  FAIL  {name}: {e}")
    print(f"\n{'all tests passed' if not failures else f'{failures} failure(s)'}")
    sys.exit(1 if failures else 0)
