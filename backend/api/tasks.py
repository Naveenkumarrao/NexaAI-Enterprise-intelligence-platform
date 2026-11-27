import uuid
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from pydantic import BaseModel, Field, field_validator
from typing import List, Literal
from backend.database import (
    get_db,
    TaskRecord,
    DocumentRecord,
    WorkflowExecutionRecord,
)
from backend.agents.state import AgentState
from backend.execution_manager import PRIORITY_VALUES, execution_manager

router = APIRouter(prefix="/tasks", tags=["Tasks"])


class TaskCreateRequest(BaseModel):
    user_instruction: str = Field(min_length=1)
    task_type: Literal["analysis", "comparison", "summary", "report"] = "analysis"
    document_ids: List[str] = Field(min_length=1)
    priority: Literal["low", "normal", "high", "urgent"] = "normal"

    @field_validator("user_instruction")
    @classmethod
    def instruction_must_not_be_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("User instruction must not be blank")
        return value


@router.post("/")
async def create_task(
    req: TaskCreateRequest,
    db: AsyncSession = Depends(get_db),
):
    if req.task_type == "comparison" and len(set(req.document_ids)) < 2:
        raise HTTPException(
            status_code=422,
            detail="Comparison workflows require at least two distinct documents",
        )

    # Validate documents exist
    doc_paths = []
    document_names = {}
    for doc_id in req.document_ids:
        result = await db.execute(select(DocumentRecord).where(DocumentRecord.id == doc_id))
        doc = result.scalar_one_or_none()
        if not doc:
            raise HTTPException(status_code=404, detail=f"Document {doc_id} not found")
        doc_paths.append(doc.file_path)
        document_names[doc_id] = doc.filename

    task_id = str(uuid.uuid4())
    record = TaskRecord(
        id=task_id,
        task_type=req.task_type,
        user_instruction=req.user_instruction,
        status="pending",
        workflow_steps=[],
    )
    db.add(record)
    await db.commit()

    initial_state: AgentState = {
        "task_id": task_id,
        "resume_from": "supervisor",
        "task_type": req.task_type,
        "user_instruction": req.user_instruction,
        "document_ids": req.document_ids,
        "document_names": document_names,
        "document_paths": doc_paths,
        "extracted_texts": {},
        "chunks": {},
        "embeddings_ready": False,
        "combined_index_id": "",
        "retrieved_context": "",
        "analysis_result": {},
        "comparison_result": {},
        "report_data": {},
        "pdf_path": "",
        "excel_path": "",
        "workflow_steps": [],
        "next": "",
        "error": None,
    }

    execution = WorkflowExecutionRecord(
        id=str(uuid.uuid4()),
        task_id=task_id,
        kind="report",
        priority=PRIORITY_VALUES[req.priority],
        status="queued",
        input_data={"agent_state": initial_state},
    )
    db.add(execution)
    await db.commit()
    await execution_manager.enqueue(execution.id)

    return {
        "task_id": task_id,
        "run_id": execution.id,
        "status": "pending",
        "priority": req.priority,
        "message": "Workflow queued",
    }


@router.get("/")
async def list_tasks(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(TaskRecord).order_by(TaskRecord.created_at.desc()))
    tasks = result.scalars().all()
    return [
        {
            "task_id": t.id,
            "task_type": t.task_type,
            "user_instruction": t.user_instruction,
            "status": t.status,
            "created_at": str(t.created_at),
            "updated_at": str(t.updated_at),
        }
        for t in tasks
    ]


@router.get("/{task_id}")
async def get_task(task_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(TaskRecord).where(TaskRecord.id == task_id))
    task = result.scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    execution_result = await db.execute(
        select(WorkflowExecutionRecord).where(
            WorkflowExecutionRecord.task_id == task_id
        )
    )
    execution = execution_result.scalar_one_or_none()
    return {
        "task_id": task.id,
        "task_type": task.task_type,
        "user_instruction": task.user_instruction,
        "status": task.status,
        "workflow_steps": task.workflow_steps,
        "result": task.result,
        "error": task.error,
        "run_id": execution.id if execution else None,
        "priority": execution.priority if execution else None,
        "progress": execution.progress if execution else [],
        "attempts": execution.attempts if execution else 0,
        "created_at": str(task.created_at),
        "updated_at": str(task.updated_at),
    }


@router.post("/{task_id}/retry")
async def retry_task(task_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(WorkflowExecutionRecord).where(
            WorkflowExecutionRecord.task_id == task_id
        )
    )
    execution = result.scalar_one_or_none()
    if not execution:
        raise HTTPException(status_code=404, detail="Task execution not found")
    try:
        await execution_manager.retry(execution.id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"task_id": task_id, "run_id": execution.id, "status": "queued"}
