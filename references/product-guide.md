# FCL Product Selection Guide

Run `products` for the live catalog and prices; this guide maps a sequencing
need to the right `product_code`. Prices below are the catalog list as of the
last check — always trust the live `products` output for current pricing.

## Decision guide

| You have / want | Product | code | Price | Notes |
|---|---|---|---|---|
| A **whole plasmid** / cloning construct (≤ ~30 kb), no primers | Full-Length Plasmid Sequencing | `FLPS001` | £12 | Whole-plasmid read; "no primers needed". The default for verifying a construct. |
| A **single, clonal PCR amplicon** (> ~300 bp), want a consensus | PCR Amplicon Sequencing | `PAS001` | £12 | Assumes ONE product per sample. **Not** for mixed PCR products / libraries. |
| A **PCR library / non-clonal mix**, OR **short fragments** (< 300 bp, down to ~50 bp), OR full-length library reads | PCR Library Sequencing | `PLS001` | £30 | Premium library-prep service. Longer turnaround (< 7 days). Submit at **equal concentrations, 400 fmol in 20 µL nuclease-free water**; ~1000 reads/sample. |
| **Short-read NGS** (Illumina replacement), 200–250 bp reads, fast | Short Read 50k | `SR50K` | £60 | Turnaround < 7 days (target ~3). |
| **Top up account credit** to pay / share across accounts | Virtual Card Credit | `VC001` | £0.01 | Not a sequencing service — buys virtual-card balance. |

## How to choose — quick logic

1. **Plasmid?** → `FLPS001`.
2. **PCR product?**
   - One clean band, you just want its sequence → `PAS001`.
   - A library / multiple products, or any fragment **< 300 bp**, or you need
     full-length library reads → `PLS001`.
3. **Want short-read NGS-style data** (not Sanger/whole-plasmid) → `SR50K`.
4. **Just adding money** to the account → `VC001`.

## Clarifying questions to ask the user before picking

- What's the molecule — a **plasmid**, a **PCR product**, or a **library**?
- If PCR: is it **a single clonal product** or a **mix/library**? What's the
  **fragment size** (the < 300 bp cutoff routes plasmid-style amplicon vs
  library service)?
- How many samples, and roughly what **size / concentration**? (PLS001 has a
  strict 400 fmol / 20 µL submission spec.)
- Any **turnaround** constraints? (PLS001 and SR50K quote < 7 days.)

When the answer is unambiguous, recommend the single best `product_code` and
proceed to `cart`. When it's genuinely ambiguous (e.g. "a PCR product" with
unknown clonality/size), ask the one disambiguating question rather than
guessing — the wrong service can waste the run.
