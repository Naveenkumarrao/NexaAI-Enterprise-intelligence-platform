import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool


class IntelligenceRunApiTests(unittest.TestCase):
    @staticmethod
    def wait_for_run(client, run_id):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            response = client.get(f"/intelligence/runs/{run_id}")
            if response.json()["status"] in {"completed", "failed"}:
                return response
            time.sleep(0.05)
        return response

    def test_run_is_queued_tracked_and_persisted_without_model_access(self):
        from backend import database, execution_manager as manager_module
        from backend.config import settings
        from backend.main import app

        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            documents_dir = data_dir / "documents"
            documents_dir.mkdir()
            test_engine = create_async_engine(
                f"sqlite+aiosqlite:///{data_dir / 'integration.db'}",
                poolclass=NullPool,
            )
            test_sessions = sessionmaker(
                test_engine, class_=AsyncSession, expire_on_commit=False
            )
            original_engine = database.engine
            original_sessions = database.AsyncSessionLocal
            original_manager_sessions = manager_module.AsyncSessionLocal
            original_documents_dir = settings.DOCUMENTS_DIR
            database.engine = test_engine
            database.AsyncSessionLocal = test_sessions
            manager_module.AsyncSessionLocal = test_sessions
            settings.DOCUMENTS_DIR = documents_dir
            try:
                with TestClient(app) as client:
                    uploaded = client.post(
                        "/documents/upload",
                        files={
                            "file": (
                                "invoice.txt",
                                b"INVOICE Number INV-204\nAmount due: $1,250.00",
                                "text/plain",
                            )
                        },
                    )
                    self.assertEqual(uploaded.status_code, 200, uploaded.text)
                    document_id = uploaded.json()["doc_id"]
                    submitted = client.post(
                        "/intelligence/runs",
                        json={
                            "document_ids": [document_id],
                            "agent_ids": ["classification"],
                            "use_ai_recommendation": False,
                            "priority": "high",
                        },
                    )
                    self.assertEqual(submitted.status_code, 200, submitted.text)
                    run_id = submitted.json()["run_id"]
                    self.assertEqual(submitted.json()["priority"], "high")

                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline:
                        run = client.get(f"/intelligence/runs/{run_id}")
                        self.assertEqual(run.status_code, 200, run.text)
                        if run.json()["status"] in {"completed", "failed"}:
                            break
                        time.sleep(0.05)

                    self.assertEqual(run.json()["status"], "completed", run.text)
                    result = run.json()["result"]
                    self.assertEqual(result["classifications"][0]["category"], "Invoice")
                    self.assertTrue(result["agent_runs"])
                    self.assertTrue(any(event["agent_id"] == "classification" for event in run.json()["progress"]))
                    approvals = client.get("/intelligence/approvals")
                    self.assertEqual(approvals.status_code, 200, approvals.text)
                    self.assertTrue(any(item["approval_id"] == result["approval"]["approval_id"] for item in approvals.json()))
                    history = client.get("/intelligence/runs")
                    self.assertNotIn("result", history.json()[0])

                    from backend.graph.intelligence_workflow import (
                        stream_intelligence_workflow as original_stream,
                    )

                    async def always_fail(state, callback):
                        raise RuntimeError("simulated agent service failure")

                    with patch(
                        "backend.graph.intelligence_workflow.stream_intelligence_workflow",
                        new=always_fail,
                    ):
                        failed_submission = client.post(
                            "/intelligence/runs",
                            json={
                                "document_ids": [document_id],
                                "agent_ids": ["classification"],
                                "use_ai_recommendation": False,
                            },
                        )
                        failed_run_id = failed_submission.json()["run_id"]
                        failed_run = self.wait_for_run(client, failed_run_id)
                    self.assertEqual(failed_run.json()["status"], "failed")
                    self.assertEqual(failed_run.json()["attempts"], 3)

                    with patch(
                        "backend.graph.intelligence_workflow.stream_intelligence_workflow",
                        new=original_stream,
                    ):
                        retried = client.post(
                            f"/intelligence/runs/{failed_run_id}/retry"
                        )
                        self.assertEqual(retried.status_code, 200, retried.text)
                        retried_run = self.wait_for_run(client, failed_run_id)
                    self.assertEqual(retried_run.json()["status"], "completed")
                    self.assertEqual(retried_run.json()["attempts"], 1)
            finally:
                database.engine = original_engine
                database.AsyncSessionLocal = original_sessions
                manager_module.AsyncSessionLocal = original_manager_sessions
                settings.DOCUMENTS_DIR = original_documents_dir
                asyncio.run(test_engine.dispose())

    def test_interrupted_report_task_resumes_from_checkpoint(self):
        from backend import database, execution_manager as manager_module
        from backend.config import settings
        from backend.database import TaskRecord, WorkflowExecutionRecord
        from backend.execution_manager import PRIORITY_VALUES
        from backend.main import app

        with tempfile.TemporaryDirectory() as temp_dir:
            data_dir = Path(temp_dir)
            documents_dir = data_dir / "documents"
            documents_dir.mkdir()
            test_engine = create_async_engine(
                f"sqlite+aiosqlite:///{data_dir / 'recovery.db'}",
                poolclass=NullPool,
            )
            test_sessions = sessionmaker(
                test_engine, class_=AsyncSession, expire_on_commit=False
            )
            original_engine = database.engine
            original_sessions = database.AsyncSessionLocal
            original_manager_sessions = manager_module.AsyncSessionLocal
            original_documents_dir = settings.DOCUMENTS_DIR
            database.engine = test_engine
            database.AsyncSessionLocal = test_sessions
            manager_module.AsyncSessionLocal = test_sessions
            settings.DOCUMENTS_DIR = documents_dir
            task_id = "recovered-report-task"
            run_id = "recovered-report-run"
            checkpoint_state = {
                "task_id": task_id,
                "resume_from": "analysis_agent",
                "task_type": "analysis",
                "user_instruction": "Summarize the document",
                "workflow_steps": ["supervisor: completed", "analysis_agent: running"],
            }

            async def seed_interrupted_execution():
                async with test_engine.begin() as connection:
                    await connection.run_sync(database.Base.metadata.create_all)
                async with test_sessions() as session:
                    session.add(
                        TaskRecord(
                            id=task_id,
                            task_type="analysis",
                            user_instruction="Summarize the document",
                            status="running",
                            workflow_steps=checkpoint_state["workflow_steps"],
                        )
                    )
                    session.add(
                        WorkflowExecutionRecord(
                            id=run_id,
                            task_id=task_id,
                            kind="report",
                            priority=PRIORITY_VALUES["normal"],
                            status="running",
                            input_data={"agent_state": checkpoint_state},
                            checkpoint={
                                "agent_state": checkpoint_state,
                                "steps": checkpoint_state["workflow_steps"],
                            },
                            attempts=1,
                            max_attempts=3,
                        )
                    )
                    await session.commit()

            asyncio.run(seed_interrupted_execution())
            resumed_from = []

            async def complete_resumed_report(state, progress_callback):
                resumed_from.append(state["resume_from"])
                final_state = {
                    **state,
                    "analysis_result": {},
                    "comparison_result": {},
                    "report_data": {"summary": "Recovered report"},
                    "pdf_path": "",
                    "excel_path": "",
                    "document_names": {},
                    "workflow_steps": ["analysis_agent: completed", "report_agent: completed"],
                    "next": "END",
                }
                await progress_callback(final_state)
                return final_state

            try:
                with patch(
                    "backend.graph.workflow.run_workflow",
                    new=complete_resumed_report,
                ):
                    with TestClient(app) as client:
                        deadline = time.monotonic() + 10
                        while time.monotonic() < deadline:
                            task = client.get(f"/tasks/{task_id}")
                            if task.json()["status"] in {"completed", "failed"}:
                                break
                            time.sleep(0.05)

                        self.assertEqual(task.json()["status"], "completed", task.text)
                        self.assertEqual(task.json()["result"]["report"]["summary"], "Recovered report")
                        self.assertEqual(resumed_from, ["analysis_agent"])
            finally:
                database.engine = original_engine
                database.AsyncSessionLocal = original_sessions
                manager_module.AsyncSessionLocal = original_manager_sessions
                settings.DOCUMENTS_DIR = original_documents_dir
                asyncio.run(test_engine.dispose())


if __name__ == "__main__":
    unittest.main()
