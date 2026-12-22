from __future__ import annotations

import os
from pathlib import Path

import httpx
import stripe
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from facturmint import convert_invoice
from mapper import default_seller_from_env, map_stripe_invoice_to_en16931, pick_output_format

load_dotenv()

API_URL = os.getenv("FACTURMINT_API_URL", "https://api.facturmint.com")
OUTPUT_FORMAT = os.getenv("OUTPUT_FORMAT", "auto")
EMBED_STRIPE_PDF = os.getenv("EMBED_STRIPE_PDF", "false").lower() == "true"
OUT_DIR = Path.cwd() / "out"

stripe.api_key = os.getenv("STRIPE_SECRET_KEY", "")

app = FastAPI(title="stripe-to-zugferd", version="1.0.0")


@app.get("/health")
async def health():
    return {
        "status": "ok",
        "output_format": OUTPUT_FORMAT,
        "embed_stripe_pdf": EMBED_STRIPE_PDF,
    }


@app.post("/webhook/stripe")
async def stripe_webhook(
    request: Request,
    stripe_signature: str | None = Header(default=None, alias="Stripe-Signature"),
):
    webhook_secret = os.getenv("STRIPE_WEBHOOK_SECRET", "")
    if not webhook_secret or not stripe_signature:
        raise HTTPException(status_code=400, detail="Missing Stripe webhook secret or signature.")

    payload = await request.body()
    try:
        event = stripe.Webhook.construct_event(payload, stripe_signature, webhook_secret)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Webhook Error: {exc}")

    if event["type"] != "invoice.finalized":
        return {"received": True, "ignored": event["type"]}

    stripe_invoice = event["data"]["object"]
    seller = default_seller_from_env()
    output_format = pick_output_format(stripe_invoice, OUTPUT_FORMAT)
    mapped = map_stripe_invoice_to_en16931(stripe_invoice, seller)

    base_pdf_bytes: bytes | None = None
    if EMBED_STRIPE_PDF and stripe_invoice.get("invoice_pdf"):
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            pdf_res = await client.get(stripe_invoice["invoice_pdf"])
            if pdf_res.status_code == 200:
                base_pdf_bytes = pdf_res.content

    result = await convert_invoice(
        invoice=mapped,
        output_format=output_format,
        api_key=os.getenv("FACTURMINT_API_KEY", ""),
        api_url=API_URL,
        base_pdf_bytes=base_pdf_bytes,
    )

    if not result.get("valid") or not result.get("bytes"):
        return JSONResponse(
            status_code=422,
            content={
                "error": "Generated e-invoice did not pass EN 16931 validation.",
                "credit_refunded": result.get("credit_refunded"),
                "issues": result.get("issues"),
            },
        )

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUT_DIR / Path(result["filename"]).name
    out_path.write_bytes(result["bytes"])

    # Replace file write above with S3/R2 upload or email attachment to stripe_invoice["customer_email"]
    return {
        "received": True,
        "filename": result["filename"],
        "output_format": output_format,
        "valid": result["valid"],
        "xsd_valid": result.get("xsd_valid"),
        "checks_passed": result.get("checks_passed"),
        "checks_total": result.get("checks_total"),
    }
