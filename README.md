# NexaAI — Enterprise Intelligence Platform

A document-intelligence workspace for analyzing business documents with a React frontend and FastAPI backend. Upload documents, run evidence-backed reviews, build reusable workflows, compare versions, and manage human approvals.

## Features

- Upload PDF, Word, text and image documents and describe the requested analysis in a prompt.
- Extract document text with PDF and Word parsers, with OCR fallback for scanned documents and images.
- Run analysis, comparison, summary, and report workflows.
- Validate required business fields, check configurable policy terms, and surface contractual risk indicators.
- Classify documents and extract structured amounts, dates, email addresses, and reference numbers as JSON or Excel.
- Compare two document versions and review cross-document differences.
- Save reusable document review workflows and review recommendations in a human approval queue.
- Continue conversations with persistent per-browser conversation history and optional document context.
- Review evidence excerpts linked to their source documents. Automated findings are decision support, not legal or forensic determinations.
- Retrieve relevant document context using sentence-transformer embeddings and a local FAISS index.
- Generate executive summaries, structured findings, recommendations, PDF reports, and Excel reports.
- Watch the orchestration agent coordinate ingestion, retrieval, analysis, comparison, and report generation.
- Submit prioritized background analyses and saved workflows; follow per-agent progress, inspect persisted run history, retry failures, and recover interrupted work from database checkpoints.
- Run independent specialist agents in parallel, verify their cited evidence before recommendations, and inspect explicit model fallback states.
- Review, edit, and approve generated report content before downloading updated PDF and Excel files.

## Architecture

- **Frontend:** React 18 and Vite workspace
- **API:** FastAPI
- **Workflow orchestration:** LangGraph and LangChain
- **Document intelligence agents:** Classification, extraction, validation, compliance, risk, financial, fraud, cross-document reasoning, recommendations, and explainability agents
- **Language model:** Ollama; defaults to `qwen2.5:1.5b`
- **Embeddings and vector search:** Sentence Transformers and FAISS
- **Database:** SQLite with SQLAlchemy
- **Background execution:** Persistent execution records and checkpoints, with a priority queue serviced by the FastAPI process
- **Reports:** ReportLab (PDF) and OpenPyXL (Excel)

## Requirements

- Python 3.10–3.12
- [Ollama](https://ollama.com/) with a model available locally
- Tesseract OCR for scanned-document and image OCR

The Python dependencies are listed in [`requirements.txt`](./requirements.txt). PyTorch is configured for CPU installation; embedding and language-model tasks may take longer without a GPU.

### Install Tesseract

Install the Tesseract executable using your operating system's package manager. For example:

```bash
# Ubuntu / Debian
sudo apt-get update
sudo apt-get install tesseract-ocr

# macOS with Homebrew
brew install tesseract
```

On Windows, install Tesseract and ensure its executable is on `PATH`.

## Setup

Run these commands from the project root.

### 1. Create and activate a virtual environment

**Linux / macOS**

```bash
python3 -m venv .venv
source .venv/bin/activate
```

**Windows PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
```

### 2. Install Python dependencies

```bash
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

### 3. Start Ollama and download the default model

Ensure the Ollama service is running, then:

```bash
ollama pull qwen2.5:1.5b
```

The application also uses the `all-MiniLM-L6-v2` sentence-transformer model. It is downloaded the first time embeddings are created, so the first workflow may take longer and needs access to the model source.

## Run the application

Start the backend and frontend in separate terminals from the project root. Activate the Python virtual environment in the backend terminal.

**Terminal 1 — FastAPI**

```bash
uvicorn backend.main:app --reload --host 0.0.0.0 --port 8000
```

**Terminal 2 — React**

```bash
cd frontend
npm install
npm run dev
```

Vite prints the local frontend URL (normally `http://localhost:5173`). Set `VITE_API_BASE_URL` in the frontend environment if the FastAPI server is not at `http://localhost:8000`.

## Use the application

1. Upload documents in the Documents workspace and select them for analysis.
2. Run an intelligence review, configure required fields or policy terms, compare document versions, or create a reusable workflow.
3. Review evidence-linked findings and recommendations in the approval queue. The full agent workflow can also generate a report for review and export.

## API overview

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/health` | Check API health |
| `POST` | `/documents/upload` | Upload a document |
| `GET` | `/documents/` | List documents |
| `GET` | `/documents/{doc_id}` | Get a document |
| `DELETE` | `/documents/{doc_id}` | Delete a document |
| `POST` | `/tasks/` | Start an analysis workflow |
| `GET` | `/tasks/` | List workflows |
| `GET` | `/tasks/{task_id}` | Get workflow status and details |
| `POST` | `/tasks/{task_id}/retry` | Retry a failed report workflow |
| `GET` | `/analysis/task/{task_id}/result` | Get completed results |
| `GET` | `/analysis/task/{task_id}/download/pdf` | Download a PDF report |
| `GET` | `/analysis/task/{task_id}/download/excel` | Download an Excel report |
| `POST` | `/analysis/calculate` | Evaluate a supported calculator expression |
| `POST` | `/analysis/tco` | Calculate total cost of ownership |
| `POST` | `/analysis/compare-numeric` | Compare numeric values |
| `GET` | `/intelligence/overview` | Dashboard metrics and recent activity |
| `POST` | `/intelligence/analyze` | Validate, classify, extract, assess risks, and create an approval |
| `POST` | `/intelligence/runs` | Queue a prioritized, background intelligence run |
| `GET` | `/intelligence/runs` | List persisted intelligence and saved-workflow runs |
| `GET` | `/intelligence/runs/{run_id}` | Get progress, checkpointed status, and results |
| `POST` | `/intelligence/runs/{run_id}/retry` | Retry a failed intelligence run |
| `POST` | `/intelligence/compare-versions` | Compare the text of two document versions |
| `GET` | `/intelligence/extract/{document_id}` | Extract structured document fields |
| `GET` | `/intelligence/extract/{document_id}/excel` | Download extracted fields as Excel |
| `GET` / `POST` / `PUT` / `DELETE` | `/intelligence/workflows` | Manage reusable review workflows |
| `POST` | `/intelligence/workflow-run/{workflow_id}` | Queue a saved review workflow |
| `GET` | `/intelligence/approvals` | List human reviews |
| `POST` | `/intelligence/approvals/{approval_id}` | Approve or reject a review |
| `GET` | `/intelligence/memory/{conversation_id}` | Load saved conversation history |
| `POST` | `/intelligence/memory/{conversation_id}/chat` | Continue a document-aware conversation |

## Configuration and stored data

The application reads these optional environment variables:

| Variable | Default | Description |
| --- | --- | --- |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama server URL |
| `OLLAMA_MODEL` | `qwen2.5:1.5b` | Ollama model name |

The database and generated files are stored under `data/`:

- `data/app.db` — SQLite database
- `data/documents/` — uploaded documents
- `data/vector_store/` — FAISS indexes and metadata
- `data/reports/` — generated PDF and Excel reports

The React application lives in [`frontend/`](./frontend/). The former Streamlit frontend has been removed.

The built-in priority queue is owned by a single FastAPI process; parallelism is applied to specialist agents within each LangGraph analysis. For multi-process or multi-host deployments, replace the local worker with a shared queue service.

These files are local application data; back them up if they need to be retained. Do not commit uploaded documents, database contents, or generated reports.

