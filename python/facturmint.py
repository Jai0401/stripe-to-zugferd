from __future__ import annotations

import base64
import json
from typing import Any

import httpx

DEFAULT_API_URL = "https://api.facturmint.com"


async def check_draft(
    invoice: dict[str, Any],
    output_format: str = "zugferd_en16931",
    api_url: str = DEFAULT_API_URL,
) -> dict[str, Any]:
    url = f"{api_url.rstrip('/')}/api/v1/check-draft"
    async with httpx.AsyncClient(timeout=30.0) as client:
        res = await client.post(
            url,
            json={"invoice": invoice, "output_format": output_format, "lang": "en"},
        )
        res.raise_for_status()
        return res.json()


async def convert_invoice(
    invoice: dict[str, Any],
    output_format: str = "zugferd_en16931",
    api_key: str = "",
    api_url: str = DEFAULT_API_URL,
    base_pdf_bytes: bytes | None = None,
    lang: str = "en",
) -> dict[str, Any]:
    if not api_key:
        raise ValueError("FACTURMINT_API_KEY is required for /api/v1/convert")

    url = f"{api_url.rstrip('/')}/api/v1/convert"
    headers = {"Authorization": f"Bearer {api_key}"}

    async with httpx.AsyncClient(timeout=60.0) as client:
        if base_pdf_bytes:
            files = {
                "base_pdf": (
                    f"{invoice.get('invoice_number') or 'invoice'}.pdf",
                    base_pdf_bytes,
                    "application/pdf",
                )
            }
            data = {
                "invoice_json": json.dumps(invoice),
                "output_format": output_format,
                "response_mode": "json",
                "lang": lang,
            }
            res = await client.post(url, headers=headers, data=data, files=files)
        else:
            res = await client.post(
                url,
                headers=headers,
                json={
                    "output_format": output_format,
                    "response_mode": "json",
                    "lang": lang,
                    "invoice": invoice,
                },
            )
        res.raise_for_status()
        payload = res.json()

    if payload.get("file_base64"):
        payload["bytes"] = base64.b64decode(payload["file_base64"])
    else:
        payload["bytes"] = None
    return payload


async def validate_document(
    file_bytes: bytes,
    filename: str,
    api_url: str = DEFAULT_API_URL,
    lang: str = "en",
) -> dict[str, Any]:
    mime = "application/xml" if filename.lower().endswith(".xml") else "application/pdf"
    url = f"{api_url.rstrip('/')}/api/v1/validate"
    async with httpx.AsyncClient(timeout=30.0) as client:
        res = await client.post(
            url,
            files={"file": (filename, file_bytes, mime)},
            data={"lang": lang},
        )
        res.raise_for_status()
        return res.json()
