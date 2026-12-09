# Catalog search evaluation

## V2 hypothesis recorded before evaluation

A single bounded score component for equivalent catalog phrases should recover
queries whose wording differs from product descriptions. V1 ranks safety goggles
for `hard hat with vents` through the literal word `vents`. The combination of
`hard hat` and `vents` should give the vented safety helmet stronger alias
evidence than either a plain helmet or goggles.

V2 adds up to `0.30` to the v1 score, proportional to the share of recognized
query concepts that appear under a different form in the product document. The
controlled vocabulary covers hard hats and safety helmets, ventilation, door
bells, measuring tapes, and coaxial cables. Each concept contributes once and
matching is independent of product IDs. All v1 weights, the candidate floor,
and the selection threshold and margin carry forward. The prediction is higher
top-1 and top-5 accuracy with zero lost v1 hits and zero incorrect automatic
selections on the supplied pairs.

## Results

| Run | Top-1 | Top-5 | Correct automatic selections | Clarification | No results |
| --- | ---: | ---: | ---: | ---: | ---: |
| Starter keyword search | 10/20 | 12/20 | — | — | — |
| Hybrid v1 | 13/20 | 13/20 | 11 | 4 | 5 |
| Hybrid v2 | 14/20 | 14/20 | 11 | 4 | 5 |

Top-1 and top-5 are measured from the ranked candidates before the selection
policy runs. The starter returns rankings only. [Baseline evidence](baseline.json),
[v1 evidence](v1.json), and [v2 evidence](v2.json).

V2 recovered one top-1 and top-5 result and retained every v1 hit. For `hard
hat with vents`, v1 returned goggles (`P-0051`) at `0.16090325`. V2 ranks the
vented helmet (`P-0049`) first at `0.30`, the goggles second at `0.16090325`,
and the plain helmet (`P-0048`) third at `0.15`. The best score remains below
the `0.53` selection threshold, so the system still asks the user to choose.
Every query retained its v1 decision and decision reason. V2 is the application
default on that evidence. The 20 supplied pairs informed the hypothesis and
were reused for comparison, so the observed gain is in-sample.

## Predictions on all 20 supplied pairs

Each run column shows the first returned ID. Parentheses give the expected
item's rank when it appeared below first. A dash means the run returned no
candidates. Full top-five lists and score components are in the evidence above.

| Query | Expected ID | Starter top-1 | V1 top-1 | V2 top-1 |
| --- | --- | --- | --- | --- |
| `hex bolt m12 50` | `P-0001` | `P-0001` | `P-0001` | `P-0001` |
| `FST-HB-M12X50` | `P-0001` | `P-0001` | `P-0001` | `P-0001` |
| `18 watt led panel` | `P-0032` | `P-0032` | `P-0032` | `P-0032` |
| `heavy duty galvanised hex bolt m12` | `P-0002` | `P-0002` | `P-0002` | `P-0002` |
| `CBL-PVC-25` | `P-0011` | `P-0011` | `P-0011` | `P-0011` |
| `mcb 63 amp c curve` | `P-0024` | `P-0024` | `P-0024` | `P-0024` |
| `armoured cable 6mm` | `P-0022` | `P-0013` (2) | `P-0022` | `P-0022` |
| `brass cable gland pg16` | `P-0018` | `P-0018` | `P-0018` | `P-0018` |
| `TORQMAX` | `P-0043` | `P-0042` (2) | `P-0043` | `P-0043` |
| `wd40` | `P-0055` | — | `P-0055` | `P-0055` |
| `elcb` | `P-0026` | — | — | — |
| `hard hat with vents` | `P-0049` | `P-0016` (10) | `P-0051` | `P-0049` |
| `rust loosener can` | `P-0055` | `P-0061` | — | — |
| `disposable hand protection` | `P-0050` | `P-0029` | `P-0029` | `P-0029` |
| `fluorescent worker jacket` | `P-0052` | — | — | — |
| `spike arrestor for switchboard` | `P-0029` | `P-0002` (7) | — | — |
| `dynabolt` | `P-0007` | — | — | — |
| `tape measure 5m` | `P-0041` | `P-0041` | `P-0041` | `P-0041` |
| `8 way distribution board` | `P-0028` | `P-0028` | `P-0028` | `P-0028` |
| `steel toe boots size 7` | `P-0053` | `P-0053` | `P-0053` | `P-0053` |

## Named misses

- **Starter top-1** included `armoured cable 6mm` and `TORQMAX` (both
  recovered in the top five), `wd40`, `elcb`, `hard hat with vents`,
  `rust loosener can`, `disposable hand protection`, `fluorescent worker jacket`,
  `spike arrestor for switchboard`, and `dynabolt`. The last eight were also
  top-five misses.
- **Hybrid v1 top-1 and top-5** missed `elcb`, `hard hat with vents`,
  `rust loosener can`, `disposable hand protection`, `fluorescent worker jacket`,
  `spike arrestor for switchboard`, and `dynabolt`.
- **Hybrid v2 top-1 and top-5** missed `elcb`, `rust loosener can`,
  `disposable hand protection`, `fluorescent worker jacket`,
  `spike arrestor for switchboard`, and `dynabolt`.
