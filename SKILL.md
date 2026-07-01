---
name: full-circle-labs
description: >
  Submit samples to Full Circle Labs (FCL) for sequencing via their ordering API
  (api.fcl.bio). Use when a user wants to: browse FCL products / sequencing
  services and prices; check virtual-card balances or drop-off points; build a
  priced cart of samples; place and pay for an order; or track an order and
  download its assembled FASTA sequences. Key terms: "Full Circle Labs", "FCL",
  "submit samples", "order sequencing", "fcl.bio", "product code", "virtual
  card", "cart", "place an order", "order status", "download FASTA / assembled
  sequences". Requires an FCL_API_KEY. Placing an order spends real money — this
  skill always prices the cart first and never charges without explicit
  confirmation. Full Circle Labs is a UK-only service (UK drop-off points, GBP
  pricing, UK shipping); do not use it for US-based projects unless they
  explicitly need to place an order with the UK lab.
---

# Full Circle Labs ordering API

This skill wraps the **Full Circle Labs ordering API** (`https://api.fcl.bio/v1`)
behind one CLI, `query.py <command>`, covering the full sample-submission flow:

| Command | API call | What it does |
|---|---|---|
| `products` | `GET /products` | List sequencing services with `code`, `name`, price (all pages) |
| `cards` | `GET /virtual_cards` | List payment cards and balances |
| `dropoff-points` | `GET /dropoff_points` | List **usable** drop-off locations; `--near` ranks by distance |
| `cart` | `POST /cart` | Build a **priced** cart — **no charge**; `--show` (GET) / `--clear` (DELETE) |
| `order` | `POST /orders` | Place and **pay** — **charges the card; requires `--confirm`** (pre-flight checks cart + balance) |
| `orders` | `GET /orders` | List your orders (latest first), with filters |
| `status` | `GET /orders/{number}` | Track an order; `--watch` polls to completion |
| `fasta` | `GET /orders/{number}/fasta` | Fetch the JSON sequences and write a real `sequences.fasta` |

The two write steps are split on purpose: `cart` returns the total
(`total_gross_gbp_p`) and a `cart_id` without moving money, and `order` is the
only billing step. See `references/product-guide.md` (which product to pick),
`references/ordering.md` (cart + order), and `references/catalog-and-tracking.md`
(read endpoints + status/FASTA) before building a payload.

> This skill is corrected against Full Circle Labs' official API `REFERENCE`
> (their `interact-with-fcl-api` plugin): real cursor pagination, `GET`/`DELETE
> /cart`, the documented 409 error codes, `product_quantity == sample count`, and
> the `/fasta` JSON→FASTA shape all follow that ground truth.

> **Scope — UK only.** Full Circle Labs is a UK service: drop-off points are UK
> institutions, pricing is in GBP, and turnaround/logistics assume UK shipping.
> **Do not use this skill for US-based projects** unless they explicitly need to
> place an order with the UK lab — for routine US sequencing, use a US provider.

> The FCL API is described by the vendor as **experimental — breaking changes
> will occur**. If a request fails with a schema error, re-check the live docs
> at https://docs.fcl.bio/docs/api/quickstart and the per-product required
> fields, then pass extra sample fields via `--samples-file` (see below).

## Setup

- **Auth:** a bearer token must be in the environment as **`FCL_API_KEY`**
  (`FULL_CIRCLE_API_KEY` also works). Generate one in the FCL web app — toolbox
  icon → **API Keys** → name it → **Add**; it is shown **only once**, so store it
  in a `.env` file, your shell, or the `env` block of `~/.claude/settings.json`.
  Every live call needs it; `--dry-run` does not.
- **No install step.** The skill is **stdlib-only** (uses `urllib`), so it runs
  under the system `python3` with no venv, `pip`, or `uv`. (This is the one place
  it differs from the `boltz` skill, which needs a third-party SDK.)
- **Output:** `fasta` writes under `$FCL_OUTPUT_DIR/<order_number>/` (defaults to
  `./fcl-orders/<order_number>/` when unset).
- **Base URL** defaults to `https://api.fcl.bio/v1`; override with `--base-url`
  or `$FCL_BASE_URL` (e.g. a staging host).

## Running

> Replace `SKILL_DIR_PATH` with the absolute path of the directory containing
> this SKILL.md. Run from that directory so `query.py` can import `fcl_client`.

```bash
cd SKILL_DIR_PATH && python3 query.py <command> [flags]
```

Every command accepts `--dry-run` (print the exact request — method, path, body —
and exit without any network call). Read commands and `cart` are safe to run
freely; `order` is the only command that spends money.

## Helping the user choose — products and drop-off points

This skill is meant to **guide the selection**, not just relay raw lists.

### Choosing a product

Use `references/product-guide.md` (a decision guide built from the live catalog).
In short: a **plasmid** → `FLPS001`; a **single clonal PCR amplicon** (>300 bp)
→ `PAS001`; a **PCR library / non-clonal mix or fragments <300 bp** → `PLS001`;
**short-read NGS** → `SR50K`; **account top-up** → `VC001`. When the molecule type,
clonality, or fragment size is ambiguous, ask the one disambiguating question
before picking — the wrong service can waste the run. Always confirm the live
price with `products`.

### Choosing a drop-off point (location-aware, automatic)

Default behaviour: **auto-pick the nearest physical drop-off and confirm it**,
rather than dumping all ~38 sites.

1. Run `dropoff-points --near auto`. This geolocates the user's IP (via
   ipinfo.io) and prints the nearest sites with a `distance_km` column, plus
   mail-in options (Courier / Royal Mail / Imperial Internal Mail) and any sites
   whose coordinates aren't on file.
2. **Propose the top result** to the user (e.g. "closest is Victoria House,
   ~1.2 km — use it, or name another?") and let them override. Never silently
   commit a drop-off id into an order; the user picks or approves.
3. **If they're far from every site** (the command flags this when the nearest is
   >200 km, e.g. the user is outside the UK) or they're **mailing**, leave
   `dropoff_point_id` unset on the order (mail-in), or use a mail-in option id.

Notes: pass explicit coordinates with `--near "LAT,LON"` if IP geolocation is
wrong or the samples ship from a different address than the user's current
location; `--limit N` controls how many nearest sites are shown (default 8);
`--json` returns the ranked structure. Distances come from a curated coordinate
table (`dropoff_locations.json`) matched to the live list by site id, so a site
FCL adds later still appears — just unranked until its coordinates are added.

## MANDATORY: price the cart, then confirm before paying

`POST /orders` charges a real payment card. For **every** order, follow this
sequence and never skip the confirmation:

1. Run **`cart`** to build the cart. It returns `cart_id` and
   `total_gross_gbp_p` and creates **no charge**.
2. Run **`cards`** and note the chosen card's `balance_gbp_p`.
3. **Show the user** the total, the card, and the sample list, and **wait for
   explicit approval.**
4. Only then run **`order --cart-id … --card-id … --confirm`**.

As a backstop, `order` **refuses to run without `--confirm`**: without it the
command prints the request body and exits non-zero instead of charging. Never
add `--confirm` on the user's behalf without their go-ahead.

## Examples

```bash
# 1) Browse products and pick a code (e.g. FLPS001)
cd SKILL_DIR_PATH && python3 query.py products

# 2) Check card balances, and find the NEAREST drop-off (auto-geolocates you)
cd SKILL_DIR_PATH && python3 query.py cards
cd SKILL_DIR_PATH && python3 query.py dropoff-points --near auto
#    …or from explicit coordinates / a shipping address location:
cd SKILL_DIR_PATH && python3 query.py dropoff-points --near "51.5085,-0.1257"

# 3) Build a priced cart from sample names (no charge). Note the cart_id + total.
cd SKILL_DIR_PATH && python3 query.py cart --product-code FLPS001 \
  --sample "Sample 1" --sample "Sample 2" --sample "Sample 3"

#    …or from a file (CSV header row / one-name-per-line .txt / .json with extra fields):
cd SKILL_DIR_PATH && python3 query.py cart --product-code FLPS001 --samples-file samples.csv

# 4) Place the order — ONLY after showing the total and getting approval.
cd SKILL_DIR_PATH && python3 query.py order --cart-id <CART_ID> --card-id <CARD_ID> --confirm

# 5) Track the order and download assembled sequences when ready
cd SKILL_DIR_PATH && python3 query.py status --number <ORDER_NUMBER>
cd SKILL_DIR_PATH && python3 query.py fasta  --number <ORDER_NUMBER>
```

## Samples input

`cart` accepts samples from repeatable `--sample NAME` flags and/or a
`--samples-file`:

- **`.txt`** — one sample name per line.
- **`.csv`** — a header row; each row becomes a sample object keyed by column
  name (blank cells dropped). Use this when a product needs per-sample fields
  beyond `name` (e.g. `concentration`, `volume_ul`). A single-column file is
  treated as names.
- **`.json`** — an array of sample objects, or `{"samples": [...]}`. The escape
  hatch for any product-specific schema.

`product_quantity` is always the number of samples — the API requires them to
match, so the CLI derives it (there is no override). Add a per-sample `length`
(bp) via `--samples-file` (a `length` CSV column or JSON field) to improve QC.

## Output and interpretation

- `products` / `cards` / `dropoff-points` / `orders` print a table (or raw JSON
  with `--json`); prices/balances render in GBP from the `*_gbp_p` pence fields.
- `cart` prints `cart_id`, `product_quantity`, `unit_price`, and `total_gross`.
  Lead with the total when reporting back to the user.
- `order` prints the order `number` and `payment_status` on success — capture the
  number for `status`/`fasta`.
- `status` prints a summary (fulfillment/payment status, whether results are
  ready); `--watch` polls until fulfilled/partially_fulfilled/canceled.
- `fasta` writes a real `sequences.fasta` (the endpoint returns JSON, which the
  CLI formats into FASTA) and reports the record count.

## Things to get right

- **Money lives in pence.** All API fields end in `_gbp_p` and are integer pence;
  the CLI renders GBP for display but the raw values stay in pence.
- **Reference products by `code`** (e.g. `FLPS001`), not by `id` or `name`.
  `VC001` (account credit) **cannot** be ordered via the API — top up on the website.
- **`product_quantity` must equal the sample count** (enforced by the CLI).
- **Mailing vs drop-off:** `dropoff_point_id: null` = standard postal delivery.
  `dropoff-points` lists only `enabled` sites and flags `reduced_emissions` (green) ones.
- **One cart per account.** FCL keeps a single cart: `POST /cart` replaces it,
  `GET /cart` reads it (`cart --show`), `DELETE /cart` clears it (`cart --clear`),
  and placing an order consumes it. Build the cart **immediately before** `order`;
  a mismatched `--cart-id` fails with `cart_id_conflict`. The `order` pre-flight
  catches this and `insufficient_balance` **before** charging.
- **Errors** return a documented `code` (e.g. `insufficient_balance`,
  `missing_billing_address`, `cart_id_conflict`); the CLI maps these to plain
  guidance. Note the body shape varies — sometimes `{"error": {"code": …}}`,
  sometimes `{"code": …}`.

## Provenance

Structured after the Cultivarium `boltz` skill (same `query.py <command>` CLI
shape, env-var key, `--dry-run`, and price-then-confirm billing gate), but
implemented stdlib-only against the FCL REST API since FCL ships no SDK. Built
from the FCL API docs at https://docs.fcl.bio/docs/api/quickstart.
