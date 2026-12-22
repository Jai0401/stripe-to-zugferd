from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Mapping

EU_COUNTRIES = frozenset({
    "AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI",
    "FR", "GR", "HR", "HU", "IE", "IT", "LT", "LU", "LV", "MT",
    "NL", "PL", "PT", "RO", "SE", "SI", "SK",
})

LEITWEG_ID_RE = re.compile(r"^\d{2,12}-\d{1,30}-\d{2}$")

EXEMPTION_REASONS = {
    "AE": "Reverse charge (Art. 196 EU VAT Directive)",
    "G": "Export outside the European Union",
    "E": "VAT exempt supply",
    "Z": "Zero-rated supply",
}


def _d(value: float | int | str | Decimal) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _unix_to_iso_date(ts: int | float | None, fallback_offset_days: int = 0) -> str:
    if ts is not None:
        dt = datetime.fromtimestamp(float(ts), tz=timezone.utc)
    else:
        dt = datetime.now(tz=timezone.utc)
    dt = dt + timedelta(days=fallback_offset_days)
    return dt.date().isoformat()


def _extract_eu_vat_id(stripe_invoice: Mapping[str, Any]) -> str:
    for item in stripe_invoice.get("customer_tax_ids") or []:
        if isinstance(item, dict) and item.get("type") == "eu_vat" and item.get("value"):
            return str(item["value"]).strip()
    return ""


def _extract_line_vat(
    line: Mapping[str, Any],
    stripe_invoice: Mapping[str, Any],
    seller_country: str,
    buyer_country: str,
    buyer_vat_id: str,
) -> tuple[str, Decimal]:
    for rate in line.get("tax_rates") or []:
        pct = Decimal(str((rate or {}).get("percentage") or 0))
        if pct > 0:
            return "S", _d(pct)

    net_cents = abs(int(line.get("amount") or 0))
    if net_cents > 0:
        total_tax_cents = sum(
            abs(int((ta or {}).get("amount") or 0))
            for ta in (line.get("tax_amounts") or [])
        )
        if total_tax_cents > 0:
            inferred = _d((Decimal(total_tax_cents) / Decimal(net_cents)) * Decimal("100"))
            return "S", inferred

    is_cross_border_eu = (
        seller_country in EU_COUNTRIES
        and buyer_country in EU_COUNTRIES
        and seller_country != buyer_country
    )
    if stripe_invoice.get("customer_tax_exempt") == "reverse" or (is_cross_border_eu and bool(buyer_vat_id)):
        return "AE", Decimal("0.00")

    if buyer_country and buyer_country not in EU_COUNTRIES:
        return "G", Decimal("0.00")

    return "E", Decimal("0.00")


def default_seller_from_env(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    src = env if env is not None else os.environ
    contact_email = src.get("SELLER_CONTACT_EMAIL") or "billing@example.de"
    return {
        "name": src.get("SELLER_NAME") or "Nordlicht Digital GmbH",
        "vat_id": src.get("SELLER_VAT_ID") or "DE318459201",
        "registration_id": src.get("SELLER_REGISTRATION_ID") or "HRB 184291 B",
        "contact_name": src.get("SELLER_CONTACT_NAME") or "Billing Team",
        "contact_phone": src.get("SELLER_CONTACT_PHONE") or "+49 30 55501920",
        "contact_email": contact_email,
        "email": contact_email,
        "iban": src.get("SELLER_IBAN") or "DE89370400440532013000",
        "bic": src.get("SELLER_BIC") or "COBADEFFXXX",
        "address": {
            "street": src.get("SELLER_STREET") or "Torstr. 142",
            "postal_code": src.get("SELLER_POSTAL_CODE") or "10119",
            "city": src.get("SELLER_CITY") or "Berlin",
            "country_code": (src.get("SELLER_COUNTRY") or "DE").upper(),
        },
    }


def pick_output_format(stripe_invoice: Mapping[str, Any], configured_format: str = "auto") -> str:
    mode = (configured_format or "auto").strip().lower()
    if mode and mode != "auto":
        return mode

    meta = stripe_invoice.get("metadata") or {}
    cust_meta = stripe_invoice.get("customer_metadata") or {}
    buyer_ref = str(
        meta.get("buyer_reference")
        or meta.get("leitweg_id")
        or cust_meta.get("leitweg_id")
        or ""
    ).strip()

    if LEITWEG_ID_RE.match(buyer_ref):
        return "xrechnung_ubl"

    country = str((stripe_invoice.get("customer_address") or {}).get("country") or "").upper()
    if country == "FR":
        return "facturx_en16931"
    if country in ("DE", "AT"):
        return "zugferd_en16931"
    return "peppol_bis_3"


def map_stripe_invoice_to_en16931(
    stripe_invoice: Mapping[str, Any],
    seller: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    seller_cfg = seller if seller is not None else default_seller_from_env()
    seller_addr = seller_cfg.get("address") or {}
    seller_country = str(seller_addr.get("country_code") or "DE").upper()

    buyer_addr = stripe_invoice.get("customer_address") or {}
    buyer_country = str(buyer_addr.get("country") or seller_country).upper()
    buyer_vat_id = _extract_eu_vat_id(stripe_invoice)

    meta = stripe_invoice.get("metadata") or {}
    cust_meta = stripe_invoice.get("customer_metadata") or {}
    buyer_siret = str(cust_meta.get("siret") or meta.get("siret") or "").strip()

    invoice_number = str(stripe_invoice.get("number") or stripe_invoice.get("id") or "INV-DRAFT")
    is_credit_note = int(stripe_invoice.get("total") or 0) < 0
    created_ts = stripe_invoice.get("created")
    issue_date = _unix_to_iso_date(created_ts, 0)
    due_ts = stripe_invoice.get("due_date")
    due_date = _unix_to_iso_date(due_ts, 0) if due_ts else _unix_to_iso_date(created_ts, 14)
    currency = str(stripe_invoice.get("currency") or "eur").upper()

    buyer_reference = str(
        meta.get("buyer_reference")
        or meta.get("leitweg_id")
        or cust_meta.get("leitweg_id")
        or invoice_number
    ).strip()

    raw_lines = (stripe_invoice.get("lines") or {}).get("data") or []
    tax_groups: dict[tuple[str, Decimal], Decimal] = {}
    line_total_sum = Decimal("0.00")
    line_items: list[dict[str, Any]] = []

    for idx, line in enumerate(raw_lines, start=1):
        qty = Decimal(str(line.get("quantity") or 1))
        if qty == 0:
            qty = Decimal("1")
        raw_amount_cents = int(line.get("amount") or 0)
        abs_amount_cents = abs(raw_amount_cents) if is_credit_note else raw_amount_cents

        vat_category, vat_rate = _extract_line_vat(
            line, stripe_invoice, seller_country, buyer_country, buyer_vat_id
        )

        # Handle tax-inclusive Stripe lines in exact integer cents to avoid BR-CO-15 1-cent errors.
        inclusive_tax_cents = sum(
            abs(int((ta or {}).get("amount") or 0))
            for ta in (line.get("tax_amounts") or [])
            if (ta or {}).get("inclusive")
        )
        has_inclusive_rate = any(bool((r or {}).get("inclusive")) for r in (line.get("tax_rates") or []))

        if inclusive_tax_cents > 0:
            net_cents = abs_amount_cents - inclusive_tax_cents
            is_inclusive = True
        elif has_inclusive_rate and vat_rate > 0:
            net_cents = int(
                (Decimal(abs_amount_cents) / (Decimal("1") + vat_rate / Decimal("100"))).quantize(
                    Decimal("1"), rounding=ROUND_HALF_UP
                )
            )
            is_inclusive = True
        else:
            net_cents = abs_amount_cents
            is_inclusive = False

        candidate_unit = line.get("unit_amount_excluding_tax")
        if candidate_unit is None and not is_inclusive:
            candidate_unit = (line.get("price") or {}).get("unit_amount")

        if candidate_unit is not None and int(
            (Decimal(str(candidate_unit)) * qty).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        ) == net_cents:
            unit_price_cents = Decimal(str(candidate_unit))
        else:
            unit_price_cents = (Decimal(net_cents) / qty).quantize(Decimal("1"), rounding=ROUND_HALF_UP)

        unit_price = _d(unit_price_cents / Decimal("100"))
        computed_net = _d((unit_price_cents * qty) / Decimal("100"))

        key = (vat_category, vat_rate)
        tax_groups[key] = _d(tax_groups.get(key, Decimal("0.00")) + computed_net)
        line_total_sum = _d(line_total_sum + computed_net)

        desc = str(line.get("description") or f"Line item {idx}")
        line_items.append({
            "line_id": str(idx),
            "name": desc[:120],
            "description": desc,
            "quantity": float(qty),
            "unit_code": "H87",
            "unit_price": float(unit_price),
            "vat_rate": float(vat_rate),
            "vat_category": vat_category,
            "line_total": float(computed_net),
        })

    tax_breakdown: list[dict[str, Any]] = []
    tax_total_amount = Decimal("0.00")
    for (category_code, vat_rate), taxable_amount in tax_groups.items():
        if category_code == "S":
            tax_amount = _d(taxable_amount * vat_rate / Decimal("100"))
            exemption_reason = ""
        else:
            tax_amount = Decimal("0.00")
            exemption_reason = EXEMPTION_REASONS.get(category_code, "VAT exempt")
        tax_total_amount = _d(tax_total_amount + tax_amount)
        tax_breakdown.append({
            "category_code": category_code,
            "vat_rate": float(vat_rate),
            "taxable_amount": float(taxable_amount),
            "tax_amount": float(tax_amount),
            "exemption_reason": exemption_reason,
        })

    grand_total = _d(line_total_sum + tax_total_amount)
    seller_email = str(seller_cfg.get("email") or seller_cfg.get("contact_email") or "")
    buyer_email = str(stripe_invoice.get("customer_email") or "")

    return {
        "invoice_number": invoice_number,
        "type_code": "381" if is_credit_note else "380",
        "issue_date": issue_date,
        "due_date": due_date,
        "currency": currency,
        "buyer_reference": buyer_reference,
        "seller": {
            "name": str(seller_cfg.get("name") or ""),
            "vat_id": str(seller_cfg.get("vat_id") or ""),
            "registration_id": str(seller_cfg.get("registration_id") or ""),
            "contact_name": str(seller_cfg.get("contact_name") or ""),
            "contact_phone": str(seller_cfg.get("contact_phone") or ""),
            "contact_email": str(seller_cfg.get("contact_email") or seller_email),
            "email": seller_email,
            "endpoint_id": seller_email,
            "endpoint_scheme": "EM",
            "address": {
                "street": str(seller_addr.get("street") or ""),
                "postal_code": str(seller_addr.get("postal_code") or ""),
                "city": str(seller_addr.get("city") or ""),
                "country_code": seller_country,
            },
        },
        "buyer": {
            "name": str(stripe_invoice.get("customer_name") or "Customer"),
            "vat_id": buyer_vat_id,
            "registration_id": buyer_siret,
            "email": buyer_email,
            "endpoint_id": buyer_email,
            "endpoint_scheme": "EM",
            "address": {
                "street": str(buyer_addr.get("line1") or ""),
                "postal_code": str(buyer_addr.get("postal_code") or ""),
                "city": str(buyer_addr.get("city") or ""),
                "country_code": buyer_country,
            },
        },
        "line_items": line_items,
        "tax_breakdown": tax_breakdown,
        "payment": {
            "type_code": "58",
            "iban": str(seller_cfg.get("iban") or ""),
            "bic": str(seller_cfg.get("bic") or ""),
            "account_name": str(seller_cfg.get("name") or ""),
            "payment_reference": invoice_number,
            "terms_note": "Payable within 14 days via SEPA transfer",
        },
        "line_total_amount": float(line_total_sum),
        "allowance_total_amount": 0.0,
        "charge_total_amount": 0.0,
        "tax_basis_total_amount": float(line_total_sum),
        "tax_total_amount": float(tax_total_amount),
        "grand_total_amount": float(grand_total),
        "due_payable_amount": float(grand_total),
    }
