# stripe-to-zugferd

Turn Stripe `invoice.finalized` webhooks into XSD-verified **ZUGFeRD 2.5**, **Factur-X 1.09**, **XRechnung 3.0**, and **Peppol BIS Billing 3.0** EU e-invoices.

Includes ready-to-run **Node.js (Express)** and **Python (FastAPI)** webhook handlers, realistic Stripe invoice fixtures, EU VAT mapping (standard rates, cross-border Reverse Charge `AE`, French SIRET, credit notes `381`), and a free live dry-run powered by [FacturMint](https://facturmint.com/solutions/stripe-einvoicing).

## How It Works

```text
Stripe invoice.finalized webhook
        |
        v
   mapper.js / mapper.py
   - Minor units (cents) -> exact decimal EUR
   - EU VAT categories (S, AE Reverse Charge, G Export, E Exempt)
   - French SIRET + German Leitweg-ID detection
   - Auto-selects ZUGFeRD / Factur-X / XRechnung / Peppol BIS 3.0
        |
        v
FacturMint REST API (zero file retention, RAM-only)
   - POST /api/v1/convert (JSON or multipart with Stripe invoice_pdf)
   - Automatic post-conversion XSD + EN 16931 revalidation
   - Fail-closed credit refund if output fails validation
        |
        v
Compliant PDF/A-3 or UBL/CII XML saved to ./out/
(swap the file write for S3/R2 upload or customer email attachment)
```

## Instant 10-Second Dry-Run (No API Key or Stripe Account Needed)

Both dry-run scripts map all 4 sample Stripe fixtures (`DE 19% MwSt`, `DE 19% tax-inclusive XRechnung 3.0`, `FR 20% TVA + SIRET`, `DE -> NL Reverse Charge`) and validate them live against FacturMint's free `/api/v1/check-draft` endpoint.

> **Tax-inclusive rounding (`BR-CO-15`) & XRechnung seller phone (`BR-DE-6`):**
> Stripe's tax-inclusive lines (for example `3 seats x €10.00 gross` at 19% VAT) can trigger a 1-cent `BR-CO-15` rejection in KoSIT if totals are summed from gross amounts. Both mappers convert tax-inclusive lines to integer-cent net prices (`€8.40`), derive document totals from rounded lines (`€25.20 net + €4.79 VAT = €29.99`), and emit `SELLER_CONTACT_PHONE` (`BT-42`) so German XRechnung 3.0 invoices pass KoSIT rules cleanly.

**Node.js (20+):**
```bash
node node/src/dry-run.js
node --test node/test/mapper.test.js
```

**Python (3.10+, zero extra packages required):**
```bash
python3 python/dry_run.py
python3 -m unittest python/test_mapper.py
```

## Automatic Format Selection

When `OUTPUT_FORMAT=auto` (the default), the mapper chooses the right EU profile automatically:

| Condition | Output Format | Standard |
| :--- | :--- | :--- |
| `metadata.buyer_reference` matches a German Leitweg-ID (`^\d{2,12}-\d{1,30}-\d{2}$`) | `xrechnung_ubl` | XRechnung 3.0 (UBL 2.1 XML) |
| Buyer country is `FR` | `facturx_en16931` | Factur-X 1.09 (PDF/A-3) |
| Buyer country is `DE` or `AT` | `zugferd_en16931` | ZUGFeRD 2.5 (PDF/A-3) |
| Any other country | `peppol_bis_3` | Peppol BIS Billing 3.0 (UBL 2.1 XML) |

You can override this anytime by setting `OUTPUT_FORMAT` in `.env`.

## Run the Webhook Server

Copy the example config and fill in your seller company details, Stripe webhook secret, and FacturMint Bearer API key (`fm_live_...` from [facturmint.com/api-docs](https://facturmint.com/api-docs)):

```bash
cp .env.example .env
```

### Node.js (Express)

```bash
cd node
npm install
npm start
```

Server listens on `http://localhost:4242/webhook/stripe` (health check at `GET /health`).

### Python (FastAPI)

```bash
cd python
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 4242
```

Server listens on `http://localhost:4242/webhook/stripe` (health check at `GET /health`).

### Test Locally with Stripe CLI

```bash
stripe listen --forward-to localhost:4242/webhook/stripe
stripe trigger invoice.finalized
```

## Preserve Stripe's Branded PDF Layout

By default (`EMBED_STRIPE_PDF=false`), FacturMint renders a clean archival PDF/A-3 with an embedded **SEPA EPC069-12 QR code (GiroCode)**.

To keep your exact Stripe-branded invoice PDF instead, set:

```env
EMBED_STRIPE_PDF=true
```

When enabled, the webhook downloads Stripe's `invoice.invoice_pdf` and sends it as `base_pdf` via `multipart/form-data` to `/api/v1/convert`. FacturMint embeds the validated EN 16931 XML directly into your PDF without storing either file on disk.

## Useful Links

* [FacturMint Stripe E-Invoicing Guide](https://facturmint.com/solutions/stripe-einvoicing)
* [FacturMint REST API Docs](https://facturmint.com/api-docs)
* [Free Online Validator (No Login)](https://facturmint.com/validate)
* [OpenAPI 3.1 Spec](https://facturmint.com/openapi.json)

## License

MIT. See [LICENSE](./LICENSE).
