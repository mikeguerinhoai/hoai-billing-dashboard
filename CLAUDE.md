# Billing Dashboard

Monthly billing estimates per customer based on call volumes + contract data. Computes daily call grids, monthly invoices with credits, and contract lifecycle alerts.

## Pipeline

`fetch-billing-data.py` queries Supabase (call_logs) + loads contracts from `unified-financial-config.json` → `data/billing-data.json` → `generate-billing-dashboard.js` injects JSON into `template.html` → `output/HOAi_Billing_Dashboard.html`.

## Commands

```bash
# Full refresh:
npm run billing
# Custom date range:
python hoai-billing-dashboard/fetch-billing-data.py --start 2026-03-01 --end 2026-03-31
node hoai-billing-dashboard/generate-billing-dashboard.js
# Open in browser:
start hoai-billing-dashboard/output/HOAi_Billing_Dashboard.html
```

## Key Files

| File | Role |
|------|------|
| `fetch-billing-data.py` | CLI with `--start`, `--end` flags (default: current month). Computes daily_grid (per-company daily call counts + billing), monthly_volume (6-month totals), monthly_invoices (billing estimates with credits), contracts (lifecycle + utilization), contract_alerts (terminated, pushed go-lives, upcoming renewals, expired) |
| `generate-billing-dashboard.js` | Reads JSON + template, injects data, writes self-contained HTML |
| `template.html` | Interactive React dashboard (~60 KB) |
| `billing-config.json` | Dashboard benchmarks, design tokens |

## Config

- `billing-config.json` — Dashboard benchmarks, design tokens
- `unified-financial-model/unified-financial-config.json` — Contract data (loaded by fetcher)

## Data Paths

| Path | Contents |
|------|----------|
| `data/billing-data.json` | Generated payload (gitignored) |
| `output/HOAi_Billing_Dashboard.html` | Generated dashboard (gitignored) |

## Dependencies

- `unified-financial-model/unified-financial-config.json` — 36+ voice contracts with lifecycle fields
- `supabase/queries/call_logs.py` — Call volume data
