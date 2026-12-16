"""
Acoustic feature extraction for pond soundscapes.

PondSentinel does not try to recognise "the sound of a sick fish". No such
signature is established, and claiming one would be dishonest. What it does
is measure a small set of interpretable descriptors of the pond soundscape,
so that a later stage can ask whether today's pond sounds unlike its own
recent self at the same hour.

Every feature below is chosen because a fisheries officer can be told what it
means in one sentence. Black-box embeddings would likely score better on a
benchmark; they would be far harder for a farmer co-operative to audit, and
auditability is a project requirement, not a nice-to-have.

Dependencies: numpy, scipy. Deliberately no deep-learning stack - the field
node must run this on a battery-powered board with no network.
"""

from __future__ import annotations

import wave
from dataclasses import dataclass, asdict

import numpy as np
from scipy import signal

# numpy 2 renamed trapz to trapezoid and later removed the old name. A node
# image and a laptop will not always carry the same numpy, so accept either.
_trapezoid = np.trapezoid if hasattr(np, "trapezoid") else np.trapz

# Analysis bands, in Hz. Chosen for shallow earthen catfish ponds with
# paddle/splash aeration, not for marine net pens.
BANDS = {
    "b_aerator": (50.0, 300.0),     # bulk water movement, aerator, wind on surface
    "b_motion": (300.0, 1200.0),    # body and fin movement, surface breaking
    "b_transient": (1200.0, 3500.0),  # feeding clicks, gulping, sharp knocks
}

SILENCE = 8 / 32768   # peak to peak, a few steps of 16-bit audio

FEATURE_NAMES = [
    "rms_db",
    "b_aerator_db",
    "b_motion_db",
    "b_transient_db",
    "motion_ratio",
    "transient_rate",
    "spectral_centroid",
    "spectral_flatness",
    "activity_duty",
]


@dataclass
class FeatureVector:
    """One analysis window of pond sound, reduced to interpretable numbers."""

    rms_db: float            # overall level, dB re full scale
    b_aerator_db: float      # energy in the aeration / bulk-water band
    b_motion_db: float       # energy in the fish-movement band
    b_transient_db: float    # energy in the click / feeding band
    motion_ratio: float      # motion band as a fraction of total energy
    transient_rate: float    # detected transients per minute
    spectral_centroid: float # brightness, Hz
    spectral_flatness: float # 0 tonal (pump hum) .. 1 broadband (splash, rain)
    activity_duty: float     # fraction of time the pond is above its own floor

    def as_array(self) -> np.ndarray:
        d = asdict(self)
        return np.array([d[k] for k in FEATURE_NAMES], dtype=float)

    def to_dict(self) -> dict:
        return {k: float(v) for k, v in asdict(self).items()}


def read_wav(path: str) -> tuple[np.ndarray, int]:
    """Read a mono or multi-channel PCM WAV into float32 in [-1, 1].

    Uses the standard library so the field node needs no audio packages.
    """
    with wave.open(path, "rb") as w:
        n_channels = w.getnchannels()
        sampwidth = w.getsampwidth()
        sr = w.getframerate()
        raw = w.readframes(w.getnframes())

    if sampwidth != 2:
        raise ValueError(f"expected 16-bit PCM, got {sampwidth * 8}-bit")

    x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if n_channels > 1:
        x = x.reshape(-1, n_channels).mean(axis=1)
    return x, sr


def write_wav(path: str, x: np.ndarray, sr: int) -> None:
    """Write float audio in [-1, 1] as 16-bit PCM."""
    clipped = np.clip(x, -1.0, 1.0)
    pcm = (clipped * 32767.0).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def _band_power(freqs: np.ndarray, psd: np.ndarray, lo: float, hi: float) -> float:
    sel = (freqs >= lo) & (freqs < hi)
    if not sel.any():
        return 1e-12
    return float(_trapezoid(psd[sel], freqs[sel])) + 1e-12


def _to_db(power: float) -> float:
    return float(10.0 * np.log10(max(power, 1e-12)))


def _transient_rate(x: np.ndarray, sr: int) -> float:
    """Count sharp onsets per minute in the click band.

    Short-time energy in a high band, then peaks that rise well above the
    local median. A median baseline is used rather than a mean so that one
    loud boat or bucket drop does not suppress the whole recording.
    """
    sos = signal.butter(4, [1200.0, min(3500.0, 0.45 * sr)], btype="bandpass", fs=sr, output="sos")
    band = signal.sosfilt(sos, x)

    hop = max(1, int(0.010 * sr))          # 10 ms hop
    win = max(hop, int(0.025 * sr))        # 25 ms window
    n = 1 + max(0, (len(band) - win) // hop)
    if n < 10:
        return 0.0

    frames = np.lib.stride_tricks.as_strided(
        band,
        shape=(n, win),
        strides=(band.strides[0] * hop, band.strides[0]),
    )
    energy = np.sqrt((frames.astype(np.float64) ** 2).mean(axis=1) + 1e-20)

    med = np.median(energy)
    mad = np.median(np.abs(energy - med)) + 1e-12
    threshold = med + 6.0 * mad

    peaks, _ = signal.find_peaks(energy, height=threshold, distance=int(0.050 / 0.010))
    duration_min = len(x) / sr / 60.0
    return float(len(peaks) / max(duration_min, 1e-6))


def _activity_duty(x: np.ndarray, sr: int) -> float:
    """Fraction of 100 ms blocks whose level sits above this clip's own floor.

    The floor is the 10th percentile of block levels, so the measure is
    relative to the pond's own quiet periods and survives a hydrophone with
    unknown absolute gain - which is what a self-built sensor will have.
    """
    block = max(1, int(0.100 * sr))
    usable = (len(x) // block) * block
    if usable < block * 5:
        return 0.0
    blocks = x[:usable].reshape(-1, block)
    lvl = np.sqrt((blocks.astype(np.float64) ** 2).mean(axis=1) + 1e-20)
    floor = np.percentile(lvl, 10)
    return float((lvl > floor * 2.0).mean())


def extract(x: np.ndarray, sr: int) -> FeatureVector:
    """Reduce one recording to a FeatureVector."""
    x = np.asarray(x, dtype=np.float64)
    if x.size < sr:  # under one second is not worth scoring
        raise ValueError("recording too short: need at least 1 second")
    if not np.isfinite(x).all():
        raise ValueError("recording contains invalid samples")
    # A dead hydrophone or a cut cable sounds like a perfectly still pond, and
    # would be scored as the worst decline ever heard. No real pond is silent
    # at the resolution of 16-bit audio, so refuse it rather than score it.
    if float(np.ptp(x)) < SILENCE:
        raise ValueError("recording is silent: check the hydrophone and its cable")

    # Remove DC and very low frequency hydrophone cable rumble.
    sos_hp = signal.butter(2, 40.0, btype="highpass", fs=sr, output="sos")
    x = signal.sosfilt(sos_hp, x - x.mean())

    nperseg = int(2 ** np.round(np.log2(0.050 * sr)))  # ~50 ms
    nperseg = int(max(256, min(nperseg, len(x))))
    freqs, psd = signal.welch(x, fs=sr, nperseg=nperseg, noverlap=nperseg // 2)

    powers = {name: _band_power(freqs, psd, lo, hi) for name, (lo, hi) in BANDS.items()}
    total = sum(powers.values()) + 1e-12

    rms = float(np.sqrt((x ** 2).mean() + 1e-20))

    psd_sum = float(psd.sum()) + 1e-12
    centroid = float((freqs * psd).sum() / psd_sum)
    # Geometric over arithmetic mean: 0 for a pure tone, 1 for white noise.
    flatness = float(
        np.exp(np.log(psd + 1e-20).mean()) / (psd.mean() + 1e-20)
    )

    return FeatureVector(
        rms_db=_to_db(rms ** 2),
        b_aerator_db=_to_db(powers["b_aerator"]),
        b_motion_db=_to_db(powers["b_motion"]),
        b_transient_db=_to_db(powers["b_transient"]),
        motion_ratio=float(powers["b_motion"] / total),
        transient_rate=_transient_rate(x, sr),
        spectral_centroid=centroid,
        spectral_flatness=min(1.0, flatness),
        activity_duty=_activity_duty(x, sr),
    )


def extract_file(path: str) -> FeatureVector:
    x, sr = read_wav(path)
    return extract(x, sr)
