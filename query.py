#!/usr/bin/env python3
"""Command-line wrapper for the Full Circle Labs ordering API.

One CLI, one subcommand per step of the sample-submission workflow::

    query.py products           # GET  /products        list sequencing services + prices
    query.py cards              # GET  /virtual_cards    list payment cards + balances
    query.py dropoff-points     # GET  /dropoff_points   list drop-off locations
    query.py cart               # POST /cart             build a PRICED cart (no charge)
    query.py order              # POST /orders           place + pay (CHARGES; needs --confirm)
    query.py status             # GET  /orders/{number}  track an order
    query.py fasta              # GET  /orders/{number}/fasta   download assembled sequences

The two write steps are deliberately split so cost is always surfaced before
money moves: ``cart`` creates a priced cart and returns its ``total_gross_gbp_p``
without charging; ``order`` is the only billing step and refuses to run without
``--confirm``. Every command supports ``--dry-run`` (print the request, make no
call). Authentication is read from ``FCL_API_KEY``.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path
from typing import Any

import fcl_client as fc


# --------------------------------------------------------------------------- #
# Sample / payload construction (pure functions; unit-tested)
# --------------------------------------------------------------------------- #


def load_samples(sample_args: list[str] | None, samples_file: str | None) -> list[dict[str, Any]]:
    """Build the ``items.samples`` list from repeatable ``--sample`` flags and/or a file.

    Each ``--sample NAME`` becomes ``{"name": NAME}``. ``--samples-file`` accepts:

    - ``.json``: an array of sample objects, or ``{"samples": [...]}`` — the
      escape hatch for product-specific fields beyond ``name``.
    - ``.csv``: a header row; every row becomes a sample object keyed by column
      name (blank cells dropped). A lone unnamed column is treated as ``name``.
    - ``.txt`` / other: one sample name per line.
    """
    samples: list[dict[str, Any]] = [{"name": s} for s in (sample_args or [])]
    if samples_file:
        samples.extend(_parse_samples_file(Path(samples_file)))
    return samples


def _parse_samples_file(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise SystemExit(f"--samples-file not found: {path}")
    suffix = path.suffix.lower()
    if suffix == ".json":
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            loaded = loaded.get("samples", loaded.get("items"))
        if not isinstance(loaded, list):
            raise SystemExit("--samples-file JSON must be an array or {\"samples\": [...]}")
        return [s if isinstance(s, dict) else {"name": str(s)} for s in loaded]
    if suffix == ".csv":
        return _parse_samples_csv(path)
    return [{"name": line.strip()} for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _parse_samples_csv(path: Path) -> list[dict[str, Any]]:
    with open(path, newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    if not rows:
        return []
    header = [h.strip() for h in rows[0]]
    # A single unnamed/"name"-less column => treat every value as a sample name.
    if len(header) == 1:
        key = header[0] if header[0].lower() in {"name", "sample", "sample_name"} else "name"
        body = rows[1:] if header[0].lower() in {"name", "sample", "sample_name"} else rows
        return [{key: r[0].strip()} for r in body if r and r[0].strip()]
    out: list[dict[str, Any]] = []
    for row in rows[1:]:
        rec = {header[i]: row[i].strip() for i in range(min(len(header), len(row))) if row[i].strip()}
        if rec:
            out.append(rec)
    return out


def build_cart_payload(product_code: str, samples: list[dict[str, Any]]) -> dict[str, Any]:
    """Assemble the POST /cart body.

    REFERENCE requires ``product_quantity`` to equal the sample count, so it is
    always derived (no override) rather than accepted as a flag.
    """
    if not product_code:
        raise SystemExit("--product-code is required")
    if not samples:
        raise SystemExit("provide at least one sample via --sample or --samples-file")
    return {
        "product_code": product_code,
        "product_quantity": len(samples),
        "items": {"samples": samples},
    }


def build_order_payload(cart_id: str, card_id: str | None, payment_method: str,
                        dropoff_point_id: str | None, bag_code: str | None) -> dict[str, Any]:
    """Assemble the POST /orders body. ``dropoff_point_id`` / ``bag_code`` default to null."""
    if not cart_id:
        raise SystemExit("--cart-id is required")
    if payment_method == "virtual_card" and not card_id:
        raise SystemExit("--card-id is required for payment_method=virtual_card")
    return {
        "payment_method": payment_method,
        "payment_virtual_card_id": card_id,
        "cart_id": cart_id,
        "dropoff_point_id": dropoff_point_id,
        "bag_code": bag_code,
    }


# --------------------------------------------------------------------------- #
# Shared command setup
# --------------------------------------------------------------------------- #


def _resolve_call(args: argparse.Namespace) -> tuple[str, str]:
    """Return ``(api_key, base_url)``; exit 2 with guidance if the key is missing.

    ``--dry-run`` short-circuits before this is reached, so a missing key never
    blocks a dry run.
    """
    api_key = fc.resolve_api_key()
    if not api_key:
        sys.stderr.write(fc.MISSING_KEY_MESSAGE + "\n")
        raise SystemExit(2)
    return api_key, fc.resolve_base_url(args.base_url)


def _emit_items(items: list[Any], columns: list[str], as_json: bool) -> None:
    """Print a list of records as JSON (``--json``) or a fixed-width table."""
    if as_json:
        print(json.dumps(items, indent=2))
    else:
        fc.print_table([i for i in items if isinstance(i, dict)], columns)


# --------------------------------------------------------------------------- #
# Read commands
# --------------------------------------------------------------------------- #


def cmd_products(args: argparse.Namespace) -> int:
    """GET /products — available sequencing services with codes and prices (all pages)."""
    if args.dry_run:
        print(json.dumps({"method": "GET", "path": "/products", "paginate": "next cursor"}, indent=2))
        return 0
    api_key, base_url = _resolve_call(args)
    items = fc.paginate("GET", base_url, "/products", api_key)
    for item in items:
        if isinstance(item, dict) and "price_gbp" not in item:
            item["price_gbp"] = fc.fmt_gbp_p(item.get("price_gbp_p"))
    _emit_items(items, ["code", "name", "price_gbp", "id", "description"], args.json)
    return 0


def cmd_cards(args: argparse.Namespace) -> int:
    """GET /virtual_cards — payment cards and their balances (all pages)."""
    if args.dry_run:
        print(json.dumps({"method": "GET", "path": "/virtual_cards", "paginate": "next cursor"}, indent=2))
        return 0
    api_key, base_url = _resolve_call(args)
    items = fc.paginate("GET", base_url, "/virtual_cards", api_key)
    for item in items:
        if isinstance(item, dict) and "balance_gbp" not in item:
            item["balance_gbp"] = fc.fmt_gbp_p(item.get("balance_gbp_p"))
    # REFERENCE: card fields are id, owner_email, label, balance_gbp_p.
    _emit_items(items, ["id", "label", "owner_email", "balance_gbp"], args.json)
    return 0


FAR_KM = 200.0  # beyond this, treat the user as not near any physical site (mail instead)


def rank_dropoffs(items: list[dict[str, Any]], coords: dict[str, dict[str, Any]],
                  origin: tuple[float, float, str]) -> tuple[list[dict], list[dict], list[dict]]:
    """Split live drop-off items into (ranked-by-distance, mail-methods, unranked).

    Each live item is matched to the curated table by ``id``. Items with known
    coordinates are returned sorted nearest-first with a ``distance_km`` field;
    shipping methods and coordinate-less sites are returned separately.
    """
    lat0, lon0, _label = origin
    ranked: list[dict[str, Any]] = []
    methods: list[dict[str, Any]] = []
    unranked: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        meta = coords.get(item.get("id"), {})
        row = {"id": item.get("id"), "name": item.get("name"), "city": meta.get("city", ""),
               "reduced_emissions": item.get("reduced_emissions")}
        if meta.get("type") == "mail_method":
            methods.append(row)
        elif meta.get("lat") is not None and meta.get("lon") is not None:
            row["distance_km"] = round(fc.haversine_km(lat0, lon0, meta["lat"], meta["lon"]), 1)
            ranked.append(row)
        else:
            unranked.append(row)
    ranked.sort(key=lambda r: r["distance_km"])
    return ranked, methods, unranked


def _enabled_dropoffs(items: list[Any]) -> list[dict[str, Any]]:
    """Keep only usable drop-off points (REFERENCE: only ``enabled: true`` can be used)."""
    return [i for i in items if isinstance(i, dict) and i.get("enabled", True)]


def cmd_dropoff_points(args: argparse.Namespace) -> int:
    """GET /dropoff_points — usable drop-off locations; with --near, rank by distance from you."""
    if args.dry_run:
        action: dict[str, Any] = {"method": "GET", "path": "/dropoff_points", "paginate": "next cursor"}
        if args.near:
            action["near"] = args.near
        print(json.dumps(action, indent=2))
        return 0
    api_key, base_url = _resolve_call(args)
    items = _enabled_dropoffs(fc.paginate("GET", base_url, "/dropoff_points", api_key))
    if not args.near:
        _emit_items(items, ["id", "name", "reduced_emissions"], args.json)
        return 0
    origin = fc.resolve_origin(args.near)
    ranked, methods, unranked = rank_dropoffs(items, fc.load_dropoff_coords(), origin)
    if args.json:
        print(json.dumps({"origin": {"lat": origin[0], "lon": origin[1], "label": origin[2]},
                          "ranked": ranked, "mail_methods": methods, "unranked": unranked}, indent=2))
        return 0
    sys.stderr.write(f"[fcl] ranking usable drop-off points by distance from {origin[2]} "
                     f"({origin[0]:.4f},{origin[1]:.4f})\n")
    top = ranked[: args.limit] if args.limit else ranked
    fc.print_table(top, ["distance_km", "id", "name", "city", "reduced_emissions"])
    if ranked and ranked[0]["distance_km"] > FAR_KM:
        print(f"\nNearest physical site is {ranked[0]['distance_km']} km away — you appear to be far "
              "from all drop-off points. If you're not near one, MAIL your samples instead: leave "
              "dropoff unset, or use a mail-in option below.")
    if methods:
        print("\nMail-in options (not geographic):")
        fc.print_table(methods, ["id", "name"])
    if unranked:
        print("\nNot distance-ranked (no coordinates on file):")
        fc.print_table(unranked, ["id", "name", "city"])
    return 0


# --------------------------------------------------------------------------- #
# cart — priced, NO charge
# --------------------------------------------------------------------------- #


def _print_cart(result: Any, sample_count: int | None = None) -> None:
    """Print a human summary of a cart record."""
    cart_id = fc.getval(result, "id")
    total = fc.getval(result, "total_gross_gbp_p")
    unit = fc.getval(result, "product_unit_price_gbp_p")
    print(f"cart_id:           {cart_id}")
    print(f"product_quantity:  {fc.getval(result, 'product_quantity')}")
    if sample_count is not None:
        print(f"samples:           {sample_count}")
    if unit is not None:
        print(f"unit_price:        {fc.fmt_gbp_p(unit)}")
    print(f"total_gross:       {fc.fmt_gbp_p(total)}  ({total} pence)")
    print("\nNo charge yet. Review the total and a card balance (`cards`), then place the order:")
    print(f"  query.py order --cart-id {cart_id} --card-id <CARD_ID> --confirm")


def cmd_cart(args: argparse.Namespace) -> int:
    """POST /cart — build a priced cart (no charge); or --show (GET) / --clear (DELETE)."""
    if args.show:
        if args.dry_run:
            print(json.dumps({"method": "GET", "path": "/cart"}, indent=2))
            return 0
        api_key, base_url = _resolve_call(args)
        try:
            result = fc.request_json("GET", base_url, "/cart", api_key)
        except fc.FCLError as exc:
            if exc.status == 404:
                print("(no active cart)")
                return 0
            raise
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            _print_cart(result)
        return 0
    if args.clear:
        if args.dry_run:
            print(json.dumps({"method": "DELETE", "path": "/cart"}, indent=2))
            return 0
        api_key, base_url = _resolve_call(args)
        fc.request("DELETE", base_url, "/cart", api_key)
        print("cart cleared.")
        return 0

    samples = load_samples(args.sample, args.samples_file)
    payload = build_cart_payload(args.product_code, samples)
    if args.dry_run:
        print(json.dumps({"method": "POST", "path": "/cart", "body": payload}, indent=2))
        return 0
    api_key, base_url = _resolve_call(args)
    sys.stderr.write(f"[fcl] building cart: product={args.product_code} samples={len(samples)}\n")
    result = fc.request_json("POST", base_url, "/cart", api_key, body=payload)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        _print_cart(result, sample_count=len(samples))
    return 0


# --------------------------------------------------------------------------- #
# order — the ONLY billing step
# --------------------------------------------------------------------------- #


def _preflight_order(base_url: str, api_key: str, args: argparse.Namespace) -> None:
    """Best-effort checks before charging: cart matches, and the card covers the total.

    Catches the two most common documented 409s (``cart_id_conflict``,
    ``insufficient_balance``) *before* money moves, using the `GET /cart` and
    `GET /virtual_cards` read endpoints. Raises ``SystemExit`` to abort.
    """
    try:
        cart = fc.request_json("GET", base_url, "/cart", api_key)
    except fc.FCLError as exc:
        if exc.status == 404:
            raise SystemExit("no active cart to order — build one with `cart` immediately before ordering.")
        return  # other read errors are non-fatal; the order call will surface them
    current_id = fc.getval(cart, "id")
    if current_id and current_id != args.cart_id:
        raise SystemExit(
            f"--cart-id {args.cart_id} != current cart {current_id}. FCL keeps one cart per account; "
            "rebuild the cart right before ordering and use the id it returns (avoids cart_id_conflict).")
    total = fc.getval(cart, "total_gross_gbp_p")
    if args.payment_method != "virtual_card" or total is None:
        return
    try:
        cards = fc.paginate("GET", base_url, "/virtual_cards", api_key)
    except fc.FCLError:
        return
    card = next((c for c in cards if fc.getval(c, "id") == args.card_id), None)
    bal = fc.getval(card, "balance_gbp_p") if card else None
    if isinstance(bal, int) and bal < total:
        raise SystemExit(
            f"card {args.card_id} balance {fc.fmt_gbp_p(bal)} < cart total {fc.fmt_gbp_p(total)} — "
            "top up at fcl.bio or use another card (avoids insufficient_balance).")
    if isinstance(bal, int):
        sys.stderr.write(f"[fcl] pre-flight OK: total {fc.fmt_gbp_p(total)} <= card balance {fc.fmt_gbp_p(bal)}\n")


def cmd_order(args: argparse.Namespace) -> int:
    """POST /orders — place and PAY for an order. Charges the card; requires --confirm."""
    payload = build_order_payload(args.cart_id, args.card_id, args.payment_method,
                                  args.dropoff_point_id, args.bag_code)
    if args.dry_run:
        print(json.dumps({"method": "POST", "path": "/orders", "body": payload}, indent=2))
        return 0
    if not args.confirm:
        sys.stderr.write(
            "REFUSING to place order: this CHARGES the payment card. Re-run with --confirm once the "
            "user has approved the total. The exact request body is printed below (also via --dry-run).\n"
        )
        print(json.dumps({"method": "POST", "path": "/orders", "body": payload}, indent=2))
        return 2
    api_key, base_url = _resolve_call(args)
    if not args.no_preflight:
        _preflight_order(base_url, api_key, args)
    sys.stderr.write(f"[fcl] PLACING ORDER (charges card {args.card_id}): cart={args.cart_id}\n")
    sys.stderr.flush()
    result = fc.request_json("POST", base_url, "/orders", api_key, body=payload)
    number = fc.getval(result, "number")
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"order placed. number: {number}  (payment: {fc.getval(result, 'payment_status')})")
        print(f"track with:  query.py status --number {number} --watch")
    return 0


# --------------------------------------------------------------------------- #
# status / fasta
# --------------------------------------------------------------------------- #


# REFERENCE fulfillment flow: on_hold -> unfulfilled -> partially_fulfilled/fulfilled (or canceled).
TERMINAL_FULFILLMENT = {"fulfilled", "partially_fulfilled", "canceled"}


def _print_order_summary(order: Any) -> None:
    """Print a concise human summary of an order record."""
    url = fc.getval(order, "results_download_url")
    print(f"order:              {fc.getval(order, 'number')}")
    print(f"fulfillment_status: {fc.getval(order, 'fulfillment_status')}")
    print(f"payment_status:     {fc.getval(order, 'payment_status')}")
    print(f"samples:            {len(fc.getval(order, 'samples') or [])}")
    print(f"results_ready:      {'yes' if url else 'no'}")
    if url:
        print(f"download sequences: query.py fasta --number {fc.getval(order, 'number')}")


def cmd_status(args: argparse.Namespace) -> int:
    """GET /orders/{number} — order status; with --watch, poll until fulfilled/canceled."""
    path = f"/orders/{args.number}"
    if args.dry_run:
        print(json.dumps({"method": "GET", "path": path, "watch": args.watch}, indent=2))
        return 0
    api_key, base_url = _resolve_call(args)
    started = time.time()
    result: Any = None
    while True:
        result = fc.request_json("GET", base_url, path, api_key)
        fs = fc.getval(result, "fulfillment_status")
        if not args.json:
            _print_order_summary(result)
        if not args.watch or fs in TERMINAL_FULFILLMENT:
            break
        if time.time() - started > args.max_wait:
            sys.stderr.write(f"[fcl] still '{fs}' after {args.max_wait}s — stopping watch\n")
            break
        sys.stderr.write(f"[fcl] order {args.number} status={fs}; polling again in {args.interval}s\n")
        sys.stderr.flush()
        time.sleep(args.interval)
    if args.json:
        print(json.dumps(result, indent=2))
    return 0


def cmd_orders(args: argparse.Namespace) -> int:
    """GET /orders — list your orders (latest first), with optional filters."""
    query: dict[str, Any] = {}
    if args.status:
        query["fulfillment_status"] = args.status
    if args.card:
        query["payment_virtual_card"] = args.card
    if args.number:
        query["number"] = args.number
    if args.dry_run:
        print(json.dumps({"method": "GET", "path": "/orders", "query": query, "paginate": "next cursor"}, indent=2))
        return 0
    api_key, base_url = _resolve_call(args)
    items = fc.paginate("GET", base_url, "/orders", api_key, query=query)
    _emit_items(items, ["number", "fulfillment_status", "payment_status", "product_id", "placed_time"], args.json)
    return 0


def cmd_fasta(args: argparse.Namespace) -> int:
    """GET /orders/{number}/fasta — fetch the JSON sequences and write proper FASTA.

    The endpoint returns a JSON array ``[{sample_name, length, sequence}]`` (only
    once the order is fulfilled/partially_fulfilled), which this formats into a
    real ``sequences.fasta`` file.
    """
    path = f"/orders/{args.number}/fasta"
    out_dir = fc.resolve_output_dir(args.output_dir) / str(args.number)
    dest = out_dir / "sequences.fasta"
    if args.dry_run:
        print(json.dumps({"method": "GET", "path": path, "dest": str(dest)}, indent=2))
        return 0
    api_key, base_url = _resolve_call(args)
    try:
        records = fc.request_json("GET", base_url, path, api_key)
    except fc.FCLError as exc:
        if exc.status == 409:
            sys.stderr.write(f"[fcl] no sequences for order {args.number} yet — results are only available once "
                             "the order is fulfilled/partially_fulfilled. Check `status --number "
                             f"{args.number} --watch`.\n")
            return 1
        raise
    if not isinstance(records, list):
        records = fc.extract_items(records)
    text = fc.fasta_records_to_text(records)
    out_dir.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8")
    if args.json:
        print(json.dumps(records, indent=2))
    else:
        print(json.dumps({"number": args.number, "path": str(dest),
                          "sequences": len(records), "bytes": len(text)}, indent=2))
    return 0


# --------------------------------------------------------------------------- #
# Argument parser
# --------------------------------------------------------------------------- #


def _add_base_url(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--base-url", help="Override API base URL (default $FCL_BASE_URL or "
                        f"{fc.DEFAULT_BASE_URL}).")
    parser.add_argument("--dry-run", action="store_true", help="Print the request and exit; make no API call.")


def build_parser() -> argparse.ArgumentParser:
    """Construct the top-level parser with one subcommand per workflow step."""
    parser = argparse.ArgumentParser(description="Submit samples to Full Circle Labs via the ordering API.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("products", help="List available products (sequencing services) and prices.")
    p.add_argument("--json", action="store_true", help="Emit raw JSON instead of a table.")
    _add_base_url(p)
    p.set_defaults(func=cmd_products)

    p = sub.add_parser("cards", help="List virtual payment cards and balances.")
    p.add_argument("--json", action="store_true", help="Emit raw JSON instead of a table.")
    _add_base_url(p)
    p.set_defaults(func=cmd_cards)

    p = sub.add_parser("dropoff-points", help="List usable drop-off locations; --near ranks them by distance.")
    p.add_argument("--near", help="Rank by distance from a location: 'auto' (geolocate your IP) or 'LAT,LON'.")
    p.add_argument("--limit", type=int, default=8, help="With --near, show this many nearest sites (default 8).")
    p.add_argument("--json", action="store_true", help="Emit raw JSON instead of a table.")
    _add_base_url(p)
    p.set_defaults(func=cmd_dropoff_points)

    p = sub.add_parser("cart", help="Build a PRICED cart (no charge); or --show / --clear the current cart.")
    p.add_argument("--product-code", help="Product code, e.g. FLPS001 (see `products`). Required when building.")
    p.add_argument("--sample", action="append", help="Sample name. Repeat per sample.")
    p.add_argument("--samples-file", help="Samples from .json (objects, e.g. name+length), .csv (header row), "
                   "or .txt (one name/line). Use this to add per-sample `length` (bp) for QC.")
    p.add_argument("--show", action="store_true", help="GET /cart — show the current cart instead of building.")
    p.add_argument("--clear", action="store_true", help="DELETE /cart — clear the current cart.")
    p.add_argument("--json", action="store_true", help="Emit raw JSON instead of a summary.")
    _add_base_url(p)
    p.set_defaults(func=cmd_cart)

    p = sub.add_parser("order", help="Place and PAY for an order (charges the card; requires --confirm).")
    p.add_argument("--cart-id", required=True, help="Cart id returned by `cart` (must match the current cart).")
    p.add_argument("--card-id", help="Virtual card id to charge (see `cards`). Required for virtual_card.")
    p.add_argument("--payment-method", default="virtual_card", help="Payment method (default virtual_card).")
    p.add_argument("--dropoff-point-id", help="Drop-off location id (omit / null = standard postal delivery).")
    p.add_argument("--bag-code", help="Bag code, if applicable.")
    p.add_argument("--no-preflight", action="store_true",
                   help="Skip the pre-charge cart-match + balance check.")
    p.add_argument("--confirm", action="store_true", help="Required to actually charge and place the order.")
    p.add_argument("--json", action="store_true", help="Emit raw JSON instead of a summary.")
    _add_base_url(p)
    p.set_defaults(func=cmd_order)

    p = sub.add_parser("orders", help="List your orders (latest first), with optional filters.")
    p.add_argument("--status", help="Filter by fulfillment_status (comma-separated).")
    p.add_argument("--card", help="Filter by payment virtual-card id.")
    p.add_argument("--number", help="Partial order-number match.")
    p.add_argument("--json", action="store_true", help="Emit raw JSON instead of a table.")
    _add_base_url(p)
    p.set_defaults(func=cmd_orders)

    p = sub.add_parser("status", help="Track an order by its number; --watch polls to completion.")
    p.add_argument("--number", required=True, help="Order number returned by `order`.")
    p.add_argument("--watch", action="store_true", help="Poll until fulfilled/partially_fulfilled/canceled.")
    p.add_argument("--interval", type=int, default=300, help="Seconds between polls with --watch (default 300).")
    p.add_argument("--max-wait", type=int, default=86400, help="Give up watching after this many seconds.")
    p.add_argument("--json", action="store_true", help="Emit the raw order JSON.")
    _add_base_url(p)
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("fasta", help="Fetch assembled sequences (JSON) and write a FASTA file.")
    p.add_argument("--number", required=True, help="Order number.")
    p.add_argument("--output-dir", help="Output root (default $FCL_OUTPUT_DIR or ./fcl-orders).")
    p.add_argument("--json", action="store_true", help="Also print the raw JSON records.")
    _add_base_url(p)
    p.set_defaults(func=cmd_fasta)

    return parser


def main() -> int:
    """Parse arguments and dispatch to the selected command handler."""
    args = build_parser().parse_args()
    try:
        return args.func(args)
    except fc.FCLError as exc:
        hint = fc.friendly_error(exc)
        if hint:
            sys.stderr.write(f"[fcl] {hint}\n")
        else:
            sys.stderr.write(f"[fcl] API error: {exc}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
