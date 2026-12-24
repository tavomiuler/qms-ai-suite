# QMS AI Suite — Hybrid RAG & Multi-Agent Quality Management Platform

[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Streamlit](https://img.shields.io/badge/UI-Streamlit-FF4B4B?logo=streamlit&logoColor=white)](https://streamlit.io/)
[![ChromaDB](https://img.shields.io/badge/Vector%20DB-ChromaDB%20(Local)-2E7D32)](https://www.trychroma.com/)
[![Google GenAI](https://img.shields.io/badge/LLM-Google%20Gemini-4285F4?logo=google&logoColor=white)](https://ai.google.dev/)
[![Tests](https://img.shields.io/badge/Tests-43%20Passing%20(Offline)-16A34A)](#-running-the-test-suite)
[![License: MIT](https://img.shields.io/badge/License-MIT-0F172A.svg)](./LICENSE)

An end-to-end, modular **AI Quality Management System (QMS / SGC)** platform engineered for regulated industrial manufacturing environments (**ISO 9001:2015**, **API Spec Q1**, **ASME BPVC**).

It combines a **local Hybrid RAG Technical Assistant**, a **6-Stage Multi-Agent Controlled Document Factory**, and a **Non-Destructive Document Lifecycle Engine** — designed as independent modules today that share a single source of truth and converge into one unified compliance suite.

> **White-Label Demo Notice:** All sample procedures, Excel inventories, compliance matrices, role codes (`MGR-QMS/GSC`, `LEAD-ENG/JI`, etc.), templates, and visual assets in this repository are **100% synthetic** and generated programmatically via [`scripts/generate_demo_data.py`](./scripts/generate_demo_data.py) for demonstration and portfolio evaluation.

---

## The Engineering Problem

In regulated manufacturing (pressure vessels, heavy fabrication, oil & gas), general-purpose LLMs fail in production for four critical reasons:
1. **Hallucinated tolerances & clauses** — inventing acceptance criteria or citing non-existent procedures.
2. **Cross-standard contamination** — mixing ASME BPVC rules into ISO 9001 / API Spec Q1 answers.
3. **Uncontrolled document generation** — producing free-form text instead of structured, auditable controlled forms with revision tracking and approval trails.
4. **Silent document drift** — stale vector embeddings surviving after a procedure is superseded by a newer revision.

---

## System Architecture

```mermaid
flowchart LR
    subgraph Shared["Shared QMS Source of Truth (assistant_rag/)"]
        VDB[(ChromaDB Local\nIsolated Normative Metadata)]
        SQL[(SQLite Registry\nsgc_maestro.db)]
        XLS[Master Excel Inventories\n& Compliance Matrices]
    end

    subgraph M1["Module 1: Hybrid RAG Assistant (:8501)"]
        UI1[Streamlit Chat & KPI Views]
        RAG1[Isolated ASME / API-ISO\nHybrid Retriever]
        UI1 --> RAG1
    end

    subgraph M2["Module 2: Multi-Agent Document Factory (:8502)"]
        UI2[Streamlit Factory UI\n& Live Excel Preview]
        ORQ[6-Stage Orchestrator\nCoordinator · Investigator · Writer\nAuditor · Formatter · Office Injector]
        RES[LLM Resilience Layer\nCircuit Breaker & Failover]
        LIF[Lifecycle Manager\nAuto-Retire & Atomic Rollback]
        UI2 --> ORQ
        ORQ --> RES
        UI2 --> LIF
    end

    subgraph M3["Module 3: Virtual Auditor (Planned)"]
        AUD[Clause-by-Clause Gap\n& Audit Engine]
    end

    RAG1 --> VDB
    UI1 --> XLS
    ORQ --> VDB
    ORQ --> XLS
    LIF --> VDB
    LIF --> SQL
    AUD -.-> VDB
    AUD -.-> SQL
    AUD -.-> XLS
```

See [`ARCHITECTURE.md`](./ARCHITECTURE.md) for a detailed breakdown of the layered design, concurrency controls, and unification roadmap.

---

## Key Engineering Highlights

* **Normative Context Isolation (`assistant_rag/logica/motor_rag.py`):** Strictly isolates **ASME** and **API / ISO** retrieval scopes inside local ChromaDB using metadata filters and local CPU multilingual embeddings (`paraphrase-multilingual-MiniLM-L12-v2`), returning exact document codes, revisions, and page references.
* **6-Stage Multi-Agent Document Pipeline (`document_factory/orquestador_formatos.py`):**
  1. **Coordinator Agent** classifies document type and Management of Change (MOC) subtype (`PROCEDIMIENTOS`, `IMPACTO_CRUZADO`, `PROVEEDORES`, `PERSONAL`, `ESTRUCTURA`).
  2. **Pre-Flight & Governance Gate** validates required inputs and hard-blocks executive-only organizational changes with mandatory human escalation.
  3. **RAG Investigator Agent** pulls real normative evidence without re-embedding on CPU.
  4. **Technical Writer Agent** drafts engineering-grade content grounded in playbooks (`Fabrica_Formatos/Reglas_Llenado/*.json`).
  5. **Normative Auditor Agent** cross-checks regulatory compliance before packaging.
  6. **Structured Formatter & Office Injector** packs validated JSON, injects Excel/Word templates (`openpyxl` / `docxtpl`), appends sanitized cross-impact annexes, and seals outputs with **SHA-256 cryptographic hashes** + Markdown audit logs.
* **LLM Resilience & Circuit Breaker (`document_factory/llm_resiliente.py`):** Thread-safe nested context manager with automatic HTTP 404 model exclusion, exponential backoff retries on transient 429/503/timeout faults, and strict JSON extraction resilient to markdown fences and surrounding prose.
* **Non-Destructive Lifecycle & Rollback (`document_factory/gestor_vigencia.py`):** Infers document codes/revisions, detects revision downgrades, automatically retires and archives superseded versions, and guarantees **atomic non-destructive rollback** if ChromaDB or SQLite writes fail mid-transaction.
* **Security & Integrity Controls:** Full HTML escaping (anti-XSS) across UI cards, Excel formula-injection neutralization (`=`, `+`, `-`, `@`), path-traversal filename sanitization, and disk-vs-manifest SHA-256 tamper detection.

---

## Repository Structure

```text
qms-ai-suite/
├── assistant_rag/           # Module 1: Hybrid RAG Assistant + Master QMS Data Layer
├── document_factory/        # Module 2: 6-Stage Multi-Agent Document Factory & Lifecycle Engine
│   ├── Fabrica_Formatos/    # Generic MOC template, catalog & JSON rule playbooks
│   ├── interfaz/            # Modular Streamlit UI, live Excel preview & neutral QMS-Bot assets
│   └── tests/               # 43 offline unit & integration tests
├── virtual_auditor/         # Module 3: Virtual Auditor specification & roadmap
├── scripts/
│   └── generate_demo_data.py # Reproducible synthetic Excel, DOCX & asset generator
├── ARCHITECTURE.md          # Detailed system architecture & unification plan
├── .env.example             # White-label configuration template
└── requirements.txt         # Unified Python dependencies
```

---

## Quickstart

### 1. Clone & Install Dependencies
```bash
git clone https://github.com/tavomiuler/qms-ai-suite.git
cd qms-ai-suite
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux / macOS:
# source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Configure Environment (White-Label)
Copy `.env.example` to `.env` inside `assistant_rag/` and/or `document_factory/`, and set your Google AI Studio API key:
```env
COMPANY_NAME="Apex Industrial Manufacturing"
GOOGLE_API_KEY="YOUR_GEMINI_API_KEY"
GEMINI_API_KEY="YOUR_GEMINI_API_KEY"
```

### 3. (Optional) Regenerate Synthetic Demo Data
The repo already includes pre-generated synthetic fixtures, and you can regenerate them cleanly anytime:
```bash
python scripts/generate_demo_data.py
```

### 4. Launch Either Module
* **Module 1 — Hybrid RAG Assistant (port `8501`):**
  ```bash
  cd assistant_rag
  streamlit run app.py --server.port 8501
  ```
* **Module 2 — Multi-Agent Document Factory (port `8502`):**
  ```bash
  cd document_factory
  streamlit run app_fabrica.py --server.port 8502
  ```

---

## Running the Test Suite

The full suite of **43 automated unit and integration tests** runs 100% offline (zero network calls to Gemini, zero mutations to repository templates):

```bash
cd document_factory
python -m unittest discover -s tests -v
```

Coverage spans 4 layers:
1. **Layer 1 (`TestCapa1LLMResiliente`):** JSON extraction edge cases, 404 failover, transient timeout retries, 400 fail-fast, thread-safe nested resilience contexts.
2. **Layer 2 (`TestCapa2InventariosYEsquemas`):** Inventory lookup, corrupt playbook handling, 100% template-to-playbook cell mapping validation.
3. **Layer 3 (`TestCapa3AgentesYOrquestador`):** Governance hard-block, end-to-end 6-stage sandbox generation, concurrent non-colliding file creation, formula-injection sanitization, Word/Excel injection.
4. **Layer 4 (`TestCapa4InterfazSeguridadYHistorial`):** SHA-256 tamper detection, XSS escaping, zero-reembedding Chroma retrieval, lifecycle retirement, and non-destructive rollback on storage failures.

---

## License

Released under the [MIT License](./LICENSE).
