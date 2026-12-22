import "dotenv/config";
import fs from "node:fs/promises";
import path from "node:path";
import express from "express";
import Stripe from "stripe";
import { defaultSellerFromEnv, mapStripeInvoiceToEN16931, pickOutputFormat } from "./mapper.js";
import { convertInvoice } from "./facturmint.js";

const app = express();
const PORT = Number(process.env.PORT || 4242);
const API_URL = process.env.FACTURMINT_API_URL || "https://api.facturmint.com";
const OUTPUT_FORMAT = process.env.OUTPUT_FORMAT || "auto";
const EMBED_STRIPE_PDF = String(process.env.EMBED_STRIPE_PDF || "false").toLowerCase() === "true";
const OUT_DIR = path.resolve(process.cwd(), "out");

const stripe = process.env.STRIPE_SECRET_KEY ? new Stripe(process.env.STRIPE_SECRET_KEY) : null;

app.get("/health", (_req, res) => {
  res.json({ status: "ok", output_format: OUTPUT_FORMAT, embed_stripe_pdf: EMBED_STRIPE_PDF });
});

app.post("/webhook/stripe", express.raw({ type: "application/json" }), async (req, res) => {
  const sig = req.headers["stripe-signature"];
  const webhookSecret = process.env.STRIPE_WEBHOOK_SECRET;

  let event;
  try {
    if (!stripe || !webhookSecret) {
      throw new Error("STRIPE_SECRET_KEY and STRIPE_WEBHOOK_SECRET must be set.");
    }
    event = stripe.webhooks.constructEvent(req.body, sig, webhookSecret);
  } catch (err) {
    console.error("Webhook signature verification failed:", err.message);
    return res.status(400).send(`Webhook Error: ${err.message}`);
  }

  if (event.type !== "invoice.finalized") {
    return res.json({ received: true, ignored: event.type });
  }

  const stripeInvoice = event.data.object;
  const seller = defaultSellerFromEnv();
  const outputFormat = pickOutputFormat(stripeInvoice, OUTPUT_FORMAT);
  const mappedInvoice = mapStripeInvoiceToEN16931(stripeInvoice, seller);

  try {
    let basePdfBuffer = null;
    if (EMBED_STRIPE_PDF && stripeInvoice.invoice_pdf) {
      const pdfRes = await fetch(stripeInvoice.invoice_pdf);
      if (pdfRes.ok) {
        basePdfBuffer = Buffer.from(await pdfRes.arrayBuffer());
      }
    }

    const result = await convertInvoice({
      invoice: mappedInvoice,
      outputFormat,
      apiKey: process.env.FACTURMINT_API_KEY,
      apiUrl: API_URL,
      basePdfBuffer,
    });

    if (!result.valid || !result.buffer) {
      console.error("FacturMint validation failed:", result.issues);
      return res.status(422).json({
        error: "Generated e-invoice did not pass EN 16931 validation.",
        credit_refunded: result.credit_refunded,
        issues: result.issues,
      });
    }

    await fs.mkdir(OUT_DIR, { recursive: true });
    const outPath = path.join(OUT_DIR, path.basename(result.filename));
    await fs.writeFile(outPath, result.buffer);

    console.log(
      `Saved ${result.filename} (${outputFormat}, XSD: ${result.xsd_valid}, checks: ${result.checks_passed}/${result.checks_total}) -> ${outPath}`
    );

    // Replace file write above with S3/R2 upload or email attachment to stripeInvoice.customer_email
    return res.json({
      received: true,
      filename: result.filename,
      output_format: outputFormat,
      valid: result.valid,
      xsd_valid: result.xsd_valid,
      checks_passed: result.checks_passed,
      checks_total: result.checks_total,
    });
  } catch (err) {
    console.error("E-invoice conversion error:", err.message);
    return res.status(500).json({ error: err.message });
  }
});

app.listen(PORT, () => {
  console.log(`stripe-to-zugferd (Node.js) listening on http://localhost:${PORT}/webhook/stripe`);
});
