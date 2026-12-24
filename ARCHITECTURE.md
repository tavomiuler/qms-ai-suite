# Architecture — QMS AI Suite

This document describes the engineering architecture of **QMS AI Suite**, a 3-pillar modular platform built around a shared local knowledge and governance layer.

---

## 1. Design Principles

1. **Decoupled Modules, Single Source of Truth:** Each operational domain (*Technical Consultation*, *Controlled Document Generation*, *Automated Auditing*) runs as an independent module with its own UI and port, while sharing a single canonical repository (`assistant_rag/`) for vector embeddings, SQLite document state, and master Excel inventories.
2. **Zero-Hallucination Grounding:** Retrieval is strictly scoped by normative metadata (`ENTORNO_ASME` vs. `ENTORNO_API_ISO`) and backed by low-temperature (`0.1`) generation with explicit source traceability.
3. **Deterministic Guardrails Around LLMs:** Critical invariants — official change categories, submission dates, governance blocks, template placeholder mapping, formula sanitization, and SHA-256 hashing — are enforced in deterministic Python rather than left to prompt adherence alone.
4. **Non-Destructive State Transitions:** Document updates validate version monotonicity, insert new embeddings before retiring old ones, and archive superseded files rather than deleting them.

---

## 2. Module Breakdown

### Module 1 — Hybrid RAG Assistant (`assistant_rag/`)
Organized in a strict **3-layer architecture**:
* `datos/` — Environment configuration (`configuracion.py`), local ChromaDB/HuggingFace embedding store (`base_vectorial.py`), and Excel compliance/inventory loaders (`repositorio_excel.py`).
* `logica/` — Gemini client wrapper (`cliente_gemini.py`), isolated hybrid retrieval (`motor_rag.py`), document ingestion (`servicio_ingesta.py`), and incremental upsert (`servicio_upsert.py`).
* `interfaz/` — Streamlit views for grounded chat (`vista_chat.py`), interactive compliance matrices (`vista_matrices.py`), and master inventories (`vista_inventarios.py`).

### Module 2 — Multi-Agent Document Factory (`document_factory/`)
* **Orchestration Layer:** `orquestador_formatos.py` coordinates 5 specialized agents (`agente_coordinador.py`, `agente_investigador.py`, `agente_redactor.py`, `agente_auditor.py`, `agente_capturista.py`) plus deterministic post-processing and Office template injection (`openpyxl` & `docxtpl`).
* **Resilience Layer:** `llm_resiliente.py` wraps `google-genai` calls with thread-safe circuit breaking, model fallback, retry backoff, and robust JSON recovery.
* **Lifecycle & Governance Layer:** `gestor_vigencia.py` synchronizes physical controlled files, SQLite (`sgc_maestro.db`), and ChromaDB chunks with atomic rollback protection.
* **Presentation Layer (`interfaz/`):** Modular Streamlit views designed to run standalone (`app_fabrica.py`) or embed directly inside a unified parent shell without refactoring.

### Module 3 — Virtual Auditor (`virtual_auditor/`)
Planned third pillar consuming the exact same shared layer (`assistant_rag/` + `llm_resiliente.py`) to run clause-by-clause ISO 9001 / API Spec Q1 / ASME readiness audits. See [`virtual_auditor/README.md`](./virtual_auditor/README.md).

---

## 3. Concurrency & Safety Patterns

* **Thread-safe working directory bridge:** `document_factory/motor_rag.py` guards temporary directory switches with `threading.RLock()` to avoid race conditions across concurrent Streamlit sessions.
* **Collision-free document generation:** Output filenames include timestamp + uniqueness guarantees so concurrent runs never overwrite artifacts.
* **Cryptographic audit trail:** Every generated document records its SHA-256 digest alongside a structured Markdown audit log and JSON telemetry manifest for post-generation tamper verification.
* **Security hardening:** All dynamic UI strings pass through `html.escape()`; Excel annex values neutralize leading formula characters (`=`, `+`, `-`, `@`); uploaded filenames strip path-traversal sequences.
