# PondSentinel data charter — draft v0.1 for farmer negotiation

**This is a draft to be argued with, not a policy to be accepted.**

It was written by the project, which means it is written from the wrong side
of the table. Its purpose is to give the farmer advisory group something
concrete to reject, amend and sign in Q1, in Yoruba and in English, before any
sensor is installed. A charter the farmers did not change is a charter they
did not negotiate.

## 1. What is collected

| Data | Where it is held | Leaves the pond? |
|------|------------------|------------------|
| Raw pond audio | microSD card at the pond | Only if the farmer sends it |
| Acoustic features (nine numbers per recording) | Node, then project server | Yes |
| Water chemistry readings | Node and paper log | Yes |
| Alerts sent and farmer replies | Node and project server | Yes |
| Fish and water samples, and their laboratory results | CVRL | Yes |
| Farm location, size, stocking, treatment history | Project server | Yes, generalised |

Raw audio stays at the pond by default. This is a deliberate cost: it makes
central model training harder. It is accepted because pond-bank audio contains
conversation, and a farmer should not have to trust a promise about a recording
that could simply never have been transmitted.

## 2. Who decides

The farmer owns the data from their pond. Not "owns, subject to a licence
granted to the project" — owns.

The project holds a licence to use it for the pilot, which the farmer may
withdraw at any time without giving a reason, after which that farm's data is
removed from working datasets and excluded from future releases. Already-published
open datasets cannot be recalled from people who downloaded them, and the
charter says so plainly rather than promising otherwise.

A farmer co-operative, not the project and not the university, decides:

- what goes into a public release and what is held back
- how precisely farm locations are published (the default is local government
  area, never GPS)
- whether and on what terms a commercial party may use the dataset
- what happens to the data if the project ends

## 3. What is never published

- GPS coordinates of any farm
- Any farmer's name against a disease result
- Any raw audio containing identifiable speech
- Mortality or treatment records attributable to a named farm

Disease findings are published in aggregate. A published map of which farms had
an outbreak would depress the price those farmers get, and they would be right
never to trust the project again.

## 4. Onward disclosure to authorities

Nigerian veterinary and fisheries authorities have a legitimate interest in
emerging aquatic pathogens, and the project genuinely wants to serve it.

The charter's position: aggregated, de-identified surveillance summaries are
shared with authorities as a matter of course. Farm-attributable findings are
shared only with that farmer's specific consent, obtained for that disclosure.

Where a notifiable disease is confirmed, Nigerian law may compel reporting
regardless of what this charter says. **The charter must state this honestly
before any farmer signs**, including which diseases are notifiable and what
reporting triggers. A farmer who discovers this after an outbreak will conclude
the project was a surveillance programme wearing a service's clothes — and
every other farmer in the state will hear about it within a week.

The project's commitment is narrower and keepable: no surprises, the farmer is
told at the same time as the authority, and the project does not report
anything it is not legally required to report.

## 5. If the project ends

Trained models, code, hardware designs and protocols are already open and stay
open. The dataset transfers to the co-operative. The project commits in advance
to funding one year of co-operative data custody beyond the fellowship, because
handing a community a dataset with no means of keeping it is not a transfer, it
is a disposal.

## 6. Open questions for the advisory group

Carried deliberately unanswered into the Q1 negotiation:

1. Should alerts go to the farmer only, or also to a co-operative officer?
   Faster help against the farmer's privacy — the farmers decide, not the project.
2. Should a farmer be able to turn the hydrophone off for a period, and should
   the project see that it was off?
3. If the dataset is later licensed commercially, who receives the money?
4. What happens to data from a farmer who leaves the co-operative?
5. Should tone marks be used in Yoruba alerts, given they roughly triple the
   SMS cost per message? (See `pondsentinel/alert.py`.)

---

Licensed CC BY 4.0. Reuse and adapt it for your own project — and change it,
because a charter copied unchanged from somewhere else has the same defect as
one written by the project alone.
