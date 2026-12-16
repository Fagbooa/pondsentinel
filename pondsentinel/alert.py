"""
Alert decisions and farmer-facing messages.

The system screens. It does not diagnose. Every message here is written so a
farmer reading it on a feature phone knows three things: what was noticed,
what to do in the next hour, and what not to do yet. "What not to do yet" is
deliberate - the commonest response to a sick pond in the region is to dose
the whole pond with whatever antibiotic the input shop has, and that habit is
one of the things this project exists to change.

Every alert asks the farmer a question back. The reply is an input to the
model, not a courtesy. A farmer who answers "no dead fish, but they are not
eating" has given the system a label it could not have obtained any other
way, and has become a participant in the model rather than its subject.

LANGUAGE NOTE: the English is final. The Yoruba and Nigerian Pidgin strings
below are first drafts and are marked for review by the pilot farmer advisory
group before any field deployment. Alert wording that is merely grammatical
is not good enough - it has to be the words farmers actually use for these
conditions, and only farmers can supply those.

ENCODING NOTE: the Yoruba strings are written without tone marks on purpose.
An SMS in the GSM 7-bit alphabet carries 160 characters; a single character
outside it forces the whole message into UCS-2, which carries 70. Correctly
accented Yoruba would therefore cost three segments where unaccented Yoruba
costs one, on every alert, to every farmer, forever. The advisory group will
be asked to decide this trade-off themselves rather than have it decided for
them - and if they want the tone marks, the project pays for the segments.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# Alert levels, in order of escalation.
GREEN = "green"
CHECK_WATER = "check_water"   # sounds wrong, oxygen unknown: cannot say which
AMBER_WATER = "amber_water"
AMBER_BIO = "amber_bio"
RED_BIO = "red_bio"

LEVEL_LABEL = {
    GREEN: "Normal",
    CHECK_WATER: "Change heard, oxygen unknown - check water",
    AMBER_WATER: "Water quality - act now",
    AMBER_BIO: "Unexplained change - inspect",
    RED_BIO: "Sustained change - sample now",
}


# An out-of-range reading that is not yet an emergency keeps the AMBER_WATER
# level but not its words: telling a farmer to change the water "now" over a
# mild reading spends the urgency that the real emergency will need.
WATER_WATCH = "amber_water_watch"   # message key, not a level
WATER_WATCH_LABEL = "Water quality - keep watch"


@dataclass
class Alert:
    pond_id: str
    day: int
    hour: int
    level: str
    score: float
    reasons: list[str]
    driver: str | None
    action: str
    question: str | None
    urgent: bool = False           # must be acted on within the hour
    unmeasured: list[str] = field(default_factory=list)   # water tests not available

    @property
    def is_actionable(self) -> bool:
        return self.level != GREEN

    @property
    def message_key(self) -> str:
        """Which message this alert sends. Also what the resend limit counts."""
        if self.level == AMBER_WATER and not self.urgent:
            return WATER_WATCH
        return self.level

    @property
    def label(self) -> str:
        if self.message_key == WATER_WATCH:
            return WATER_WATCH_LABEL
        return LEVEL_LABEL[self.level]


MESSAGES = {
    CHECK_WATER: {
        "en": (
            "PondSentinel {pond}: the pond sounds different from normal but "
            "there is no oxygen reading, so we cannot say why. Check the water "
            "first. If fish are gulping, aerate or change water now. "
            "Do not treat yet. "
            "Any fish at the surface gulping? Reply 1 yes 2 no."
        ),
        "pcm": (
            "PondSentinel {pond}: the pond no dey sound as e dey normally do, "
            "but we no get oxygen reading, so we no fit talk wetin cause am. "
            "Check the water first. If fish dey open mouth for top, put aerator "
            "or change the water now now. No give medicine yet. "
            "Fish dey for top dey open mouth? Reply 1 yes 2 no."
        ),
        "yo": (
            "PondSentinel {pond}: iro adagun naa yato si ti tele, sugbon a ko "
            "ni iwon ategun inu omi, a ko le so idi re. Koko ye omi naa wo. "
            "Ti eja ba n mi loke omi, tan ero afefe tabi pada omi ni bayi. "
            "Ma fun won ni oogun sibe. "
            "Nje eja wa loke omi ti won n mi? Da pada 1 beeni 2 beeko."
        ),
    },
    WATER_WATCH: {
        "en": (
            "PondSentinel {pond}: keep an eye on the water ({why}). "
            "Test again this evening and before sunrise, and be ready to "
            "aerate or change water. This is not a disease alert. "
            "Any fish at the surface gulping? Reply 1 yes 2 no."
        ),
        "pcm": (
            "PondSentinel {pond}: make you dey watch the water ({why}). "
            "Test am again this evening and before day break, and ready to put "
            "aerator or change the water. Na no be sickness alert. "
            "Fish dey for top dey open mouth? Reply 1 yes 2 no."
        ),
        "yo": (
            "PondSentinel {pond}: e maa so omi naa ({why}). "
            "Tun omi wo ni irole yii ati ki ile to mo, ki e si mura lati tan "
            "ero afefe tabi pada omi. Eyi ki se ikilo arun. "
            "Nje eja wa loke omi ti won n mi? Da pada 1 beeni 2 beeko."
        ),
    },
    AMBER_WATER: {
        "en": (
            "PondSentinel {pond}: water problem detected ({why}). "
            "Start aerator or change water now. This is not a disease alert. "
            "Any fish at the surface gulping? Reply 1 yes 2 no."
        ),
        "pcm": (
            "PondSentinel {pond}: water get problem ({why}). "
            "Put aerator or change the water now now. Na no be sickness alert. "
            "Fish dey for top dey open mouth? Reply 1 yes 2 no."
        ),
        "yo": (
            "PondSentinel {pond}: omi ni isoro ({why}). "
            "Tan ero afefe tabi pada omi ni bayi. Eyi ki se ikilo arun. "
            "Nje eja wa loke omi ti won n mi? Da pada 1 beeni 2 beeko."
        ),
    },
    AMBER_BIO: {
        "en": (
            "PondSentinel {pond}: the pond sounds different from normal for this "
            "time of day and {water}. Walk the pond and look "
            "at the fish. Do not treat yet. "
            "Any dead fish or fish not eating? Reply 1 yes 2 no."
        ),
        "pcm": (
            "PondSentinel {pond}: the pond no dey sound as e dey normally do this "
            "time, and {water}. Waka go look the fish well well. "
            "No give medicine yet. "
            "Any fish don die or dem no dey chop? Reply 1 yes 2 no."
        ),
        "yo": (
            "PondSentinel {pond}: iro adagun naa yato si bi o ti maa n ri ni akoko "
            "yii, {water}. Lo wo eja naa. Ma fun won ni oogun sibe. "
            "Nje eja ku tabi won ko jeun? Da pada 1 beeni 2 beeko."
        ),
    },
    RED_BIO: {
        "en": (
            "PondSentinel {pond}: change has lasted {days} days and {water}. "
            "Take fish and water samples today for the laboratory. "
            "Do not use antibiotics before the result - it may be a parasite, "
            "and blanket dosing costs money and breeds resistance. "
            "Can an officer reach the farm today? Reply 1 yes 2 no."
        ),
        "pcm": (
            "PondSentinel {pond}: the change don tey reach {days} days and {water}. "
            "Carry fish and water sample go laboratory today. "
            "No use antibiotic before result comot - e fit be parasite, and to "
            "dey pour medicine anyhow dey waste money and dey breed resistance. "
            "Officer fit reach the farm today? Reply 1 yes 2 no."
        ),
        "yo": (
            "PondSentinel {pond}: iyipada naa ti to ojo {days}, {water}. "
            "Mu apere eja ati omi lo si ile-iwosan loni. "
            "Ma lo oogun aporo ki abajade to jade - o le je kokoro, bibo oogun "
            "fun gbogbo won n na owo o si n mu resistance wa. "
            "Nje osise le de oko loni? Da pada 1 beeni 2 beeko."
        ),
    },
}

# What the biological messages may claim about the water. "Fine" is only said
# when ammonia was checked as well as oxygen. (Oxygen is always known here: a
# pond without an oxygen reading gets CHECK_WATER instead.)
WATER_CLAUSE = {
    "full": {
        "en": "the water tests are fine",
        "pcm": "water test okay",
        "yo": "omi si dara",
    },
    "no_ammonia": {
        "en": "oxygen is fine (ammonia not checked)",
        "pcm": "oxygen okay (nobody check ammonia)",
        "yo": "ategun inu omi dara (a ko ye ammonia wo)",
    },
}

# Reason fragments, localised. Interpolating an English laboratory phrase into
# a Yoruba sentence would produce exactly the half-translated interface that
# makes people distrust a tool, so the reasons are translated too.
REASON_TERMS = {
    "dissolved oxygen critical": {
        "pcm": "oxygen for water don low well well",
        "yo": "ategun inu omi ti dinku pupo",
    },
    "dissolved oxygen low": {
        "pcm": "oxygen for water low",
        "yo": "ategun inu omi ti dinku",
    },
    "un-ionised ammonia critical": {
        "pcm": "ammonia don high well well",
        "yo": "ammonia ti po ju",
    },
    "un-ionised ammonia high": {
        "pcm": "ammonia high",
        "yo": "ammonia ti po",
    },
    "water temperature high": {
        "pcm": "water hot pass normal",
        "yo": "omi gbona ju",
    },
    "water temperature low": {
        "pcm": "water cold pass normal",
        "yo": "omi tutu ju",
    },
    "pH out of range": {
        "pcm": "pH no dey range",
        "yo": "pH ko si ni ipele to ye",
    },
    "acoustic change consistent with water conditions": {
        "pcm": "the sound change fit na because of the water",
        "yo": "iyipada ohun le je nitori omi",
    },
}


def localise_reason(reason: str, lang: str) -> str:
    """Translate a reason string, keeping its measured value attached."""
    if lang == "en":
        return reason
    for term, translations in REASON_TERMS.items():
        if reason.startswith(term):
            tail = reason[len(term):]          # e.g. " at 1.2 mg/L"
            tail = tail.replace(" at ", " - ") if tail else ""
            return translations.get(lang, term) + tail
    return reason


# The question each message ends with, for whoever records the reply.
QUESTIONS = {
    CHECK_WATER: "fish gulping at surface?",
    WATER_WATCH: "fish gulping at surface?",
    AMBER_WATER: "fish gulping at surface?",
    AMBER_BIO: "any dead fish or fish not eating?",
    RED_BIO: "can an officer reach the farm today?",
}

ACTIONS = {
    GREEN: "No action.",
    CHECK_WATER: "Check oxygen and look for gulping fish before anything else. Hold treatment.",
    WATER_WATCH: "Watch the water. Re-test this evening and before dawn.",
    AMBER_WATER: "Aerate or exchange water. Re-test in 2 hours.",
    AMBER_BIO: "Inspect fish and feeding response. Hold treatment.",
    RED_BIO: "Collect fish and pond-water samples for Layer 2 (qPCR). Hold antibiotics pending result.",
}


def decide(
    pond_id: str,
    day: int,
    hour: int,
    deviation_score: float,
    acoustic_flag: bool,
    sustained_days: int,
    water_status: str,
    water_reasons: list[str],
    water_explains: bool,
    driver: str | None,
    persistent: bool = True,
    water_missing: list[str] | None = None,
) -> Alert:
    """Combine the acoustic and water evidence into one decision.

    Order matters. Water is resolved first, because a hypoxic pond needs an
    aerator within the hour and sending its farmer to collect laboratory
    samples instead would be a dangerous error. Only a pond whose water is
    sound and whose sound has changed anyway becomes a biological question,
    and only once the change has been heard more than once (`persistent`).
    """
    missing = list(water_missing or [])
    oxygen_unknown = water_status == "unknown" or "oxygen" in missing

    def make(key: str, reasons: list[str], urgent: bool = False) -> Alert:
        return Alert(
            pond_id=pond_id, day=day, hour=hour,
            level=AMBER_WATER if key == WATER_WATCH else key,
            score=deviation_score, reasons=reasons, driver=driver,
            action=ACTIONS[key], question=QUESTIONS.get(key),
            urgent=urgent, unmeasured=missing,
        )

    if water_status == "alarm":
        return make(AMBER_WATER, list(water_reasons), urgent=True)

    if acoustic_flag and oxygen_unknown:
        # It may be suffocating and it may be sick, and nothing here can tell
        # which. Say that, and send the farmer to the water first: that is the
        # cheaper mistake. Sent on one recording for the same reason.
        return make(
            CHECK_WATER, ["dissolved oxygen not measured"] + list(water_reasons),
            urgent=True,
        )

    if acoustic_flag and water_explains:
        # Something changed, but the chemistry accounts for it. Treat as a
        # water event and say so, rather than spending the farmer's trust on
        # a disease alert that the meter already explains.
        reasons = list(water_reasons) + ["acoustic change consistent with water conditions"]
        return make(AMBER_WATER, reasons, urgent=True)

    if acoustic_flag and persistent:
        red = sustained_days >= 3
        reasons = [
            f"acoustic deviation {deviation_score:.1f} sigma"
            + (f" sustained {sustained_days} days" if red else ""),
            "water quality within range"
            + (f" (not measured: {', '.join(missing)})" if missing else ""),
        ]
        if driver:
            reasons.append(f"largest change in {driver}")
        return make(RED_BIO if red else AMBER_BIO, reasons)

    if water_status == "watch":
        return make(WATER_WATCH, list(water_reasons))

    green = make(GREEN, [])
    if acoustic_flag:
        green.reasons.append("one unusual recording - waiting for a second before alerting")
        green.action = "No action yet. Listening again."
    if oxygen_unknown:
        green.reasons.append("dissolved oxygen not measured")
        green.action = "No change heard. Oxygen is not being measured - check the probe."
    return green


def render(alert: Alert, lang: str = "en", days: int = 0) -> str:
    """Render an alert as an SMS body. Returns '' for green."""
    if alert.level == GREEN:
        return ""
    messages = MESSAGES[alert.message_key]
    if lang not in messages:
        lang = "en"
    reasons = [localise_reason(r, lang) for r in alert.reasons[:2]]
    why = "; ".join(reasons) if reasons else "sensor reading"
    clause = "no_ammonia" if "ammonia" in alert.unmeasured else "full"
    return messages[lang].format(
        pond=alert.pond_id, why=why, days=max(days, 1),
        water=WATER_CLAUSE[clause][lang],
    )


# The GSM 7-bit default alphabet. Anything outside it pushes the whole message
# into UCS-2 at 70 characters a segment instead of 160.
GSM7 = set(
    "@£$¥èéùìòÇ\nØø\rÅå"
    "Δ_ΦΓΛΩΠΨΣΘΞÆæßÉ"
    " !\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§"
    "¿abcdefghijklmnopqrstuvwxyzäöñüà"
)


def sms_segments(text: str) -> int:
    """How many SMS segments this message costs.

    Airtime is a real project cost and a farmer who pays to receive alerts
    will eventually stop reading them, so this is checked in tests rather
    than discovered after deployment.
    """
    if all(ch in GSM7 for ch in text):
        single, multi = 160, 153
    else:
        single, multi = 70, 67
    return 1 if len(text) <= single else -(-len(text) // multi)
