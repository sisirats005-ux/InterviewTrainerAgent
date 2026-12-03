# Verification results

Run date: 2026-12-03. Tests ran in the provided Python 3.12.3 sandbox using an isolated virtual environment, fresh temporary SQLite database, and temporary upload/vector/graph paths. The deployment target declared in Render is Python 3.11.11; that interpreter was not available in this test environment.

## Automated tests

Command:

```bash
.venv/bin/python -m py_compile app.py aptitude.py analytics.py graph_rag.py rag.py storage.py resume_parser.py object_storage.py run_tests.py test_e2e.py
.venv/bin/python -m unittest -v run_tests test_e2e
```

Result: **11 tests passed; 1 test skipped; 0 failures.** The skipped test was `test_granite_inference`, because watsonx.ai credentials were not configured.

Passing cases covered:

- Existing authenticated Flask routes, resume parsing, local FAISS retrieval, and weighted scoring.
- Registration/login, anonymous access control, rejection of missing CSRF tokens, and account-scoped analytics/aptitude/video data.
- Aptitude coverage across every taxonomy topic, result explanations, and persistent attempts.
- Full multi-answer video interview report history, local recording upload/play/delete, and cross-user report/recording denial.
- GraphRAG entity/relation extraction, source-fingerprint refresh, local fallback, and empty-knowledge-base cleanup of stale FAISS artifacts.

## Deployment and configuration checks

- Reduced requirements installed successfully in the isolated virtual environment.
- `gunicorn --check-config app:app`: **PASS**.
- Live local Gunicorn HTTP smoke: **PASS** — `/health` returned `200` with `{"status":"ok"}` and anonymous `/analytics` returned a `302` sign-in redirect.
- Render Blueprint parsed as YAML; dynamic `$PORT`, health check, PostgreSQL binding, persistent `/var/data` disk, and upload/vector/graph paths: **PASS**.
- HTML template scan: every POST form contains exactly one CSRF field: **PASS**.

## Not tested against live services

No live Render deployment or operator account was available. PostgreSQL (the integration tests use temporary SQLite), Neo4j, Cloudflare R2/S3, and IBM watsonx.ai were not connected. Their behavior is implemented/configured in source but is not represented as live-service verified. Browser-specific camera, MediaRecorder, and speech-recognition behavior was not automated; upload validation and persistence were tested through Flask's HTTP test client.
