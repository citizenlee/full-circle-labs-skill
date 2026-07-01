# FCL Catalog and Tracking Reference

The read-only endpoints: the catalog you consult before ordering (`products`,
`cards`, `dropoff-points`) and the post-order endpoints (`orders`, `status`,
`fasta`). None of these spend money. All list endpoints use **cursor
pagination** — responses are `{"items": [...], "next": "<cursor>|null"}`, and the
CLI follows `next` to fetch every page automatically.

## Catalog

### `products` (`GET /products`)

Available sequencing services. Each item includes `id`, `name`, `code`,
`description`, and `price_gbp_p` (pence). **Order by `code`** (e.g. `FLPS001`).
`VC001` (Virtual Card Credit) cannot be ordered via the API.

- `--json` for the raw response (the table derives a GBP `price_gbp` column).

### `cards` (`GET /virtual_cards`)

Payment cards. Fields: `id`, `owner_email`, `label`, `balance_gbp_p` (pence). Use
the `id` as `--card-id` when ordering; the `order` pre-flight checks the balance
covers the cart `total_gross_gbp_p`.

### `dropoff-points` (`GET /dropoff_points`)

Drop-off locations, each with `id`, `name`, `enabled`, `reduced_emissions`. The
CLI lists only **`enabled: true`** sites and shows the `reduced_emissions` (green)
flag. Pass a site `id` as `--dropoff-point-id` on `order`; **for postal delivery
leave it unset** (`dropoff_point_id: null`). `--near auto|LAT,LON` ranks physical
sites by distance and lists mail-in options separately.

## Tracking

### `orders` (`GET /orders`)

List your orders (latest first). Filters: `--status` (comma-separated
`fulfillment_status`), `--card`, `--number` (partial match). Columns: `number`,
`fulfillment_status`, `payment_status`, `product_id`, `placed_time`.

### `status` (`GET /orders/{number}`)

Order status. Prints a summary (fulfillment/payment status, whether results are
ready); `--json` for the full record. Fulfillment flow:
`on_hold → unfulfilled → partially_fulfilled / fulfilled` (or `canceled`).

```bash
python3 query.py status --number <ORDER_NUMBER>            # one-shot summary
python3 query.py status --number <ORDER_NUMBER> --watch    # poll to completion
```

`--watch` polls (`--interval`, default 300s; `--max-wait`, default 24h) until a
terminal fulfillment state.

### `fasta` (`GET /orders/{number}/fasta`)

**The endpoint returns JSON, not a FASTA file** — an array of
`{"sample_name", "length", "sequence"}`, available only once the order is
`fulfilled`/`partially_fulfilled`. The CLI formats it into a real FASTA file at
`$FCL_OUTPUT_DIR/<number>/sequences.fasta` (or `./fcl-orders/<number>/…`) and
reports the record count.

```bash
python3 query.py fasta --number <ORDER_NUMBER>
# writes sequences.fasta; prints path + sequence count
```

If results aren't ready the endpoint returns `409` — the CLI prints a clear
"results not ready, check `status --watch`" message rather than a raw error.
Also exposed on the order record once ready: `results_download_url` (a direct
file link that **expires after 24 hours**).
