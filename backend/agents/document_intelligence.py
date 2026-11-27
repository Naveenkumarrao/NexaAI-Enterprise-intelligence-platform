import re
import operator
from collections import Counter
from typing import Annotated, Any, TypedDict


class DocumentIntelligenceState(TypedDict, total=False):
    documents: list[dict[str, Any]]
    required_fields: list[str]
    compliance_terms: list[str]
    requested_agent_ids: list[str] | None
    execution_plan: dict[str, Any]
    checkpointed_agent_ids: list[str]
    use_llm: bool
    classifications: list[dict[str, Any]]
    extractions: list[dict[str, Any]]
    validation: list[dict[str, Any]]
    compliance: list[dict[str, Any]]
    risks: list[dict[str, Any]]
    financial_intelligence: list[dict[str, Any]]
    fraud_indicators: list[dict[str, Any]]
    cross_document_findings: list[dict[str, Any]]
    recommendation: dict[str, Any]
    evidence: list[dict[str, str]]
    verification: dict[str, Any]
    agent_runs: Annotated[list[dict[str, Any]], operator.add]


RISK_TERMS = {
    "High": (
        "unlimited liability",
        "personal guarantee",
        "automatic renewal",
        "penalty",
        "service interruption",
        "business continuity",
    ),
    "Medium": (
        "termination",
        "late fee",
        "sole discretion",
        "non-refundable",
        "indemn",
        "price increase",
        "budget overrun",
        "delivery delay",
        "interest rate",
    ),
}


def _excerpt(text: str, term: str, radius: int = 100) -> str:
    match = re.search(re.escape(term), text, re.IGNORECASE)
    if not match:
        return ""
    start = max(0, match.start() - radius)
    end = min(len(text), match.end() + radius)
    return " ".join(text[start:end].split())


def _evidence(document: dict[str, Any], term: str, label: str) -> dict[str, str]:
    return {
        "document": document["filename"],
        "label": label,
        "excerpt": _excerpt(document["text"], term),
    }


def _trace(
    state: DocumentIntelligenceState,
    agent_id: str,
    name: str,
    summary: str,
    output_count: int,
) -> list[dict[str, Any]]:
    return [{
        "agent_id": agent_id,
        "name": name,
        "status": "completed",
        "summary": summary,
        "output_count": output_count,
    }]


def document_classification_agent(
    state: DocumentIntelligenceState,
) -> DocumentIntelligenceState:
    classifications = [
        {
            "document_id": document["document_id"],
            "filename": document["filename"],
            "category": document["category"],
            "confidence": document["confidence"],
        }
        for document in state["documents"]
    ]
    return {
        "classifications": classifications,
        "agent_runs": _trace(
            state,
            "classification",
            "Document Classification Agent",
            f"Categorized {len(classifications)} document(s).",
            len(classifications),
        ),
    }


def intelligent_extraction_agent(
    state: DocumentIntelligenceState,
) -> DocumentIntelligenceState:
    extractions = [
        {"document_id": document["document_id"], **document["fields"]}
        for document in state["documents"]
    ]
    field_count = sum(
        len(item["amounts"])
        + len(item["dates"])
        + len(item["emails"])
        + len(item["reference_numbers"])
        for item in extractions
    )
    return {
        "extractions": extractions,
        "agent_runs": _trace(
            state,
            "extraction",
            "Intelligent Data Extraction Agent",
            f"Extracted {field_count} structured value(s).",
            field_count,
        ),
    }


def document_validation_agent(
    state: DocumentIntelligenceState,
) -> DocumentIntelligenceState:
    required_fields = state.get("required_fields", [])
    findings = []
    for document in state["documents"]:
        missing_fields = [
            field
            for field in required_fields
            if not re.search(re.escape(field), document["text"], re.IGNORECASE)
        ]
        findings.append(
            {
                "document_id": document["document_id"],
                "filename": document["filename"],
                "status": "needs_review" if missing_fields else "passed",
                "missing_fields": missing_fields,
                "checked_fields": required_fields,
            }
        )
    needs_review = sum(item["status"] == "needs_review" for item in findings)
    return {
        "validation": findings,
        "agent_runs": _trace(
            state,
            "validation",
            "Document Validation Agent",
            f"{needs_review} document(s) need required-field review.",
            len(findings),
        ),
    }


def compliance_agent(state: DocumentIntelligenceState) -> DocumentIntelligenceState:
    terms = state.get("compliance_terms", [])
    findings = []
    for document in state["documents"]:
        matched_terms = [
            term
            for term in terms
            if re.search(re.escape(term), document["text"], re.IGNORECASE)
        ]
        missing_terms = [term for term in terms if term not in matched_terms]
        findings.append(
            {
                "document_id": document["document_id"],
                "filename": document["filename"],
                "status": "needs_review" if missing_terms else "matched",
                "matched_terms": matched_terms,
                "terms_to_review": missing_terms,
                "note": "Checklist matches are not a legal compliance determination.",
            }
        )
    return {
        "compliance": findings,
        "agent_runs": _trace(
            state,
            "compliance",
            "Compliance Agent",
            f"Checked {len(terms)} configured policy term(s).",
            sum(len(item["matched_terms"]) + len(item["terms_to_review"]) for item in findings),
        ),
    }


def risk_assessment_agent(
    state: DocumentIntelligenceState,
) -> DocumentIntelligenceState:
    findings = []
    for document in state["documents"]:
        lowered = document["text"].lower()
        for severity, terms in RISK_TERMS.items():
            for term in terms:
                if term in lowered:
                    findings.append(
                        {
                            "document_id": document["document_id"],
                            "filename": document["filename"],
                            "severity": severity,
                            "finding": f"Review clause mentioning '{term}'.",
                            "evidence": _evidence(document, term, "Risk clause"),
                        }
                    )
    return {
        "risks": findings,
        "agent_runs": _trace(
            state,
            "risk-assessment",
            "Risk Assessment Agent",
            f"Flagged {len(findings)} contractual or operational risk phrase(s).",
            len(findings),
        ),
    }


def financial_intelligence_agent(
    state: DocumentIntelligenceState,
) -> DocumentIntelligenceState:
    insights = []
    for document in state["documents"]:
        metrics = document["fields"]["financial_metrics"]
        if not metrics:
            continue
        item: dict[str, Any] = {
            "document_id": document["document_id"],
            "filename": document["filename"],
            "metrics": metrics,
        }
        if "budget_variance" in metrics:
            item["budget_status"] = (
                "over_budget" if metrics["budget_variance"] > 0 else "within_budget"
            )
        insights.append(item)
    return {
        "financial_intelligence": insights,
        "agent_runs": _trace(
            state,
            "financial-intelligence",
            "Financial Intelligence Agent",
            f"Analyzed financial figures in {len(insights)} document(s).",
            len(insights),
        ),
    }


def document_fraud_agent(
    state: DocumentIntelligenceState,
) -> DocumentIntelligenceState:
    findings = []
    reference_pattern = (
        r"\b(?:invoice|contract|purchase order|PO)\s*(?:number|no\.?|#)?\s*[:#-]?\s*"
        r"([A-Z0-9][A-Z0-9/-]{2,})\b"
    )
    indicators = ("altered", "tampered", "forged", "inconsistent", "unauthorized change")
    for document in state["documents"]:
        lowered = document["text"].lower()
        for term in indicators:
            if term in lowered:
                findings.append(
                    {
                        "document_id": document["document_id"],
                        "filename": document["filename"],
                        "indicator": f"Document text references '{term}'.",
                        "severity": "review",
                        "evidence": _evidence(document, term, "Potential inconsistency"),
                    }
                )
        references = Counter(
            re.findall(reference_pattern, document["text"], re.IGNORECASE)
        )
        for reference, count in references.items():
            if count > 1:
                findings.append(
                    {
                        "document_id": document["document_id"],
                        "filename": document["filename"],
                        "indicator": f"Reference number '{reference}' appears more than once.",
                        "severity": "review",
                        "evidence": _evidence(document, reference, "Repeated reference"),
                    }
                )
    return {
        "fraud_indicators": findings,
        "agent_runs": _trace(
            state,
            "fraud-detection",
            "Document Fraud Detection Agent",
            f"Flagged {len(findings)} indicator(s) for manual verification.",
            len(findings),
        ),
    }


def multi_document_reasoning_agent(
    state: DocumentIntelligenceState,
) -> DocumentIntelligenceState:
    documents = state["documents"]
    findings = []
    if len(documents) > 1:
        for field, label in (("amounts", "monetary values"), ("dates", "dates")):
            values_by_file = {
                document["filename"]: set(document["fields"][field])
                for document in documents
            }
            common_values = set.intersection(*values_by_file.values())
            if any(values_by_file.values()) and not common_values:
                findings.append(
                    {
                        "finding": f"No identical {label} were found across the selected documents.",
                        "evidence": [
                            {"document": filename, field: sorted(values)}
                            for filename, values in values_by_file.items()
                        ],
                        "interpretation": (
                            "Confirm that the documents describe the same transaction or "
                            "period before treating this as a discrepancy."
                        ),
                    }
                )
    return {
        "cross_document_findings": findings,
        "agent_runs": _trace(
            state,
            "multi-document-reasoning",
            "Multi-Document Reasoning Agent",
            f"Compared shared values across {len(documents)} document(s).",
            len(findings),
        ),
    }


def recommendation_agent(
    state: DocumentIntelligenceState,
) -> DocumentIntelligenceState:
    validation_gaps = sum(bool(item["missing_fields"]) for item in state.get("validation", []))
    compliance_gaps = sum(bool(item["terms_to_review"]) for item in state.get("compliance", []))
    risks = state.get("risks", [])
    fraud = state.get("fraud_indicators", [])
    budget_overruns = sum(
        item.get("budget_status") == "over_budget"
        for item in state.get("financial_intelligence", [])
    )
    reasoning = [
        f"{len(risks)} risk clause(s) identified",
        f"{len(fraud)} potential inconsistency indicator(s) found",
        f"{validation_gaps} document(s) have missing required fields",
        f"{compliance_gaps} document(s) have policy terms to review",
        f"{budget_overruns} document(s) exceed their stated budget",
    ]
    needs_escalation = risks or fraud or validation_gaps or compliance_gaps or budget_overruns
    fallback_text = (
        "Hold approval until the flagged terms, missing fields, and financial exceptions are verified against the source documents."
        if needs_escalation
        else "No configured checks were flagged. Confirm the extracted figures and business context before making a decision."
    )
    text = fallback_text
    mode = "rule_based"
    fallback_reason = ""
    attempts = 0
    if state.get("use_llm", True):
        from langchain_core.messages import HumanMessage, SystemMessage
        from backend.llm_factory import get_llm

        evidence_summary = {
            "validation_gaps": validation_gaps,
            "compliance_gaps": compliance_gaps,
            "risk_findings": [
                {"severity": item["severity"], "finding": item["finding"]}
                for item in risks
            ],
            "fraud_indicators": [item["indicator"] for item in fraud],
            "financial_findings": state.get("financial_intelligence", []),
            "cross_document_findings": state.get("cross_document_findings", []),
            "verification": state.get("verification", {}),
        }
        for attempts in range(1, 3):
            try:
                response = get_llm(temperature=0.1, timeout=30).invoke(
                    [
                        SystemMessage(
                            content=(
                                "You are a cautious business decision-support agent. "
                                "Recommend a next step using only the supplied verified findings. "
                                "Do not invent facts, assert legal compliance, or claim fraud. "
                                "If evidence is incomplete, recommend human verification. "
                                "Return a concise recommendation and explain the key reasons."
                            )
                        ),
                        HumanMessage(
                            content=(
                                "Prepare an explainable decision recommendation from these findings. "
                                "Mention when checks were skipped or verification found warnings.\n\n"
                                f"{evidence_summary}"
                            )
                        ),
                    ]
                )
                generated_text = str(response.content).strip()
                if not generated_text:
                    raise RuntimeError("The configured model returned an empty recommendation")
                text = generated_text
                mode = "llm"
                break
            except Exception as exc:
                fallback_reason = f"Model attempt {attempts} failed: {exc}"
        else:
            mode = "rule_fallback"

    return {
        "recommendation": {
            "text": text,
            "reasoning": reasoning,
            "mode": mode,
            "fallback_reason": fallback_reason,
        },
        "agent_runs": [
            {
                **_trace(
                    state,
                    "recommendations",
                    "AI Recommendation Agent",
                    (
                        "Generated the next step from verified findings."
                        if mode == "llm"
                        else "Used a transparent rule-based recommendation because the configured model was unavailable."
                        if mode == "rule_fallback"
                        else "Generated an explainable recommendation from completed agent findings."
                    ),
                    1,
                )[0],
                "status": "fallback" if mode == "rule_fallback" else "completed",
                "attempts": attempts,
            }
        ],
    }


def explainability_agent(state: DocumentIntelligenceState) -> DocumentIntelligenceState:
    evidence: list[dict[str, str]] = []
    for document in state["documents"]:
        fields = document["fields"]
        for amount in fields["amounts"]:
            evidence.append(_evidence(document, amount, "Extracted amount"))
        for date in fields["dates"]:
            evidence.append(_evidence(document, date, "Extracted date"))
        metric_labels = {
            "revenue": ("revenue", "sales"),
            "expenses": ("expenses", "operating costs", "expenditure"),
            "budget": ("budget", "budgeted amount"),
            "assets": ("total assets", "assets"),
            "liabilities": ("total liabilities", "liabilities"),
        }
        for metric in fields["financial_metrics"]:
            for label in metric_labels.get(metric, ()):
                if re.search(re.escape(label), document["text"], re.IGNORECASE):
                    evidence.append(
                        _evidence(document, label, f"Financial metric: {metric}")
                    )
                    break
    for finding in (
        *state.get("risks", []),
        *state.get("fraud_indicators", []),
    ):
        if finding.get("evidence"):
            evidence.append(finding["evidence"])
    for document, checks in zip(
        state["documents"], state.get("compliance", [])
    ):
        evidence.extend(
            _evidence(document, term, "Policy checklist match")
            for term in checks["matched_terms"]
        )

    unique_evidence = []
    seen = set()
    for item in evidence:
        key = (item["document"], item["label"], item["excerpt"])
        if key not in seen:
            seen.add(key)
            unique_evidence.append(item)
    return {
        "evidence": unique_evidence,
        "agent_runs": _trace(
            state,
            "explainability",
            "Explainability Agent",
            f"Linked {len(unique_evidence)} finding(s) to source excerpts.",
            len(unique_evidence),
        ),
    }
