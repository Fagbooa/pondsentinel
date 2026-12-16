"""
Tests for the application around the engine: storage, replies and dashboard.

Like test_pipeline.py, each one describes a failure that would cost a farmer
money or trust.
"""

from __future__ import annotations

import http.client
import os
import sys
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pondsentinel import cli
from pondsentinel.features import write_wav
from pondsentinel.pipeline import PondMonitor
from pondsentinel.server import MAX_UPLOAD, make_server
from pondsentinel.service import (
    BadRecording, DuplicateRecording, OutOfOrder, Service, ServiceError,
    parse_reply, pond_now,
)
from pondsentinel.simulate import BIN_HOURS, SR, default_scenario, pond_clip
from pondsentinel.sms import SmsGateway
from pondsentinel.store import Store
from pondsentinel.water import WaterReading

SEED = 20261217
GOOD = WaterReading(do_mg_l=6.0, temp_c=27.0, ph=7.4, tan_mg_l=0.4)
CRASH = WaterReading(do_mg_l=1.0, temp_c=27.0, ph=7.4, tan_mg_l=0.4)


def days_ago(n: int, hour: int = 9) -> datetime:
    return (pond_now() - timedelta(days=n)).replace(hour=hour, minute=0, second=0)


def clip(seed: int = 1, seconds: int = 12, sr: int = SR) -> np.ndarray:
    return pond_clip(0.9, 9, np.random.default_rng(seed), seconds=seconds, sr=sr)


@pytest.fixture
def db(tmp_path):
    return str(tmp_path / "ponds.db")


@pytest.fixture
def service(db):
    with Store(db) as store:
        s = Service(store)
        s.add_pond("OY-02", phone="080 3123 4567", start_date=days_ago(5).date())
        yield s


@pytest.fixture
def wav(tmp_path):
    def make(seed: int = 1, **kw) -> str:
        path = str(tmp_path / f"clip{seed}.wav")
        write_wav(path, clip(seed, **kw), kw.get("sr", SR))
        return path
    return make


def test_restarting_before_every_recording_changes_nothing(db):
    """Power fails daily. A node that decides differently after a restart
    would alert, or stay silent, depending on the electricity supply."""
    rng = np.random.default_rng(SEED)
    scenario = default_scenario(rng)
    clips = [(sd.day, h, pond_clip(sd.activity[h], h, rng, seconds=20), sd.water[h])
             for sd in scenario for h in BIN_HOURS]

    continuous = PondMonitor("OY-01")
    expected = []
    for day, hour, audio, water in clips:
        o = continuous.submit(audio, SR, day, hour, water)
        text = continuous.render_message(o, "yo") if o.notify else None
        expected.append((day, hour, o.alert.level, bool(o.notify), o.deviation.score, text))

    start = days_ago(len(scenario), 0)
    with Store(db) as store:
        Service(store).add_pond("OY-01", language="yo", phone="+2348000000000",
                                start_date=start.date(), simulated=True)
    for day, hour, audio, water in clips:
        with Store(db) as store:      # a fresh process every time
            Service(store).ingest_audio("OY-01", audio, SR,
                                        start + timedelta(days=day, hours=hour), water,
                                        source="simulated")
    with Store(db) as store:
        rows = store.all(
            "SELECT o.day, o.hour, o.level, COALESCE(a.notified, 0) AS notified, o.score, m.body "
            "FROM observations o LEFT JOIN alerts a ON a.observation_id = o.id "
            "LEFT JOIN messages m ON m.alert_id = a.id ORDER BY o.recorded_at")
    actual = [(r["day"], r["hour"], r["level"], bool(r["notified"]), r["score"], r["body"])
              for r in rows]
    assert actual == expected
    assert any(r[3] for r in expected), "the scenario raised nothing, so this proved nothing"


def test_low_oxygen_texts_the_farmer_even_in_the_first_week(service, wav):
    r = service.ingest("OY-02", wav(), days_ago(2), CRASH)
    assert r.level == "amber_water" and r.notified
    m = service.store.latest_message_to("+2348031234567")
    assert m["status"] == "dry_run", "nothing may be sent for real by default"
    assert "OY-02" in m["body"]


def test_reply_is_linked_to_the_alert_it_answers(service, wav):
    service.ingest("OY-02", wav(), days_ago(2), CRASH)
    alert = service.store.latest_notified_alert("OY-02")
    r = service.record_reply(" 1. ", phone="08031234567")
    assert (r.pond_id, r.alert_id, r.answer) == ("OY-02", alert["id"], "yes")
    assert service.record_reply("2", pond_id="OY-02").answer == "no"


def test_reply_by_phone_goes_to_the_pond_last_texted_about(service, wav):
    service.add_pond("OY-03", phone="+2348031234567", start_date=days_ago(5).date())
    service.ingest("OY-03", wav(1), days_ago(3), CRASH)
    service.ingest("OY-02", wav(2), days_ago(2), CRASH)
    assert service.record_reply("1", phone="08031234567").pond_id == "OY-02"


def test_a_sentence_is_never_guessed_into_a_label(service, wav):
    """'2 fish dead' read as '2 = no' would record a dying pond as healthy."""
    assert [parse_reply(t) for t in ("1", "2", "Yes", "beeko", "2 fish dead", "12", "")] == \
        ["yes", "no", "yes", "no", None, None, None]
    service.ingest("OY-02", wav(), days_ago(2), CRASH)
    r = service.record_reply("2 fish dead", pond_id="OY-02")
    assert r.answer is None and r.alert_id is not None
    assert service.store.replies("OY-02")[0]["body"] == "2 fish dead"


def test_reply_before_any_alert_is_kept_but_is_not_a_label(service):
    r = service.record_reply("1", phone="08031234567")
    assert r.alert_id is None and r.answer is None
    with pytest.raises(ServiceError, match="No pond"):
        service.record_reply("1", phone="08099999999")


def test_duplicates_and_late_recordings_are_refused_and_change_nothing(service, wav):
    service.ingest("OY-02", wav(1), days_ago(2), GOOD)
    before = service.store.load_state("OY-02")
    with pytest.raises(DuplicateRecording):
        service.ingest("OY-02", wav(1), days_ago(1), GOOD)        # same audio, new time
    with pytest.raises(DuplicateRecording):
        service.ingest("OY-02", wav(2), days_ago(2), GOOD)        # same time, new audio
    with pytest.raises(OutOfOrder):
        service.ingest("OY-02", wav(3), days_ago(3), GOOD)
    with pytest.raises(ServiceError, match="future"):
        service.ingest("OY-02", wav(4), pond_now() + timedelta(days=1), GOOD)
    with pytest.raises(ServiceError, match="before monitoring"):
        service.ingest("OY-02", wav(5), days_ago(40), GOOD)
    assert service.store.load_state("OY-02") == before
    assert len(service.store.observations("OY-02")) == 1


def test_blank_oxygen_is_unknown_not_normal(service, wav):
    r = service.ingest("OY-02", wav(), days_ago(0, 0), WaterReading())
    row = service.store.latest_observation("OY-02")
    assert row["do_mg_l"] is None and row["nh3_mg_l"] is None
    assert row["water_status"] == "unknown"
    assert any("Oxygen was not measured" in w for w in r.warnings)
    assert service.pond_status("OY-02")["label"] != "Normal"


def test_one_unusual_recording_is_not_shown_as_normal(service):
    """The engine rightly waits for a second one before texting anybody, but
    the dashboard must not say "Normal" about a recording above the alert line."""
    service.store.insert(
        "observations", pond_id="OY-02", recorded_at=days_ago(0, 0).isoformat(), day=9, hour=0,
        source="recording", duration_s=60, water_status="ok", score=4.1, ready=1, learning=0,
        level="green", label="Normal", reasons="[]", action="", features="{}", created_at="")
    assert service.pond_status("OY-02")["state"] == "held"


def test_impossible_readings_are_questioned(service, wav):
    for bad in (WaterReading(do_mg_l=61.0), WaterReading(ph=74.0), WaterReading(temp_c=float("nan"))):
        with pytest.raises(ServiceError, match="possible range"):
            service.ingest("OY-02", wav(), days_ago(1), bad)


def test_bad_recordings_are_refused_with_a_reason(service, tmp_path, wav):
    def refuse(path: str, reason: str) -> None:
        with pytest.raises(BadRecording, match=reason):
            service.ingest("OY-02", path, days_ago(1), GOOD)

    fake = tmp_path / "memo.wav"
    fake.write_bytes(b"ftypM4A not a wav at all")
    refuse(str(fake), "not a readable WAV")
    refuse(str(tmp_path / "missing.wav"), "No file")
    refuse(wav(7, seconds=3), "seconds long")
    # A dead hydrophone must not be mistaken for a quiet, sick pond.
    silent = str(tmp_path / "silent.wav")
    write_wav(silent, np.zeros(SR * 12), SR)
    refuse(silent, "silent")
    whole = open(wav(8, seconds=12), "rb").read()
    cut = tmp_path / "cut.wav"
    cut.write_bytes(whole[: len(whole) // 4])
    refuse(str(cut), "cut short")
    assert service.store.latest_observation("OY-02") is None


def test_a_phone_recording_is_scored_at_the_pond_rate(service, wav):
    """48 kHz from a phone and 8 kHz from a node must be comparable."""
    service.ingest("OY-02", wav(1, sr=48000), days_ago(1), GOOD)
    import json
    f = json.loads(service.store.latest_observation("OY-02")["features"])
    assert f["spectral_centroid"] < 4000


def test_raw_audio_is_not_stored_in_the_database(service, wav, db):
    path = wav()
    service.ingest("OY-02", path, days_ago(1), GOOD)
    audio = open(path, "rb").read()
    assert audio[5000:5064] not in open(db, "rb").read()
    assert service.store.latest_observation("OY-02")["audio_path"] == os.path.abspath(path)


def test_a_failed_send_is_kept_not_lost(db, wav):
    class Broken(SmsGateway):
        def send(self, phone, body):
            raise ConnectionError("no signal")

    with Store(db) as store:
        s = Service(store, Broken())
        s.add_pond("OY-02", phone="08031234567", start_date=days_ago(5).date())
        s.ingest("OY-02", wav(), days_ago(2), CRASH)
        m = store.latest_message_to("+2348031234567")
        assert m["status"] == "failed" and "no signal" in m["detail"]


def test_simulated_audio_cannot_enter_a_real_pond(service):
    with pytest.raises(ServiceError, match="real pond"):
        service.ingest_audio("OY-02", clip(), SR, days_ago(1), GOOD, source="simulated")


def test_command_line_round_trip(tmp_path, wav, capsys):
    db = str(tmp_path / "cli.db")
    assert cli.main(["status", "--db", db]) == 1          # says to run init
    assert cli.main(["init", "--db", db]) == 0
    assert cli.main(["add-pond", "OY-09", "--db", db, "--start", days_ago(3).date().isoformat()]) == 0
    assert cli.main(["ingest", "OY-09", wav(), "--db", db, "--do", "1.0",
                     "--time", days_ago(1).isoformat()]) == 0
    assert cli.main(["reply", "--pond", "OY-09", "1", "--db", db]) == 0
    assert "recorded 'yes'" in capsys.readouterr().out
    assert cli.main(["demo", "--db", db]) == 1, "the demo must never write into real data"


# --- dashboard

@contextmanager
def running(db: str):
    server = make_server(db, 0, quiet=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def request(port: int, method: str, path: str, body: bytes = b"", **headers):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    try:
        c.request(method, path, body or None, {k.replace("_", "-"): v for k, v in headers.items()})
        r = c.getresponse()
        return r.status, dict(r.getheaders()), r.read().decode("utf-8")
    finally:
        c.close()


def multipart(wav_bytes: bytes, **fields: str):
    out = []
    for k, v in fields.items():
        out.append(f'--XBOUND\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    out.append(b'--XBOUND\r\nContent-Disposition: form-data; name="wav"; filename="../../evil.wav"\r\n'
               b"Content-Type: audio/wav\r\n\r\n" + wav_bytes + b"\r\n--XBOUND--\r\n")
    return b"".join(out), "multipart/form-data; boundary=XBOUND"


def test_upload_through_the_dashboard(service, wav, db, tmp_path):
    audio = open(wav(), "rb").read()
    with running(db) as port:
        body, ctype = multipart(audio, time=days_ago(1).strftime("%Y-%m-%dT%H:%M"),
                                do="", temp="27,5", ph="7.4", tan="", keep="on")
        status, headers, _ = request(port, "POST", "/pond/OY-02/recordings", body, Content_Type=ctype,
                                     Origin=f"http://127.0.0.1:{port}")
        assert status == 303 and headers["Location"].startswith("/pond/OY-02")
        status, _, page = request(port, "GET", headers["Location"])
        assert status == 200 and "not measured" in page and "27.5 C" in page

        row = service.store.latest_observation("OY-02")
        assert row["do_mg_l"] is None and row["temp_c"] == 27.5
        kept = row["audio_path"]
        assert os.path.dirname(kept) == str(tmp_path / "ponds-recordings" / "OY-02")
        assert open(kept, "rb").read() == audio, "the kept recording must be byte for byte"

        status, _, page = request(port, "POST", "/pond/OY-02/recordings", body, Content_Type=ctype)
        assert status == 400 and "already been added" in page
        assert os.listdir(os.path.dirname(kept)) == [os.path.basename(kept)], "left a partial file"


def test_dashboard_refuses_other_sites(service, db):
    with running(db) as port:
        form = b"text=1"
        for bad in ({"Origin": "https://evil.example"}, {"Origin": "null"},
                    {"Sec_Fetch_Site": "cross-site"}, {"Host": "evil.example"}):
            status, _, _ = request(port, "POST", "/pond/OY-02/replies", form, **bad)
            assert status == 403, bad
        assert request(port, "GET", "/", Host="evil.example")[0] == 403
        assert service.store.replies("OY-02") == []


def test_dashboard_escapes_what_people_type(service, db):
    attack = "<script>alert(1)</script>"
    service.record_reply(attack, pond_id="OY-02")
    with running(db) as port:
        status, headers, page = request(port, "GET", "/pond/OY-02")
        assert status == 200 and attack not in page and "&lt;script&gt;" in page
        assert "default-src 'none'" in headers["Content-Security-Policy"]
        _, _, page = request(port, "POST", "/ponds", b"pond=%22%3E%3Cb%3E&species=catfish&language=en")
        assert '"><b>' not in page


def test_dashboard_limits_upload_size(service, db):
    with running(db) as port:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        c.putrequest("POST", "/pond/OY-02/replies")
        c.putheader("Content-Length", str(1 << 20))
        c.endheaders()
        c.send(b"x" * (1 << 18))
        c.sock.shutdown(1)
        assert c.getresponse().status == 413
        c.close()
        assert MAX_UPLOAD <= 1 << 27
        assert request(port, "GET", "/pond/NOPE")[0] == 404
        assert request(port, "GET", "/static/../service.py")[0] == 404
