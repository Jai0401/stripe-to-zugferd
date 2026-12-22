const DEFAULT_API_URL = "https://api.facturmint.com";

export async function checkDraft(invoice, outputFormat = "zugferd_en16931", apiUrl = DEFAULT_API_URL) {
  const res = await fetch(`${apiUrl.replace(/\/$/, "")}/api/v1/check-draft`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      invoice,
      output_format: outputFormat,
      lang: "en",
    }),
  });
  if (!res.ok) {
    throw new Error(`FacturMint /check-draft failed (${res.status}): ${await res.text()}`);
  }
  return res.json();
}

export async function convertInvoice({
  invoice,
  outputFormat = "zugferd_en16931",
  apiKey,
  apiUrl = DEFAULT_API_URL,
  basePdfBuffer = null,
  lang = "en",
}) {
  if (!apiKey) {
    throw new Error("FACTURMINT_API_KEY is required for /api/v1/convert");
  }

  const endpoint = `${apiUrl.replace(/\/$/, "")}/api/v1/convert`;
  let res;

  if (basePdfBuffer) {
    const form = new FormData();
    form.append("invoice_json", JSON.stringify(invoice));
    form.append("output_format", outputFormat);
    form.append("response_mode", "json");
    form.append("lang", lang);
    form.append(
      "base_pdf",
      new Blob([basePdfBuffer], { type: "application/pdf" }),
      `${invoice.invoice_number || "invoice"}.pdf`
    );

    res = await fetch(endpoint, {
      method: "POST",
      headers: { Authorization: `Bearer ${apiKey}` },
      body: form,
    });
  } else {
    res = await fetch(endpoint, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${apiKey}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        output_format: outputFormat,
        response_mode: "json",
        lang,
        invoice,
      }),
    });
  }

  if (!res.ok) {
    throw new Error(`FacturMint /convert failed (${res.status}): ${await res.text()}`);
  }

  const payload = await res.json();
  return {
    ...payload,
    buffer: payload.file_base64 ? Buffer.from(payload.file_base64, "base64") : null,
  };
}

export async function validateDocument(fileBuffer, filename, apiUrl = DEFAULT_API_URL, lang = "en") {
  const form = new FormData();
  const mime = filename.toLowerCase().endsWith(".xml") ? "application/xml" : "application/pdf";
  form.append("file", new Blob([fileBuffer], { type: mime }), filename);
  form.append("lang", lang);

  const res = await fetch(`${apiUrl.replace(/\/$/, "")}/api/v1/validate`, {
    method: "POST",
    body: form,
  });
  if (!res.ok) {
    throw new Error(`FacturMint /validate failed (${res.status}): ${await res.text()}`);
  }
  return res.json();
}
