const EU_COUNTRIES = new Set([
  "AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI",
  "FR", "GR", "HR", "HU", "IE", "IT", "LT", "LU", "LV", "MT",
  "NL", "PL", "PT", "RO", "SE", "SI", "SK",
]);

const LEITWEG_ID_RE = /^\d{2,12}-\d{1,30}-\d{2}$/;

const EXEMPTION_REASONS = {
  AE: "Reverse charge (Art. 196 EU VAT Directive)",
  G: "Export outside the European Union",
  E: "VAT exempt supply",
  Z: "Zero-rated supply",
};

function round2(n) {
  return Math.round((Number(n) + Number.EPSILON) * 100) / 100;
}

function unixToIsoDate(ts, fallbackOffsetDays = 0) {
  const baseMs = ts ? Number(ts) * 1000 : Date.now();
  const date = new Date(baseMs + fallbackOffsetDays * 86400000);
  return date.toISOString().slice(0, 10);
}

function extractEuVatId(stripeInvoice) {
  const taxIds = stripeInvoice.customer_tax_ids || [];
  for (const item of taxIds) {
    if (item && item.type === "eu_vat" && item.value) {
      return String(item.value).trim();
    }
  }
  return "";
}

function extractLineVat(line, stripeInvoice, sellerCountry, buyerCountry, buyerVatId) {
  const rates = line.tax_rates || [];
  for (const rate of rates) {
    const pct = Number(rate?.percentage ?? 0);
    if (pct > 0) {
      return { vat_category: "S", vat_rate: round2(pct) };
    }
  }

  const taxAmounts = line.tax_amounts || [];
  const netCents = Math.abs(Number(line.amount ?? 0));
  if (netCents > 0) {
    let totalTaxCents = 0;
    for (const ta of taxAmounts) {
      totalTaxCents += Math.abs(Number(ta?.amount ?? 0));
    }
    if (totalTaxCents > 0) {
      const inferredRate = round2((totalTaxCents / netCents) * 100);
      return { vat_category: "S", vat_rate: inferredRate };
    }
  }

  const isCrossBorderEu =
    EU_COUNTRIES.has(sellerCountry) &&
    EU_COUNTRIES.has(buyerCountry) &&
    sellerCountry !== buyerCountry;

  if (stripeInvoice.customer_tax_exempt === "reverse" || (isCrossBorderEu && Boolean(buyerVatId))) {
    return { vat_category: "AE", vat_rate: 0 };
  }

  if (buyerCountry && !EU_COUNTRIES.has(buyerCountry)) {
    return { vat_category: "G", vat_rate: 0 };
  }

  return { vat_category: "E", vat_rate: 0 };
}

export function defaultSellerFromEnv(env = process.env) {
  return {
    name: env.SELLER_NAME || "Nordlicht Digital GmbH",
    vat_id: env.SELLER_VAT_ID || "DE318459201",
    registration_id: env.SELLER_REGISTRATION_ID || "HRB 184291 B",
    contact_name: env.SELLER_CONTACT_NAME || "Billing Team",
    contact_phone: env.SELLER_CONTACT_PHONE || "+49 30 55501920",
    contact_email: env.SELLER_CONTACT_EMAIL || "billing@example.de",
    email: env.SELLER_CONTACT_EMAIL || "billing@example.de",
    iban: env.SELLER_IBAN || "DE89370400440532013000",
    bic: env.SELLER_BIC || "COBADEFFXXX",
    address: {
      street: env.SELLER_STREET || "Torstr. 142",
      postal_code: env.SELLER_POSTAL_CODE || "10119",
      city: env.SELLER_CITY || "Berlin",
      country_code: (env.SELLER_COUNTRY || "DE").toUpperCase(),
    },
  };
}

export function pickOutputFormat(stripeInvoice, configuredFormat = "auto") {
  const mode = String(configuredFormat || "auto").trim().toLowerCase();
  if (mode && mode !== "auto") {
    return mode;
  }

  const buyerRef = String(
    stripeInvoice.metadata?.buyer_reference ||
      stripeInvoice.metadata?.leitweg_id ||
      stripeInvoice.customer_metadata?.leitweg_id ||
      ""
  ).trim();

  if (LEITWEG_ID_RE.test(buyerRef)) {
    return "xrechnung_ubl";
  }

  const country = String(stripeInvoice.customer_address?.country || "").toUpperCase();
  if (country === "FR") {
    return "facturx_en16931";
  }
  if (country === "DE" || country === "AT") {
    return "zugferd_en16931";
  }
  return "peppol_bis_3";
}

export function mapStripeInvoiceToEN16931(stripeInvoice, sellerInput) {
  const seller = sellerInput || defaultSellerFromEnv();
  const sellerCountry = String(seller.address?.country_code || "DE").toUpperCase();
  const buyerAddr = stripeInvoice.customer_address || {};
  const buyerCountry = String(buyerAddr.country || sellerCountry).toUpperCase();
  const buyerVatId = extractEuVatId(stripeInvoice);
  const buyerSiret = String(
    stripeInvoice.customer_metadata?.siret ||
      stripeInvoice.metadata?.siret ||
      ""
  ).trim();

  const invoiceNumber = String(stripeInvoice.number || stripeInvoice.id || "INV-DRAFT");
  const isCreditNote = Number(stripeInvoice.total ?? 0) < 0;
  const issueDate = unixToIsoDate(stripeInvoice.created, 0);
  const dueDate = stripeInvoice.due_date
    ? unixToIsoDate(stripeInvoice.due_date, 0)
    : unixToIsoDate(stripeInvoice.created, 14);
  const currency = String(stripeInvoice.currency || "eur").toUpperCase();

  const buyerReference = String(
    stripeInvoice.metadata?.buyer_reference ||
      stripeInvoice.metadata?.leitweg_id ||
      stripeInvoice.customer_metadata?.leitweg_id ||
      invoiceNumber
  ).trim();

  const rawLines = stripeInvoice.lines?.data || [];
  const taxGroups = new Map();
  let lineTotalSum = 0;

  const lineItems = rawLines.map((line, index) => {
    const qty = Number(line.quantity ?? 1) || 1;
    const rawAmountCents = Number(line.amount ?? 0);
    const absAmountCents = isCreditNote ? Math.abs(rawAmountCents) : rawAmountCents;

    const { vat_category, vat_rate } = extractLineVat(
      line,
      stripeInvoice,
      sellerCountry,
      buyerCountry,
      buyerVatId
    );

    // Handle tax-inclusive Stripe lines in exact integer cents to avoid BR-CO-15 1-cent errors.
    const inclusiveTaxCents = (line.tax_amounts || []).reduce(
      (sum, ta) => (ta?.inclusive ? sum + Math.abs(Number(ta.amount ?? 0)) : sum),
      0
    );
    const hasInclusiveRate = (line.tax_rates || []).some((r) => Boolean(r?.inclusive));

    let netCents;
    let isInclusive = false;
    if (inclusiveTaxCents > 0) {
      netCents = absAmountCents - inclusiveTaxCents;
      isInclusive = true;
    } else if (hasInclusiveRate && vat_rate > 0) {
      netCents = Math.round(absAmountCents / (1 + vat_rate / 100));
      isInclusive = true;
    } else {
      netCents = absAmountCents;
    }

    const lineNet = round2(netCents / 100);
    let unitPriceCents;
    const candidateUnit =
      line.unit_amount_excluding_tax != null
        ? Number(line.unit_amount_excluding_tax)
        : !isInclusive && line.price?.unit_amount != null
          ? Number(line.price.unit_amount)
          : null;

    if (candidateUnit != null && Math.round(candidateUnit * qty) === netCents) {
      unitPriceCents = candidateUnit;
    } else {
      unitPriceCents = Math.round(netCents / qty);
    }

    const unitPrice = round2(unitPriceCents / 100);
    const computedNet = round2((unitPriceCents * qty) / 100);

    const groupKey = `${vat_category}:${vat_rate.toFixed(2)}`;
    const prev = taxGroups.get(groupKey) || {
      category_code: vat_category,
      vat_rate,
      taxable_amount: 0,
    };
    prev.taxable_amount = round2(prev.taxable_amount + computedNet);
    taxGroups.set(groupKey, prev);
    lineTotalSum = round2(lineTotalSum + computedNet);

    return {
      line_id: String(index + 1),
      name: String(line.description || `Line item ${index + 1}`).slice(0, 120),
      description: String(line.description || ""),
      quantity: qty,
      unit_code: "H87",
      unit_price: unitPrice,
      vat_rate,
      vat_category,
      line_total: computedNet,
    };
  });

  const taxBreakdown = [];
  let taxTotalAmount = 0;
  for (const group of taxGroups.values()) {
    const taxAmount =
      group.category_code === "S"
        ? round2((group.taxable_amount * group.vat_rate) / 100)
        : 0;
    taxTotalAmount = round2(taxTotalAmount + taxAmount);
    taxBreakdown.push({
      category_code: group.category_code,
      vat_rate: group.vat_rate,
      taxable_amount: group.taxable_amount,
      tax_amount: taxAmount,
      exemption_reason:
        group.category_code === "S"
          ? ""
          : EXEMPTION_REASONS[group.category_code] || "VAT exempt",
    });
  }

  const grandTotal = round2(lineTotalSum + taxTotalAmount);

  return {
    invoice_number: invoiceNumber,
    type_code: isCreditNote ? "381" : "380",
    issue_date: issueDate,
    due_date: dueDate,
    currency,
    buyer_reference: buyerReference,
    seller: {
      name: seller.name,
      vat_id: seller.vat_id,
      registration_id: seller.registration_id || "",
      contact_name: seller.contact_name || "",
      contact_phone: seller.contact_phone || "",
      contact_email: seller.contact_email || seller.email || "",
      email: seller.email || seller.contact_email || "",
      endpoint_id: seller.email || seller.contact_email || "",
      endpoint_scheme: "EM",
      address: {
        street: seller.address?.street || "",
        postal_code: seller.address?.postal_code || "",
        city: seller.address?.city || "",
        country_code: sellerCountry,
      },
    },
    buyer: {
      name: String(stripeInvoice.customer_name || "Customer"),
      vat_id: buyerVatId,
      registration_id: buyerSiret,
      email: String(stripeInvoice.customer_email || ""),
      endpoint_id: String(stripeInvoice.customer_email || ""),
      endpoint_scheme: "EM",
      address: {
        street: String(buyerAddr.line1 || ""),
        postal_code: String(buyerAddr.postal_code || ""),
        city: String(buyerAddr.city || ""),
        country_code: buyerCountry,
      },
    },
    line_items: lineItems,
    tax_breakdown: taxBreakdown,
    payment: {
      type_code: "58",
      iban: seller.iban || "",
      bic: seller.bic || "",
      account_name: seller.name || "",
      payment_reference: invoiceNumber,
      terms_note: "Payable within 14 days via SEPA transfer",
    },
    line_total_amount: lineTotalSum,
    allowance_total_amount: 0,
    charge_total_amount: 0,
    tax_basis_total_amount: lineTotalSum,
    tax_total_amount: taxTotalAmount,
    grand_total_amount: grandTotal,
    due_payable_amount: grandTotal,
  };
}
