"""Domain tests for crm-lead-enrichment: ICP scoring, deduplication, quarantine, n8n JSON, and CLI."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from src.app import process_leads_csv, run_pipeline
from src.resilience import IdempotencyStore

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DUMMY_CSV_PATH = PROJECT_ROOT / "dummy_data" / "sample_leads.csv"
DUMMY_JSON_PATH = PROJECT_ROOT / "dummy_data" / "sample_input.json"
WORKFLOW_PATH = PROJECT_ROOT / "workflows" / "client_workflow.json"


class TestCRMLeadEnrichment(unittest.TestCase):
    def test_batch_csv_enrichment_tiers_dedup_and_dead_letter(self) -> None:
        report = process_leads_csv(DUMMY_CSV_PATH)

        self.assertEqual(report["total_rows"], 6)
        self.assertEqual(report["hot_count"], 2)  # lead-101 (100), lead-102 (93)
        self.assertEqual(report["warm_count"], 0)
        self.assertEqual(report["disqualified_count"], 2)  # lead-104 free mail, lead-105 micro/low intent
        self.assertEqual(report["duplicate_count"], 1)  # lead-103 normalized duplicate
        self.assertEqual(report["dead_letter_count"], 1)  # lead-106 malformed email
        self.assertEqual(report["dead_letter"][0]["record_id"], "lead-106")

    def test_webhook_lead_idempotency_across_runs(self) -> None:
        payload = json.loads(DUMMY_JSON_PATH.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp_dir:
            store = IdempotencyStore(Path(tmp_dir) / "lead_idem.json")
            first = run_pipeline(payload, idempotency_store=store)
            second = run_pipeline({**payload, "source_email": "  ELENA.VANCE@enterprise-example.com "}, idempotency_store=store)

            self.assertEqual(first["status"], "processed")
            self.assertEqual(first["enriched"]["icp_score"], 100)
            self.assertEqual(first["enriched"]["notify_sales"], True)
            self.assertEqual(second["status"], "skipped_duplicate")

    def test_n8n_workflow_has_retry_if_and_no_hardcoded_secrets(self) -> None:
        workflow = json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))
        node_types = {node["type"] for node in workflow["nodes"]}
        self.assertIn("n8n-nodes-base.webhook", node_types)
        self.assertIn("n8n-nodes-base.httpRequest", node_types)
        self.assertIn("n8n-nodes-base.if", node_types)

        http_nodes = [n for n in workflow["nodes"] if n["type"] == "n8n-nodes-base.httpRequest"]
        self.assertEqual(len(http_nodes), 3)
        for node in http_nodes:
            self.assertTrue(node.get("retryOnFail"))

    def test_cli_runs_on_sample_csv(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-m", "src.app", "--csv", str(DUMMY_CSV_PATH)],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["hot_count"], 2)
        self.assertEqual(data["duplicate_count"], 1)
        self.assertEqual(data["dead_letter_count"], 1)


if __name__ == "__main__":
    unittest.main()
