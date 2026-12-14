"""CRM Lead Enrichment pipeline: CSV/webhook ingestion, ICP scoring, and deduplication."""

from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
from typing import Any, Callable, Sequence

from .enricher import enrich_and_score_lead
from .resilience import IdempotencyStore, execute_with_retry, validate_payload


def _default_crm_upsert(enriched_envelope: dict[str, Any]) -> dict[str, Any]:
    lead = enriched_envelope["enriched"]
    return {
        "status": "processed",
        "record_id": enriched_envelope["record_id"],
        "idempotency_key": enriched_envelope["idempotency_key"],
        "crm_action": f"upsert_{lead['crm_target']}_contact",
        "enriched": lead,
    }


def run_pipeline(
    payload: dict[str, Any],
    *,
    idempotency_store: IdempotencyStore | None = None,
    enrich_provider: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
    worker: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Validate, enrich, score, and idempotently route a single B2B lead payload."""
    validated = validate_payload(payload)
    max_retries = int(os.getenv("MAX_RETRIES", "3"))
    backoff = float(os.getenv("RETRY_BACKOFF_SECONDS", "0.05"))
    timeout = float(os.getenv("REQUEST_TIMEOUT_SECONDS", "15"))

    enriched = execute_with_retry(
        lambda: enrich_and_score_lead(validated, provider=enrich_provider),
        max_retries=max_retries,
        backoff_seconds=backoff,
        timeout_seconds=timeout,
    )

    idem_key = IdempotencyStore.build_key(enriched["normalized_email"])
    if idempotency_store is not None and idempotency_store.has(idem_key):
        prior = idempotency_store.get(idem_key) or {}
        return {
            **prior,
            "status": "skipped_duplicate",
            "idempotency_key": idem_key,
        }

    envelope = {
        "record_id": validated["record_id"],
        "idempotency_key": idem_key,
        "enriched": enriched,
    }
    fn = worker if worker is not None else _default_crm_upsert
    result = execute_with_retry(
        lambda: fn(envelope),
        max_retries=max_retries,
        backoff_seconds=backoff,
        timeout_seconds=timeout,
    )

    if idempotency_store is not None:
        idempotency_store.record(idem_key, result)
    return result


def process_leads_csv(
    csv_path: str | Path,
    *,
    idempotency_store: IdempotencyStore | None = None,
) -> dict[str, Any]:
    """Enrich a batch CSV of leads, deduplicating repeats and quarantining malformed rows."""
    path = Path(csv_path)
    if not path.is_file():
        raise FileNotFoundError(f"Leads CSV not found: {path}")

    store = idempotency_store if idempotency_store is not None else IdempotencyStore()
    processed: list[dict[str, Any]] = []
    dead_letter: list[dict[str, Any]] = []

    with path.open("r", encoding="utf-8", newline="") as handle:
        for row_num, row in enumerate(csv.DictReader(handle), start=2):
            payload = {
                **row,
                "action": row.get("action") or "enrich_lead",
            }
            try:
                processed.append(run_pipeline(payload, idempotency_store=store))
            except ValueError as exc:
                dead_letter.append(
                    {
                        "csv_row": row_num,
                        "record_id": row.get("record_id", ""),
                        "error": str(exc),
                    }
                )

    return {
        "total_rows": len(processed) + len(dead_letter),
        "hot_count": sum(
            1
            for r in processed
            if r["status"] == "processed" and r["enriched"]["routing_tier"] == "HOT_SALES_ALERT"
        ),
        "warm_count": sum(
            1
            for r in processed
            if r["status"] == "processed" and r["enriched"]["routing_tier"] == "WARM_NURTURE"
        ),
        "disqualified_count": sum(
            1
            for r in processed
            if r["status"] == "processed" and r["enriched"]["routing_tier"] == "DISQUALIFIED"
        ),
        "duplicate_count": sum(1 for r in processed if r["status"] == "skipped_duplicate"),
        "dead_letter_count": len(dead_letter),
        "processed": processed,
        "dead_letter": dead_letter,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Enrich, ICP-score, and route synthetic B2B CRM leads."
    )
    parser.add_argument("--csv", help="Path to a batch leads CSV file.")
    parser.add_argument("--json", help="Path to a single webhook lead JSON file.")
    args = parser.parse_args(argv)

    if args.json:
        payload = json.loads(Path(args.json).read_text(encoding="utf-8"))
        output: dict[str, Any] = run_pipeline(payload)
    else:
        default_csv = args.csv or str(Path(__file__).resolve().parent.parent / "dummy_data" / "sample_leads.csv")
        output = process_leads_csv(default_csv)

    print(json.dumps(output, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
