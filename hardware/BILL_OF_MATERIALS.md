# Sensor node v0.1 — bill of materials

One node watches one pond. Prices are indicative USD for single-unit purchase,
December 2026, before shipping and customs. **Naira figures are deliberately
left blank: they must be filled from an actual Ibadan quotation on the day of
purchase, not from an exchange rate.**

Design constraints, in priority order:

1. A farmer must be able to afford a replacement without the project.
2. A technician in Ibadan must be able to repair it with locally available parts.
3. It must run for a week with no mains power and no network.
4. Nothing in it may require a proprietary cloud account to function.

| # | Part | Purpose | Unit USD | Notes |
|---|------|---------|---------:|-------|
| 1 | Piezo disc element, 27 mm | Hydrophone transducer | 0.50 | Sold as a buzzer element. The cheapest honest hydrophone there is. |
| 2 | Shielded microphone cable, 3 m | Signal run to the bank | 3.00 | Shielding matters more than conductor quality here. |
| 3 | Polyurethane potting compound | Waterproofing the element | 4.00 | Epoxy is stiffer and damps the element; polyurethane keeps sensitivity. |
| 4 | JFET preamp (2N5457 + passives) | Impedance matching | 3.00 | A piezo into a low-impedance input loses all its bass. This part is not optional. |
| 5 | ESP32-S3, 8 MB PSRAM | Capture, features, edge inference | 8.00 | PSRAM is required to hold an audio buffer. The plain ESP32 will not do. |
| 6 | microSD module + 32 GB card | Local storage of raw audio | 7.00 | Raw audio never leaves the pond unless the farmer sends it. |
| 7 | DS18B20, waterproof | Water temperature | 3.00 | Also needed to compute un-ionised ammonia. |
| 8 | Analogue pH probe + interface board | pH | 25.00 | Needs recalibration monthly; budget buffer sachets per node. |
| 9 | Galvanic dissolved-oxygen probe | DO | 80.00 | **The cost driver — see below.** |
| 10 | Turbidity sensor | Turbidity | 10.00 | Cheap, and useful mostly for flagging turnover after rain. |
| 11 | SIM800L GSM module | SMS out, farmer reply in | 6.00 | 2G. Coverage in rural Oyo is 2G long before it is anything else. |
| 12 | 10 W solar panel + charge controller | Power | 18.00 | |
| 13 | 18650 cells ×4 + holder + BMS | Storage | 9.00 | Sized for five days without sun. |
| 14 | IP65 enclosure, float, mounting | Housing | 12.00 | |
| 15 | Consumables (glands, heatshrink, fixings) | | 5.00 | |
| | **Total per node** | | **≈ 193.50** | |

Fifteen nodes ≈ **USD 2,900**, plus roughly 15% for spares and failures in
year one.

## The dissolved-oxygen problem

Item 9 is 41% of the node. It is also the sensor the system most depends on,
because DO is what separates "this pond is sick" from "this pond is
suffocating", and getting that separation wrong is the failure that would
lose a farmer their stock.

Optical DO probes are stable and accurate and cost upwards of USD 150.
Galvanic probes cost less and drift, needing membrane and electrolyte service
every few months. Neither is something a farmer replaces casually.

Three options will be tested in Q1 and the result published either way:

- **A.** One galvanic probe per node. Simple, expensive, drifts.
- **B.** One shared probe per cluster of three to four ponds, read on a round,
  with the node interpolating between visits. Cheaper, coarser in time.
- **C.** No DO probe. Infer hypoxia from the acoustic signature of surface
  gulping, which is loud, distinctive, and exactly what the hydrophone is
  already listening to — validated against a probe during the pilot, then
  dropped if it does not hold up.

Option C would take the node under USD 120 and is the most interesting
scientific question in the hardware. It is also the one most likely to fail,
which is why it is tested against a probe rather than assumed.

## Ammonia

No ISE ammonia probe is specified. Field-grade ones cost more than the rest of
the node combined and foul quickly in pond water. The pilot uses standard
colorimetric sachet tests read by the farmer during routine rounds, with total
ammonia nitrogen entered by SMS or by the extension officer's phone. The code
converts TAN to un-ionised ammonia using measured pH and temperature
(`pondsentinel/water.py`), which is the number that actually matters and which
very few farm-level systems bother to compute.

This is a deliberate choice to put a human in the loop where the hardware is
weak, rather than to pretend a cheap sensor is good enough.
