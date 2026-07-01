# full-circle-labs skill

A [Claude Code](https://claude.com/claude-code) skill that drives the
[Full Circle Labs](https://fullcirclelabs.bio) sequencing ordering API
(`api.fcl.bio`) end-to-end — browse products, price a cart, place and pay for an
order, then track it and download the assembled sequences.

One CLI, `query.py <command>`, with a deliberate safety design: the only step
that spends money (`order`) **refuses to run without an explicit `--confirm`**,
and every command supports `--dry-run` to preview the exact request first.

> **Scope — UK only.** Full Circle Labs is a UK service (UK drop-off points, GBP
> pricing, UK shipping). Don't use it for US-based projects unless they
> explicitly need to order from the UK lab.

## Commands

| Command | API call | What it does |
|---|---|---|
| `products` | `GET /products` | List sequencing services with `code`, `name`, price |
| `cards` | `GET /virtual_cards` | List payment cards and balances |
| `dropoff-points` | `GET /dropoff_points` | List usable drop-off locations; `--near` ranks by distance |
| `cart` | `POST /cart` | Build a **priced** cart — **no charge**; `--show` / `--clear` |
| `order` | `POST /orders` | Place and **pay** — **charges the card; requires `--confirm`** |
| `orders` | `GET /orders` | List your orders (latest first), with filters |
| `status` | `GET /orders/{n}` | Track an order; `--watch` polls to completion |
| `fasta` | `GET /orders/{n}/fasta` | Fetch the JSON sequences and write a real `sequences.fasta` |

## Highlights

- **Confirm gate + dry-run** — cost is always surfaced and approved before money moves.
- **Order pre-flight** — checks the cart matches and the card covers the total, so
  `cart_id_conflict` / `insufficient_balance` / `missing_billing_address` surface
  *before* the charge.
- **Product guidance** — maps the experiment (plasmid / amplicon / library / NGS) to
  the right product code (`references/product-guide.md`).
- **Location-aware drop-off** — `dropoff-points --near auto` geolocates you and ranks
  the ~38 UK sites by real distance instead of dumping a flat list.
- **Correct API details** — cursor pagination, `GET`/`DELETE /cart`, documented 409/401
  error codes mapped to plain guidance, and the `/fasta` JSON→FASTA shape all follow
  Full Circle Labs' official API reference.
- **Stdlib-only** — no third-party dependencies; runs under the system `python3`.

## Setup

Generate an API key in the FCL web app (toolbox → **API Keys** — shown once), then
expose it to Claude Code as `FCL_API_KEY`:

```jsonc
// ~/.claude/settings.json  (or a project .claude/settings.json)
{ "env": { "FCL_API_KEY": "your-key-here" } }
```

## Usage

```bash
# 1. browse products and pick a code (e.g. FLPS001)
python3 query.py products

# 2. check card balances; find the nearest drop-off (auto-geolocates you)
python3 query.py cards
python3 query.py dropoff-points --near auto

# 3. build a PRICED cart (no charge) — note the cart_id + total
python3 query.py cart --product-code FLPS001 --sample "Sample 1" --sample "Sample 2"

# 4. place the order — only after reviewing the total (charges the card)
python3 query.py order --cart-id <CART_ID> --card-id <CARD_ID> --confirm

# 5. track it and download sequences when ready
python3 query.py status --number <ORDER_NUMBER> --watch
python3 query.py fasta  --number <ORDER_NUMBER>
```

Every command accepts `--dry-run` (print the request, make no call) and `--json`.

## Tests

```bash
python3 test_query.py
```

## Layout

- `query.py` — the CLI (one subcommand per workflow step)
- `fcl_client.py` — stdlib HTTP client, pagination, error mapping, GBP/FASTA formatting
- `dropoff_locations.json` — curated coordinates for distance-ranking drop-off points
- `references/` — product selection, ordering, and catalog/tracking guides
- `SKILL.md` — the skill manifest Claude Code loads

## Relationship to the official FCL plugin

Full Circle Labs publishes an official, docs-oriented plugin at
[Full-Circle-Labs/fcl-ai-skills](https://github.com/Full-Circle-Labs/fcl-ai-skills).
This skill takes a different shape — a deterministic CLI with code-enforced billing
guardrails — and is corrected against that plugin's API reference as ground truth.

## License

MIT — see [LICENSE](LICENSE).
