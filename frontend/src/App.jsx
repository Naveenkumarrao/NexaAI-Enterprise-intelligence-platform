import React, { useCallback, useEffect, useMemo, useState } from "react";

const API_BASE = (import.meta.env.VITE_API_BASE_URL || "http://localhost:8000").replace(/\/$/, "");
const NAV_ITEMS = [
  ["overview", "Overview", "⌂"],
  ["documents", "Documents", "▤"],
  ["analysis", "Intelligence", "✧"],
  ["workflows", "Workflows", "⑂"],
  ["approvals", "Approvals", "✓"],
  ["assistant", "Assistant", "◌"],
];
const CAPABILITIES = [
  ["Document validation", "Check required fields and business rules", "High"],
  ["Compliance review", "Check policy terms and surface gaps for review", "High"],
  ["Risk assessment", "Find contractual and operational risk clauses", "High"],
  ["Financial intelligence", "Extract amounts, dates and financial signals", "High"],
  ["Fraud indicators", "Flag suspicious text and repeated references", "High"],
  ["Multi-document reasoning", "Compare key values across documents", "High"],
  ["Recommendations", "Explain next steps with supporting evidence", "High"],
  ["Version comparison", "Review line-level changes between versions", "Medium"],
  ["Conversational memory", "Continue document conversations over time", "Medium"],
  ["Human approval", "Record explicit approval or rejection decisions", "High"],
  ["Explainable AI", "Trace findings to source document excerpts", "High"],
  ["Workflow builder", "Save reusable validation and compliance checks", "Medium"],
  ["Document classification", "Categorize common business documents", "Medium"],
  ["Structured extraction", "Export extracted fields as JSON or Excel", "High"],
  ["Analytics dashboard", "Track processing, reviews and activity", "Medium"],
];
const AGENT_OPTIONS = [
  ["classification", "Document classification"],
  ["extraction", "Structured extraction"],
  ["validation", "Business-rule validation"],
  ["compliance", "Policy compliance"],
  ["risk-assessment", "Risk assessment"],
  ["financial-intelligence", "Financial intelligence"],
  ["fraud-detection", "Fraud indicators"],
  ["multi-document-reasoning", "Cross-document reasoning"],
  ["recommendations", "AI recommendation"],
  ["explainability", "Evidence and citations"],
];

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(`${API_BASE}${path}`, options);
  } catch (error) {
    throw new Error(`Could not connect to the API at ${API_BASE}. Start the FastAPI backend. (${error.message})`);
  }
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      detail = body.detail || detail;
    } catch {
      // Keep the HTTP status when the server does not return JSON.
    }
    throw new Error(`API error (${response.status}): ${detail}`);
  }
  return response.status === 204 ? null : response;
}

async function json(path, options = {}) {
  const response = await api(path, {
    ...options,
    headers: {
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...options.headers,
    },
  });
  return response.json();
}

function dateLabel(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

function initials(filename = "") {
  return filename.split(".")[0].split(/[-_\s]+/).slice(0, 2).map((part) => part[0] || "").join("").toUpperCase() || "D";
}

function StatusPill({ children }) {
  const status = String(children || "unknown").toLowerCase().replaceAll(" ", "-");
  return <span className={`status-pill status-${status}`}>{children}</span>;
}

function EmptyState({ title, detail }) {
  return <div className="empty-state"><span className="empty-icon">✧</span><strong>{title}</strong><p>{detail}</p></div>;
}

function App() {
  const [page, setPage] = useState("overview");
  const [overview, setOverview] = useState(null);
  const [documents, setDocuments] = useState([]);
  const [workflows, setWorkflows] = useState([]);
  const [runHistory, setRunHistory] = useState([]);
  const [approvals, setApprovals] = useState([]);
  const [selectedIds, setSelectedIds] = useState([]);
  const [analysis, setAnalysis] = useState(null);
  const [agentIds, setAgentIds] = useState(AGENT_OPTIONS.map(([id]) => id));
  const [useAiRecommendation, setUseAiRecommendation] = useState(true);
  const [comparison, setComparison] = useState(null);
  const [extraction, setExtraction] = useState(null);
  const [activeTask, setActiveTask] = useState(null);
  const [activeRun, setActiveRun] = useState(null);
  const [runPriority, setRunPriority] = useState("normal");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [query, setQuery] = useState("");
  const [requiredFields, setRequiredFields] = useState("");
  const [complianceTerms, setComplianceTerms] = useState("");
  const [workflowName, setWorkflowName] = useState("");
  const [workflowDescription, setWorkflowDescription] = useState("");
  const [conversationId, setConversationId] = useState("");
  const [messages, setMessages] = useState([]);
  const [chatText, setChatText] = useState("");
  const [chatDocs, setChatDocs] = useState([]);
  const [taskInstruction, setTaskInstruction] = useState("");

  const refresh = useCallback(async () => {
    const [stats, docs, savedWorkflows, decisions, savedRuns, savedTasks] = await Promise.all([
      json("/intelligence/overview"),
      json("/documents/"),
      json("/intelligence/workflows"),
      json("/intelligence/approvals"),
      json("/intelligence/runs"),
      json("/tasks/"),
    ]);
    setOverview(stats);
    setDocuments(docs);
    setWorkflows(savedWorkflows);
    setApprovals(decisions);
    setRunHistory(savedRuns);
    setActiveRun((current) => {
      if (current && ["queued", "running"].includes(current.status)) return current;
      return savedRuns.find((run) => ["queued", "running"].includes(run.status)) || current;
    });
    setActiveTask((current) => {
      if (current && ["pending", "running"].includes(current.status)) return current;
      return savedTasks.find((task) => ["pending", "running"].includes(task.status)) || current;
    });
  }, []);

  useEffect(() => {
    refresh().catch((exception) => setError(exception.message));
    let id = window.localStorage.getItem("nexaai-conversation-id");
    if (!id) {
      id = window.crypto?.randomUUID?.() || `conversation-${Date.now()}`;
      window.localStorage.setItem("nexaai-conversation-id", id);
    }
    setConversationId(id);
  }, [refresh]);

  useEffect(() => {
    if (!conversationId) return;
    json(`/intelligence/memory/${encodeURIComponent(conversationId)}`)
      .then(setMessages)
      .catch((exception) => setError(exception.message));
  }, [conversationId]);

  useEffect(() => {
    if (!activeTask || !["pending", "running"].includes(activeTask.status)) return undefined;
    const timer = window.setInterval(() => {
      json(`/tasks/${activeTask.task_id}`)
        .then(setActiveTask)
        .catch((exception) => setError(exception.message));
    }, 2500);
    return () => window.clearInterval(timer);
  }, [activeTask?.task_id, activeTask?.status]);

  useEffect(() => {
    if (!activeRun || !["queued", "running"].includes(activeRun.status)) return undefined;
    const timer = window.setInterval(() => {
      json(`/intelligence/runs/${activeRun.run_id}`)
        .then((run) => {
          setActiveRun(run);
          if (run.status === "completed") {
            setAnalysis(run.result);
            refresh().catch((exception) => setError(exception.message));
          }
        })
        .catch((exception) => setError(exception.message));
    }, 1200);
    return () => window.clearInterval(timer);
  }, [activeRun?.run_id, activeRun?.status, refresh]);

  const selectedDocuments = useMemo(
    () => documents.filter((document) => selectedIds.includes(document.doc_id)),
    [documents, selectedIds],
  );
  const filteredDocuments = useMemo(
    () => documents.filter((document) => document.filename.toLowerCase().includes(query.toLowerCase())),
    [documents, query],
  );

  function showError(exception) {
    setError(exception.message || String(exception));
    setNotice("");
  }

  function toggleDocument(id) {
    setSelectedIds((current) => current.includes(id) ? current.filter((value) => value !== id) : [...current, id]);
  }

  async function uploadFiles(files) {
    if (!files.length) return;
    setBusy(true);
    setError("");
    try {
      for (const file of files) {
        const formData = new FormData();
        formData.append("file", file);
        await api("/documents/upload", { method: "POST", body: formData });
      }
      await refresh();
      setNotice(`${files.length} document${files.length === 1 ? "" : "s"} added to your library.`);
    } catch (exception) {
      showError(exception);
    } finally {
      setBusy(false);
    }
  }

  async function runAnalysis() {
    if (!selectedIds.length) return setError("Select at least one document to analyze.");
    setBusy(true);
    setError("");
    setAnalysis(null);
    try {
      const result = await json("/intelligence/runs", {
        method: "POST",
        body: JSON.stringify({
          document_ids: selectedIds,
          required_fields: requiredFields.split(",").map((part) => part.trim()).filter(Boolean),
          compliance_terms: complianceTerms.split(",").map((part) => part.trim()).filter(Boolean),
          agent_ids: agentIds,
          use_ai_recommendation: useAiRecommendation,
          priority: runPriority,
        }),
      });
      setActiveRun(result);
      setPage("analysis");
      await refresh();
    } catch (exception) {
      showError(exception);
    } finally {
      setBusy(false);
    }
  }

  async function compareVersions(firstId, secondId) {
    setBusy(true);
    setError("");
    try {
      setComparison(await json("/intelligence/compare-versions", {
        method: "POST",
        body: JSON.stringify({ document_ids: [firstId, secondId] }),
      }));
    } catch (exception) {
      showError(exception);
    } finally {
      setBusy(false);
    }
  }

  async function extractFields(documentId) {
    setBusy(true);
    setError("");
    try {
      setExtraction(await json(`/intelligence/extract/${documentId}`));
    } catch (exception) {
      showError(exception);
    } finally {
      setBusy(false);
    }
  }

  async function createWorkflow(event) {
    event.preventDefault();
    const steps = [
      ...requiredFields.split(",").map((value) => value.trim()).filter(Boolean).map((value) => `validate:${value}`),
      ...complianceTerms.split(",").map((value) => value.trim()).filter(Boolean).map((value) => `compliance:${value}`),
    ];
    if (!workflowName.trim()) return setError("Enter a name for your workflow.");
    if (!steps.length) return setError("Add at least one required field or policy term.");
    setBusy(true);
    setError("");
    try {
      await json("/intelligence/workflows", {
        method: "POST",
        body: JSON.stringify({ name: workflowName, description: workflowDescription, steps }),
      });
      setWorkflowName("");
      setWorkflowDescription("");
      await refresh();
      setNotice("Workflow saved and ready to run.");
    } catch (exception) {
      showError(exception);
    } finally {
      setBusy(false);
    }
  }

  async function runWorkflow(workflow) {
    if (!selectedIds.length) return setError("Select documents from the library before running a workflow.");
    setBusy(true);
    setError("");
    try {
      const result = await json(`/intelligence/workflow-run/${workflow.workflow_id}`, {
        method: "POST",
        body: JSON.stringify({ document_ids: selectedIds, priority: runPriority }),
      });
      setActiveRun(result);
      setAnalysis(null);
      await refresh();
      setPage("analysis");
    } catch (exception) {
      showError(exception);
    } finally {
      setBusy(false);
    }
  }

  async function decideApproval(approvalId, decision) {
    setBusy(true);
    setError("");
    try {
      await json(`/intelligence/approvals/${approvalId}`, {
        method: "POST",
        body: JSON.stringify({ decision, reviewer_comment: "" }),
      });
      await refresh();
    } catch (exception) {
      showError(exception);
    } finally {
      setBusy(false);
    }
  }

  async function sendMessage(event) {
    event.preventDefault();
    if (!chatText.trim() || !conversationId) return;
    const question = chatText.trim();
    setChatText("");
    setMessages((current) => [...current, { role: "user", content: question, pending: true }]);
    setBusy(true);
    setError("");
    try {
      const result = await json(`/intelligence/memory/${encodeURIComponent(conversationId)}/chat`, {
        method: "POST",
        body: JSON.stringify({ message: question, document_ids: chatDocs }),
      });
      const history = await json(`/intelligence/memory/${encodeURIComponent(conversationId)}`);
      setMessages(history);
      setNotice("Conversation saved. You can continue where you left off.");
      return result;
    } catch (exception) {
      setMessages((current) => current.filter((message) => !message.pending));
      showError(exception);
    } finally {
      setBusy(false);
    }
  }

  async function startAgentTask() {
    if (!selectedIds.length) return setError("Select at least one document before starting an agent workflow.");
    if (!taskInstruction.trim()) return setError("Describe what the agent workflow should do.");
    setBusy(true);
    setError("");
    try {
      const task = await json("/tasks/", {
        method: "POST",
        body: JSON.stringify({
          task_type: selectedIds.length > 1 ? "comparison" : "analysis",
          user_instruction: taskInstruction,
          document_ids: selectedIds,
          priority: runPriority,
        }),
      });
      setActiveTask(task);
    } catch (exception) {
      showError(exception);
    } finally {
      setBusy(false);
    }
  }

  async function retryTask() {
    if (!activeTask?.task_id) return;
    setBusy(true);
    setError("");
    try {
      const result = await json(`/tasks/${activeTask.task_id}/retry`, { method: "POST" });
      setActiveTask({ ...activeTask, ...result, status: "pending" });
    } catch (exception) {
      showError(exception);
    } finally {
      setBusy(false);
    }
  }

  async function retryRun(runId) {
    setBusy(true);
    setError("");
    try {
      const run = await json(`/intelligence/runs/${runId}/retry`, { method: "POST" });
      setActiveRun(run);
      setAnalysis(null);
    } catch (exception) {
      showError(exception);
    } finally {
      setBusy(false);
    }
  }

  async function selectRun(run) {
    setActiveRun(run);
    setPage("analysis");
    setAnalysis(null);
    if (run.status !== "completed") return;
    try {
      const details = await json(`/intelligence/runs/${run.run_id}`);
      setActiveRun(details);
      setAnalysis(details.result);
    } catch (exception) {
      showError(exception);
    }
  }

  async function approveReport() {
    if (!activeTask?.result?.report) return;
    const report = activeTask.result.report;
    setBusy(true);
    try {
      await json(`/analysis/task/${activeTask.task_id}/report`, {
        method: "PUT",
        body: JSON.stringify({
          summary: report.summary || "",
          key_insights: Array.isArray(report.key_insights)
            ? report.key_insights
            : typeof report.key_insights === "string"
              ? report.key_insights.split(/\r?\n/).map((item) => item.replace(/^[\s•*-]+/, "").trim()).filter(Boolean)
              : [],
          risks: report.risks || "",
          pros_cons: report.pros_cons || "",
          numerical_data: report.numerical_data || "",
          recommendation: report.recommendation || "",
          comparison_strengths_weaknesses: report.comparison_strengths_weaknesses || "",
          comparison_risk_assessment: report.comparison_risk_assessment || "",
          comparison_table: report.comparison_table || [],
        }),
      });
      const updated = await json(`/tasks/${activeTask.task_id}`);
      setActiveTask(updated);
      setNotice("Report approved. PDF and Excel downloads are enabled.");
    } catch (exception) {
      showError(exception);
    } finally {
      setBusy(false);
    }
  }

  async function removeDocument(documentId) {
    if (!window.confirm("Remove this document from the library?")) return;
    try {
      await api(`/documents/${documentId}`, { method: "DELETE" });
      setSelectedIds((ids) => ids.filter((id) => id !== documentId));
      await refresh();
    } catch (exception) {
      showError(exception);
    }
  }

  async function removeWorkflow(workflowId) {
    try {
      await api(`/intelligence/workflows/${workflowId}`, { method: "DELETE" });
      await refresh();
    } catch (exception) {
      showError(exception);
    }
  }

  function downloadJson() {
    const blob = new Blob([JSON.stringify(extraction, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${extraction.filename.replace(/\.[^.]+$/, "")}-fields.json`;
    link.click();
    URL.revokeObjectURL(url);
  }

  const pageTitle = {
    overview: ["Overview", "A clear view of your document intelligence workspace."],
    documents: ["Document library", "Upload, organize and inspect business documents."],
    analysis: ["Intelligence", "Review evidence-backed findings and business signals."],
    workflows: ["Workflow builder", "Create repeatable rules for your document reviews."],
    approvals: ["Human review", "Review decisions that need an accountable human."],
    assistant: ["Document assistant", "Ask questions with your selected source documents."],
  }[page];

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand-lockup"><span className="brand-mark">N</span><span>Nexa<span className="brand-accent">AI</span></span></div>
        <div className="workspace-label">WORKSPACE</div>
        <nav className="main-nav">
          {NAV_ITEMS.map(([id, label, icon]) => (
            <button key={id} className={`nav-item ${page === id ? "active" : ""}`} onClick={() => setPage(id)}>
              <span className="nav-icon">{icon}</span><span>{label}</span>
              {id === "approvals" && overview?.approvals_pending > 0 && <span className="nav-count">{overview.approvals_pending}</span>}
            </button>
          ))}
        </nav>
        <div className="sidebar-spacer" />
        <div className="sidebar-card">
          <div className="sidebar-card-icon">✳</div>
          <strong>Intelligence, with context</strong>
          <p>Every finding links back to a source document for review.</p>
        </div>
        <div className="profile-row"><div className="avatar">NA</div><div><strong>Workspace admin</strong><small>Enterprise workspace</small></div><span className="profile-more">···</span></div>
      </aside>

      <main className="main-content">
        <header className="topbar">
          <div className="breadcrumb">NexaAI <span>/</span> <b>{pageTitle[0]}</b></div>
          <div className="topbar-actions"><span className="api-indicator"><i /> Local API</span><button className="icon-button" title="Refresh workspace" onClick={() => refresh().catch(showError)}>↻</button></div>
        </header>
        <div className="page-wrap">
          <div className="page-heading">
            <div><div className="eyebrow">ENTERPRISE INTELLIGENCE PLATFORM</div><h1>{pageTitle[0]}</h1><p>{pageTitle[1]}</p></div>
            <button className="button button-primary" onClick={() => setPage("documents")}><span>＋</span> Add documents</button>
          </div>
          {error && <div className="alert alert-error"><span>!</span><p>{error}</p><button onClick={() => setError("")}>×</button></div>}
          {notice && <div className="alert alert-success"><span>✓</span><p>{notice}</p><button onClick={() => setNotice("")}>×</button></div>}

          {page === "overview" && <OverviewPage overview={overview} documents={documents} approvals={approvals} onNavigate={setPage} />}
          {page === "documents" && <DocumentsPage documents={filteredDocuments} selectedIds={selectedIds} query={query} setQuery={setQuery} onToggle={toggleDocument} onUpload={uploadFiles} onExtract={extractFields} onDelete={removeDocument} extraction={extraction} onDownloadJson={downloadJson} busy={busy} />}
          {page === "analysis" && <AnalysisPage documents={documents} selectedIds={selectedIds} onToggle={toggleDocument} requiredFields={requiredFields} setRequiredFields={setRequiredFields} complianceTerms={complianceTerms} setComplianceTerms={setComplianceTerms} agentIds={agentIds} setAgentIds={setAgentIds} useAiRecommendation={useAiRecommendation} setUseAiRecommendation={setUseAiRecommendation} runPriority={runPriority} setRunPriority={setRunPriority} onAnalyze={runAnalysis} analysis={analysis} busy={busy} comparison={comparison} onCompare={compareVersions} activeTask={activeTask} onRetryTask={retryTask} activeRun={activeRun} runHistory={runHistory} onSelectRun={selectRun} onRetryRun={retryRun} taskInstruction={taskInstruction} setTaskInstruction={setTaskInstruction} onStartAgentTask={startAgentTask} onApproveReport={approveReport} />}
          {page === "workflows" && <WorkflowsPage workflows={workflows} selectedIds={selectedIds} onToggle={toggleDocument} documents={documents} name={workflowName} setName={setWorkflowName} description={workflowDescription} setDescription={setWorkflowDescription} requiredFields={requiredFields} setRequiredFields={setRequiredFields} complianceTerms={complianceTerms} setComplianceTerms={setComplianceTerms} runPriority={runPriority} setRunPriority={setRunPriority} onCreate={createWorkflow} onRun={runWorkflow} onDelete={removeWorkflow} busy={busy} />}
          {page === "approvals" && <ApprovalsPage approvals={approvals} onDecide={decideApproval} busy={busy} />}
          {page === "assistant" && <AssistantPage messages={messages} text={chatText} setText={setChatText} docs={documents} selectedIds={chatDocs} onToggle={setChatDocs} onSend={sendMessage} busy={busy} />}
        </div>
        <footer className="page-footer"><span>© 2026 NexaAI Enterprise Intelligence</span><span>Automated findings are decision support. Verify source evidence before action.</span></footer>
      </main>
    </div>
  );
}

function OverviewPage({ overview, documents, approvals, onNavigate }) {
  const cards = [
    ["Documents analyzed", overview?.documents_processed ?? "—", "Across your workspace", "▤", "blue"],
    ["Completed workflows", overview?.tasks_completed ?? "—", "Agent runs completed", "✧", "purple"],
    ["Awaiting review", overview?.approvals_pending ?? "—", "Human decisions needed", "⌑", "amber"],
    ["Documents in library", overview?.documents_total ?? "—", "Ready for intelligence", "◫", "green"],
  ];
  const activity = overview?.activity_by_day || [];
  const activityMax = Math.max(1, ...activity.flatMap((day) => [day.documents, day.reviews]));
  const categories = overview?.document_categories || [];
  const categoryMax = Math.max(1, ...categories.map((item) => item.count));
  return <>
    <section className="welcome-panel">
      <div><div className="welcome-chip"><span>✦</span> BUSINESS DOCUMENT INTELLIGENCE</div><h2>Make confident decisions<br />from your documents.</h2><p>Bring your business documents together. Find what matters, validate the details, and keep people in control.</p><button className="button button-light" onClick={() => onNavigate("analysis")}>Start an analysis <span>→</span></button></div>
      <div className="welcome-art" aria-hidden="true"><div className="orbit orbit-one" /><div className="orbit orbit-two" /><div className="art-center">✦</div><div className="art-node node-one">▤</div><div className="art-node node-two">✓</div><div className="art-node node-three">⌕</div><div className="art-node node-four">↗</div></div>
    </section>
    <section className="metric-grid">
      {cards.map(([label, value, caption, icon, color]) => <article className="metric-card" key={label}><div className={`metric-icon ${color}`}>{icon}</div><div className="metric-label">{label}</div><div className="metric-value">{value}</div><div className="metric-caption">{caption}</div></article>)}
    </section>
    <section className="analytics-grid">
      <article className="panel analytics-panel"><div className="section-heading compact"><div><h2>Workspace activity</h2><p>Document and review activity · last 7 days</p></div><div className="chart-legend"><span><i className="legend-doc" />Documents</span><span><i className="legend-review" />Reviews</span></div></div><div className="activity-chart">{activity.map((day) => <div className="activity-day" key={day.date}><div className="bar-track"><i className="bar-doc" style={{ height: `${Math.max(3, (day.documents / activityMax) * 100)}%` }} /><i className="bar-review" style={{ height: `${Math.max(3, (day.reviews / activityMax) * 100)}%` }} /></div><small>{new Date(`${day.date}T12:00:00`).toLocaleDateString(undefined, { weekday: "short" })}</small></div>)}</div></article>
      <article className="panel analytics-panel"><div className="section-heading compact"><div><h2>Document mix</h2><p>Classified document types</p></div></div>{categories.length ? <div className="category-bars">{categories.map((item) => <div className="category-bar-row" key={item.category}><div><span>{item.category}</span><b>{item.count}</b></div><i><span style={{ width: `${Math.max(4, (item.count / categoryMax) * 100)}%` }} /></i></div>)}</div> : <EmptyState title="No classified documents" detail="Run an analysis to see the mix of document types." />}</article>
    </section>
    <section className="capability-section">
      <div className="section-heading"><div><h2>Intelligence suite</h2><p>Purpose-built agents across your document lifecycle</p></div><button className="text-button" onClick={() => onNavigate("analysis")}>Explore analysis <span>→</span></button></div>
      <div className="capability-grid">{CAPABILITIES.map(([name, description, priority], index) => <div className="capability-card" key={name}><span className={`capability-symbol symbol-${index % 6}`}>{["✓", "⌑", "↗", "$", "◉", "⇄"][index % 6]}</span><div><div className="capability-title">{name}<span className="priority">{priority}</span></div><p>{description}</p></div><span className="capability-arrow">↗</span></div>)}</div>
    </section>
    <div className="dashboard-columns">
      <section className="panel"><div className="section-heading compact"><div><h2>Recent documents</h2><p>Latest files in your library</p></div><button className="text-button" onClick={() => onNavigate("documents")}>View all →</button></div>
        {documents.length ? <div className="compact-list">{documents.slice(0, 4).map((document) => <div className="compact-row" key={document.doc_id}><div className="file-avatar">{initials(document.filename)}</div><div className="row-main"><strong>{document.filename}</strong><small>{dateLabel(document.created_at)}</small></div><StatusPill>{document.status || "uploaded"}</StatusPill></div>)}</div> : <EmptyState title="No documents yet" detail="Upload a file to start building your library." />}
      </section>
      <section className="panel"><div className="section-heading compact"><div><h2>Review queue</h2><p>Decisions waiting on your team</p></div><button className="text-button" onClick={() => onNavigate("approvals")}>Review queue →</button></div>
        {approvals.filter((item) => item.status === "pending").slice(0, 3).map((item) => <div className="review-preview" key={item.approval_id}><div className="review-dot" /><div><strong>{item.title}</strong><p>{item.summary}</p></div></div>)}
        {!approvals.some((item) => item.status === "pending") && <EmptyState title="You're all caught up" detail="New decisions will appear here for human review." />}
      </section>
    </div>
  </>;
}

function DocumentsPage({ documents, selectedIds, query, setQuery, onToggle, onUpload, onExtract, onDelete, extraction, onDownloadJson, busy }) {
  return <>
    <section className="upload-zone">
      <div className="upload-icon">↑</div><h2>Bring your documents into focus</h2><p>Upload contracts, invoices, reports and business documents to get started.</p>
      <label className={`button button-primary ${busy ? "button-disabled" : ""}`}>＋ Upload documents<input type="file" multiple accept=".pdf,.doc,.docx,.txt,.png,.jpg,.jpeg,.tiff" disabled={busy} onChange={(event) => { onUpload(Array.from(event.target.files || [])); event.target.value = ""; }} /></label>
      <small>PDF, Word, text and image files · Extracted locally through your API</small>
    </section>
    <section className="panel document-panel">
      <div className="section-heading compact"><div><h2>All documents <span className="count-badge">{documents.length}</span></h2><p>{selectedIds.length} selected for analysis</p></div><div className="search-wrap"><span>⌕</span><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search documents" /></div></div>
      {documents.length ? <div className="table-scroll"><table><thead><tr><th><span className="sr-only">Select</span></th><th>DOCUMENT</th><th>TYPE</th><th>STATUS</th><th>ADDED</th><th>ACTIONS</th></tr></thead><tbody>{documents.map((document) => <tr key={document.doc_id}><td><input aria-label={`Select ${document.filename}`} type="checkbox" checked={selectedIds.includes(document.doc_id)} onChange={() => onToggle(document.doc_id)} /></td><td><div className="document-cell"><div className="file-avatar">{initials(document.filename)}</div><div><strong>{document.filename}</strong><small>{document.doc_id.slice(0, 8)}</small></div></div></td><td><span className="type-tag">{(document.file_type || "").replace(".", "").toUpperCase()}</span></td><td><StatusPill>{document.status || "uploaded"}</StatusPill></td><td>{dateLabel(document.created_at)}</td><td><div className="table-actions"><button title="Extract structured fields" onClick={() => onExtract(document.doc_id)}>Extract</button><button className="danger-text" title="Remove document" onClick={() => onDelete(document.doc_id)}>Remove</button></div></td></tr>)}</tbody></table></div> : <EmptyState title="No matching documents" detail="Upload a document or adjust your search." />}
    </section>
    {extraction && <section className="panel extraction-panel"><div className="section-heading compact"><div><h2>Structured extraction</h2><p>{extraction.filename} · {extraction.document_type}</p></div><div className="button-row"><button className="button button-secondary" onClick={onDownloadJson}>Download JSON</button><a className="button button-secondary" href={`${API_BASE}/intelligence/extract/${extraction.document_id}/excel`}>Download Excel</a></div></div><div className="extract-grid">{[["Amounts", extraction.amounts], ["Dates", extraction.dates], ["Email addresses", extraction.emails], ["Reference numbers", extraction.reference_numbers]].map(([label, values]) => <div key={label} className="extract-field"><span>{label}</span><strong>{values?.length ? values.join(", ") : "No values found"}</strong></div>)}</div></section>}
  </>;
}

function AnalysisPage({ documents, selectedIds, onToggle, requiredFields, setRequiredFields, complianceTerms, setComplianceTerms, agentIds, setAgentIds, useAiRecommendation, setUseAiRecommendation, runPriority, setRunPriority, onAnalyze, analysis, busy, comparison, onCompare, activeTask, onRetryTask, activeRun, runHistory, onSelectRun, onRetryRun, taskInstruction, setTaskInstruction, onStartAgentTask, onApproveReport }) {
  const [firstVersion, setFirstVersion] = useState("");
  const [secondVersion, setSecondVersion] = useState("");
  return <>
    <section className="analysis-layout">
      <div className="panel analysis-controls"><div className="panel-title"><span className="step-number">01</span><div><h2>Choose source documents</h2><p>Selected documents power your analysis and evidence.</p></div></div>
        {documents.length ? <div className="select-list">{documents.map((document) => <label className="select-row" key={document.doc_id}><input type="checkbox" checked={selectedIds.includes(document.doc_id)} onChange={() => onToggle(document.doc_id)} /><span className="file-avatar small">{initials(document.filename)}</span><span className="select-row-name">{document.filename}<small>{(document.file_type || "").replace(".", "").toUpperCase()}</small></span><span className="check-mark">✓</span></label>)}</div> : <EmptyState title="Add documents first" detail="Upload source files from the Documents page." />}
        <div className="field-group"><label htmlFor="required-fields">Required business fields <span>Optional</span></label><input id="required-fields" value={requiredFields} onChange={(event) => setRequiredFields(event.target.value)} placeholder="e.g. effective date, vendor name, total" /><small>Comma-separated. Missing values are flagged for review.</small></div>
        <div className="field-group"><label htmlFor="compliance-terms">Policy checklist terms <span>Optional</span></label><input id="compliance-terms" value={complianceTerms} onChange={(event) => setComplianceTerms(event.target.value)} placeholder="e.g. data protection, termination" /><small>Terms are checked in the text, not treated as legal advice.</small></div>
        <details className="agent-selection"><summary>Agent plan <span>{agentIds.length} selected</span></summary><div className="agent-selection-options">{AGENT_OPTIONS.map(([id, label]) => <label key={id}><input type="checkbox" checked={agentIds.includes(id)} onChange={() => setAgentIds((current) => current.includes(id) ? current.filter((value) => value !== id) : [...current, id])} /><span>{label}</span></label>)}</div><small>Recommendation and evidence agents are always included. Single-document runs skip cross-document reasoning; unconfigured checks are skipped.</small></details>
        <label className="ai-recommendation-toggle"><input type="checkbox" checked={useAiRecommendation} onChange={(event) => setUseAiRecommendation(event.target.checked)} /><span><strong>Use configured AI model</strong><small>Attempts the configured Ollama model twice, then reports a transparent fallback if unavailable.</small></span></label>
        <div className="field-group"><label htmlFor="run-priority">Queue priority</label><select id="run-priority" value={runPriority} onChange={(event) => setRunPriority(event.target.value)}><option value="low">Low</option><option value="normal">Normal</option><option value="high">High</option><option value="urgent">Urgent</option></select><small>Higher-priority work is picked up before queued runs.</small></div>
        <button className="button button-primary full-button" disabled={busy || !selectedIds.length} onClick={onAnalyze}>{busy ? <><span className="spinner" /> Reviewing documents…</> : <>Run intelligence review <span>→</span></>}</button>
      </div>
      <div className="analysis-results">
        {activeRun && <ExecutionProgress run={activeRun} onRetry={() => onRetryRun(activeRun.run_id)} />}
        {analysis ? <AnalysisResults analysis={analysis} /> : <div className="analysis-placeholder"><div className="placeholder-art"><div className="placeholder-sheet">▤<span>✧</span></div></div><h2>Your intelligence brief starts here</h2><p>Select one or more documents, configure checks if needed, and run a review to see evidence-backed findings.</p><div className="placeholder-points"><span>✓ Source-linked evidence</span><span>✓ Human-reviewed decisions</span><span>✓ Structured data extraction</span></div></div>}
        <RunHistory runs={runHistory} onSelect={onSelectRun} onRetry={onRetryRun} />
        <section className="panel task-panel"><div className="section-heading compact"><div><h2>Full agent workflow</h2><p>Run the LangGraph analysis and report pipeline.</p></div><span className="priority">LLM-powered</span></div><textarea value={taskInstruction} onChange={(event) => setTaskInstruction(event.target.value)} placeholder="Describe the question for the agent, e.g. Compare pricing and identify delivery risks." rows="2" /><button className="button button-secondary" disabled={busy || !selectedIds.length} onClick={onStartAgentTask}>Start agent report</button>
          {activeTask && <div className="task-status"><div><strong>Agent task</strong><span>{activeTask.task_id.slice(0, 8)}</span></div><StatusPill>{activeTask.status}</StatusPill>{activeTask.status === "failed" && <><p className="inline-error">{activeTask.error}</p><button className="button button-secondary" onClick={onRetryTask}>Retry report</button></>}{activeTask.status === "completed" && <><p>{activeTask.result?.report?.summary || "The report is ready for human review."}</p>{activeTask.result?.human_approved ? <div className="download-links"><a href={`${API_BASE}/analysis/task/${activeTask.task_id}/download/pdf`}>PDF report</a><a href={`${API_BASE}/analysis/task/${activeTask.task_id}/download/excel`}>Excel report</a></div> : <button className="button button-primary" onClick={onApproveReport}>Review and approve report</button>}</>}</div>}
        </section>
      </div>
    </section>
    <VersionComparison documents={documents} first={firstVersion} setFirst={setFirstVersion} second={secondVersion} setSecond={setSecondVersion} result={comparison} onCompare={onCompare} busy={busy} />
  </>;
}

function ExecutionProgress({ run, onRetry }) {
  const events = (run.progress || []).slice(-8).reverse();
  return <section className="panel task-status">
    <div className="section-heading compact"><div><h3>Intelligence run · {run.run_id.slice(0, 8)}</h3><p>Priority {run.priority} · attempt {run.attempts}/{run.max_attempts}</p></div><StatusPill>{run.status}</StatusPill></div>
    {run.error && <p className="inline-error">{run.error}</p>}
    {events.map((event) => <div className="finding-row" key={event.event_id}><div><strong>{event.agent_id}</strong><small>{event.message}</small></div><StatusPill>{event.status}</StatusPill></div>)}
    {run.status === "failed" && <button className="button button-secondary" onClick={onRetry}>Retry run</button>}
  </section>;
}

function RunHistory({ runs, onSelect, onRetry }) {
  if (!runs.length) return null;
  return <section className="panel result-panel">
    <div className="section-heading compact"><div><h3>Execution history</h3><p>Persisted background runs and their outcomes</p></div></div>
    {runs.slice(0, 8).map((run) => <div className="finding-row" key={run.run_id}>
      <button className="table-link" onClick={() => onSelect(run)}>{run.kind === "saved-workflow" ? "Saved workflow" : "Document analysis"} · {run.run_id.slice(0, 8)}</button>
      <span className="priority">{run.priority}</span><StatusPill>{run.status}</StatusPill>
      {run.status === "failed" && <button className="table-link" onClick={() => onRetry(run.run_id)}>Retry</button>}
    </div>)}
  </section>;
}

function AnalysisResults({ analysis }) {
  const metrics = [
    ["Classified", analysis.classifications?.length || 0, "blue"],
    ["Risks found", analysis.risks?.length || 0, "amber"],
    ["Need review", (analysis.validation || []).filter((item) => item.status === "needs_review").length, "red"],
    ["Fraud indicators", analysis.fraud_indicators?.length || 0, "purple"],
  ];
  return <div className="results-stack">
    <div className="result-title"><div><div className="eyebrow">INTELLIGENCE SUMMARY</div><h2>Review findings</h2></div><StatusPill>{analysis.approval?.status === "pending" ? "Pending review" : "Complete"}</StatusPill></div>
    <AgentRuns runs={analysis.agent_runs || []} />
    <div className="result-metrics">{metrics.map(([label, value, color]) => <div className="result-metric" key={label}><span className={`metric-dot ${color}`} />{label}<b>{value}</b></div>)}</div>
    <div className="recommendation-card"><div className="recommendation-heading"><span>✧</span><strong>Recommended next step</strong></div><p>{analysis.recommendation?.text}</p><ul>{analysis.recommendation?.reasoning?.map((reason) => <li key={reason}>{reason}</li>)}</ul>{analysis.recommendation?.mode && <small>Generation mode: {analysis.recommendation.mode.replaceAll("_", " ")}</small>}</div>
    {analysis.verification && <div className="panel result-panel"><div className="section-heading compact"><div><h3>Cross-agent result verification</h3><p>{analysis.verification.verified_agents} of {analysis.verification.checked_agents} selected agents verified</p></div><StatusPill>{analysis.verification.status === "verified" ? "Verified" : "Review required"}</StatusPill></div>{analysis.verification.issues?.map((issue, index) => <p className="subtle-copy" key={index}>{issue}</p>)}</div>}
    <div className="panel result-panel"><div className="section-heading compact"><div><h3>Document classification</h3><p>Automatically categorized from document content</p></div></div>{analysis.classifications?.map((item) => <div className="finding-row" key={item.document_id}><div><strong>{item.filename}</strong><small>Confidence {Math.round(item.confidence * 100)}%</small></div><span className="type-tag">{item.category}</span></div>)}</div>
    <div className="panel result-panel"><div className="section-heading compact"><div><h3>Financial intelligence</h3><p>Extracted figures and calculated ratios, when present</p></div></div>{analysis.extractions?.filter((item) => Object.keys(item.financial_metrics || {}).length).length ? analysis.extractions.filter((item) => Object.keys(item.financial_metrics || {}).length).map((item) => <div className="financial-document" key={item.document_id}><strong>{item.filename}</strong><div className="financial-metrics">{Object.entries(item.financial_metrics).map(([name, value]) => <span key={name}><small>{name.replaceAll("_", " ")}</small><b>{name.endsWith("_percent") ? `${value}%` : value.toLocaleString()}</b></span>)}</div></div>) : <p className="subtle-copy">No labeled revenue, expenses, assets or liabilities were extracted.</p>}</div>
    <div className="panel result-panel"><div className="section-heading compact"><div><h3>Validation & compliance</h3><p>Checklist outcomes that need confirmation</p></div></div>{[...(analysis.validation || []).map((item) => ({ ...item, kind: "Validation" })), ...(analysis.compliance || []).map((item) => ({ ...item, kind: "Policy checklist" }))].map((item, index) => <div className="finding-row" key={`${item.document_id}-${item.kind}-${index}`}><div><strong>{item.kind} · {item.filename}</strong><small>{item.missing_fields?.length ? `Missing: ${item.missing_fields.join(", ")}` : item.terms_to_review?.length ? `Review: ${item.terms_to_review.join(", ")}` : item.checked_fields?.length || item.matched_terms?.length ? "Configured checks reviewed" : "No checks configured"}</small></div><StatusPill>{item.status === "passed" || item.status === "matched" ? "Clear" : "Review"}</StatusPill></div>)}</div>
    <FindingsPanel title="Risk assessment" findings={analysis.risks} empty="No configured risk phrases were found." />
    <FindingsPanel title="Fraud indicators" findings={analysis.fraud_indicators} empty="No suspicious text indicators were found. This is not a forensic assessment." />
    {analysis.cross_document_findings?.length > 0 && <div className="panel result-panel"><div className="section-heading compact"><div><h3>Across-document reasoning</h3><p>Signals that may be useful to verify</p></div></div>{analysis.cross_document_findings.map((item, index) => <div className="cross-finding" key={index}><strong>{item.finding}</strong><p>{item.interpretation}</p><div>{item.evidence?.map((entry) => <span className="evidence-chip" key={entry.document}>{entry.document}: {[...(entry.amounts || []), ...(entry.dates || [])].join(", ") || "No values extracted"}</span>)}</div></div>)}</div>}
    <EvidencePanel evidence={analysis.evidence} />
    <p className="disclaimer">{analysis.disclaimer}</p>
  </div>;
}

function AgentRuns({ runs }) {
  if (!runs.length) return null;
  return <section className="panel agent-runs-panel"><div className="section-heading compact"><div><h3>Specialist agent execution</h3><p>{runs.length} agents ran through the document intelligence workflow</p></div><StatusPill>Completed</StatusPill></div><div className="agent-runs-grid">{runs.map((run) => <article className="agent-run" key={run.agent_id}><span className="agent-run-check">✓</span><div><strong>{run.name}</strong><p>{run.summary}</p></div><span className="agent-output-count">{run.output_count}</span></article>)}</div></section>;
}

function FindingsPanel({ title, findings = [], empty }) {
  return <div className="panel result-panel"><div className="section-heading compact"><div><h3>{title}</h3><p>Automated indicators; verify against the source</p></div></div>{findings.length ? findings.map((item, index) => <div className="risk-row" key={`${item.document_id}-${index}`}><span className="risk-indicator">!</span><div><strong>{item.finding || item.indicator}</strong><small>{item.filename} · {item.severity}</small>{item.evidence?.excerpt && <blockquote>{item.evidence.excerpt}</blockquote>}</div></div>) : <p className="subtle-copy">{empty}</p>}</div>;
}

function EvidencePanel({ evidence = [] }) {
  return <div className="panel result-panel"><div className="section-heading compact"><div><h3>Evidence & source references</h3><p>{evidence.length} source excerpts support these findings</p></div></div>{evidence.length ? evidence.slice(0, 10).map((item, index) => <div className="evidence-row" key={`${item.document}-${index}`}><div className="evidence-file">▤</div><div><strong>{item.label}</strong><small>{item.document}</small><blockquote>{item.excerpt || "Supporting details are listed in the finding above."}</blockquote></div></div>) : <p className="subtle-copy">Evidence appears when a configured check matches source text.</p>}</div>;
}

function VersionComparison({ documents, first, setFirst, second, setSecond, result, onCompare, busy }) {
  return <section className="panel version-panel"><div className="section-heading compact"><div><h2>Compare document versions</h2><p>See added, removed and changed text between two documents.</p></div><span className="version-icon">⇄</span></div><div className="compare-controls"><label>Version 1<select value={first} onChange={(event) => setFirst(event.target.value)}><option value="">Select a document</option>{documents.map((doc) => <option value={doc.doc_id} key={doc.doc_id}>{doc.filename}</option>)}</select></label><span className="compare-arrow">⇄</span><label>Version 2<select value={second} onChange={(event) => setSecond(event.target.value)}><option value="">Select a document</option>{documents.map((doc) => <option value={doc.doc_id} key={doc.doc_id}>{doc.filename}</option>)}</select></label><button className="button button-secondary" disabled={busy || !first || !second || first === second} onClick={() => onCompare(first, second)}>Compare versions</button></div>
    {result && <div className="diff-results"><div className="diff-summary"><strong>{result.summary}</strong><span>{result.version_1.filename} <b>→</b> {result.version_2.filename}</span></div>{result.changes.length ? result.changes.map((change, index) => <div className={`diff-card diff-${change.change}`} key={index}><span className="diff-label">{change.change}</span><div>{change.version_1.length > 0 && <pre>- {change.version_1.join("\n- ")}</pre>}{change.version_2.length > 0 && <pre>+ {change.version_2.join("\n+ ")}</pre>}</div></div>) : <p className="subtle-copy">No text differences found.</p>}</div>}
  </section>;
}

function WorkflowsPage({ workflows, selectedIds, onToggle, documents, name, setName, description, setDescription, requiredFields, setRequiredFields, complianceTerms, setComplianceTerms, runPriority, setRunPriority, onCreate, onRun, onDelete, busy }) {
  return <div className="workflow-layout">
    <section className="panel workflow-form"><div className="panel-title"><span className="step-number">＋</span><div><h2>Build a review workflow</h2><p>Save checks your team can run consistently.</p></div></div><form onSubmit={onCreate}><div className="field-group"><label>Workflow name</label><input value={name} onChange={(event) => setName(event.target.value)} placeholder="e.g. Vendor contract review" required /></div><div className="field-group"><label>Description <span>Optional</span></label><textarea value={description} onChange={(event) => setDescription(event.target.value)} placeholder="What should this workflow check?" rows="3" /></div><div className="field-group"><label>Required business fields</label><input value={requiredFields} onChange={(event) => setRequiredFields(event.target.value)} placeholder="effective date, vendor name" /><small>Comma-separated terms to validate.</small></div><div className="field-group"><label>Policy terms to check</label><input value={complianceTerms} onChange={(event) => setComplianceTerms(event.target.value)} placeholder="data protection, termination" /><small>Comma-separated terms; missing matches are flagged.</small></div><button className="button button-primary full-button" disabled={busy}>Save workflow</button></form></section>
    <div className="workflow-list-column"><section className="panel document-picker"><div className="section-heading compact"><div><h2>Run against documents</h2><p>{selectedIds.length} selected</p></div></div>{documents.length ? documents.slice(0, 8).map((document) => <label key={document.doc_id} className="workflow-doc"><input type="checkbox" checked={selectedIds.includes(document.doc_id)} onChange={() => onToggle(document.doc_id)} /><span>{document.filename}</span></label>) : <p className="subtle-copy">Upload documents to run a workflow.</p>}<label className="workflow-priority">Queue priority<select value={runPriority} onChange={(event) => setRunPriority(event.target.value)}><option value="low">Low</option><option value="normal">Normal</option><option value="high">High</option><option value="urgent">Urgent</option></select></label></section>
      <section className="panel saved-workflows"><div className="section-heading compact"><div><h2>Saved workflows</h2><p>Reusable checks in this workspace</p></div><span className="count-badge">{workflows.length}</span></div>{workflows.length ? workflows.map((workflow) => <article className="saved-workflow" key={workflow.workflow_id}><div className="workflow-icon">⑂</div><div className="saved-workflow-main"><strong>{workflow.name}</strong><p>{workflow.description || "No description"}</p><div className="workflow-tags">{workflow.steps.map((step) => <span key={step}>{step.replace("validate:", "Required · ").replace("compliance:", "Policy · ")}</span>)}</div></div><div className="workflow-actions"><button className="button button-primary" disabled={busy || !selectedIds.length} onClick={() => onRun(workflow)}>Run workflow</button><button className="danger-text" onClick={() => onDelete(workflow.workflow_id)}>Delete</button></div></article>) : <EmptyState title="No saved workflows" detail="Configure checks on the left to create your first reusable workflow." />}</section></div>
  </div>;
}

function ApprovalsPage({ approvals, onDecide, busy }) {
  const pending = approvals.filter((item) => item.status === "pending");
  const reviewed = approvals.filter((item) => item.status !== "pending");
  return <>
    <section className="approval-intro"><div className="approval-emblem">✓</div><div><h2>Keep important decisions human-led</h2><p>Review the recommendation and source evidence before approving or rejecting a decision.</p></div><div className="approval-count"><strong>{pending.length}</strong><span>awaiting review</span></div></section>
    <section className="approvals-section"><div className="section-heading"><div><h2>Needs your review</h2><p>Recommendations generated from document analysis</p></div></div>{pending.length ? pending.map((item) => <ApprovalCard key={item.approval_id} item={item} onDecide={onDecide} busy={busy} />) : <div className="panel"><EmptyState title="No pending approvals" detail="New reviews are created when an analysis or workflow produces a recommendation." /></div>}</section>
    {reviewed.length > 0 && <section className="approvals-section"><div className="section-heading"><div><h2>Review history</h2><p>Previously reviewed decisions</p></div></div><div className="panel history-panel">{reviewed.map((item) => <div className="history-row" key={item.approval_id}><div><strong>{item.title}</strong><small>{dateLabel(item.created_at)}</small></div><StatusPill>{item.status}</StatusPill></div>)}</div></section>}
  </>;
}

function ApprovalCard({ item, onDecide, busy }) {
  const [expanded, setExpanded] = useState(false);
  return <article className="panel approval-card"><div className="approval-card-head"><div className="approval-card-icon">✧</div><div className="approval-card-title"><span className="eyebrow">DECISION REVIEW</span><h3>{item.title}</h3><small>Submitted {dateLabel(item.created_at)} · {item.document_ids.length} source document(s)</small></div><StatusPill>{item.status}</StatusPill></div><div className="approval-summary"><strong>Suggested next step</strong><p>{item.summary}</p></div><button className="text-button evidence-toggle" onClick={() => setExpanded((value) => !value)}>{expanded ? "Hide" : "Review"} supporting evidence <span>{expanded ? "↑" : "↓"}</span></button>{expanded && <div className="approval-evidence">{item.evidence.map((entry, index) => <div className="evidence-row" key={`${entry.document}-${index}`}><div className="evidence-file">▤</div><div><strong>{entry.label}</strong><small>{entry.document}</small><blockquote>{entry.excerpt}</blockquote></div></div>)}</div>}<div className="approval-actions"><button className="button button-secondary" disabled={busy} onClick={() => onDecide(item.approval_id, "rejected")}>Reject</button><button className="button button-primary" disabled={busy} onClick={() => onDecide(item.approval_id, "approved")}>Approve decision <span>→</span></button></div></article>;
}

function AssistantPage({ messages, text, setText, docs, selectedIds, onToggle, onSend, busy }) {
  return <section className="assistant-layout"><div className="panel assistant-chat"><div className="assistant-head"><div className="assistant-avatar">✧</div><div><h2>Nexa document assistant</h2><p>Conversation memory is saved in this workspace.</p></div><span className="memory-indicator"><i /> Memory on</span></div><div className="chat-log">{messages.length ? messages.map((message, index) => <div className={`chat-message ${message.role === "user" ? "from-user" : "from-assistant"}`} key={message.message_id || index}><div className="chat-avatar">{message.role === "user" ? "NA" : "✧"}</div><div><span>{message.role === "user" ? "You" : "NexaAI"} · {message.created_at ? dateLabel(message.created_at) : "Just now"}</span><p>{message.content}</p></div></div>) : <EmptyState title="Start a conversation" detail="Ask a question about selected documents. Your conversation will be available when you return." />}</div><form className="chat-composer" onSubmit={onSend}><textarea value={text} onChange={(event) => setText(event.target.value)} placeholder="Ask a question about your documents…" rows="2" /><div className="composer-footer"><span>Responses use your selected source documents when provided.</span><button className="button button-primary" disabled={busy || !text.trim()}>Send <span>↑</span></button></div></form></div><aside className="panel chat-sources"><div className="section-heading compact"><div><h2>Source documents</h2><p>Choose context for your question</p></div><span className="count-badge">{selectedIds.length}</span></div>{docs.length ? docs.map((document) => <label className="source-row" key={document.doc_id}><input type="checkbox" checked={selectedIds.includes(document.doc_id)} onChange={() => onToggle(selectedIds.includes(document.doc_id) ? selectedIds.filter((id) => id !== document.doc_id) : [...selectedIds, document.doc_id])} /><span className="file-avatar small">{initials(document.filename)}</span><span>{document.filename}</span></label>) : <p className="subtle-copy">Upload documents to add conversation context.</p>}<div className="privacy-note"><span>⌑</span><p>Conversation history and documents are stored by your local API. Verify answers against source files.</p></div></aside></section>;
}

export default App;
