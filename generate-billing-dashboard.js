#!/usr/bin/env node
/**
 * HOAi Billing Dashboard Generator
 *
 * Reads data/billing-data.json and template.html, injects DASHBOARD_DATA
 * and PACKAGE_CONFIG (from unified-financial-config.json),
 * writes output/HOAi_Billing_Dashboard.html.
 *
 * Usage:
 *   node hoai-billing-dashboard/generate-billing-dashboard.js
 */

const fs = require('fs');
const path = require('path');

const ROOT = __dirname;
const DATA_PATH = path.join(ROOT, 'data', 'billing-data.json');
const UNIFIED_CONFIG_PATH = path.join(ROOT, '..', 'unified-financial-model', 'unified-financial-config.json');
const TEMPLATE_PATH = path.join(ROOT, 'template.html');
const OUTPUT_PATH = path.join(ROOT, 'output', 'HOAi_Billing_Dashboard.html');

function main() {
  console.log('[generate-billing-dashboard] Starting...');

  // 1. Read data JSON
  if (!fs.existsSync(DATA_PATH)) {
    console.error(`ERROR: ${DATA_PATH} not found. Run fetch-billing-data.py first.`);
    process.exit(1);
  }
  const data = JSON.parse(fs.readFileSync(DATA_PATH, 'utf8'));
  console.log(`  Data generated at: ${data.generated_at}`);
  console.log(`  Companies (daily): ${(data.daily_grid || []).length}`);
  console.log(`  Contracts: ${(data.contracts || []).length}`);
  console.log(`  Months: ${(data.months || []).length}`);

  // 2. Read template HTML
  if (!fs.existsSync(TEMPLATE_PATH)) {
    console.error(`ERROR: ${TEMPLATE_PATH} not found.`);
    process.exit(1);
  }
  let html = fs.readFileSync(TEMPLATE_PATH, 'utf8');

  // 2b. Read unified config — extract voice packages + contracts for client-side display
  if (!fs.existsSync(UNIFIED_CONFIG_PATH)) {
    console.error(`ERROR: ${UNIFIED_CONFIG_PATH} not found.`);
    process.exit(1);
  }
  const unifiedConfig = JSON.parse(fs.readFileSync(UNIFIED_CONFIG_PATH, 'utf8'));
  const pkgConfig = {
    packages: (unifiedConfig.voice || {}).packages || {},
    customer_contracts: (unifiedConfig.voice || {}).customer_contracts || {},
  };
  console.log(`  Packages: ${Object.keys(pkgConfig.packages).length}`);
  console.log(`  Customer contracts: ${Object.keys(pkgConfig.customer_contracts).length}`);

  // 3. Inject data — replace the placeholders in template.html
  const dataJson = JSON.stringify(data, null, 2).replace(/<\/script>/gi, '<\\/script>');
  html = html.replace(
    'const DASHBOARD_DATA = {};',
    `const DASHBOARD_DATA = ${dataJson};`
  );

  const configJson = JSON.stringify(pkgConfig, null, 2).replace(/<\/script>/gi, '<\\/script>');
  html = html.replace(
    'const PACKAGE_CONFIG = {};',
    `const PACKAGE_CONFIG = ${configJson};`
  );

  // 4. Write output
  const outputDir = path.dirname(OUTPUT_PATH);
  if (!fs.existsSync(outputDir)) {
    fs.mkdirSync(outputDir, { recursive: true });
  }
  fs.writeFileSync(OUTPUT_PATH, html, 'utf8');

  const sizeMb = (Buffer.byteLength(html) / (1024 * 1024)).toFixed(2);
  console.log(`  Output: ${OUTPUT_PATH} (${sizeMb} MB)`);
  console.log('  Done.');
}

main();
