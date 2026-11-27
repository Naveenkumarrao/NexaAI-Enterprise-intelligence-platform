from types import SimpleNamespace
import unittest

from backend.api.intelligence import _build_analysis, _classify, _extract_fields
from backend.graph.intelligence_workflow import stream_intelligence_workflow


class DocumentIntelligenceTests(unittest.TestCase):
    def test_extracts_structured_fields_and_classifies_document(self):
        text = (
            "INVOICE Number INV-204\nAmount due: $1,250.00\n"
            "Invoice date: March 15, 2025\nContact: accounts@example.com"
        )

        fields = _extract_fields("invoice.pdf", text)

        self.assertEqual(fields["document_type"], "Invoice")
        self.assertIn("$1,250.00", fields["amounts"])
        self.assertIn("March 15, 2025", fields["dates"])
        self.assertIn("accounts@example.com", fields["emails"])
        self.assertIn("INV-204", fields["reference_numbers"])
        self.assertEqual(_classify("contract.pdf", "Agreement between both parties")[0], "Contract")

    def test_analysis_flags_missing_fields_and_includes_source_evidence(self):
        document = SimpleNamespace(id="doc-1", filename="agreement.txt")
        result = _build_analysis(
            [(document, "Agreement contains an automatic renewal and unlimited liability clause.")],
            required_fields=["effective date"],
            compliance_terms=["confidentiality"],
        )

        self.assertEqual(result["validation"][0]["status"], "needs_review")
        self.assertEqual(result["validation"][0]["missing_fields"], ["effective date"])
        self.assertEqual(result["compliance"][0]["terms_to_review"], ["confidentiality"])
        self.assertEqual(len(result["risks"]), 2)
        self.assertIn("automatic renewal", result["risks"][0]["evidence"]["excerpt"].lower())
        self.assertIn("agreement.txt", result["risks"][0]["evidence"]["document"])
        self.assertIn("approval", result["recommendation"]["text"].lower())
        self.assertEqual(len(result["agent_runs"]), 11)
        self.assertTrue(
            all(run["status"] in {"completed", "skipped"} for run in result["agent_runs"])
        )
        self.assertEqual(result["verification"]["status"], "verified")

    def test_cross_document_checks_are_explained_as_review_signals(self):
        documents = [
            (SimpleNamespace(id="doc-a", filename="a.txt"), "Total is $100.00 on 1/1/2025"),
            (SimpleNamespace(id="doc-b", filename="b.txt"), "Total is $200.00 on 2/1/2025"),
        ]

        result = _build_analysis(documents, [], [])

        self.assertEqual(len(result["cross_document_findings"]), 2)
        self.assertTrue(all(item["interpretation"] for item in result["cross_document_findings"]))

    def test_financial_ratios_and_repeated_references_are_flagged(self):
        document = SimpleNamespace(id="doc-finance", filename="statement.txt")
        text = (
            "Revenue: $1,000.00\nExpenses: $800.00\nBudget: $900.00\n"
            "Purchase order PO-77\nPurchase order PO-77"
        )

        fields = _extract_fields(document.filename, text)
        result = _build_analysis([(document, text)], [], [])

        self.assertEqual(fields["financial_metrics"]["operating_profit"], 200)
        self.assertEqual(fields["financial_metrics"]["operating_margin_percent"], 20)
        self.assertEqual(fields["financial_metrics"]["expenses_to_revenue_percent"], 80)
        self.assertEqual(fields["financial_metrics"]["budget_variance"], -100)
        self.assertEqual(fields["financial_metrics"]["budget_variance_percent"], -11.11)
        self.assertTrue(any("PO-77" in item["indicator"] for item in result["fraud_indicators"]))
        self.assertTrue(any(item["label"] == "Financial metric: revenue" for item in result["evidence"]))


class IntelligenceStreamingTests(unittest.IsolatedAsyncioTestCase):
    async def test_stream_emits_individual_agent_progress_and_final_state(self):
        state = {
            "documents": [
                {
                    "document_id": "doc-1",
                    "filename": "invoice.txt",
                    "text": "Invoice total is $250.00.",
                    "category": "Invoice",
                    "confidence": 1.0,
                    "fields": {"amounts": ["$250.00"], "dates": []},
                }
            ],
            "required_fields": [],
            "compliance_terms": [],
            "requested_agent_ids": ["classification"],
            "use_llm": False,
            "agent_runs": [],
        }
        updates = []

        async def collect_progress(update):
            updates.append(update)

        result = await stream_intelligence_workflow(state, collect_progress)

        self.assertGreater(len(updates), 1)
        self.assertTrue(
            any(
                run["agent_id"] == "classification"
                for update in updates
                for run in update.get("agent_runs", [])
            )
        )
        self.assertEqual(result["classifications"][0]["category"], "Invoice")
        self.assertIn("verification", result)


if __name__ == "__main__":
    unittest.main()
