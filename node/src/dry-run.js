import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { defaultSellerFromEnv, mapStripeInvoiceToEN16931, pickOutputFormat } from "./mapper.js";
import { checkDraft } from "./facturmint.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FIXTURES_DIR = path.resolve(__dirname, "../../fixtures");
const API_URL = process.env.FACTURMINT_API_URL || "https://api.facturmint.com";

async function main() {
  const files = (await fs.readdir(FIXTURES_DIR)).filter((f) => f.endsWith(".json")).sort();
  const seller = defaultSellerFromEnv();
  let failed = 0;

  console.log(`Running free dry-run against ${API_URL}/api/v1/check-draft (no API key needed)\n`);

  for (const file of files) {
    const raw = await fs.readFile(path.join(FIXTURES_DIR, file), "utf8");
    const stripeInvoice = JSON.parse(raw);
    const outputFormat = pickOutputFormat(stripeInvoice, "auto");
    const mapped = mapStripeInvoiceToEN16931(stripeInvoice, seller);
    const report = await checkDraft(mapped, outputFormat, API_URL);

    const status = report.valid ? "PASS" : "FAIL";
    console.log(
      `[${status}] ${file} -> ${outputFormat} (${report.checks_passed}/${report.checks_total} checks passed)`
    );

    if (report.issues && report.issues.length > 0) {
      for (const issue of report.issues) {
        console.log(`   - [${issue.severity}] ${issue.code}: ${issue.title}`);
      }
    }

    if (!report.valid) {
      failed += 1;
    }
  }

  console.log("");
  if (failed > 0) {
    console.error(`${failed} fixture(s) failed EN 16931 readiness check.`);
    process.exit(1);
  }
  console.log(`All ${files.length} Stripe fixtures passed EN 16931 readiness checks.`);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
