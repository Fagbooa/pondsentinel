# PondSentinel

**Farmer-owned open early warning for fish disease.**

A pond that has gone quiet is telling you something. PondSentinel listens to
earthen catfish and tilapia ponds, learns what each individual pond normally
sounds like at each hour of the day, and raises an alert when one of them stops
sounding like itself — then uses molecular diagnostics to find out why.

Alerts reach farmers by SMS in English, Nigerian Pidgin and Yoruba, on feature
phones, over 2G. The data belongs to the farmers.

---

## Status — read this first

| Layer | What it is | Status |
|-------|-----------|--------|
| 1. Acoustic screening | Hydrophone + water probes + on-device anomaly detection | **Prototype runs end to end. Synthetic input only.** |
| 2. Targeted confirmation | qPCR panel triggered by an alert | Outline. Panel not yet fixed. |
| 3. Scheduled metagenomics | Nanopore sequencing, ground truth for Layer 1 | Outline. Workflows exist at CVRL for other matrices. |

**No pond has been recorded yet.** Every number this repository produces comes
from a synthetic signal generator (`pondsentinel/simulate.py`) written from a
model of what a pond is *expected* to sound like. That generator has not been
validated against field data, because no field data exists.

What the current code honestly demonstrates:

- the full Layer 1 pipeline runs, on 84 recordings, in about ten seconds on a laptop
- a per-pond, per-hour-of-day baseline does not mistake the daily feeding
  rhythm for an anomaly
- a simulated dissolved-oxygen crash is routed to a *water* alert telling the
  farmer to aerate — not to a disease alert sending them to collect samples
- a simulated gradual decline escalates from inspect to sample, and the pond
  does not quietly get re-learned as normal while it is still declining

One run can be lucky, so the season is repeated with 200 random seeds
(`tools/seed_sweep.py`, results in `examples/seed_sweep.json`):

| In simulation, 200 seeds | Result |
|---|---|
| Oxygen crash reported as a water problem | 200 of 200 |
| Oxygen crash that could be heard in the sound alone | 133 of 200 |
| Decline raised an alert before the day a farmer is assumed to notice | 200 of 200 |
| Healthy ponds with at least one false disease alert in 52 days | 50 of 200 |
| Healthy ponds wrongly told to take samples in 52 days | 10 of 200 |

The last two rows are too high to ignore and are the next thing to improve. The
second row is why the oxygen reading cannot simply be dropped.

What it does not demonstrate: that real diseased ponds sound like this, what
the real false-alarm rate is, or how much warning this would really give.
Those are empirical questions. Answering them is what the pilot is for.
`field/FIRST_RECORDING_SOP.md` is how the first real recording gets made.

---

## The problem

Fish is a major source of animal protein in Nigeria, and smallholder pond
farmers mostly find out their stock is sick by seeing dead fish. By then the
usual response is to dose the entire pond with whatever antibiotic the input
shop has in stock — late, often wrong, sometimes for a parasite that no
antibiotic touches, expensive, and a steady contribution to resistance moving
from ponds into water bodies and the food chain.

Existing precision-aquaculture monitoring is built for industrial net pens and
recirculating systems: capital-intensive, cloud-dependent, sold on terms that
treat the farm's data as the vendor's asset. None of it is designed for an
earthen pond behind a compound in Oyo State.

## How it works

![PondSentinel architecture](docs/architecture.svg)

Solid boxes run today on simulated input. Dashed boxes are designed and not yet
built. [ARCHITECTURE.md](ARCHITECTURE.md) explains each part, what can fail and
what happens when it does.

**It screens. It does not diagnose.** There is no established acoustic
signature of a sick fish and this project does not claim one. What changes
measurably is behaviour — feeding response and movement — and behaviour changes
for many reasons. That is precisely why Layer 1 never stands alone, and why
water chemistry is resolved before anything is called biological.

### Three design decisions worth arguing about

**Every pond is its own reference.** No population model, no cross-farm
threshold. A pond beside a road with a paddle aerator and a quiet pond behind a
compound share almost nothing acoustically, and a model trained on one would
flag the other as permanently abnormal.

**Comparisons are hour against hour.** Pond soundscapes are strongly diurnal.
Compare 06:00 against a daily average and the dawn feed is an anomaly every
morning, forever.

**Flagged recordings never join the baseline.** A rolling window that absorbs
an ongoing outbreak will declare a sick pond normal within a fortnight. This is
the standard failure of anomaly detection on a slowly degrading system, and
`tests/test_pipeline.py` has a test that fails if it is reintroduced.

### Every alert asks a question

```
PondSentinel OY-01: the pond sounds different from normal for this time of day
and the water tests are fine. Walk the pond and look at the fish. Do not treat
yet. Any dead fish or fish not eating? Reply 1 yes 2 no.
```

The reply is a training label the system could not obtain any other way. A
farmer who answers is a participant in the model, not its subject. An alert
that does not ask anything is a broadcast, and this is not a broadcast system.

---

## Run it

```bash
git clone https://github.com/Fagbooa/pondsentinel.git && cd pondsentinel
pip install numpy scipy
python -m pondsentinel demo --serve
```

That builds a simulated 21-day season in its own database and opens a dashboard
at the address it prints, on your computer only. Everything in it is labelled
simulated.

![The dashboard on a simulated pond](docs/dashboard.png)

With a real recording and whatever water readings you have:

```bash
python -m pondsentinel init
python -m pondsentinel add-pond OY-01 --language yo
python -m pondsentinel ingest OY-01 clip_A.wav --do 5.8 --temp 27 --ph 7.3 --tan 0.4
python -m pondsentinel reply --pond OY-01 "2"
python -m pondsentinel status
```

Leave out `--do` if oxygen was not measured. The system then says it does not
know, instead of assuming the water is fine. SMS messages are written to an
outbox and never sent: no provider is connected yet.

| Command | What it does |
|---|---|
| `python run_demo.py` | prints every alert of the simulated season |
| `python tools/seed_sweep.py` | repeats the season over many random seeds |
| `python tools/build_site.py` | rebuilds the public site in `docs/` from a real run |
| `python -m pytest tests/` | runs the tests |

Dependencies are numpy and scipy only (matplotlib for the figure). No deep
learning stack — the node has to run this on a battery-powered board with no
network, and a co-operative has to be able to audit it.

---

## What would show this is wrong

Stated in advance, so the pilot can be judged against them rather than around
them:

1. **Real pond audio is dominated by non-fish sound** — generators, rain,
   boreholes, roads — to the point that behavioural features cannot be
   recovered. The honest response is to say so and fall back to Layers 2–3.
2. **Feeding decline is not detectable before visible clinical signs**, making
   the lead time zero and the system pointless.
3. **The false-alarm rate is high enough that farmers stop reading alerts.**
   This is measured by whether they keep replying, not by asking them if they
   like it.
4. **Farmers do not want it.** A system nobody switches on has failed
   regardless of its ROC curve.

Results get published either way. A negative result on open hardware and open
protocols is still worth more to the next team than silence.

---

## Why farmer-owned is load-bearing

Not a value statement bolted onto a technical project. Three places it changes
the engineering:

- **Raw audio stays at the pond** unless the farmer sends it. This makes
  central model training harder. It is accepted because pond-bank audio carries
  conversation, and a farmer should not have to trust a promise about a
  recording that could simply never have left.
- **Features are interpretable** rather than learned embeddings. Worse on a
  benchmark; auditable by a co-operative.
- **Disease findings are never published against a named farm.** A public map
  of which farms had an outbreak would depress exactly those farmers' prices,
  and they would be right never to trust the project again.

`governance/DATA_CHARTER.md` is the draft charter — including the part where
Nigerian law may compel reporting of notifiable disease regardless of what the
charter promises. Farmers are told that before they sign, not after.

---

## Repository

```
pondsentinel/     engine: features, baseline, water, alert, pipeline, simulate
                  app: store, service, sms, cli, server
tests/            properties that matter in the field, not coverage
hardware/         bill of materials, ~USD 193/node, and the DO cost problem
protocols/        Layer 2 and 3 scope, and what must be verified first
governance/       draft data charter for farmers to argue with
docs/             public site and architecture diagram (GitHub Pages serves this)
field/            how to make the first real recording with parts on a bench
examples/         output of the demo run
```

## Licences

| | |
|---|---|
| Code | MIT |
| Documentation, protocols, charter | CC BY 4.0 |
| Hardware designs (when published) | CERN-OHL-S v2 |
| Datasets (when published) | CC BY 4.0, on terms the co-operative sets |

## Contact

Prof. Olusegun A. Fagbohun — Central Veterinary Research Laboratory,
University of Ibadan.

Collaborators wanted on embedded audio capture, on-device inference, and
low-cost dissolved-oxygen sensing. Fisheries researchers with real pond
recordings, especially of ponds that later turned out to be sick: please get
in touch — that recording is more valuable than you think.
