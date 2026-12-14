# crm-lead-enrichment

B2B CRM Lead Normalization, Deterministic ICP Scoring & n8n Routing Workflow (`n8n` + `python`).

## What Problem It Solves
Inbound B2B leads often arrive with inconsistent casing, free-mail addresses, duplicate submissions, and malformed rows that pollute HubSpot/Pipedrive. This pipeline normalizes emails, enriches firmographics with `429`/timeout retry protection, computes a transparent `0-100` ICP score, deduplicates contacts by normalized email, quarantines malformed records, and routes qualified hot leads through an importable 5-node n8n workflow.

## Architecture

```text
  [ Webhook / Batch CSV Leads ]
                │
                ▼
       [ src/enricher.py ]
  Email/domain normalization + Free-mail filter
  Firmographic enrichment + ICP Score (0-100)
                │
       ┌────────┴────────┐
       ▼                 ▼
 Valid Lead         Malformed Row
       │                 └──► [ Dead-Letter Quarantine ]
       ▼
[ IdempotencyStore (Normalized Email SHA-256) ]
       │
       ▼
[ n8n: IF icp_score >= 75 ] ──► Upsert CRM + Notify Sales Channel
```

## ICP Scoring Rules
| Signal | Points |
|---|---:|
| Corporate domain (non-free-mail) | +30 |
| Decision-maker title (`CTO`, `VP`, `Director`, `Head`, `Founder`, `CEO`) | +25 |
| Company size (`>=200`: +25, `>=50`: +18, `>=15`: +8) | +8 to +25 |
| High intent (`requested_api_demo`, `pricing_inquiry`, `enterprise_quote`) | +20 |

- `>= 75`: `HOT_SALES_ALERT` (`notify_sales = true`)
- `45 - 74`: `WARM_NURTURE`
- `< 45`: `DISQUALIFIED`

## Project Structure
- `src/enricher.py` — Email/domain validator, deterministic firmographic enricher, and ICP scorer.
- `src/resilience.py` — Schema validator, `IdempotencyStore`, and `Retry-After`-aware `429`/timeout retry executor.
- `src/app.py` — Single-lead webhook pipeline (`run_pipeline`), CSV batch processor (`process_leads_csv`), and CLI.
- `workflows/client_workflow.json` — 5-node importable n8n workflow (`retryOnFail: true`, zero hardcoded secrets).
- `dummy_data/` — Synthetic `@example.com` fixtures (`sample_input.json`, `sample_leads.csv`).
- `tests/` — Unit tests for batch scoring, deduplication, dead-letter quarantine, n8n workflow JSON, and CLI.
- `DELIVERY_CHECKLIST.md` — 8-point pre-delivery security & quality checklist.

## Setup & Usage

```powershell
# 1. Copy environment template
Copy-Item .env.example .env

# 2. Run all unit tests
py -m unittest discover -s tests -v

# 3. Enrich and score batch CSV leads
py -m src.app --csv dummy_data/sample_leads.csv

# 4. Run single webhook JSON payload
py -m src.app --json dummy_data/sample_input.json
```

## Sample Output (`py -m src.app --csv dummy_data/sample_leads.csv`)
```json
{
  "total_rows": 6,
  "hot_count": 2,
  "warm_count": 0,
  "disqualified_count": 2,
  "duplicate_count": 1,
  "dead_letter_count": 1
}
```
- `lead-101` (`elena.vance@enterprise-example.com`, CTO, 450 employees) → `icp_score: 100`, `HOT_SALES_ALERT`.
- `lead-103` (`ELENA.VANCE@enterprise-example.com`) → `status: "skipped_duplicate"`.
- `lead-106` (`not-an-email`) → isolated in `dead_letter` with `Malformed email address`.

## Security & Privacy Notes
- Zero real customer PII or live CRM keys; all fixtures use synthetic `@example.com` / dummy data.
- n8n workflow reads endpoint URLs from `$env` variables only.
