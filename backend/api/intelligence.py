import difflib
import io
import json
import re
import uuid
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.graph.intelligence_workflow import run_intelligence_workflow
from backend.database import (
    ApprovalRecord,
    ConversationMessage,
    DocumentRecord,
    TaskRecord,
    WorkflowExecutionRecord,
    WorkflowRecord,
    get_db,
)
from backend.execution_manager import PRIORITY_VALUES, execution_manager
from backend.tools.document_processor import extract_text_from_file
from backend.tools.ocr_tool import extract_with_ocr

router = APIRouter(prefix="/intelligence", tags=["Intelligence"])

CATEGORY_TERMS = {
    "Contract": ("agreement", "contract", "parties", "governing law", "termination"),
    "Invoice": ("invoice", "bill to", "amount due", "invoice number", "subtotal"),
    "Financial report": ("balance sheet", "income statement", "revenue", "cash flow"),
    "Proposal": ("proposal", "scope of work", "deliverables", "pricing"),
    "Policy": ("policy", "guidelines", "compliance", "procedure"),
}
FINANCIAL_PATTERN = re.compile(
    r"(?<!\w)(?:USD|EUR|GBP|CAD|AUD|\$|€|£)\s?-?\d[\d,]*(?:\.\d{1,2})?"
    r"|-?\d[\d,]*(?:\.\d{1,2})?\s?(?:USD|EUR|GBP|CAD|AUD)(?!\w)",
    re.IGNORECASE,
)
DATE_PATTERN = re.compile(
    r"\b(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|"
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|"
    r"Dec(?:ember)?)\s+\d{1,2},?\s+\d{4})\b",
    re.IGNORECASE,
)


class AnalyzeRequest(BaseModel):
    document_ids: list[str] = Field(min_length=1)
    required_fields: list[str] = Field(default_factory=list)
    compliance_terms: list[str] = Field(default_factory=list)
    agent_ids: list[
        Literal[
            "classification",
            "extraction",
            "validation",
            "compliance",
            "risk-assessment",
            "financial-intelligence",
            "fraud-detection",
            "multi-document-reasoning",
            "recommendations",
            "explainability",
        ]
    ] | None = None
    use_ai_recommendation: bool = True


class CompareRequest(BaseModel):
    document_ids: list[str] = Field(min_length=2, max_length=2)

    @field_validator("document_ids")
    @classmethod
    def require_different_versions(cls, value: list[str]) -> list[str]:
        if value[0] == value[1]:
            raise ValueError("Choose two different documents to compare")
        return value


class WorkflowRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    steps: list[str] = Field(default_factory=list)


class ApprovalRequest(BaseModel):
    decision: Literal["approved", "rejected"]
    reviewer_comment: str = ""


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    document_ids: list[str] = Field(default_factory=list)


class WorkflowRunRequest(BaseModel):
    document_ids: list[str] = Field(min_length=1)
    priority: Literal["low", "normal", "high", "urgent"] = "normal"


class IntelligenceRunRequest(AnalyzeRequest):
    priority: Literal["low", "normal", "high", "urgent"] = "normal"


def _classify(filename: str, text: str) -> tuple[str, float]:
    haystack = f"{filename} {text[:5000]}".lower()
    scores = {
        category: sum(term in haystack for term in terms)
        for category, terms in CATEGORY_TERMS.items()
    }
    category, score = max(scores.items(), key=lambda item: item[1])
    total = sum(scores.values())
    return (category if score else "Other", round(score / total, 2) if total else 0.0)


def _extract_fields(filename: str, text: str) -> dict[str, Any]:
    amounts = list(dict.fromkeys(match.group(0).strip() for match in FINANCIAL_PATTERN.finditer(text)))
    dates = list(dict.fromkeys(match.group(0) for match in DATE_PATTERN.finditer(text)))
    emails = list(dict.fromkeys(re.findall(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b", text)))
    identifiers = list(
        dict.fromkeys(
            re.findall(
                r"\b(?:invoice|contract|purchase order|PO)\s*(?:number|no\.?|#)?\s*[:#-]?\s*"
                r"([A-Z0-9][A-Z0-9/-]{2,})\b",
                text,
                re.IGNORECASE,
            )
        )
    )
    financial_metrics: dict[str, float] = {}
    metric_patterns = {
        "revenue": r"\b(?:revenue|sales)\b\s*(?:[:=]|\bis\b)?\s*(?:USD|EUR|GBP|CAD|AUD|[$€£])?\s*(-?\d[\d,]*(?:\.\d{1,2})?)",
        "expenses": r"\b(?:expenses|operating costs|expenditure)\b\s*(?:[:=]|\bis\b)?\s*(?:USD|EUR|GBP|CAD|AUD|[$€£])?\s*(-?\d[\d,]*(?:\.\d{1,2})?)",
        "budget": r"\b(?:budget|budgeted amount)\b\s*(?:[:=]|\bis\b)?\s*(?:USD|EUR|GBP|CAD|AUD|[$€£])?\s*(-?\d[\d,]*(?:\.\d{1,2})?)",
        "assets": r"\b(?:total assets|assets)\b\s*(?:[:=]|\bis\b)?\s*(?:USD|EUR|GBP|CAD|AUD|[$€£])?\s*(-?\d[\d,]*(?:\.\d{1,2})?)",
        "liabilities": r"\b(?:total liabilities|liabilities)\b\s*(?:[:=]|\bis\b)?\s*(?:USD|EUR|GBP|CAD|AUD|[$€£])?\s*(-?\d[\d,]*(?:\.\d{1,2})?)",
    }
    for metric, pattern in metric_patterns.items():
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            financial_metrics[metric] = float(match.group(1).replace(",", ""))
    if "revenue" in financial_metrics and "expenses" in financial_metrics:
        revenue = financial_metrics["revenue"]
        profit = revenue - financial_metrics["expenses"]
        financial_metrics["operating_profit"] = profit
        if revenue > 0:
            financial_metrics["operating_margin_percent"] = round(profit / revenue * 100, 2)
            financial_metrics["expenses_to_revenue_percent"] = round(
                financial_metrics["expenses"] / revenue * 100, 2
            )
    if {"expenses", "budget"}.issubset(financial_metrics):
        budget = financial_metrics["budget"]
        variance = financial_metrics["expenses"] - budget
        financial_metrics["budget_variance"] = variance
        if budget > 0:
            financial_metrics["budget_variance_percent"] = round(variance / budget * 100, 2)
    if {"assets", "liabilities"}.issubset(financial_metrics):
        assets = financial_metrics["assets"]
        if assets > 0:
            financial_metrics["liabilities_to_assets_percent"] = round(
                financial_metrics["liabilities"] / assets * 100, 2
            )
    return {
        "filename": filename,
        "document_type": _classify(filename, text)[0],
        "amounts": amounts,
        "dates": dates,
        "emails": emails,
        "reference_numbers": identifiers,
        "financial_metrics": financial_metrics,
        "word_count": len(text.split()),
    }


async def _load_documents(
    db: AsyncSession, document_ids: list[str]
) -> list[tuple[DocumentRecord, str]]:
    documents: list[tuple[DocumentRecord, str]] = []
    for document_id in dict.fromkeys(document_ids):
        result = await db.execute(
            select(DocumentRecord).where(DocumentRecord.id == document_id)
        )
        document = result.scalar_one_or_none()
        if not document:
            raise HTTPException(status_code=404, detail=f"Document {document_id} not found")
        text = document.extracted_text or ""
        if not text.strip():
            try:
                extracted = extract_text_from_file(document.file_path)
                text = extracted["text"]
                if len(text.strip()) < 100 and document.file_type in {
                    ".pdf", ".png", ".jpg", ".jpeg", ".tiff"
                }:
                    text = extract_with_ocr(document.file_path)
            except Exception as exc:
                raise HTTPException(
                    status_code=422,
                    detail=f"Could not extract text from {document.filename}: {exc}",
                ) from exc
            if not text.strip():
                raise HTTPException(
                    status_code=422,
                    detail=f"No text could be extracted from {document.filename}",
                )
            document.extracted_text = text
            document.status = "processed"
        documents.append((document, text))
    await db.commit()
    return documents


def _prepare_intelligence_state(
    documents: list[tuple[DocumentRecord, str]],
    required_fields: list[str],
    compliance_terms: list[str],
    agent_ids: list[str] | None = None,
    use_llm: bool = False,
) -> dict[str, Any]:
    agent_documents = []
    for document, text in documents:
        category, confidence = _classify(document.filename, text)
        agent_documents.append(
            {
                "document_id": document.id,
                "filename": document.filename,
                "text": text,
                "category": category,
                "confidence": confidence,
                "fields": _extract_fields(document.filename, text),
            }
        )
    return {
        "documents": agent_documents,
        "required_fields": required_fields,
        "compliance_terms": compliance_terms,
        "requested_agent_ids": agent_ids,
        "use_llm": use_llm,
        "agent_runs": [],
    }


def _format_intelligence_result(result: dict[str, Any]) -> dict[str, Any]:
    agent_runs = sorted(
        result.get("agent_runs", []),
        key=lambda run: {
            "classification": 0,
            "extraction": 1,
            "validation": 2,
            "compliance": 3,
            "risk-assessment": 4,
            "financial-intelligence": 5,
            "fraud-detection": 6,
            "multi-document-reasoning": 7,
            "result-verification": 8,
            "recommendations": 9,
            "explainability": 10,
        }.get(run["agent_id"], 99),
    )
    return {
        "classifications": result.get("classifications", []),
        "extractions": result.get("extractions", []),
        "validation": result.get("validation", []),
        "compliance": result.get("compliance", []),
        "risks": result.get("risks", []),
        "financial_intelligence": result.get("financial_intelligence", []),
        "fraud_indicators": result.get("fraud_indicators", []),
        "cross_document_findings": result.get("cross_document_findings", []),
        "recommendation": result.get("recommendation", {}),
        "evidence": result.get("evidence", []),
        "agent_runs": agent_runs,
        "execution_plan": result.get("execution_plan", {}),
        "verification": result.get("verification", {}),
        "disclaimer": "Automated review is decision support, not legal, accounting, or forensic advice.",
    }


def _build_analysis(
    documents: list[tuple[DocumentRecord, str]],
    required_fields: list[str],
    compliance_terms: list[str],
    agent_ids: list[str] | None = None,
    use_llm: bool = False,
) -> dict[str, Any]:
    initial_state = _prepare_intelligence_state(
        documents, required_fields, compliance_terms, agent_ids, use_llm
    )
    result = run_intelligence_workflow(initial_state)
    return _format_intelligence_result(result)


def _approval_payload(record: ApprovalRecord) -> dict[str, Any]:
    return {
        "approval_id": record.id,
        "title": record.title,
        "summary": record.summary,
        "document_ids": record.document_ids or [],
        "evidence": record.evidence or [],
        "status": record.status,
        "reviewer_comment": record.reviewer_comment,
        "created_at": record.created_at.isoformat() if record.created_at else None,
    }


def _execution_payload(
    record: WorkflowExecutionRecord, include_result: bool = False
) -> dict[str, Any]:
    priority_name = next(
        (name for name, value in PRIORITY_VALUES.items() if value == record.priority),
        "normal",
    )
    payload = {
        "run_id": record.id,
        "kind": record.kind,
        "status": record.status,
        "priority": priority_name,
        "priority_rank": record.priority,
        "attempts": record.attempts,
        "max_attempts": record.max_attempts,
        "progress": record.progress or [],
        "error": record.error,
        "created_at": record.created_at.isoformat() if record.created_at else None,
        "updated_at": record.updated_at.isoformat() if record.updated_at else None,
    }
    if include_result:
        payload["result"] = record.result
    return payload


async def _validate_document_ids(db: AsyncSession, document_ids: list[str]) -> list[str]:
    unique_ids = list(dict.fromkeys(document_ids))
    result = await db.execute(
        select(DocumentRecord.id).where(DocumentRecord.id.in_(unique_ids))
    )
    existing_ids = set(result.scalars().all())
    missing_ids = [document_id for document_id in unique_ids if document_id not in existing_ids]
    if missing_ids:
        raise HTTPException(status_code=404, detail=f"Document {missing_ids[0]} not found")
    return unique_ids


async def _submit_execution(
    db: AsyncSession, kind: str, input_data: dict[str, Any], priority: str
) -> WorkflowExecutionRecord:
    record = WorkflowExecutionRecord(
        id=str(uuid.uuid4()),
        kind=kind,
        priority=PRIORITY_VALUES[priority],
        status="queued",
        input_data=input_data,
    )
    db.add(record)
    await db.commit()
    await execution_manager.enqueue(record.id)
    return record


@router.get("/overview")
async def get_overview(db: AsyncSession = Depends(get_db)):
    documents = (await db.execute(select(DocumentRecord))).scalars().all()
    tasks = (await db.execute(select(TaskRecord))).scalars().all()
    approvals = (await db.execute(select(ApprovalRecord))).scalars().all()
    now = datetime.utcnow().date()
    activity_by_day = [
        {
            "date": (now - timedelta(days=day_offset)).isoformat(),
            "documents": sum(
                document.created_at is not None
                and document.created_at.date() == now - timedelta(days=day_offset)
                for document in documents
            ),
            "reviews": sum(
                approval.created_at is not None
                and approval.created_at.date() == now - timedelta(days=day_offset)
                for approval in approvals
            ),
        }
        for day_offset in range(6, -1, -1)
    ]
    category_counts = Counter(
        _classify(document.filename, document.extracted_text or "")[0]
        for document in documents
        if document.extracted_text
    )
    return {
        "documents_total": len(documents),
        "documents_processed": sum(document.status == "processed" for document in documents),
        "tasks_total": len(tasks),
        "tasks_completed": sum(task.status == "completed" for task in tasks),
        "approvals_pending": sum(item.status == "pending" for item in approvals),
        "approvals_breakdown": {
            status: sum(item.status == status for item in approvals)
            for status in ("pending", "approved", "rejected")
        },
        "activity_by_day": activity_by_day,
        "document_categories": [
            {"category": category, "count": count}
            for category, count in category_counts.most_common()
        ],
        "recent_documents": [
            {
                "doc_id": document.id,
                "filename": document.filename,
                "file_type": document.file_type,
                "status": document.status,
                "created_at": document.created_at.isoformat() if document.created_at else None,
            }
            for document in sorted(
                documents, key=lambda item: item.created_at or datetime.min, reverse=True
            )[:5]
        ],
        "recent_tasks": [
            {
                "task_id": task.id,
                "task_type": task.task_type,
                "status": task.status,
                "created_at": task.created_at.isoformat() if task.created_at else None,
            }
            for task in sorted(
                tasks, key=lambda item: item.created_at or datetime.min, reverse=True
            )[:5]
        ],
    }


@router.post("/analyze")
async def analyze_documents(
    req: AnalyzeRequest, db: AsyncSession = Depends(get_db)
):
    documents = await _load_documents(db, req.document_ids)
    analysis = _build_analysis(
        documents,
        req.required_fields,
        req.compliance_terms,
        req.agent_ids,
        req.use_ai_recommendation,
    )

    approval = ApprovalRecord(
        id=str(uuid.uuid4()),
        title="Business intelligence review",
        summary=analysis["recommendation"]["text"],
        document_ids=[document.id for document, _ in documents],
        evidence=analysis["evidence"][:20],
    )
    db.add(approval)
    await db.commit()
    analysis["approval"] = _approval_payload(approval)
    return analysis


@router.post("/runs")
async def submit_intelligence_run(
    req: IntelligenceRunRequest, db: AsyncSession = Depends(get_db)
):
    document_ids = await _validate_document_ids(db, req.document_ids)
    record = await _submit_execution(
        db,
        "intelligence",
        {
            "document_ids": document_ids,
            "required_fields": req.required_fields,
            "compliance_terms": req.compliance_terms,
            "agent_ids": req.agent_ids,
            "use_ai_recommendation": req.use_ai_recommendation,
        },
        req.priority,
    )
    return _execution_payload(record)


@router.get("/runs")
async def list_intelligence_runs(
    limit: int = Query(default=100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
):
    rows = (
        await db.execute(
            select(WorkflowExecutionRecord)
            .where(WorkflowExecutionRecord.kind.in_(("intelligence", "saved-workflow")))
            .order_by(WorkflowExecutionRecord.created_at.desc())
            .limit(limit)
        )
    ).scalars()
    return [_execution_payload(row) for row in rows]


@router.get("/runs/{run_id}")
async def get_intelligence_run(
    run_id: str, db: AsyncSession = Depends(get_db)
):
    result = await db.execute(
        select(WorkflowExecutionRecord).where(
            WorkflowExecutionRecord.id == run_id,
            WorkflowExecutionRecord.kind.in_(("intelligence", "saved-workflow")),
        )
    )
    record = result.scalar_one_or_none()
    if not record:
        raise HTTPException(status_code=404, detail="Intelligence run not found")
    return _execution_payload(record, include_result=True)


@router.post("/runs/{run_id}/retry")
async def retry_intelligence_run(run_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(WorkflowExecutionRecord).where(
            WorkflowExecutionRecord.id == run_id,
            WorkflowExecutionRecord.kind.in_(("intelligence", "saved-workflow")),
        )
    )
    record = result.scalar_one_or_none()
    if not record:
        raise HTTPException(status_code=404, detail="Intelligence run not found")
    try:
        await execution_manager.retry(run_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    await db.refresh(record)
    return _execution_payload(record)


@router.get("/extract/{document_id}")
async def extract_document_fields(
    document_id: str, db: AsyncSession = Depends(get_db)
):
    documents = await _load_documents(db, [document_id])
    document, text = documents[0]
    fields = _extract_fields(document.filename, text)
    return {
        "document_id": document.id,
        **fields,
        "evidence": [
            {"field": "amounts", "values": fields["amounts"]},
            {"field": "dates", "values": fields["dates"]},
        ],
    }


@router.get("/extract/{document_id}/excel")
async def export_extracted_fields(
    document_id: str, db: AsyncSession = Depends(get_db)
):
    documents = await _load_documents(db, [document_id])
    document, text = documents[0]
    fields = _extract_fields(document.filename, text)
    output = io.BytesIO()
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Extracted fields"
    sheet.append(["Field", "Value"])
    for key, value in fields.items():
        if isinstance(value, list):
            value = ", ".join(value)
        elif isinstance(value, dict):
            value = json.dumps(value, sort_keys=True)
        sheet.append([key, value])
    workbook.save(output)
    output.seek(0)
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "-", Path(document.filename).stem).strip(".-")
    filename = f"{safe_stem or 'document'}-extracted.xlsx"
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/compare-versions")
async def compare_document_versions(
    req: CompareRequest, db: AsyncSession = Depends(get_db)
):
    documents = await _load_documents(db, req.document_ids)
    (first, first_text), (second, second_text) = documents
    first_lines = first_text.splitlines()
    second_lines = second_text.splitlines()
    matcher = difflib.SequenceMatcher(a=first_lines, b=second_lines)
    changes = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "equal":
            changes.append(
                {
                    "change": tag,
                    "version_1_lines": [i1 + 1, i2],
                    "version_2_lines": [j1 + 1, j2],
                    "version_1": first_lines[i1:i2],
                    "version_2": second_lines[j1:j2],
                }
            )
    return {
        "version_1": {"document_id": first.id, "filename": first.filename},
        "version_2": {"document_id": second.id, "filename": second.filename},
        "change_count": len(changes),
        "changes": changes,
        "summary": f"{len(changes)} changed section(s) found.",
    }


@router.get("/workflows")
async def list_workflows(db: AsyncSession = Depends(get_db)):
    rows = (await db.execute(select(WorkflowRecord).order_by(WorkflowRecord.updated_at.desc()))).scalars()
    return [
        {
            "workflow_id": row.id,
            "name": row.name,
            "description": row.description,
            "steps": row.steps or [],
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }
        for row in rows
    ]


@router.post("/workflows")
async def create_workflow(
    req: WorkflowRequest, db: AsyncSession = Depends(get_db)
):
    record = WorkflowRecord(
        id=str(uuid.uuid4()),
        name=req.name.strip(),
        description=req.description,
        steps=req.steps,
    )
    if not record.name:
        raise HTTPException(status_code=422, detail="Workflow name must not be blank")
    db.add(record)
    await db.commit()
    return {
        "workflow_id": record.id,
        "name": record.name,
        "description": record.description,
        "steps": record.steps,
    }


@router.put("/workflows/{workflow_id}")
async def update_workflow(
    workflow_id: str,
    req: WorkflowRequest,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(WorkflowRecord).where(WorkflowRecord.id == workflow_id)
    )
    workflow = result.scalar_one_or_none()
    if not workflow:
        raise HTTPException(status_code=404, detail="Workflow not found")
    workflow.name = req.name.strip()
    if not workflow.name:
        raise HTTPException(status_code=422, detail="Workflow name must not be blank")
    workflow.description = req.description
    workflow.steps = req.steps
    workflow.updated_at = datetime.utcnow()
    await db.commit()
    return {
        "workflow_id": workflow.id,
        "name": workflow.name,
        "description": workflow.description,
        "steps": workflow.steps,
    }


@router.delete("/workflows/{workflow_id}")
async def delete_workflow(workflow_id: str, db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(WorkflowRecord).where(WorkflowRecord.id == workflow_id)
    )
    workflow = result.scalar_one_or_none()
    if not workflow:
        raise HTTPException(status_code=404, detail="Workflow not found")
    await db.delete(workflow)
    await db.commit()
    return {"workflow_id": workflow_id, "status": "deleted"}


@router.get("/approvals")
async def list_approvals(
    status: Literal["pending", "approved", "rejected"] | None = None,
    db: AsyncSession = Depends(get_db),
):
    query = select(ApprovalRecord).order_by(ApprovalRecord.created_at.desc())
    if status:
        query = query.where(ApprovalRecord.status == status)
    rows = (await db.execute(query)).scalars().all()
    return [_approval_payload(record) for record in rows]


@router.post("/approvals/{approval_id}")
async def decide_approval(
    approval_id: str,
    req: ApprovalRequest,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(ApprovalRecord).where(ApprovalRecord.id == approval_id)
    )
    approval = result.scalar_one_or_none()
    if not approval:
        raise HTTPException(status_code=404, detail="Approval request not found")
    if approval.status != "pending":
        raise HTTPException(status_code=409, detail="Approval request was already reviewed")
    approval.status = req.decision
    approval.reviewer_comment = req.reviewer_comment
    approval.updated_at = datetime.utcnow()
    await db.commit()
    return _approval_payload(approval)


@router.get("/memory/{conversation_id}")
async def get_conversation(
    conversation_id: str, db: AsyncSession = Depends(get_db)
):
    rows = (
        await db.execute(
            select(ConversationMessage)
            .where(ConversationMessage.conversation_id == conversation_id)
            .order_by(ConversationMessage.created_at.asc())
        )
    ).scalars().all()
    return [
        {
            "message_id": row.id,
            "role": row.role,
            "content": row.content,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        for row in rows
    ]


@router.post("/memory/{conversation_id}/chat")
async def chat_with_memory(
    conversation_id: str,
    req: ChatRequest,
    db: AsyncSession = Depends(get_db),
):
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
    from backend.llm_factory import get_llm

    documents = await _load_documents(db, req.document_ids) if req.document_ids else []
    prior = (
        await db.execute(
            select(ConversationMessage)
            .where(ConversationMessage.conversation_id == conversation_id)
            .order_by(ConversationMessage.created_at.desc())
            .limit(12)
        )
    ).scalars().all()
    history = list(reversed(prior))
    context = "\n\n".join(
        f"Document: {document.filename}\n{text[:12000]}"
        for document, text in documents
    )
    system = (
        "You are a business document assistant. Use only supplied document context and "
        "conversation history for factual claims. State when evidence is unavailable and "
        "cite the source filename when possible. Do not present legal or financial advice "
        "as a substitute for professional review.\n\n"
        f"Selected document context:\n{context or 'No documents selected.'}"
    )
    messages = [SystemMessage(content=system)]
    messages.extend(
        HumanMessage(content=row.content) if row.role == "user"
        else AIMessage(content=row.content)
        for row in history
    )
    messages.append(HumanMessage(content=req.message.strip()))
    try:
        response = get_llm(temperature=0.1).invoke(messages)
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Conversation model is unavailable: {exc}",
        ) from exc
    answer = str(response.content).strip()
    if not answer:
        raise HTTPException(status_code=502, detail="The model returned an empty response")
    db.add_all(
        [
            ConversationMessage(
                id=str(uuid.uuid4()),
                conversation_id=conversation_id,
                role="user",
                content=req.message.strip(),
            ),
            ConversationMessage(
                id=str(uuid.uuid4()),
                conversation_id=conversation_id,
                role="assistant",
                content=answer,
            ),
        ]
    )
    await db.commit()
    return {"conversation_id": conversation_id, "answer": answer}


@router.post("/workflow-run/{workflow_id}")
async def run_saved_workflow(
    workflow_id: str,
    req: WorkflowRunRequest,
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(WorkflowRecord).where(WorkflowRecord.id == workflow_id)
    )
    workflow = result.scalar_one_or_none()
    if not workflow:
        raise HTTPException(status_code=404, detail="Workflow not found")
    document_ids = await _validate_document_ids(db, req.document_ids)
    analysis_steps = workflow.steps or []
    required_fields = [step.partition(":")[2].strip() for step in analysis_steps if step.startswith("validate:")]
    compliance_terms = [step.partition(":")[2].strip() for step in analysis_steps if step.startswith("compliance:")]
    record = await _submit_execution(
        db,
        "saved-workflow",
        {
            "workflow_id": workflow.id,
            "workflow_name": workflow.name,
            "document_ids": document_ids,
            "required_fields": required_fields,
            "compliance_terms": compliance_terms,
            "agent_ids": None,
            "use_ai_recommendation": True,
        },
        req.priority,
    )
    return {
        **_execution_payload(record),
        "workflow_id": workflow.id,
        "workflow_name": workflow.name,
    }
