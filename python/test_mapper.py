from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

PYTHON_DIR = Path(__file__).resolve().parent
FIXTURES_DIR = PYTHON_DIR.parent / "fixtures"
if str(PYTHON_DIR) not in sys.path:
    sys.path.insert(0, str(PYTHON_DIR))

from mapper import default_seller_from_env, map_stripe_invoice_to_en16931, pick_output_format  # noqa: E402


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


class StripeMapperTests(unittest.TestCase):
    def test_german_b2b_invoice_maps_to_zugferd(self):
        inv = load_fixture("stripe_invoice_de.json")
        mapped = map_stripe_invoice_to_en16931(inv, default_seller_from_env({}))

        self.assertEqual(pick_output_format(inv, "auto"), "zugferd_en16931")
        self.assertEqual(mapped["invoice_number"], "INV-2026-1042")
        self.assertEqual(mapped["type_code"], "380")
        self.assertEqual(mapped["buyer"]["vat_id"], "DE298765432")
        self.assertEqual(len(mapped["line_items"]), 2)
        self.assertEqual(mapped["line_total_amount"], 274.0)
        self.assertEqual(mapped["tax_total_amount"], 52.06)
        self.assertEqual(mapped["grand_total_amount"], 326.06)
        self.assertEqual(mapped["tax_breakdown"][0]["category_code"], "S")
        self.assertEqual(mapped["tax_breakdown"][0]["vat_rate"], 19.0)

    def test_french_b2b_invoice_maps_to_facturx_with_siret(self):
        inv = load_fixture("stripe_invoice_fr.json")
        mapped = map_stripe_invoice_to_en16931(inv, default_seller_from_env({}))

        self.assertEqual(pick_output_format(inv, "auto"), "facturx_en16931")
        self.assertEqual(mapped["buyer"]["registration_id"], "73282932000074")
        self.assertEqual(mapped["buyer"]["vat_id"], "FR40303265045")
        self.assertEqual(mapped["line_total_amount"], 299.0)
        self.assertEqual(mapped["tax_total_amount"], 59.8)
        self.assertEqual(mapped["grand_total_amount"], 358.8)

    def test_reverse_charge_maps_to_peppol_ae(self):
        inv = load_fixture("stripe_invoice_reverse_charge.json")
        mapped = map_stripe_invoice_to_en16931(inv, default_seller_from_env({}))

        self.assertEqual(pick_output_format(inv, "auto"), "peppol_bis_3")
        self.assertEqual(mapped["line_items"][0]["vat_category"], "AE")
        self.assertEqual(mapped["line_items"][0]["vat_rate"], 0.0)
        self.assertEqual(mapped["tax_breakdown"][0]["category_code"], "AE")
        self.assertIn("Reverse charge", mapped["tax_breakdown"][0]["exemption_reason"])
        self.assertEqual(mapped["tax_total_amount"], 0.0)
        self.assertEqual(mapped["grand_total_amount"], 499.0)

    def test_leitweg_id_selects_xrechnung_ubl(self):
        inv = copy.deepcopy(load_fixture("stripe_invoice_de.json"))
        inv["metadata"]["buyer_reference"] = "991-12345-73"
        self.assertEqual(pick_output_format(inv, "auto"), "xrechnung_ubl")

    def test_negative_total_maps_to_credit_note_381(self):
        inv = copy.deepcopy(load_fixture("stripe_invoice_de.json"))
        inv["total"] = -32606
        inv["lines"]["data"][0]["amount"] = -19900
        inv["lines"]["data"][1]["amount"] = -7500
        mapped = map_stripe_invoice_to_en16931(inv, default_seller_from_env({}))

        self.assertEqual(mapped["type_code"], "381")
        self.assertEqual(mapped["grand_total_amount"], 326.06)

    def test_tax_inclusive_three_by_ten_eur_avoids_br_co_15(self):
        inv = load_fixture("stripe_invoice_de_tax_inclusive.json")
        mapped = map_stripe_invoice_to_en16931(inv, default_seller_from_env({}))

        self.assertEqual(pick_output_format(inv, "auto"), "xrechnung_ubl")
        self.assertEqual(mapped["seller"]["contact_phone"], "+49 30 55501920")
        self.assertEqual(mapped["line_items"][0]["unit_price"], 8.4)
        self.assertEqual(mapped["line_items"][0]["line_total"], 25.2)
        self.assertEqual(mapped["tax_basis_total_amount"], 25.2)
        self.assertEqual(mapped["tax_total_amount"], 4.79)
        self.assertEqual(mapped["grand_total_amount"], 29.99)


if __name__ == "__main__":
    unittest.main()
