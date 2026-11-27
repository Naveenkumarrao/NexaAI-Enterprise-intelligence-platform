import re
import time
from collections.abc import Awaitable, Callable
from typing import Any

from langgraph.graph import END, StateGraph

from backend.agents.document_intelligence import (
    DocumentIntelligenceState,
    compliance_agent,
    document_classification_agent,
    document_fraud_agent,
    document_validation_agent,
    explainability_agent,
    financial_intelligence_agent,
    intelligent_extraction_agent,
    multi_document_reasoning_agent,
    recommendation_agent,
    risk_assessment_agent,
)


AGENT_NODES = (
    ("classification", "classification_agent", document_classification_agent, "classifications"),
    ("extraction", "extraction_agent", intelligent_extraction_agent, "extractions"),
    ("validation", "validation_agent", document_validation_agent, "validation"),
    ("compliance", "compliance_agent", compliance_agent, "compliance"),
    ("risk-assessment", "risk_agent", risk_assessment_agent, "risks"),
    ("financial-intelligence", "financial_agent", financial_intelligence_agent, "financial_intelligence"),
    ("fraud-detection", "fraud_agent", document_fraud_agent, "fraud_indicators"),
    ("multi-document-reasoning", "reasoning_agent", multi_document_reasoning_agent, "cross_document_findings"),
)
AGENT_IDS = tuple(item[0] for item in AGENT_NODES) + (
    "recommendations",
    "explainability",
)
REQUIRED_AGENTS = {"recommendations", "explainability"}
MAX_AGENT_ATTEMPTS = 2


class IntelligenceWorkflowState(DocumentIntelligenceState, total=False):
    pass


def plan_agents(state: IntelligenceWorkflowState) -> dict[str, Any]:
    requested = state.get("requested_agent_ids")
    selected = set(requested if requested is not None else AGENT_IDS)
    selected.update(REQUIRED_AGENTS)
    skipped: dict[str, str] = {}
    if len(state.get("documents", [])) < 2:
        selected.discard("multi-document-reasoning")
        skipped["multi-document-reasoning"] = "At least two documents are required."
    if not state.get("required_fields"):
        selected.discard("validation")
        skipped["validation"] = "No required business fields were configured."
    if not state.get("compliance_terms"):
        selected.discard("compliance")
        skipped["compliance"] = "No policy checklist terms were configured."
    for agent_id in AGENT_IDS:
        if agent_id not in selected and agent_id not in skipped:
            skipped[agent_id] = "Not selected for this run."
    return {
        "execution_plan": {
            "selected_agents": [agent_id for agent_id in AGENT_IDS if agent_id in selected],
            "skipped_agents": skipped,
            "parallel_agents": [
                agent_id for agent_id, _, _, _ in AGENT_NODES if agent_id in selected
            ],
            "required_agents": sorted(REQUIRED_AGENTS),
        }
    }


def _skip_result(
    agent_id: str,
    output_key: str,
    reason: str,
) -> dict[str, Any]:
    return {
        output_key: [],
        "agent_runs": [
            {
                "agent_id": agent_id,
                "status": "skipped",
                "summary": reason,
                "output_count": 0,
                "attempts": 0,
            }
        ],
    }


def _run_agent_node(
    state: IntelligenceWorkflowState,
    agent_id: str,
    agent,
    output_key: str,
) -> dict[str, Any]:
    if agent_id in state.get("checkpointed_agent_ids", []):
        return {}
    plan = state.get("execution_plan", {})
    if agent_id not in plan.get("selected_agents", []):
        return _skip_result(
            agent_id,
            output_key,
            plan.get("skipped_agents", {}).get(agent_id, "Not selected for this run."),
        )

    last_error = None
    for attempt in range(1, MAX_AGENT_ATTEMPTS + 1):
        try:
            result = agent(state)
            traces = result.pop("agent_runs", [])
            if traces:
                traces[0]["attempts"] = attempt
            return {**result, "agent_runs": traces}
        except Exception as exc:
            last_error = exc
            if attempt < MAX_AGENT_ATTEMPTS:
                time.sleep(0.05 * attempt)
    return {
        output_key: [],
        "agent_runs": [
            {
                "agent_id": agent_id,
                "status": "failed",
                "summary": "Agent failed after automatic retry.",
                "error": str(last_error),
                "output_count": 0,
                "attempts": MAX_AGENT_ATTEMPTS,
            }
        ],
    }


def _agent_node(agent_id: str, agent, output_key: str):
    def run(state: IntelligenceWorkflowState) -> dict[str, Any]:
        return _run_agent_node(state, agent_id, agent, output_key)

    return run


def verify_agent_results(state: IntelligenceWorkflowState) -> dict[str, Any]:
    documents = {item["document_id"]: item for item in state.get("documents", [])}
    checks = []
    issues = []
    for agent_id, _, _, output_key in AGENT_NODES:
        if agent_id not in state.get("execution_plan", {}).get("selected_agents", []):
            continue
        matching_runs = [
            run for run in state.get("agent_runs", []) if run["agent_id"] == agent_id
        ]
        if not matching_runs or matching_runs[-1]["status"] == "failed":
            message = f"{agent_id} did not produce a successful result."
            issues.append(message)
            checks.append({"agent_id": agent_id, "status": "failed", "issues": [message]})
            continue
        output = state.get(output_key, [])
        output_issues = []
        for item in output:
            document_id = item.get("document_id")
            if document_id and document_id not in documents:
                output_issues.append(f"Unknown source document reference: {document_id}")
                continue
            source = documents.get(document_id)
            citation = item.get("evidence")
            if source and citation and citation.get("excerpt"):
                normalized_source = " ".join(source["text"].lower().split())
                normalized_excerpt = " ".join(citation["excerpt"].lower().split())
                if normalized_excerpt not in normalized_source:
                    output_issues.append(
                        f"Evidence excerpt does not match {source['filename']}."
                    )
        status = "warning" if output_issues else "verified"
        checks.append(
            {"agent_id": agent_id, "status": status, "issues": output_issues}
        )
        issues.extend(output_issues)

    verification = {
        "status": "verified" if not issues else "review_required",
        "verified_agents": sum(item["status"] == "verified" for item in checks),
        "checked_agents": len(checks),
        "checks": checks,
        "issues": issues,
    }
    return {
        "verification": verification,
        "agent_runs": [
            {
                "agent_id": "result-verification",
                "status": "completed" if not issues else "warning",
                "summary": (
                    "Cross-checked agent output sources and evidence."
                    if not issues
                    else f"Found {len(issues)} result verification issue(s)."
                ),
                "output_count": len(checks),
                "attempts": 1,
            }
        ],
    }


def build_intelligence_workflow():
    graph = StateGraph(IntelligenceWorkflowState)
    graph.add_node("planner", plan_agents)
    for agent_id, node_name, agent, output_key in AGENT_NODES:
        graph.add_node(node_name, _agent_node(agent_id, agent, output_key))
    graph.add_node("verification_agent", verify_agent_results)
    graph.add_node(
        "recommendation_agent",
        _agent_node("recommendations", recommendation_agent, "recommendation"),
    )
    graph.add_node(
        "explainability_agent",
        _agent_node("explainability", explainability_agent, "evidence"),
    )

    graph.set_entry_point("planner")
    for _, node_name, _, _ in AGENT_NODES:
        graph.add_edge("planner", node_name)
    graph.add_edge([node_name for _, node_name, _, _ in AGENT_NODES], "verification_agent")
    graph.add_edge("verification_agent", "recommendation_agent")
    graph.add_edge("recommendation_agent", "explainability_agent")
    graph.add_edge("explainability_agent", END)
    return graph.compile()


intelligence_workflow = build_intelligence_workflow()


def run_intelligence_workflow(
    initial_state: IntelligenceWorkflowState,
) -> IntelligenceWorkflowState:
    return intelligence_workflow.invoke(initial_state)


async def stream_intelligence_workflow(
    initial_state: IntelligenceWorkflowState,
    progress_callback: Callable[[dict[str, Any]], Awaitable[None]],
) -> IntelligenceWorkflowState:
    current_state: dict[str, Any] = dict(initial_state)
    async for update in intelligence_workflow.astream(
        initial_state, stream_mode="updates"
    ):
        for node_update in update.values():
            for key, value in node_update.items():
                if key == "agent_runs":
                    current_state[key] = current_state.get(key, []) + value
                else:
                    current_state[key] = value
        await progress_callback(dict(current_state))
    return current_state
