"""Zero-dependency dry-run: maps all Stripe fixtures and checks them against FacturMint's free /check-draft API."""

from __future__ import annotations

import json
import os
import ssl
import sys
import urllib.request
from pathlib import Path

from mapper import default_seller_from_env, map_stripe_invoice_to_en16931, pick_output_format

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"
API_URL = os.getenv("FACTURMINT_API_URL", "https://api.facturmint.com").rstrip("/")


def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi  # type: ignore
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        ca_bundle = Path("/etc/ssl/cert.pem")
        if ca_bundle.exists():
            return ssl.create_default_context(cafile=str(ca_bundle))
        return ssl.create_default_context()


def post_check_draft(invoice: dict, output_format: str) -> dict:
    body = json.dumps({"invoice": invoice, "output_format": output_format, "lang": "en"}).encode("utf-8")
    req = urllib.request.Request(
        f"{API_URL}/api/v1/check-draft",
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "stripe-to-zugferd-dry-run/1.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30, context=_ssl_context()) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    files = sorted(FIXTURES_DIR.glob("*.json"))
    seller = default_seller_from_env()
    failed = 0

    print(f"Running free dry-run against {API_URL}/api/v1/check-draft (no API key needed)\n")

    for path in files:
        stripe_invoice = json.loads(path.read_text(encoding="utf-8"))
        output_format = pick_output_format(stripe_invoice, "auto")
        mapped = map_stripe_invoice_to_en16931(stripe_invoice, seller)
        report = post_check_draft(mapped, output_format)

        status = "PASS" if report.get("valid") else "FAIL"
        print(
            f"[{status}] {path.name} -> {output_format} "
            f"({report.get('checks_passed')}/{report.get('checks_total')} checks passed)"
        )
        for issue in report.get("issues") or []:
            print(f"   - [{issue.get('severity')}] {issue.get('code')}: {issue.get('title')}")
        if not report.get("valid"):
            failed += 1

    print("")
    if failed:
        print(f"{failed} fixture(s) failed EN 16931 readiness check.", file=sys.stderr)
        return 1
    print(f"All {len(files)} Stripe fixtures passed EN 16931 readiness checks.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
