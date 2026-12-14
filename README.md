# crm-lead-enrichment

B2B CRM Lead Enrichment, Scoring & Webhook Sync Workflow (`n8n` + `python`).

## Portfolio Highlights
- **Problem Solved:** Automates inbound lead deduplication, firmographic enrichment, and CRM routing (HubSpot / Pipedrive / Slack).
- **Reliability & Error Handling:** Includes importable n8n template (`workflows/client_workflow.json` with `retryOnFail`), strict input validation, HTTP `429` backoff, and timeout guards (`src/resilience.py`).
- **Privacy Guarantee:** Uses only synthetic `@example.com` dummy records and `.env.example` placeholders.

## Project Structure
- `workflows/client_workflow.json`: Importable n8n webhook-to-API workflow with retry enabled.
- `src/app.py`: Lead enrichment pipeline entrypoint (`run_pipeline`).
- `src/resilience.py`: Input validation, `429` retry/backoff, and timeout guards.
- `dummy_data/sample_input.json`: Synthetic B2B lead payload.
- `tests/test_project_smoke.py`: Automated smoke, validation, retry, and timeout tests.
- `DELIVERY_CHECKLIST.md`: 8-point pre-delivery security & quality checklist.

## Quickstart & Verification
```powershell
Copy-Item .env.example .env
py -m unittest discover -s tests -v
```
