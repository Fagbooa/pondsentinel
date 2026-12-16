# Contributing

The most useful contribution is a real pond recording, made with the farmer's
consent, by following [field/FIRST_RECORDING_SOP.md](field/FIRST_RECORDING_SOP.md).
Help with embedded audio capture and low-cost dissolved-oxygen sensing comes next.

## Set up

Python 3.9 or later.

```bash
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest
.venv/bin/pondsentinel demo --serve
```

## How the code is laid out

| Part | Files | Rule |
|---|---|---|
| Engine | `features`, `baseline`, `water`, `alert`, `pipeline` | Runs on the pond node. No files, network or database. |
| Application | `store`, `service`, `sms` | One SQLite file. All input is checked in `service`. |
| Interfaces | `cli`, `server`, `views`, `web/` | Thin. No decisions about ponds are made here. |
| Simulator | `simulate` | Synthetic input for tests and the demo. Not evidence. |

## Rules that are not negotiable

- **Simulated results are labelled simulated**, everywhere they appear.
- **It screens; it does not diagnose.** No wording may suggest otherwise.
- **Unknown is not normal.** A missing reading is shown and treated as missing.
- **Raw audio stays on the farm.** It is never put in the database or uploaded.
- **No real farm data in this repository**: no names, phone numbers, locations or
  databases. Use invented ponds in tests and bug reports.
- **No new runtime dependency** beyond numpy and scipy without discussion first.
- **Farmer messages** are changed with people who speak the language, and must
  stay within the SMS length the tests check.

## Sending a change

Keep it small, add a test that fails without it, and say what it means for a
farmer. Tests here describe failures that would cost someone money or trust;
write yours the same way. CI runs them on Python 3.9 and 3.12.

Code is contributed under the MIT licence, documents under CC BY 4.0.
