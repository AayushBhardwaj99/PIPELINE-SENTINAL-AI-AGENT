# Pipeline Sentinel roadmap

Phase 1 is complete. Phase 2 includes storage, [source extraction](EXTRACTION.md), [invoice processing](FINANCIAL_PROCESSING.md) and [tracked runs](PIPELINE_RUNS.md) through Step 4.

| Phase | Status | Deliverables and verification target |
| --- | --- | --- |
| 1. Project foundation | Complete for local development | FastAPI, PostgreSQL, migration history, health checks, optional Gemini CLI, React status page, Compose and automated tests. Demonstrate startup, outage handling and recovery. |
| 2. Financial ETL engine | Steps 1–4 complete | PostgreSQL invoice and mapping tables, five input readers, explicit transformations, financial validation, idempotent loading, synchronous run tracking and persistent record failures. |
| 3. Monitoring and incidents | Planned | Monitor run history, capture detailed stage results and structured logs, detect failures and generate incidents. Verify incident-to-run traceability. |
| 4. Diagnostic tools | Planned | Authorized, bounded SQL diagnostics, redacted payload and log inspection, schema comparisons and run history. Verify read-only access and evidence references. |
| 5. Gemini investigation agent | Planned | LangGraph investigation flow using LangChain Core and Google's Gemini integration. Evaluate evidence-backed root cause reports and responses when evidence is insufficient. |
| 6. Safe remediation | Planned | Proposed fixes, validation, human approval, guarded retries and audit history. Evaluate optional retrieval against a justified use case. Verify that unauthorized changes cannot run. |
| 7. Observability dashboard | Planned | React views for runs, incidents, evidence, diagnosis and human approvals. Check accessibility and operational workflows end to end. |
| 8. Evaluation and deployment | Planned | Regression and security tests, diagnostic accuracy, reliability, latency and cost evaluation, production configuration, operating documentation and deployment. |

The `data_sources` registry links invoices, mappings and runs to their origin. Step 4 gives each attempt its own UUID and records rejections by run and position. The status page remains unchanged. Incident generation and AI investigation remain planned.
