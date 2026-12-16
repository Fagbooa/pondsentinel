"""
Application service: a recording and a water reading in, a stored decision out.

The command line and the dashboard both go through this module, so there is
one set of rules about what is accepted. The engine is restored from the
database before every recording and saved after it, which means a node that
loses power overnight resumes with the baseline it had.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import wave
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import numpy as np
from scipy import signal

from . import __version__
from . import alert as alert_mod
from .baseline import MIN_OBSERVATIONS
from .features import read_wav
from .pipeline import ALERT_SIGMA, LEARN_DAYS, PondMonitor
from .simulate import BIN_HOURS, default_scenario, pond_clip
from .sms import DryRunGateway, SmsGateway, normalise_phone
from .store import Store
from .water import PLAUSIBLE, THRESHOLDS, WaterReading

# All recordings are analysed at this rate. Several features depend on the
# sampling rate, so a pond first recorded on a node and later on a phone would
# otherwise look abnormal purely because the equipment changed.
ANALYSIS_SR = 8000
MIN_SECONDS = 10
MAX_SECONDS = 15 * 60
STALE_AFTER = timedelta(hours=24)

# Times are the pond's wall clock. Nigeria is UTC+1 all year.
POND_TZ = timezone(timedelta(hours=1))

LANGUAGES = {"en": "English", "pcm": "Nigerian Pidgin", "yo": "Yoruba"}
SPECIES = tuple(THRESHOLDS)

WATER_NAMES = {
    "do_mg_l": "Dissolved oxygen",
    "temp_c": "Temperature",
    "ph": "pH",
    "tan_mg_l": "Total ammonia",
}
DAY_PARTS = ("night", "morning", "afternoon", "evening")   # the engine's four bins


class ServiceError(Exception):
    """Something the person can fix. The message is shown to them as is."""


def is_held(obs: dict) -> bool:
    """One unusual recording, not yet an alert: the engine waits for a second."""
    return bool(obs["level"] == alert_mod.GREEN and obs["ready"]
                and not obs["learning"] and obs["score"] >= ALERT_SIGMA)


class UnknownPond(ServiceError):
    pass


class BadRecording(ServiceError):
    pass


class DuplicateRecording(ServiceError):
    pass


class OutOfOrder(ServiceError):
    pass


@dataclass
class IngestResult:
    observation_id: int
    level: str
    learning: bool
    score: float
    notified: bool
    warnings: list[str] = field(default_factory=list)


@dataclass
class ReplyResult:
    pond_id: str
    alert_id: int | None
    answer: str | None       # "yes", "no", or None when a person must read it


def pond_now() -> datetime:
    return datetime.now(POND_TZ).replace(tzinfo=None, microsecond=0)


def parse_timestamp(value: str | datetime) -> datetime:
    """Parse an ISO time as pond-local wall-clock time."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.strip())
        except ValueError:
            raise ServiceError(
                f"{value!r} is not a date and time. Use 2026-12-16T09:00."
            ) from None
    if value.tzinfo is not None:
        value = value.astimezone(POND_TZ).replace(tzinfo=None)
    return value.replace(microsecond=0)


def check_water(reading: WaterReading) -> None:
    """Refuse impossible values from a person, who can correct them.

    The engine treats the same values as not measured, which is right for a
    failing probe but would silently hide a typing error.
    """
    for name, label in WATER_NAMES.items():
        value = getattr(reading, name)
        if value is not None and reading.measured(name) is None:
            low, high = PLAUSIBLE[name]
            raise ServiceError(
                f"{label} of {value:g} is outside the possible range "
                f"{low:g} to {high:g}. Leave it blank if it was not measured."
            )


_YES = {"1", "yes", "beeni"}
_NO = {"2", "no", "beeko"}


def parse_reply(text: str) -> str | None:
    """Read a reply only when it is unambiguous.

    "2 fish dead" must not become "no dead fish", so anything beyond a bare
    answer is kept word for word and left for a person to interpret.
    """
    word = text.strip().strip(".!,'\"").lower()
    if word in _YES:
        return "yes"
    if word in _NO:
        return "no"
    return None


def load_recording(path: str) -> tuple[np.ndarray, float, str, list[str]]:
    """Read, check and resample a WAV. Returns audio, seconds, sha256, warnings."""
    try:
        with wave.open(path, "rb") as w:
            rate, width, frames = w.getframerate(), w.getsampwidth(), w.getnframes()
    except FileNotFoundError:
        raise BadRecording(f"No file at {path}.") from None
    except (wave.Error, EOFError, OSError) as e:
        raise BadRecording(
            f"This is not a readable WAV file ({e or 'the file is cut short'}). "
            "Record uncompressed WAV; voice-memo formats discard the detail this needs."
        ) from None

    if width != 2:
        raise BadRecording(f"This WAV is {width * 8}-bit. Record or export it as 16-bit.")
    if rate < ANALYSIS_SR:
        raise BadRecording(f"Sampled at {rate} Hz. At least {ANALYSIS_SR} Hz is needed.")
    seconds = frames / rate
    if seconds < MIN_SECONDS:
        raise BadRecording(f"Only {seconds:.1f} seconds long. Record at least {MIN_SECONDS}.")
    if seconds > MAX_SECONDS:
        raise BadRecording(f"{seconds / 60:.0f} minutes long. The limit is {MAX_SECONDS // 60}.")

    try:
        audio, sr = read_wav(path)
    except (ValueError, wave.Error, EOFError) as e:
        raise BadRecording(f"The file is damaged or cut short ({e}).") from None
    # A header can promise more audio than the file holds, for example when
    # the recorder lost power. Trust the samples, not the header.
    seconds = len(audio) / sr
    if seconds < MIN_SECONDS:
        raise BadRecording(f"The file is cut short: only {seconds:.1f} seconds of audio in it.")

    # A dead hydrophone sounds exactly like a very quiet pond. Refuse it here
    # so a broken cable never becomes a disease alert.
    if float(np.max(np.abs(audio))) < 4 / 32768:
        raise BadRecording("The recording is silent. Check the hydrophone and its cable.")

    warnings = []
    clipped = float((np.abs(audio) >= 0.999).mean())
    if clipped > 0.001:
        warnings.append(
            f"{clipped:.1%} of the recording is clipped. Lower the recording level."
        )
    if sr != ANALYSIS_SR:
        g = math.gcd(sr, ANALYSIS_SR)
        audio = signal.resample_poly(audio, ANALYSIS_SR // g, sr // g)

    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return audio, seconds, digest.hexdigest(), warnings


class Service:
    def __init__(self, store: Store, gateway: SmsGateway | None = None):
        self.store = store
        self.gateway = gateway or DryRunGateway()

    # --- ponds

    def add_pond(
        self,
        pond_id: str,
        species: str = "catfish",
        language: str = "en",
        phone: str | None = None,
        start_date: date | str | None = None,
        simulated: bool = False,
        learn_days: int = LEARN_DAYS,
    ) -> dict:
        pond_id = pond_id.strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,19}", pond_id):
            raise ServiceError(
                "A pond name is 1 to 20 letters, digits, hyphens or underscores, "
                "for example OY-01."
            )
        if species not in SPECIES:
            raise ServiceError(f"Species must be one of: {', '.join(SPECIES)}.")
        if language not in LANGUAGES:
            raise ServiceError(f"Language must be one of: {', '.join(LANGUAGES)}.")
        if phone and phone.strip():
            try:
                phone = normalise_phone(phone)
            except ValueError as e:
                raise ServiceError(str(e)) from None
        else:
            phone = None
        if not start_date:
            start_date = pond_now().date()
        elif isinstance(start_date, str):
            try:
                start_date = date.fromisoformat(start_date.strip())
            except ValueError:
                raise ServiceError(f"{start_date!r} is not a date. Use 2026-12-16.") from None

        with self.store.transaction():
            if self.store.pond(pond_id):
                raise ServiceError(f"Pond {pond_id} already exists.")
            self.store.insert(
                "ponds", id=pond_id, species=species, language=language, phone=phone,
                start_date=start_date.isoformat(), learn_days=learn_days,
                simulated=int(simulated), created_at=pond_now().isoformat(),
            )
        return self.pond(pond_id)

    def pond(self, pond_id: str) -> dict:
        row = self.store.pond(pond_id)
        if row is None:
            raise UnknownPond(f"There is no pond called {pond_id}.")
        return row

    def pond_status(self, pond_id: str) -> dict:
        """The state shown for a pond. Missing data is never shown as normal."""
        pond = self.pond(pond_id)
        latest = self.store.latest_observation(pond_id)
        if latest is None:
            state, label = "none", "No recordings yet"
        elif pond_now() - datetime.fromisoformat(latest["recorded_at"]) > STALE_AFTER:
            state, label = "stale", "No recording in the last 24 hours"
        elif latest["level"] == alert_mod.GREEN and (latest["learning"] or not latest["ready"]):
            state, label = "learning", "Learning what is normal"
        elif is_held(latest):
            state, label = "held", "One unusual recording, waiting for a second"
        elif latest["level"] == alert_mod.GREEN and latest["water_status"] == "unknown":
            state, label = "unknown", "Sounds normal, oxygen not measured"
        else:
            state, label = latest["level"], latest["label"]
        return {"pond": pond, "latest": latest, "state": state, "label": label}

    def learning_progress(self, pond_id: str) -> list[tuple[str, int, int]]:
        """(part of day, recordings learned from, recordings needed)."""
        state = self.store.load_state(pond_id)
        history = state["baseline"]["history"] if state else {}
        return [(name, min(len(history.get(str(i), [])), MIN_OBSERVATIONS), MIN_OBSERVATIONS)
                for i, name in enumerate(DAY_PARTS)]

    # --- recordings

    def ingest(
        self,
        pond_id: str,
        wav_path: str,
        recorded_at: str | datetime,
        water: WaterReading,
        stored_path: str | None = "",
    ) -> IngestResult:
        """Score one WAV file.

        stored_path is what the database remembers: by default the path given,
        or None when the file will not be kept.
        """
        self.pond(pond_id)
        check_water(water)
        when = parse_timestamp(recorded_at)
        audio, seconds, sha, warnings = load_recording(wav_path)
        path = os.path.abspath(wav_path) if stored_path == "" else stored_path
        result = self.ingest_audio(
            pond_id, audio, ANALYSIS_SR, when, water,
            seconds=seconds, sha256=sha, audio_path=path,
        )
        result.warnings.extend(warnings)
        return result

    def ingest_audio(
        self,
        pond_id: str,
        audio: np.ndarray,
        sr: int,
        recorded_at: datetime,
        water: WaterReading,
        source: str = "recording",
        seconds: float | None = None,
        sha256: str | None = None,
        audio_path: str | None = None,
    ) -> IngestResult:
        check_water(water)
        when = parse_timestamp(recorded_at)
        stamp = when.isoformat()
        now = pond_now()
        if when > now + timedelta(hours=1):
            raise ServiceError(f"{stamp} is in the future. Check the date and time.")

        with self.store.transaction():
            pond = self.pond(pond_id)
            if source == "simulated" and not pond["simulated"]:
                raise ServiceError(f"{pond_id} is a real pond; simulated audio is refused.")
            day = (when.date() - date.fromisoformat(pond["start_date"])).days
            if day < 0:
                raise ServiceError(
                    f"{stamp} is before monitoring of {pond_id} began on {pond['start_date']}."
                )
            if sha256 and self.store.one(
                "SELECT 1 FROM observations WHERE pond_id = ? AND audio_sha256 = ?",
                pond_id, sha256,
            ):
                raise DuplicateRecording("This recording has already been added to this pond.")
            latest = self.store.latest_observation(pond_id)
            if latest and stamp == latest["recorded_at"]:
                raise DuplicateRecording(f"{pond_id} already has a recording for {stamp}.")
            if latest and stamp < latest["recorded_at"]:
                raise OutOfOrder(
                    f"{pond_id} already has a later recording, from {latest['recorded_at']}. "
                    "The baseline is built in time order, so add recordings oldest first."
                )

            state = self.store.load_state(pond_id)
            if state is None:
                monitor = PondMonitor(
                    pond_id, species=pond["species"], learn_days=pond["learn_days"])
            else:
                monitor = PondMonitor.from_state(state)
            obs = monitor.submit(audio, sr, day, when.hour, water)

            level = obs.alert.level
            learning = day < pond["learn_days"]
            notified = bool(obs.notify)
            obs_id = self.store.insert(
                "observations", pond_id=pond_id, recorded_at=stamp, day=day, hour=when.hour,
                source=source, audio_path=audio_path, audio_sha256=sha256,
                duration_s=round(seconds if seconds is not None else len(audio) / sr, 2),
                do_mg_l=water.do_mg_l, temp_c=water.temp_c, ph=water.ph,
                tan_mg_l=water.tan_mg_l, nh3_mg_l=obs.water_verdict.nh3_mg_l,
                water_status=obs.water_verdict.status, score=float(obs.deviation.score),
                ready=int(obs.deviation.ready), learning=int(learning), level=level,
                label=obs.alert.label,
                driver=obs.alert.driver, reasons=json.dumps(obs.alert.reasons),
                action=obs.alert.action, features=json.dumps(obs.features.to_dict()),
                created_at=now.isoformat(),
            )
            if level != alert_mod.GREEN:
                text = {lang: monitor.render_message(obs, lang) for lang in LANGUAGES}
                alert_id = self.store.insert(
                    "alerts", observation_id=obs_id, pond_id=pond_id, level=level,
                    label=obs.alert.label,
                    question=obs.alert.question, notified=int(notified),
                    sms_en=text["en"], sms_pcm=text["pcm"], sms_yo=text["yo"],
                    created_at=now.isoformat(),
                )
                if notified:
                    body = text[pond["language"]]
                    self.store.insert(
                        "messages", alert_id=alert_id, pond_id=pond_id, phone=pond["phone"],
                        language=pond["language"], body=body,
                        segments=alert_mod.sms_segments(body),
                        status="queued" if pond["phone"] else "no_phone",
                        detail=None if pond["phone"] else "no phone number for this pond",
                        created_at=now.isoformat(), updated_at=now.isoformat(),
                    )
            self.store.save_state(pond_id, monitor.to_state(), __version__, now.isoformat())

        self.flush_outbox()
        warnings = []
        if water.do_mg_l is None:
            warnings.append(
                "Oxygen was not measured, so this recording was checked but not used to learn "
                "this pond's normal. A pond with no oxygen readings never finishes learning."
            )
        return IngestResult(
            observation_id=obs_id, level=level,
            learning=learning or not obs.deviation.ready,
            score=float(obs.deviation.score), notified=notified, warnings=warnings,
        )

    # --- messages

    def flush_outbox(self) -> int:
        """Hand queued messages to the gateway. Returns how many were handled.

        Each is marked "sending" before the gateway is called, so two processes
        cannot both send it and a crash part-way never sends it twice.
        """
        handled = 0
        for m in self.store.all("SELECT * FROM messages WHERE status = 'queued' ORDER BY id"):
            claimed = self.store.db.execute(
                "UPDATE messages SET status = 'sending' WHERE id = ? AND status = 'queued'",
                (m["id"],),
            ).rowcount
            if not claimed:
                continue
            try:
                sent = self.gateway.send(m["phone"], m["body"])
                status, detail = sent.status, sent.detail
            except Exception as e:   # a provider may raise anything; keep the message
                status, detail = "failed", f"{type(e).__name__}: {e}"
            self.store.db.execute(
                "UPDATE messages SET status = ?, detail = ?, updated_at = ? WHERE id = ?",
                (status, detail, pond_now().isoformat(), m["id"]),
            )
            handled += 1
        return handled

    def record_reply(
        self, text: str, pond_id: str | None = None, phone: str | None = None
    ) -> ReplyResult:
        """Store a farmer's reply against the alert it answers.

        A farmer with several ponds replies from one phone, so by phone the
        reply belongs to the last message that phone was sent.
        """
        text = text.strip()
        if not text:
            raise ServiceError("The reply is empty.")
        if len(text) > 1000:
            raise ServiceError("The reply is too long.")
        if (pond_id is None) == (phone is None):
            raise ServiceError("Give either the pond or the phone number.")

        with self.store.transaction():
            if pond_id is not None:
                self.pond(pond_id)
                alert = self.store.latest_notified_alert(pond_id)
                alert_id = alert["id"] if alert else None
            else:
                try:
                    phone = normalise_phone(phone)
                except ValueError as e:
                    raise ServiceError(str(e)) from None
                message = self.store.latest_message_to(phone)
                if message:
                    pond_id, alert_id = message["pond_id"], message["alert_id"]
                else:
                    owned = self.store.one("SELECT id FROM ponds WHERE phone = ?", phone)
                    if owned is None:
                        raise ServiceError("No pond is registered to that phone number.")
                    pond_id, alert_id = owned["id"], None
            answer = parse_reply(text) if alert_id is not None else None
            self.store.insert(
                "replies", pond_id=pond_id, alert_id=alert_id, body=text,
                answer=answer, received_at=pond_now().isoformat(),
            )
        return ReplyResult(pond_id=pond_id, alert_id=alert_id, answer=answer)


DEMO_POND = "OY-01"
DEMO_SEED = 20261217


def load_demo(service: Service, seed: int = DEMO_SEED, progress=None) -> dict:
    """Run the simulated 21-day season through the real service, ending yesterday."""
    rng = np.random.default_rng(seed)
    scenario = default_scenario(rng)
    start = pond_now().date() - timedelta(days=len(scenario))
    # An all-zero number: plainly not a person's.
    service.add_pond(DEMO_POND, language="pcm", phone="+2340000000000",
                     start_date=start, simulated=True)
    for sd in scenario:
        for hour in BIN_HOURS:
            clip = pond_clip(sd.activity[hour], hour, rng, sr=ANALYSIS_SR)
            when = datetime.combine(start + timedelta(days=sd.day), datetime.min.time())
            service.ingest_audio(
                DEMO_POND, clip, ANALYSIS_SR, when.replace(hour=hour),
                sd.water[hour], source="simulated",
            )
        if progress:
            progress(sd.day + 1, len(scenario))
    return service.pond_status(DEMO_POND)
