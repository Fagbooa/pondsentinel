# Collecting the first real pond recording

**Status: not yet done.** Everything in this repository has so far been tested
on synthetic signals. This document exists so that the first genuine recording
can be made with whatever is already in the building, today, rather than
waiting for a purpose-built node.

The first real pond recording is worth more to this project than another month
of simulation, because it is the only thing that can tell us whether the
feature set survives contact with an actual earthen pond — the aerator, the
generator two compounds away, the rain, the children, the call to prayer.

## Minimum viable hydrophone, from parts already on a bench

1. Solder a shielded cable to a 27 mm piezo disc: centre conductor to the
   ceramic face, shield to the brass plate. Keep the joint small.
2. Pot the disc and the last 3 cm of cable in polyurethane or, failing that,
   hot glue over a condom or nitrile glove finger. It needs to survive one
   afternoon, not one year.
3. Terminate in a 3.5 mm TRS plug, tip and sleeve.
4. Plug into a phone with any recorder app that can save uncompressed WAV, or
   into a laptop. **Do not use a voice-memo app that saves compressed audio** —
   the compression is tuned to discard exactly the low-level broadband detail
   this project measures.

If no piezo is available: seal a phone in two freezer bags with the air pressed
out and suspend it 30 cm below the surface. The recording will be poor and
badly coupled, and it will still be the first pond acoustic recording this
project owns.

## Protocol for the first session

Record **three ten-minute clips in one day** at a single pond:

| Clip | Timing | Why |
|------|--------|-----|
| A | Early morning, before feeding | The quiet baseline |
| B | During the morning feed | The loudest, most structured period |
| C | Mid-afternoon, between feeds | Routine activity |

For each clip record, by hand, on paper:

- Date, start time, clip length
- Pond identifier, approximate size, species, stocking density, days since stocking
- Water: temperature, DO if a meter is available, pH, TAN if a kit is available
- Aerator on or off, and what kind
- Weather in the last six hours, especially rain
- Anything audible that is not the pond: generator, road, borehole pump, people
- The farmer's own account of how the fish are feeding

That last line is the ground truth. Write down what the farmer says in the
farmer's words.

## Consent, before anything is recorded

Pond sound carries conversation from the bank. Before recording, agree with
the farmer, out loud and in their language:

- what is being recorded and for how long
- that the audio will be published openly, and what that means
- that any recording may be withdrawn later, by them, without giving a reason
- who to contact to withdraw it

Record the consent conversation itself only if they agree to that too. If any
of this cannot be agreed today, do not record today. The project's entire
claim is that farmers hold the data; the first recording is where that claim
is either true or it is marketing.

## Then

```bash
python3 -c "
from pondsentinel.features import extract_file
for f in ['clip_A.wav','clip_B.wav','clip_C.wav']:
    print(f, extract_file(f).to_dict())
"
```

Three clips are not a baseline and will not detect anything. What they will
show is whether `transient_rate` rises during the feed and whether
`activity_duty` separates the clips at all. If those two numbers move in the
expected direction on real audio, the feature set is worth building on. If
they do not, better to know now than in month six of a fellowship.

Deposit the clips and the paper log in `data/field/`, with the consent record,
under CC BY 4.0.
