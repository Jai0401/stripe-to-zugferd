import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { defaultSellerFromEnv, mapStripeInvoiceToEN16931, pickOutputFormat } from "../src/mapper.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FIXTURES_DIR = path.resolve(__dirname, "../../fixtures");

function loadFixture(name) {
  return JSON.parse(fs.readFileSync(path.join(FIXTURES_DIR, name), "utf8"));
}

test("maps German B2B Stripe invoice (19% MwSt) to ZUGFeRD 2.5", () => {
  const stripeInv = loadFixture("stripe_invoice_de.json");
  const mapped = mapStripeInvoiceToEN16931(stripeInv, defaultSellerFromEnv({}));

  assert.equal(pickOutputFormat(stripeInv, "auto"), "zugferd_en16931");
  assert.equal(mapped.invoice_number, "INV-2026-1042");
  assert.equal(mapped.type_code, "380");
  assert.equal(mapped.buyer.vat_id, "DE298765432");
  assert.equal(mapped.line_items.length, 2);
  assert.equal(mapped.line_total_amount, 274);
  assert.equal(mapped.tax_total_amount, 52.06);
  assert.equal(mapped.grand_total_amount, 326.06);
  assert.equal(mapped.tax_breakdown[0].category_code, "S");
  assert.equal(mapped.tax_breakdown[0].vat_rate, 19);
});

test("maps French B2B Stripe invoice (20% TVA + SIRET) to Factur-X 1.09", () => {
  const stripeInv = loadFixture("stripe_invoice_fr.json");
  const mapped = mapStripeInvoiceToEN16931(stripeInv, defaultSellerFromEnv({}));

  assert.equal(pickOutputFormat(stripeInv, "auto"), "facturx_en16931");
  assert.equal(mapped.buyer.registration_id, "73282932000074");
  assert.equal(mapped.buyer.vat_id, "FR40303265045");
  assert.equal(mapped.line_total_amount, 299);
  assert.equal(mapped.tax_total_amount, 59.8);
  assert.equal(mapped.grand_total_amount, 358.8);
});

test("maps cross-border EU Reverse Charge Stripe invoice to Peppol BIS 3.0", () => {
  const stripeInv = loadFixture("stripe_invoice_reverse_charge.json");
  const mapped = mapStripeInvoiceToEN16931(stripeInv, defaultSellerFromEnv({}));

  assert.equal(pickOutputFormat(stripeInv, "auto"), "peppol_bis_3");
  assert.equal(mapped.line_items[0].vat_category, "AE");
  assert.equal(mapped.line_items[0].vat_rate, 0);
  assert.equal(mapped.tax_breakdown[0].category_code, "AE");
  assert.match(mapped.tax_breakdown[0].exemption_reason, /Reverse charge/i);
  assert.equal(mapped.tax_total_amount, 0);
  assert.equal(mapped.grand_total_amount, 499);
});

test("selects XRechnung UBL automatically for valid German Leitweg-ID", () => {
  const stripeInv = loadFixture("stripe_invoice_de.json");
  stripeInv.metadata.buyer_reference = "991-12345-73";
  assert.equal(pickOutputFormat(stripeInv, "auto"), "xrechnung_ubl");
});

test("maps negative Stripe invoice total to EN 16931 credit note (381)", () => {
  const stripeInv = loadFixture("stripe_invoice_de.json");
  stripeInv.total = -32606;
  stripeInv.lines.data[0].amount = -19900;
  stripeInv.lines.data[1].amount = -7500;
  const mapped = mapStripeInvoiceToEN16931(stripeInv, defaultSellerFromEnv({}));

  assert.equal(mapped.type_code, "381");
  assert.equal(mapped.grand_total_amount, 326.06);
});

test("handles tax-inclusive 3x10 EUR Stripe invoice cleanly without BR-CO-15 mismatch", () => {
  const stripeInv = loadFixture("stripe_invoice_de_tax_inclusive.json");
  const mapped = mapStripeInvoiceToEN16931(stripeInv, defaultSellerFromEnv({}));

  assert.equal(pickOutputFormat(stripeInv, "auto"), "xrechnung_ubl");
  assert.equal(mapped.seller.contact_phone, "+49 30 55501920");
  assert.equal(mapped.line_items[0].unit_price, 8.4);
  assert.equal(mapped.line_items[0].line_total, 25.2);
  assert.equal(mapped.tax_basis_total_amount, 25.2);
  assert.equal(mapped.tax_total_amount, 4.79);
  assert.equal(mapped.grand_total_amount, 29.99);
});
