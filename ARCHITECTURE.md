# Architecture

![PondSentinel architecture](docs/architecture.svg)

Solid boxes are software that runs today, on simulated input. Dashed boxes are
designed and not yet built or connected. The picture is drawn by
`tools/build_architecture.py`. When you build a dashed box, change it there in
the same pull request.

## What happens to one recording

1. A minute of sound is reduced to nine numbers a person can check
   (`features.py`). The raw sound stays at the pond.
2. Those numbers are compared with the same pond at the same time of day
   (`baseline.py`). There is no model shared between ponds.
3. The water readings are judged on their own (`water.py`): in range, worth
   watching, an alarm, or unknown.
4. The two are combined, water first (`alert.py`, `pipeline.py`), and the
   engine decides whether the result is worth a text message.
5. The result is stored and any message is queued (`service.py`, `store.py`,
   `sms.py`). The farmer's reply is kept against the alert that prompted it.

## Who gets told what

| Water | Sound | Outcome |
|---|---|---|
| Alarm | anything | Act on the water now. Sent at once, even in the first week. |
| Watch | anything | A calmer water message |
| Unknown | changed | Test the water first. Never reported as disease. |
| In range | changed once | Nothing sent. Wait for the next recording. |
| In range | changed again within a day | Walk the pond and look. Do not treat yet. |
| In range | changed for three days | Take samples for the laboratory. Hold antibiotics. |
| Unknown | normal | Nothing sent. The recording is kept but not learned from. |
| In range | normal | Nothing sent. The recording joins the baseline. |

## What can fail

| Failure | What the system does |
|---|---|
| Oxygen probe dead, missing or reading nonsense | Treats oxygen as unknown, never as fine |
| Hydrophone dead or cable cut | Refuses the silent recording. It is never scored as a quiet pond. |
| Power cut | State is saved after each recording, so learning and decisions continue |
| Same recording submitted twice | Not counted twice |
| Pond slowly gets worse | Flagged recordings never join the baseline, so decline does not become normal |
| The same problem persists | Messages are rate limited. An escalation always goes out. |
| No network | Decisions do not need one. Messages wait in the outbox. |

## Boundaries

- **The engine knows nothing about storage, networks or screens.** It takes
  sound and water in and gives a decision out, so it can later be ported to the
  pond-side board and checked against this version recording by recording.
- **The app layer makes no decisions about fish.** It stores, displays and
  delivers what the engine decided.
- **Dependencies are numpy, scipy and the Python standard library.** A
  co-operative has to be able to audit this, and a small board has to run it.
- **The dashboard listens on this computer only.** It has no accounts, so it
  must not be exposed to a network until it does.

## Known limits

- **A pond with no oxygen meter never finishes learning.** Only recordings with
  measured oxygen join the baseline, so that a suffocating pond is never learned
  as normal. This conflicts with the hardware option that drops the oxygen probe,
  and has to be settled before that option is tested.
- **Changing the microphone or its gain looks like a change in the pond.**
  Audio is resampled to one rate, but levels are not calibrated.
- **Recordings must be added oldest first.** Late ones are refused.

- **False alarms are too common.** In simulation, 50 of 200 healthy ponds got at
  least one false disease alert in 52 days, and 10 were told to take samples.
- **A lasting mild water problem can hide disease.** While the water is outside
  its normal range, the farmer gets water messages only, even if fish are
  declining for another reason.

## Not built yet

- Firmware for the ESP32-S3 node. The engine is Python on a laptop today.
- A real SMS provider. Messages go to an outbox and are never sent.
- A shared project server with accounts and per-farmer access.
- Deleting a farmer's data when they withdraw, which the charter promises.
- Laboratory results coming back in to score alerts.
