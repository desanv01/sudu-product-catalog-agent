# Product Catalog Research Agent — write-up

## 1. Scoring and automatic selection

I chose a small local index because the starter has 63 products. A query uses cosine similarity over binary unigram and bigram TF-IDF features from the name, code and description. The ranker combines that with the fraction of unique query tokens found in the name, code and full product text. Normalization preserves dimensions, decimal values and variant suffixes.

```text
0.45 × TF-IDF cosine
+ 0.30 × name coverage + 0.10 × code coverage + 0.20 × full-text coverage
+ 0.55 × exact name + 0.95 × exact code + 1.20 × exact ID
+ up to 0.30 × alternate-phrase coverage (v2 only)
```

The exact-match terms are binary. V2 adds a bounded contribution from equivalent industrial phrases that use different forms in the query and product document. It recognizes wording such as *hard hat* and *safety helmet*. It assigns a score without mapping queries to product IDs.

The candidate floor is 0.15. Ordinary auto-selection requires a score of at least 0.53 and a lead of at least 0.11. The ranker gives an exact ID precedence and asks when an exact code or shared name remains ambiguous. The numbers are policy thresholds on a composite score. The trade-off is extra clarification for some correct top-ranked hits. With `Cable Gland PG16`, choosing the first row by score could ship the wrong material because the nylon and brass products share that name. The tool offers both so the clerk can choose.

## 2. What I verified about the starter

I ran the original Python `CatalogService` against all 20 supplied pairs and checked its category filtering, duplicate names, string identifiers and missing values. The `cable` query restricted to `Fasteners` returned ten `Cables & Wiring` products. The service computes a filtered list for logging, then calls a keyword index that ranks every product. The adapter reads copied catalog rows and checks candidate eligibility during ranking. The same constrained query returns no candidates through hybrid search. The original source, catalog and evaluation inputs are preserved. [Recorded starter probes](eval/baseline.json)

## 3. Before and after

| Run | Top-1 | Top-5 |
|---|---:|---:|
| Starter keyword | 10/20 | 12/20 |
| Hybrid v1 | 13/20 | 13/20 |
| Hybrid v2 | 14/20 | 14/20 |

**V1 misses:** `elcb`, `hard hat with vents`, `rust loosener can`, `disposable hand protection`, `fluorescent worker jacket`, `spike arrestor for switchboard`, and `dynabolt`.

**V2 misses:** `elcb`, `rust loosener can`, `disposable hand protection`, `fluorescent worker jacket`, `spike arrestor for switchboard`, and `dynabolt`.

The one scoring change moved `hard hat with vents` from safety goggles to the vented helmet. The selection policy still asks for confirmation. The other 19 top-1 outcomes held, including the remaining misses. These measurements use the supplied set and informed the tuning decision. [Per-query comparison](eval/RESULTS.md)

## 4. Product IDs and the tool budget

`add_to_shortlist` checks model-supplied identifiers against the selected product. Text queries must resolve through catalog search. For an ambiguous item, `get_product_details` checks that the requested ID was offered and that the conversation advanced to a user reply. A batch resumes only after verification of its current choice. The tool re-reads resolved IDs from the catalog before committing quantities, and a repeated request ID cannot apply the update again. Tests cover invented IDs and real IDs that the tool did not offer.

Search omits full descriptions and keeps up to five brief options. Details returns the chosen product’s price, stock and clipped description. Shortlist pages omit descriptions and carry totals for the entire shortlist. Tool responses are bounded at serialization, where punctuation and escaping count toward the 2,000-character limit. An unpriced item has no line total and stays visible beside the known subtotal.

## 5. One improvement

I would add a small reviewed supplier terminology table with independently written assessment queries. Several remaining misses use terms that never appear in the descriptions. I would measure whether those entries improve top-1 retrieval and the correctness of automatic selection while distinguishing similar electrical devices that a buyer may refer to loosely.
