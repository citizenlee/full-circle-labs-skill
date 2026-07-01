# FCL Ordering Reference — cart and order

The two write steps of the sample-submission flow. **Build the cart first** (it
prices the order with no charge), surface the total, get the user's approval,
then place the order.

## Step 1 — `cart` (`POST /cart`) — priced, no charge

Creates a cart for one product and a set of samples, and returns its price.
**No money moves at this step.**

Flags:

- `--product-code` (required when building) — e.g. `FLPS001`. From `products`
  (the `code` field), not the `id`. `VC001` (account credit) can't be ordered.
- `--sample NAME` — a sample name; repeat for each sample.
- `--samples-file PATH` — `.txt` (one name/line), `.csv` (header row → per-sample
  fields), or `.json` (array of objects, or `{"samples": [...]}`). Add a `length`
  (bp) column/field to improve QC.
- `--show` — `GET /cart`: print the current cart (404 → "no active cart").
- `--clear` — `DELETE /cart`: discard the current cart.
- `--json` — raw response instead of the summary.

`product_quantity` is always the sample count (the API requires equality), so
there is no override flag.

Request body (matches the FCL docs example):

```json
{
  "product_code": "FLPS001",
  "product_quantity": 3,
  "items": {
    "samples": [
      { "name": "Another one" },
      { "name": "One more" },
      { "name": "Sample 293847" }
    ]
  }
}
```

Response fields used: `id` (the `cart_id`), `product_quantity`,
`total_gross_gbp_p` (price in pence). Report `total_gross` to the user in GBP.

Per-product required sample fields: some products may require more than `name`
(e.g. concentration, volume, organism). The flat `--sample` flags only set
`name`; for anything richer pass a `--samples-file` (CSV columns or JSON
objects) so each sample object carries the extra keys verbatim.

## Step 2 — `order` (`POST /orders`) — the only billing step

Places the order against a cart and **charges** the payment card.

**Guardrails:**

- `order` **refuses to run without `--confirm`** — without it, it prints the
  request body and exits non-zero. Never supply `--confirm` without the user's
  explicit approval of the total.
- **Pre-flight (before charging):** the CLI reads `GET /cart` and the card
  balance and aborts if the `--cart-id` doesn't match the current cart
  (`cart_id_conflict`) or the balance is below the total (`insufficient_balance`).
  Skip with `--no-preflight`.

> **One cart per account.** FCL keeps a single cart: `POST /cart` replaces it,
> `GET /cart` (`cart --show`) reads it, `DELETE /cart` (`cart --clear`) discards
> it, and placing an order consumes it. Build the cart right before `order` and
> pass the id it returns; a second `cart` call (even for another product) replaces
> the current one, and ordering a stale `--cart-id` fails with `cart_id_conflict`.

Flags:

- `--cart-id` (required) — the `id` returned by `cart`.
- `--card-id` (required for `virtual_card`) — a virtual card `id` from `cards`.
- `--payment-method` — defaults to `virtual_card`.
- `--dropoff-point-id` — a drop-off location `id`; **omit when mailing samples**.
- `--bag-code` — only if applicable.
- `--no-preflight` — skip the pre-charge cart-match + balance check.
- `--confirm` — required to actually charge and place the order.
- `--json` — raw response instead of the summary.

**Documented order errors (HTTP 409 `code`):** `cart_not_found`,
`cart_id_conflict`, `virtual_card_not_found`, `insufficient_balance`,
`missing_billing_address` (set a billing address in the web app — no API for it),
`invalid_virtual_card_payment` (VC001 via API). The CLI maps each to plain
guidance.

Request body:

```json
{
  "payment_method": "virtual_card",
  "payment_virtual_card_id": "CQ8CPF",
  "cart_id": "<cart_id_from_step_1>",
  "dropoff_point_id": null,
  "bag_code": null
}
```

Response: `number` — the order number. Capture it for `status` and `fasta`.

## Recommended sequence

```bash
# 1. price it (no charge)
python3 query.py cart --product-code FLPS001 --sample "S1" --sample "S2"
#    -> cart_id + total_gross_gbp_p

# 2. confirm a card can cover it
python3 query.py cards
#    -> pick a card id with sufficient balance_gbp_p

# 3. show the user total + card + samples, get approval, THEN:
python3 query.py order --cart-id <CART_ID> --card-id <CARD_ID> --confirm
#    -> order number
```
