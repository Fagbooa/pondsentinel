"""
HTML for the local dashboard.

Every value that came from a person or a file passes through esc(). Charts are
drawn here as SVG so the pages need no JavaScript and work with no network.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from html import escape

from . import alert as alert_mod
from .pipeline import ALERT_SIGMA
from .service import LANGUAGES, SPECIES, Service, is_held, pond_now

WATER_LEVELS = (alert_mod.AMBER_WATER, alert_mod.CHECK_WATER)

DONE = {
    "recording": "Recording added.",
    "no-oxygen": "Recording added. Oxygen was not measured, so it was checked but not used to learn "
                 "this pond's normal. A pond with no oxygen readings never finishes learning.",
    "clipped": "Recording added, but parts of it are clipped. Lower the recording level next time.",
    "reply": "Reply saved.",
}

SMS_STATUS = {
    "dry_run": "dry run, not sent",
    "no_phone": "not sent: no phone number",
    "queued": "waiting to send",
    "sending": "sending",
    "sent": "sent",
    "failed": "failed to send",
}


def esc(value) -> str:
    return escape("" if value is None else str(value), quote=True)


def when(stamp: str) -> str:
    t = datetime.fromisoformat(stamp)
    return f"{t.day} {t:%b %Y, %H:%M}"


def measured(value, unit: str = "", digits: int = 1) -> str:
    if value is None:
        return '<span class="unknown">not measured</span>'
    return f"{value:.{digits}f}{unit}"


def layout(title: str, body: str, simulated: bool = False) -> str:
    banner = (
        '<p class="simulated" role="note"><strong>Simulated data.</strong> '
        "Ponds marked simulated do not exist. They show how the software behaves, not that the method works.</p>"
        if simulated else ""
    )
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)} - PondSentinel</title>
<link rel="stylesheet" href="/static/style.css">
</head>
<body>
{banner}
<header><div class="wrap"><a class="brand" href="/">PondSentinel</a>
<p>Screens for change. Does not diagnose disease.</p></div></header>
<main class="wrap">
{body}
</main>
<footer class="wrap"><p>Running on this computer only. No SMS is sent: messages are shown as a dry run.
Pidgin and Yoruba wording is a draft until the farmer advisory group approves it.</p></footer>
</body>
</html>
"""


def error_page(status: int, message: str) -> str:
    return layout(f"Error {status}", f'<h1>Not done</h1><p class="notice bad">{esc(message)}</p>'
                                     '<p><a href="/">Back to all ponds</a></p>')


def _options(values, chosen: str) -> str:
    pairs = values.items() if isinstance(values, dict) else ((v, v.capitalize()) for v in values)
    return "".join(
        f'<option value="{esc(v)}"{" selected" if v == chosen else ""}>{esc(text)}</option>'
        for v, text in pairs
    )


def _badge(state: str, label: str) -> str:
    return f'<span class="badge {esc(state)}">{esc(label)}</span>'


def home(service: Service, error: str = "", form: dict | None = None) -> str:
    form = form or {}
    items = []
    simulated = False
    for pond in service.store.ponds():
        s = service.pond_status(pond["id"])
        simulated = simulated or bool(pond["simulated"])
        last = f"Last recording {when(s['latest']['recorded_at'])}" if s["latest"] else "Add the first recording"
        tag = " · simulated" if pond["simulated"] else ""
        items.append(
            f'<li><a href="/pond/{esc(pond["id"])}"><span><strong>{esc(pond["id"])}</strong>'
            f'<small>{esc(pond["species"].capitalize())}{tag}. {last}</small></span>'
            f'{_badge(s["state"], s["label"])}</a></li>'
        )
    ponds = f'<ul class="ponds">{"".join(items)}</ul>' if items else (
        "<p>No ponds yet. Register one below, then add its first recording.</p>")
    notice = f'<p class="notice bad" role="alert">{esc(error)}</p>' if error else ""
    opened = " open" if error or not items else ""
    return layout("Ponds", f"""<h1>Ponds</h1>
{notice}{ponds}
<details{opened}><summary>Register a pond</summary>
<form method="post" action="/ponds" class="grid">
<label>Pond name<input id="pond" name="pond" required maxlength="20" pattern="[A-Za-z0-9][A-Za-z0-9_\\-]*" placeholder="OY-02" value="{esc(form.get('pond'))}"></label>
<label>Species<select id="species" name="species">{_options(SPECIES, form.get('species', 'catfish'))}</select></label>
<label>SMS language<select id="language" name="language">{_options(LANGUAGES, form.get('language', 'en'))}</select></label>
<label>Farmer's phone (optional)<input id="phone" name="phone" type="tel" value="{esc(form.get('phone'))}"></label>
<label>First day of monitoring<input id="start" name="start" type="date" value="{esc(form.get('start') or pond_now().date().isoformat())}"></label>
<label class="check"><input id="simulated" name="simulated" type="checkbox"{' checked' if 'simulated' in form else ''}> Test pond, using simulated clips</label>
<button>Register pond</button>
</form></details>""", simulated)


# --- charts

W, LEFT, RIGHT = 900, 46, 12


def _chart(observations: list[dict], start: datetime, learn_until: datetime) -> str:
    """Deviation over time, with dissolved oxygen on the same time axis below."""
    times = [datetime.fromisoformat(o["recorded_at"]) for o in observations]
    t1 = times[-1].replace(hour=0, minute=0, second=0) + timedelta(days=1)
    t0 = min(times[0].replace(hour=0, minute=0, second=0), t1 - timedelta(days=7))
    span = (t1 - t0).total_seconds()

    def x(t: datetime) -> float:
        return LEFT + (t - t0).total_seconds() / span * (W - LEFT - RIGHT)

    top = max(5.0, min(10.0, max(o["score"] for o in observations) * 1.1))
    s_top, s_base, o_top, o_base = 26, 226, 284, 364
    o_max = max([10.0] + [o["do_mg_l"] for o in observations if o["do_mg_l"] is not None])

    def ys(v: float) -> float:
        return s_base - min(v, top) / top * (s_base - s_top)

    def yo(v: float) -> float:
        return o_base - v / o_max * (o_base - o_top)

    out = []
    if learn_until > t0:
        left = x(max(start, t0))
        out.append(f'<rect class="learn" x="{left:.1f}" y="{s_top}" width="{x(min(learn_until, t1)) - left:.1f}" '
                   f'height="{s_base - s_top}"/><text x="{left + 8:.1f}" y="{s_top + 17}">Learning</text>')
    for v in range(0, int(top) + 1, 1 if top <= 6 else 2):
        out.append(f'<line class="rule" x1="{LEFT}" x2="{W - RIGHT}" y1="{ys(v):.1f}" y2="{ys(v):.1f}"/>'
                   f'<text x="{LEFT - 8}" y="{ys(v) + 4:.1f}" text-anchor="end">{v}</text>')
    out.append(f'<line class="limit" x1="{LEFT}" x2="{W - RIGHT}" y1="{ys(ALERT_SIGMA):.1f}" y2="{ys(ALERT_SIGMA):.1f}"/>'
               f'<text x="{LEFT + 8}" y="{ys(ALERT_SIGMA) - 6:.1f}" class="limit-text">Alert level</text>'
               f'<text x="{LEFT}" y="14" class="head">Change from this pond&#39;s own normal (robust sigma)</text>'
               f'<text x="{LEFT}" y="{o_top - 14}" class="head">Dissolved oxygen (mg/L)</text>')
    for v in (0, o_max / 2, o_max):
        out.append(f'<line class="rule" x1="{LEFT}" x2="{W - RIGHT}" y1="{yo(v):.1f}" y2="{yo(v):.1f}"/>'
                   f'<text x="{LEFT - 8}" y="{yo(v) + 4:.1f}" text-anchor="end">{v:g}</text>')
    days = (t1 - t0).days
    step = max(1, -(-days // 8))
    for d in range(0, days, step):
        t = t0 + timedelta(days=d)
        out.append(f'<text x="{x(t):.1f}" y="{o_base + 22}">{t.day} {t:%b}</text>')

    out.append('<polyline class="trace" points="' + " ".join(
        f"{x(t):.1f},{ys(o['score']):.1f}" for t, o in zip(times, observations)) + '"/>')
    run: list[str] = []
    for t, o in list(zip(times, observations)) + [(t1, {"do_mg_l": None})]:
        if o["do_mg_l"] is not None:
            run.append(f"{x(t):.1f},{yo(o['do_mg_l']):.1f}")
        elif run:     # a gap is drawn as a gap, never bridged
            out.append(f'<polyline class="oxygen" points="{" ".join(run)}"/>')
            if len(run) == 1:
                cx, cy = run[0].split(",")
                out.append(f'<circle class="oxygen-dot" cx="{cx}" cy="{cy}" r="3"/>')
            run = []

    for t, o in zip(times, observations):
        cx, cy, level = x(t), ys(o["score"]), o["level"]
        tip = f"<title>{esc(when(o['recorded_at']))}: {esc(_result(o))}, {_change(o)}</title>"
        if level == alert_mod.GREEN:
            kind = "held" if is_held(o) else "green" if o["ready"] else "unscored"
            mark = f'<circle class="mark {kind}" cx="{cx:.1f}" cy="{cy:.1f}" r="3.5">{tip}</circle>'
        elif level in WATER_LEVELS:
            mark = (f'<rect class="mark {esc(level)}" x="{cx - 5.5:.1f}" y="{cy - 5.5:.1f}" '
                    f'width="11" height="11">{tip}</rect>')
        else:
            mark = (f'<path class="mark {esc(level)}" d="M{cx:.1f} {cy - 7:.1f}l7 12h-14z">{tip}</path>')
        out.append(mark)

    return (f'<div class="scroll chart" tabindex="0" role="region" aria-label="Timeline chart">'
            f'<svg viewBox="0 0 {W} 392" role="img" aria-label="Deviation and dissolved oxygen over time. '
            f'The same values are in the table of recordings below.">{"".join(out)}</svg></div>'
            '<ul class="key"><li class="k-unscored">Not enough recordings yet to score</li>'
            '<li class="k-green">Normal</li><li class="k-held">Unusual once, waiting for a second</li><li class="k-water">Water</li>'
            '<li class="k-bio">Unexplained or sustained change</li></ul>')


# --- pond page

def _alerts(alerts: list[dict], replies: list[dict], pond: dict) -> str:
    if not alerts:
        return "<p>No alerts so far.</p>"
    by_alert: dict[int, list[dict]] = {}
    for r in replies:
        by_alert.setdefault(r["alert_id"], []).append(r)
    blocks = []
    for a in alerts:
        if not a["notified"]:
            continue
        texts = "".join(
            f'<div class="sms"><h4>{esc(name)}{" · this farmer" if lang == pond["language"] else ""}</h4>'
            f'<p lang="{lang}">{esc(a["sms_" + lang])}</p></div>'
            for lang, name in LANGUAGES.items()
        )
        answers = "".join(
            f'<li>Reply: <q>{esc(r["body"])}</q> {_answer(r)}</li>' for r in by_alert.get(a["id"], []))
        parts = f", {a['segments']} SMS" if a["segments"] else ""
        blocks.append(
            f'<li><details{" open" if not blocks else ""}><summary>{_badge(a["level"], a["label"])} '
            f'<span>{when(a["recorded_at"])}</span></summary>'
            f'<p>{esc(_reasons(a["reasons"]))}. <strong>{esc(a["action"])}</strong></p>{texts}'
            f'<p class="meta">{esc(SMS_STATUS.get(a["sms_status"], a["sms_status"]))}{parts}</p>'
            f'{f"<ul>{answers}</ul>" if answers else ""}</details></li>'
        )
    quiet = len(alerts) - len(blocks)
    note = (f'<p class="meta">{quiet} more flagged recordings did not send another SMS. '
            "They are in the table of recordings.</p>") if quiet else ""
    return f'<ol class="alerts">{"".join(blocks)}</ol>{note}'


def _answer(reply: dict) -> str:
    if reply["alert_id"] is None:
        return "(came before any alert)"
    if reply["answer"] is None:
        return "(a person should read this one)"
    return f"({reply['answer']})"


def _result(o: dict) -> str:
    if o["level"] == alert_mod.GREEN and not o["ready"]:
        return "Learning"
    return "Unusual once, waiting for a second" if is_held(o) else o["label"]


def _change(o: dict) -> str:
    return format(o["score"], ".2f") if o["ready"] else "-"


# The engine names its features; people looking at a pond should not have to.
PLAIN = {
    "rms_db": "overall loudness", "b_aerator_db": "low rumble (aerator and water)",
    "b_motion_db": "movement sounds", "b_transient_db": "loudness of feeding clicks",
    "motion_ratio": "share of movement sounds", "transient_rate": "how often feeding clicks are heard",
    "spectral_centroid": "pitch", "spectral_flatness": "hiss against hum",
    "activity_duty": "how much of the time the pond is active",
}


def _reasons(stored: str) -> str:
    text = "; ".join(json.loads(stored))
    for name, plain in PLAIN.items():
        text = text.replace(f"change in {name}", f"change in {plain}")
    return text[:1].upper() + text[1:]


def _recordings(observations: list[dict]) -> str:
    rows = "".join(
        f'<tr><td>{when(o["recorded_at"])}</td><td>{esc(_result(o))}</td>'
        f'<td>{_change(o)}</td><td>{measured(o["do_mg_l"])}</td>'
        f'<td>{measured(o["temp_c"])}</td><td>{measured(o["ph"])}</td><td>{measured(o["nh3_mg_l"], digits=3)}</td></tr>'
        for o in reversed(observations[-60:])
    )
    return (
        '<div class="scroll" tabindex="0" role="region" aria-label="Recordings table"><table><thead><tr><th>Recorded</th>'
        "<th>Result</th><th>Change</th><th>Oxygen mg/L</th><th>Temp C</th><th>pH</th>"
        f"<th>Toxic ammonia mg/L</th></tr></thead><tbody>{rows}</tbody></table></div>")


def pond_page(service: Service, pond_id: str, error: str = "", form: dict | None = None,
              done: str = "") -> str:
    s = service.pond_status(pond_id)
    pond, latest = s["pond"], s["latest"]
    form = form or {}
    store = service.store
    observations = store.observations(pond_id)
    replies = store.replies(pond_id)
    alerts = store.alerts(pond_id)

    notice = ""
    if error:
        notice = f'<p class="notice bad" role="alert">{esc(error)}</p>'
    elif done in DONE:
        notice = f'<p class="notice" role="status">{esc(DONE[done])}</p>'

    if latest:
        now_line = f"<p><strong>{esc(latest['action'])}</strong> Last recording {when(latest['recorded_at'])}.</p>"
        if s["state"] == "learning":
            now_line += "<p>Recordings learned from so far: " + ", ".join(
                f"{part} {n} of {need}" for part, n, need in service.learning_progress(pond_id)) + ".</p>"
        readings = (
            '<dl class="water">'
            f'<div><dt>Dissolved oxygen</dt><dd>{measured(latest["do_mg_l"], " mg/L")}</dd></div>'
            f'<div><dt>Temperature</dt><dd>{measured(latest["temp_c"], " C")}</dd></div>'
            f'<div><dt>pH</dt><dd>{measured(latest["ph"])}</dd></div>'
            f'<div><dt>Toxic ammonia</dt><dd>{measured(latest["nh3_mg_l"], " mg/L", 3)}</dd></div></dl>')
        start = datetime.fromisoformat(pond["start_date"])
        learn_until = start + timedelta(days=pond["learn_days"])
        history = (f"<h2>Timeline</h2>{_chart(observations, start, learn_until)}"
                   f"<h2>Alerts</h2>{_alerts(alerts, replies, pond)}")
        table = ("<details><summary>All readings (latest 60 recordings)</summary>"
                 f"{_recordings(observations)}</details>")
    else:
        now_line = (f"<p>Add recordings below, at about the same times each day. {esc(pond_id)} learns for "
                    f"{pond['learn_days']} days before a change in sound can raise an alert.</p>")
        readings = history = table = ""

    unlinked = [r for r in replies if r["alert_id"] is None]
    loose = ("<ul>" + "".join(f'<li><q>{esc(r["body"])}</q> {_answer(r)}</li>' for r in unlinked) + "</ul>"
             if unlinked else "")
    asked = store.latest_notified_alert(pond_id)
    about = (f"Saved against the latest alert: {esc(asked['label'])}." if asked
             else "There is no alert to answer yet.")
    keep = " checked" if "keep" in form or not form else ""

    return layout(pond_id, f"""<p class="back"><a href="/">All ponds</a></p>
<div class="title"><h1>{esc(pond_id)}</h1>{_badge(s["state"], s["label"])}</div>
{notice}{now_line}{readings}
{history}
<div class="forms">
<section><h2>Add a recording</h2>
<form method="post" action="/pond/{esc(pond_id)}/recordings" enctype="multipart/form-data" class="grid">
<label class="wide">WAV file, 16-bit, 10 seconds to 15 minutes<input id="wav" name="wav" type="file" accept=".wav,audio/wav,audio/x-wav" required></label>
<label class="wide">Recorded at (pond time)<input id="time" name="time" type="datetime-local" required value="{esc(form.get('time') or pond_now().strftime('%Y-%m-%dT%H:%M'))}"></label>
<label>Dissolved oxygen, mg/L<input id="do" name="do" inputmode="decimal" value="{esc(form.get('do'))}"></label>
<label>Temperature, C<input id="temp" name="temp" inputmode="decimal" value="{esc(form.get('temp'))}"></label>
<label>pH<input id="ph" name="ph" inputmode="decimal" value="{esc(form.get('ph'))}"></label>
<label>Total ammonia, mg/L<input id="tan" name="tan" inputmode="decimal" value="{esc(form.get('tan'))}"></label>
<p class="wide meta">Leave blank anything you did not measure. Blank means unknown, never normal.</p>
<label class="check wide"><input id="keep" name="keep" type="checkbox"{keep}> Keep the audio on this computer</label>
<button>Check this recording</button>
</form></section>
<section id="replies"><h2>Farmer's reply</h2>
<form method="post" action="/pond/{esc(pond_id)}/replies" class="grid">
<label class="wide">Reply exactly as received<input id="text" name="text" required maxlength="1000" placeholder="1" value="{esc(form.get('text'))}"></label>
<p class="wide meta">{about} 1 is yes, 2 is no; anything else is kept for a person to read.</p>
<button>Save reply</button>
</form>{loose}</section>
</div>
{table}""", bool(pond["simulated"]))
