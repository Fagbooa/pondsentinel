"""
Tests for what happens when the field does not behave like the simulation:
probes fail, power is cut, one lorry drives past.

Most of these script the deviation score directly instead of synthesising
audio. What is under test is the decision, not the signal processing.

Run with:  python -m pytest tests/ -v    (or: python tests/test_safety.py)
"""

from __future__ import annotations

import contextlib
import importlib
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pondsentinel import alert as alert_mod
from pondsentinel import features, pipeline
from pondsentinel.features import extract
from pondsentinel.baseline import Deviation
from pondsentinel.pipeline import PondMonitor
from pondsentinel.simulate import SR, BIN_HOURS, default_scenario, pond_clip
from pondsentinel.water import WaterReading, assess

GOOD = dict(do_mg_l=6.0, temp_c=27.0, ph=7.4, tan_mg_l=0.4)
BIO = (alert_mod.AMBER_BIO, alert_mod.RED_BIO)
NAN = float("nan")


def water(**changes) -> WaterReading:
    return WaterReading(**{**GOOD, **changes})


@contextlib.contextmanager
def scripted():
    """Yields submit(monitor, day, hour, score, reading) with the score fixed."""
    fv = features.FeatureVector(*([1.0] * len(features.FEATURE_NAMES)))
    real = pipeline.extract, pipeline.baseline_mod.score
    current = {}
    pipeline.extract = lambda x, sr: fv
    pipeline.baseline_mod.score = lambda b, f, h: Deviation(
        score=current["score"], per_feature={}, ready=True, drivers=[("activity_duty", -3.0)])

    def submit(m, day, hour, score=0.5, reading=None):
        current["score"] = score
        return m.submit(None, SR, day, hour, reading or water())
    try:
        yield submit
    finally:
        pipeline.extract, pipeline.baseline_mod.score = real


# --- 1. Learning period ----------------------------------------------------

def test_water_alarm_fires_while_still_learning():
    """A pond can suffocate in its first week."""
    with scripted() as submit:
        o = submit(PondMonitor("T"), 2, 3, reading=water(do_mg_l=0.9))
        assert o.alert.level == alert_mod.AMBER_WATER and o.notify
        assert "Start aerator" in PondMonitor.render_message(o, "en")


def test_acoustics_stay_muted_while_learning():
    with scripted() as submit:
        m = PondMonitor("T")
        for hour in BIN_HOURS:
            assert submit(m, 7, hour, score=9.0).alert.level == alert_mod.GREEN


# --- 2. Missing and broken probes ------------------------------------------

def test_missing_oxygen_is_never_reported_as_fine():
    for bad in (None, NAN, float("inf"), -5.0, 400.0):
        v = assess(water(do_mg_l=bad))
        assert v.status == "unknown", (bad, v)
        assert "oxygen" in v.missing


def test_unknown_oxygen_asks_for_a_water_check_not_a_diagnosis():
    for bad in (None, NAN, -5.0):
        with scripted() as submit:
            m = PondMonitor("T")
            for day in range(10, 15):           # long enough for red, were it allowed
                o = submit(m, day, 9, score=4.0, reading=water(do_mg_l=bad))
                assert o.alert.level == "check_water", (bad, o.alert.level)
                text = PondMonitor.render_message(o, "en")
                assert "fine" not in text and "no oxygen reading" in text, text


def test_a_real_alarm_survives_other_probes_being_dead():
    assert assess(WaterReading(1.0, None, NAN, None)).status == "alarm"
    assert assess(WaterReading(None, 31.0, 9.4, 3.0)).status == "alarm"   # ammonia


def test_slightly_negative_oxygen_is_an_emergency_not_a_broken_probe():
    """Calibration offset in water with no oxygen at all."""
    assert assess(water(do_mg_l=-0.1)).status == "alarm"


def test_unmeasured_ammonia_is_disclosed_to_the_farmer():
    with scripted() as submit:
        m = PondMonitor("T")
        submit(m, 10, 9, 4.0, water(tan_mg_l=None))
        o = submit(m, 10, 15, 4.0, water(tan_mg_l=None))
        assert o.alert.level == alert_mod.AMBER_BIO
        text = PondMonitor.render_message(o, "en")
        assert "ammonia not checked" in text and "tests are fine" not in text


def test_unknown_water_never_joins_the_baseline():
    with scripted() as submit:
        m = PondMonitor("T")
        submit(m, 1, 9, reading=water(do_mg_l=None))
        assert not m.baseline.history
        submit(m, 1, 9)
        assert m.baseline.history


def test_rows_stay_valid_json_with_dead_probes():
    with scripted() as submit:
        o = submit(PondMonitor("T"), 10, 9, 4.0, WaterReading(NAN, NAN, NAN, NAN))
        json.dumps(o.to_row(), allow_nan=False)


# --- 3. Persistence --------------------------------------------------------

def test_one_odd_recording_is_not_a_disease_alert():
    with scripted() as submit:
        m = PondMonitor("T")
        assert submit(m, 10, 9, 8.0).alert.level == alert_mod.GREEN
        assert submit(m, 10, 15, 0.5).alert.level == alert_mod.GREEN
        assert submit(m, 12, 9, 8.0).alert.level == alert_mod.GREEN   # two days on


def test_second_flag_within_a_day_alerts_even_after_a_quiet_night():
    with scripted() as submit:
        m = PondMonitor("T")
        submit(m, 10, 9, 4.0)
        submit(m, 11, 3, 0.5)
        assert submit(m, 11, 9, 4.0).alert.level == alert_mod.AMBER_BIO


def test_a_flag_explained_by_water_is_not_evidence_of_disease():
    """One suffocating night must not count as the first of two strikes, nor
    as a day towards 'this has lasted 3 days and the water is fine'."""
    with scripted() as submit:
        m = PondMonitor("T")
        submit(m, 10, 3, 4.0, water(do_mg_l=1.0))
        assert submit(m, 10, 9, 4.0).alert.level == alert_mod.GREEN
        submit(m, 11, 9, 4.0)
        o = submit(m, 11, 15, 4.0)
        assert o.alert.level == alert_mod.AMBER_BIO and o.sustained_days == 2


def test_water_alarm_does_not_wait_for_a_second_recording():
    with scripted() as submit:
        o = submit(PondMonitor("T"), 10, 3, 0.5, water(do_mg_l=1.0))
        assert o.alert.level == alert_mod.AMBER_WATER and o.alert.urgent and o.notify


# --- 4. Severity of wording ------------------------------------------------

def test_a_mild_water_reading_does_not_shout():
    with scripted() as submit:
        o = submit(PondMonitor("T"), 10, 9, reading=water(do_mg_l=2.6))
        text = PondMonitor.render_message(o, "en")
        assert "Start aerator or change water now" not in text, text
        assert "keep an eye" in text
        assert not o.alert.urgent
        assert o.alert.question and "gulping" in text and "gulping" in o.alert.question


def test_every_message_asks_and_stays_within_three_segments():
    """Longest realistic fill: two reasons, ammonia unchecked, long pond id."""
    reasons = ["un-ionised ammonia critical at 0.312 mg/L", "water temperature high at 34.5 C"]
    ask = {"en": "Reply 1", "pcm": "Reply 1", "yo": "Da pada 1"}
    for key in alert_mod.MESSAGES:
        watch = key == alert_mod.WATER_WATCH
        a = alert_mod.Alert(
            pond_id="OYO-IBD-014", day=1, hour=1,
            level=alert_mod.AMBER_WATER if watch else key, score=3.0,
            reasons=reasons, driver=None, action="", question="?",
            urgent=not watch, unmeasured=["ammonia"])
        assert a.message_key == key
        for lang, words in ask.items():
            text = alert_mod.render(a, lang, days=12)
            assert words in text, (key, lang)
            assert alert_mod.sms_segments(text) <= 3, (key, lang, len(text))


# --- 5. Alert fatigue ------------------------------------------------------

def test_ongoing_illness_is_one_text_a_day_but_escalation_goes_at_once():
    with scripted() as submit:
        m = PondMonitor("T")
        seen = [(o.alert.level, o.notify) for d in range(10, 14) for h in BIN_HOURS
                for o in [submit(m, d, h, 4.0)]]
        texts = [lvl for lvl, n in seen if n]
        # First at 09:00 on day 10, again a day later, red the moment it is red.
        assert texts == ["amber_bio", "amber_bio", "red_bio", "red_bio"], seen
        assert seen[8] == ("red_bio", True)


def test_suffocation_repeats_sooner_than_illness():
    with scripted() as submit:
        m, bad = PondMonitor("T"), water(do_mg_l=1.0)
        assert [submit(m, 10, h, reading=bad).notify for h in (2, 3, 4)] == [True, False, True]


def test_clock_reset_does_not_silence_the_node():
    with scripted() as submit:
        m, bad = PondMonitor("T"), water(do_mg_l=1.0)
        submit(m, 40, 3, reading=bad)
        assert submit(m, 0, 3, reading=bad).notify


# --- 6. numpy versions -----------------------------------------------------

def test_features_work_without_the_numpy_2_name():
    saved = getattr(np, "trapezoid", None), getattr(np, "trapz", None)
    x = np.random.default_rng(0).normal(0, 0.1, SR * 2)
    want = features.extract(x, SR).as_array()
    try:
        np.trapz = saved[0] or saved[1]
        if saved[0] is not None:
            del np.trapezoid
        got = importlib.reload(features).extract(x, SR).as_array()
    finally:
        if saved[0] is not None:
            np.trapezoid = saved[0]
        if saved[1] is None:
            del np.trapz
        else:
            np.trapz = saved[1]
        importlib.reload(features)
    assert np.allclose(got, want)


# --- 7. Power cuts ---------------------------------------------------------

def test_restart_mid_season_changes_nothing():
    """Real audio, saved through actual JSON text, with the power cut at the
    awkward moments: mid-learning, mid-decline, and after an alert."""
    rng = np.random.default_rng(20261217)
    steps = []
    for sd in default_scenario(rng):
        for hour in BIN_HOURS:
            steps.append((pond_clip(sd.activity[hour], hour, rng), sd.day, hour, sd.water[hour]))

    steady, cut = PondMonitor("T", species="tilapia"), PondMonitor("T", species="tilapia")
    for i, (clip, day, hour, reading) in enumerate(steps):
        if i in (13, 37, 66, 67, 74):
            cut = PondMonitor.from_state(json.loads(json.dumps(cut.to_state(), allow_nan=False)))
        a = steady.submit(clip, SR, day, hour, reading)
        b = cut.submit(clip, SR, day, hour, reading)
        assert a.to_row() == b.to_row(), (day, hour)
        assert steady.render_message(a) == cut.render_message(b)
    assert any(o.alert.level in BIO for o in steady.observations)
    assert steady.to_state() == cut.to_state()


def test_dead_hydrophone_is_refused_not_scored_as_a_dying_pond():
    """Silence scored over 100 sigma and escalated to 'take samples'."""
    for dead in (np.zeros(SR * 10), np.full(SR * 10, 0.2)):   # cut cable, stuck input
        try:
            extract(dead, SR)
        except ValueError as e:
            assert "silent" in str(e)
        else:
            raise AssertionError("a silent recording was scored")


def test_invalid_samples_never_reach_the_baseline():
    """One NaN in the baseline left that time of day unable to alert at all."""
    m = PondMonitor(pond_id="T")
    bad = np.random.default_rng(0).normal(0, 0.05, SR * 10)
    bad[100] = np.nan
    try:
        m.submit(bad, SR, 0, 9, WaterReading(6.0, 27.0, 7.4, 0.4))
    except ValueError:
        pass
    assert m.baseline.history == {}


def test_alert_does_not_claim_a_louder_pond_is_quieter():
    """Level features are scored both ways, so the text must not name a direction."""
    body = alert_mod.MESSAGES[alert_mod.AMBER_BIO]
    assert "quieter" not in body["en"]
    assert "quiet pass" not in body["pcm"]
    assert "dake ju" not in body["yo"]


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print(f"  PASS  {name}")
            except Exception as e:
                failures += 1
                print(f"  FAIL  {name}: {type(e).__name__}: {str(e)[:160]}")
    print(f"\n{'all tests passed' if not failures else f'{failures} failure(s)'}")
    sys.exit(1 if failures else 0)
