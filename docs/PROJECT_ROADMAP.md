# Pipeline Sentinel roadmap

Phase 1 is complete. Phase 2 covers the database foundation and [source extraction](EXTRACTION.md) through Step 2. Later steps and phases describe planned deliverables.

| Phase | Status | Deliverables and verification target |
| --- | --- | --- |
| 1. Project foundation | Complete for local development | FastAPI, PostgreSQL, migration history, health checks, optional Gemini CLI, React status page, Compose and automated tests. Demonstrate startup, outage handling and recovery. |
| 2. Financial ETL engine | Steps 1 and 2 complete | PostgreSQL tables for invoices and field mappings. CSV, XLSX, JSON, restricted XML and single-page REST extraction into memory. Mapping execution, cleansing, financial validation and loading remain planned. |
| 3. Monitoring and incidents | Planned | Execution history, stage results, structured failure logs, detection and incidents derived from actual failed runs. Verify incident-to-run traceability. |
| 4. Diagnostic tools | Planned | Authorized, bounded SQL diagnostics, redacted payload and log inspection, schema comparisons and run history. Verify read-only access and evidence references. |
| 5. Gemini investigation agent | Planned | LangGraph investigation flow using LangChain Core and Google's Gemini integration. Evaluate evidence-backed root cause reports and responses when evidence is insufficient. |
| 6. Safe remediation | Planned | Proposed fixes, validation, human approval, guarded retries and audit history. Evaluate optional retrieval against a justified use case. Verify that unauthorized changes cannot run. |
| 7. Observability dashboard | Planned | React views for runs, incidents, evidence, diagnosis and human approvals. Check accessibility and operational workflows end to end. |
| 8. Evaluation and deployment | Planned | Regression and security tests, diagnostic accuracy, reliability, latency and cost evaluation, production configuration, operating documentation and deployment. |

The `data_sources` registry links each invoice and mapping to its origin. The Phase 1 service cards still report process connectivity, a database query result and Gemini configuration. Step 2 is a standalone library and offline demo. It creates no ETL runs, invoice rows or incidents.
