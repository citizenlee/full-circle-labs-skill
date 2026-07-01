#!/usr/bin/env python3
"""Unit tests for the pure helpers in the full-circle-labs skill.

Run with the system python (no deps):  python3 test_query.py
Or:  python3 -m pytest test_query.py
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import fcl_client as fc
import query


class LoadSamplesTests(unittest.TestCase):
    def test_names_from_flags(self) -> None:
        self.assertEqual(query.load_samples(["A", "B"], None),
                         [{"name": "A"}, {"name": "B"}])

    def test_txt_file_one_per_line(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "s.txt"
            p.write_text("S1\n S2 \n\nS3\n", encoding="utf-8")
            self.assertEqual(query.load_samples(None, str(p)),
                             [{"name": "S1"}, {"name": "S2"}, {"name": "S3"}])

    def test_json_array_with_extra_fields(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "s.json"
            p.write_text(json.dumps([{"name": "S1", "volume_ul": 20}, {"name": "S2"}]), encoding="utf-8")
            self.assertEqual(query.load_samples(None, str(p)),
                             [{"name": "S1", "volume_ul": 20}, {"name": "S2"}])

    def test_json_wrapped_in_samples_key(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "s.json"
            p.write_text(json.dumps({"samples": [{"name": "S1"}]}), encoding="utf-8")
            self.assertEqual(query.load_samples(None, str(p)), [{"name": "S1"}])

    def test_csv_with_header_keeps_columns(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "s.csv"
            p.write_text("name,concentration\nS1,10\nS2,\n", encoding="utf-8")
            self.assertEqual(query.load_samples(None, str(p)),
                             [{"name": "S1", "concentration": "10"}, {"name": "S2"}])

    def test_csv_single_name_column(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "s.csv"
            p.write_text("name\nS1\nS2\n", encoding="utf-8")
            self.assertEqual(query.load_samples(None, str(p)), [{"name": "S1"}, {"name": "S2"}])

    def test_flags_and_file_merge(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "s.txt"
            p.write_text("S2\n", encoding="utf-8")
            self.assertEqual(query.load_samples(["S1"], str(p)), [{"name": "S1"}, {"name": "S2"}])


class CartPayloadTests(unittest.TestCase):
    def test_quantity_always_equals_sample_count(self) -> None:
        payload = query.build_cart_payload("FLPS001", [{"name": "A"}, {"name": "B"}, {"name": "C"}])
        self.assertEqual(payload, {
            "product_code": "FLPS001",
            "product_quantity": 3,
            "items": {"samples": [{"name": "A"}, {"name": "B"}, {"name": "C"}]},
        })

    def test_length_field_passes_through(self) -> None:
        payload = query.build_cart_payload("FLPS001", [{"name": "A", "length": 4500}])
        self.assertEqual(payload["items"]["samples"][0]["length"], 4500)

    def test_requires_samples(self) -> None:
        with self.assertRaises(SystemExit):
            query.build_cart_payload("FLPS001", [])

    def test_requires_product_code(self) -> None:
        with self.assertRaises(SystemExit):
            query.build_cart_payload("", [{"name": "A"}])


class OrderPayloadTests(unittest.TestCase):
    def test_full_body(self) -> None:
        payload = query.build_order_payload("CART1", "CARD1", "virtual_card", None, None)
        self.assertEqual(payload, {
            "payment_method": "virtual_card",
            "payment_virtual_card_id": "CARD1",
            "cart_id": "CART1",
            "dropoff_point_id": None,
            "bag_code": None,
        })

    def test_optional_fields_passthrough(self) -> None:
        payload = query.build_order_payload("CART1", "CARD1", "virtual_card", "DP1", "BAG9")
        self.assertEqual(payload["dropoff_point_id"], "DP1")
        self.assertEqual(payload["bag_code"], "BAG9")

    def test_virtual_card_requires_card_id(self) -> None:
        with self.assertRaises(SystemExit):
            query.build_order_payload("CART1", None, "virtual_card", None, None)

    def test_requires_cart_id(self) -> None:
        with self.assertRaises(SystemExit):
            query.build_order_payload("", "CARD1", "virtual_card", None, None)


class ClientHelperTests(unittest.TestCase):
    def test_fmt_gbp_p(self) -> None:
        self.assertEqual(fc.fmt_gbp_p(1234), "£12.34")
        self.assertEqual(fc.fmt_gbp_p(0), "£0.00")
        self.assertEqual(fc.fmt_gbp_p(None), "")

    def test_extract_items_variants(self) -> None:
        self.assertEqual(fc.extract_items({"items": [1, 2]}), [1, 2])
        self.assertEqual(fc.extract_items([1, 2]), [1, 2])
        self.assertEqual(fc.extract_items(None), [])
        self.assertEqual(fc.extract_items({"nothing": 1}), [])

    def test_extract_items_next_cursor_shape(self) -> None:
        self.assertEqual(fc.extract_items({"items": [1, 2], "next": "cur"}), [1, 2])


class ReferenceCorrectionTests(unittest.TestCase):
    """Corrections made against FCL's authoritative REFERENCE.md."""

    def test_fasta_records_to_text(self) -> None:
        recs = [{"sample_name": "Plasmid A", "length": 8415, "sequence": "ATGC" * 20},
                {"sample_name": "Plasmid B", "sequence": "GG"}]
        out = fc.fasta_records_to_text(recs)
        self.assertTrue(out.startswith(">Plasmid A length=8415\n"))
        self.assertIn(">Plasmid B\nGG\n", out)
        # sequence wrapped at 70 cols -> the 80-char seq spans two lines
        self.assertIn("ATGC" * 17 + "AT\n", out)

    def test_fasta_empty(self) -> None:
        self.assertEqual(fc.fasta_records_to_text([]), "")

    def test_error_code_and_hint(self) -> None:
        exc = fc.FCLError(409, "Conflict", '{"error": {"code": "insufficient_balance"}}')
        self.assertEqual(fc.error_code(exc), "insufficient_balance")
        self.assertIn("balance is too low", fc.friendly_error(exc))

    def test_friendly_error_401(self) -> None:
        self.assertIn("authentication failed", fc.friendly_error(fc.FCLError(401, "Unauthorized", "")))

    def test_friendly_error_unknown(self) -> None:
        self.assertIsNone(fc.friendly_error(fc.FCLError(500, "Server Error", "oops")))


class GeoTests(unittest.TestCase):
    def test_haversine_known_distance(self) -> None:
        # Charing Cross -> Crick Institute is ~2.6 km; allow a loose band.
        d = fc.haversine_km(51.5085, -0.1257, 51.5317, -0.1285)
        self.assertTrue(2.0 < d < 3.2, f"unexpected distance {d}")

    def test_haversine_zero(self) -> None:
        self.assertAlmostEqual(fc.haversine_km(51.5, -0.1, 51.5, -0.1), 0.0, places=6)

    def test_resolve_origin_latlon(self) -> None:
        lat, lon, label = fc.resolve_origin("51.5085,-0.1257")
        self.assertAlmostEqual(lat, 51.5085)
        self.assertAlmostEqual(lon, -0.1257)
        self.assertIn("51.5085", label)

    def test_resolve_origin_bad(self) -> None:
        with self.assertRaises(SystemExit):
            fc.resolve_origin("not-a-coord")

    def test_curated_table_loads(self) -> None:
        coords = fc.load_dropoff_coords()
        self.assertIn("HJPWR4", coords)  # UCL Cruciform
        self.assertEqual(coords["9WG24W"]["type"], "mail_method")  # Royal Mail
        self.assertNotIn("_comment", coords)

    def test_rank_dropoffs_splits_and_sorts(self) -> None:
        coords = {
            "M1": {"name": "Royal Mail", "type": "mail_method"},
            "A1": {"name": "Near", "city": "London", "lat": 51.520, "lon": -0.126},
            "A2": {"name": "Far", "city": "Bristol", "lat": 51.456, "lon": -2.602},
            "U1": {"name": "Unknown", "city": "?", "lat": None, "lon": None},
        }
        items = [{"id": "A2", "name": "Far"}, {"id": "M1", "name": "Royal Mail"},
                 {"id": "A1", "name": "Near"}, {"id": "U1", "name": "Unknown"},
                 {"id": "X9", "name": "NotInTable"}]
        ranked, methods, unranked = query.rank_dropoffs(items, coords, (51.5085, -0.1257, "London"))
        self.assertEqual([r["id"] for r in ranked], ["A1", "A2"])  # nearest first
        self.assertLess(ranked[0]["distance_km"], ranked[1]["distance_km"])
        self.assertEqual([m["id"] for m in methods], ["M1"])
        self.assertEqual({u["id"] for u in unranked}, {"U1", "X9"})  # null coords + untracked id


if __name__ == "__main__":
    unittest.main(verbosity=2)
