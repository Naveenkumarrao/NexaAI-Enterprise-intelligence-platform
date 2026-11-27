import asyncio
import logging
import uuid
from datetime import datetime
from itertools import count
from typing import Any

from sqlalchemy import select

from backend.database import (
    ApprovalRecord,
    AsyncSessionLocal,
    TaskRecord,
    WorkflowExecutionRecord,
)

logger = logging.getLogger(__name__)
PRIORITY_VALUES = {"low": 10, "normal": 50, "high": 80, "urgent": 100}
CHECKPOINT_OUTPUTS = (
    "execution_plan",
    "classifications",
    "extractions",
    "validation",
    "compliance",
    "risks",
    "financial_intelligence",
    "fraud_indicators",
    "cross_document_findings",
    "verification",
    "recommendation",
    "evidence",
    "agent_runs",
)


class ExecutionManager:
    def __init__(self) -> None:
        self._queue: asyncio.PriorityQueue[tuple[int, float, int, str]] = asyncio.PriorityQueue()
        self._sequence = count()
        self._worker_task: asyncio.Task | None = None

    async def start(self) -> None:
        if self._worker_task:
            return
        self._queue = asyncio.PriorityQueue()
        self._sequence = count()
        queued: list[WorkflowExecutionRecord]
        async with AsyncSessionLocal() as db:
            queued = list(
                (
                    await db.execute(
                        select(WorkflowExecutionRecord)
                        .where(WorkflowExecutionRecord.status.in_(("queued", "running")))
                        .order_by(WorkflowExecutionRecord.created_at.asc())
                    )
                ).scalars()
            )
            for record in queued:
                if record.status == "running":
                    record.status = "queued"
                    record.error = None
                    record.progress = [
                        *(record.progress or []),
                        self._event(
                            "recovery",
                            "queued",
                            "Recovered interrupted execution from its last checkpoint.",
                        ),
                    ]
                if record.task_id:
                    task_result = await db.execute(
                        select(TaskRecord).where(TaskRecord.id == record.task_id)
                    )
                    task = task_result.scalar_one_or_none()
                    if task and task.status == "running":
                        task.status = "pending"
            await db.commit()
        for record in queued:
            await self._put(record)
        self._worker_task = asyncio.create_task(self._run_queue(), name="nexaai-execution-worker")

    async def stop(self) -> None:
        worker = self._worker_task
        if not worker:
            return
        self._worker_task = None
        worker.cancel()
        try:
            await worker
        except asyncio.CancelledError:
            pass

    async def enqueue(self, execution_id: str) -> None:
        if not self._worker_task:
            raise RuntimeError("Execution manager is not running")
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(WorkflowExecutionRecord).where(
                    WorkflowExecutionRecord.id == execution_id
                )
            )
            record = result.scalar_one_or_none()
            if not record:
                raise ValueError(f"Execution {execution_id} does not exist")
        await self._put(record)

    async def _put(self, record: WorkflowExecutionRecord) -> None:
        created_at = record.created_at.timestamp() if record.created_at else 0.0
        await self._queue.put(
            (-record.priority, created_at, next(self._sequence), record.id)
        )

    @staticmethod
    def _event(agent_id: str, status: str, message: str) -> dict[str, str]:
        return {
            "event_id": str(uuid.uuid4()),
            "agent_id": agent_id,
            "status": status,
            "message": message,
            "timestamp": datetime.utcnow().isoformat(),
        }

    async def _run_queue(self) -> None:
        while True:
            _, _, _, execution_id = await self._queue.get()
            try:
                await self._execute(execution_id)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("Unexpected execution worker failure for %s", execution_id)
                try:
                    async with AsyncSessionLocal() as db:
                        result = await db.execute(
                            select(WorkflowExecutionRecord).where(
                                WorkflowExecutionRecord.id == execution_id
                            )
                        )
                        execution = result.scalar_one_or_none()
                        if execution and execution.status in {"queued", "running"}:
                            attempt = max(1, execution.attempts)
                        else:
                            attempt = 0
                    if attempt:
                        await self._handle_failure(execution_id, attempt, exc)
                except Exception:
                    logger.exception(
                        "Could not persist failure state for execution %s",
                        execution_id,
                    )
            finally:
                self._queue.task_done()

    async def _execute(self, execution_id: str) -> None:
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(WorkflowExecutionRecord).where(
                    WorkflowExecutionRecord.id == execution_id
                )
            )
            execution = result.scalar_one_or_none()
            if not execution or execution.status not in {"queued", "running"}:
                return
            execution.status = "running"
            execution.attempts += 1
            execution.error = None
            execution.updated_at = datetime.utcnow()
            attempt = execution.attempts
            kind = execution.kind
            input_data = dict(execution.input_data or {})
            checkpoint = dict(execution.checkpoint or {})
            execution.progress = [
                *(execution.progress or []),
                self._event("workflow", "running", f"Execution started (attempt {attempt})."),
            ]
            if execution.task_id:
                task_result = await db.execute(
                    select(TaskRecord).where(TaskRecord.id == execution.task_id)
                )
                task = task_result.scalar_one_or_none()
                if task:
                    task.status = "running"
                    task.error = None
            await db.commit()

        try:
            if kind in {"intelligence", "saved-workflow"}:
                result_data = await self._execute_intelligence(
                    execution_id, input_data, checkpoint
                )
            elif kind == "report":
                result_data = await self._execute_report(
                    execution_id, input_data, checkpoint
                )
            else:
                raise ValueError(f"Unsupported execution kind: {kind}")
        except Exception as exc:
            await self._handle_failure(execution_id, attempt, exc)
            return

        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(WorkflowExecutionRecord).where(
                    WorkflowExecutionRecord.id == execution_id
                )
            )
            execution = result.scalar_one_or_none()
            if not execution:
                return

            if kind in {"intelligence", "saved-workflow"}:
                approval = ApprovalRecord(
                    id=str(uuid.uuid4()),
                    title=(
                        f"Approval: {input_data['workflow_name']}"
                        if kind == "saved-workflow"
                        else "Business intelligence review"
                    ),
                    summary=result_data["recommendation"]["text"],
                    document_ids=input_data["document_ids"],
                    evidence=result_data["evidence"][:20],
                )
                db.add(approval)
                await db.flush()
                from backend.api.intelligence import _approval_payload

                result_data["approval"] = _approval_payload(approval)
            execution.result = result_data
            execution.status = "completed"
            execution.error = None
            execution.updated_at = datetime.utcnow()
            execution.progress = [
                *(execution.progress or []),
                self._event("workflow", "completed", "Execution completed successfully."),
            ]
            if execution.task_id:
                task_result = await db.execute(
                    select(TaskRecord).where(TaskRecord.id == execution.task_id)
                )
                task = task_result.scalar_one_or_none()
                if task:
                    task.status = "completed"
                    task.result = result_data
                    task.error = None
                    task.updated_at = datetime.utcnow()
            await db.commit()

    async def _execute_intelligence(
        self,
        execution_id: str,
        input_data: dict[str, Any],
        checkpoint: dict[str, Any],
    ) -> dict[str, Any]:
        from backend.api.intelligence import (
            _format_intelligence_result,
            _load_documents,
            _prepare_intelligence_state,
        )
        from backend.graph.intelligence_workflow import stream_intelligence_workflow

        async with AsyncSessionLocal() as db:
            documents = await _load_documents(db, input_data["document_ids"])
        state = _prepare_intelligence_state(
            documents,
            input_data.get("required_fields", []),
            input_data.get("compliance_terms", []),
            input_data.get("agent_ids"),
            input_data.get("use_ai_recommendation", True),
        )
        for key in CHECKPOINT_OUTPUTS:
            if key in checkpoint:
                state[key] = checkpoint[key]
        state["checkpointed_agent_ids"] = checkpoint.get("checkpointed_agent_ids", [])

        async def publish_progress(agent_state: dict[str, Any]) -> None:
            await self._save_intelligence_checkpoint(execution_id, agent_state)

        final_state = await stream_intelligence_workflow(state, publish_progress)
        return _format_intelligence_result(final_state)

    async def _save_intelligence_checkpoint(
        self, execution_id: str, state: dict[str, Any]
    ) -> None:
        runs = list(state.get("agent_runs", []))
        checkpoint = {
            key: state[key]
            for key in CHECKPOINT_OUTPUTS
            if key in state
        }
        checkpoint["checkpointed_agent_ids"] = [
            item["agent_id"]
            for item in runs
            if item.get("status") in {"completed", "skipped", "fallback"}
            and item.get("agent_id") not in {"result-verification"}
        ]
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(WorkflowExecutionRecord).where(
                    WorkflowExecutionRecord.id == execution_id
                )
            )
            execution = result.scalar_one_or_none()
            if not execution or execution.status != "running":
                return
            seen = set(
                (execution.checkpoint or {}).get("progress_signatures", [])
            )
            signatures = {
                f"{run.get('agent_id')}:{run.get('status')}:{run.get('attempts')}"
                for run in runs
            }
            new_events = [
                self._event(
                    run.get("agent_id", "agent"),
                    run.get("status", "running"),
                    run.get("summary", "Agent state updated."),
                )
                for run in runs
                if f"{run.get('agent_id')}:{run.get('status')}:{run.get('attempts')}" not in seen
            ]
            execution.progress = [
                *(execution.progress or []),
                *new_events,
            ][-300:]
            checkpoint["progress_signatures"] = sorted(seen | signatures)
            execution.checkpoint = checkpoint
            execution.updated_at = datetime.utcnow()
            await db.commit()

    async def _execute_report(
        self,
        execution_id: str,
        input_data: dict[str, Any],
        checkpoint: dict[str, Any],
    ) -> dict[str, Any]:
        from backend.graph.workflow import run_workflow

        state = checkpoint.get("agent_state") or input_data["agent_state"]
        if state.get("resume_from") == "END":
            final_state = state
        else:
            async def publish_progress(agent_state: dict[str, Any]) -> None:
                checkpoint_state = dict(agent_state)
                checkpoint_state["resume_from"] = agent_state.get("next") or "supervisor"
                async with AsyncSessionLocal() as db:
                    result = await db.execute(
                        select(WorkflowExecutionRecord).where(
                            WorkflowExecutionRecord.id == execution_id
                        )
                    )
                    execution = result.scalar_one_or_none()
                    if not execution or execution.status != "running":
                        return
                    steps = list(agent_state.get("workflow_steps", []))
                    previous_steps = set(execution.checkpoint.get("steps", [])) if execution.checkpoint else set()
                    new_steps = [step for step in steps if step not in previous_steps]
                    execution.progress = [
                        *(execution.progress or []),
                        *[
                            self._event(
                                step.partition(":")[0],
                                "completed" if "completed" in step else "running",
                                step,
                            )
                            for step in new_steps
                        ],
                    ][-300:]
                    execution.checkpoint = {
                        "agent_state": checkpoint_state,
                        "steps": steps,
                    }
                    execution.updated_at = datetime.utcnow()
                    if execution.task_id:
                        task_result = await db.execute(
                            select(TaskRecord).where(TaskRecord.id == execution.task_id)
                        )
                        task = task_result.scalar_one_or_none()
                        if task:
                            task.workflow_steps = steps
                            task.updated_at = datetime.utcnow()
                    await db.commit()

            final_state = await run_workflow(state, progress_callback=publish_progress)
        return {
            "analysis": final_state.get("analysis_result", {}),
            "comparison": final_state.get("comparison_result", {}),
            "report": final_state.get("report_data", {}),
            "pdf_path": final_state.get("pdf_path", ""),
            "excel_path": final_state.get("excel_path", ""),
            "documents": [
                {"doc_id": doc_id, "filename": filename}
                for doc_id, filename in final_state.get("document_names", {}).items()
            ],
        }

    async def _handle_failure(
        self, execution_id: str, attempt: int, error: Exception
    ) -> None:
        should_retry = False
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(WorkflowExecutionRecord).where(
                    WorkflowExecutionRecord.id == execution_id
                )
            )
            execution = result.scalar_one_or_none()
            if not execution:
                return
            message = str(error)
            execution.error = message
            execution.updated_at = datetime.utcnow()
            execution.progress = [
                *(execution.progress or []),
                self._event(
                    "workflow",
                    "retrying" if attempt < execution.max_attempts else "failed",
                    f"Attempt {attempt} failed: {message}",
                ),
            ][-300:]
            should_retry = attempt < execution.max_attempts
            execution.status = "queued" if should_retry else "failed"
            if execution.task_id:
                task_result = await db.execute(
                    select(TaskRecord).where(TaskRecord.id == execution.task_id)
                )
                task = task_result.scalar_one_or_none()
                if task:
                    task.status = "pending" if should_retry else "failed"
                    task.error = None if should_retry else message
                    task.updated_at = datetime.utcnow()
            await db.commit()
            priority = execution.priority
            created_at = execution.created_at
        if should_retry:
            await asyncio.sleep(min(0.25 * attempt, 1.0))
            await self._queue.put(
                (
                    -priority,
                    created_at.timestamp() if created_at else 0.0,
                    next(self._sequence),
                    execution_id,
                )
            )

    async def retry(self, execution_id: str) -> None:
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(WorkflowExecutionRecord).where(
                    WorkflowExecutionRecord.id == execution_id
                )
            )
            execution = result.scalar_one_or_none()
            if not execution:
                raise ValueError("Execution not found")
            if execution.status != "failed":
                raise ValueError("Only failed executions can be retried")
            execution.status = "queued"
            execution.attempts = 0
            execution.error = None
            execution.updated_at = datetime.utcnow()
            execution.progress = [
                *(execution.progress or []),
                self._event("workflow", "queued", "Execution queued for manual retry."),
            ]
            if execution.task_id:
                task_result = await db.execute(
                    select(TaskRecord).where(TaskRecord.id == execution.task_id)
                )
                task = task_result.scalar_one_or_none()
                if task:
                    task.status = "pending"
                    task.error = None
                    task.updated_at = datetime.utcnow()
            await db.commit()
        await self.enqueue(execution_id)


execution_manager = ExecutionManager()
