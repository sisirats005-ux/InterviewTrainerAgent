# Interview Trainer Agent

An interview-preparation platform built on the existing Flask application. It combines resume parsing, ATS and skill-gap analysis, interview practice, aptitude assessments, hybrid vector/graph retrieval, analytics, and report generation. IBM watsonx.ai/Granite remains optional for features that call the hosted model; local deterministic fallbacks are provided where implemented.

## Existing and updated features

- Resume parsing, ATS scoring, job-description matching, readiness and skill-gap analysis, interview question generation, mock and behavioural practice, learning plans, analytics, and PDF/JSON reports.
- **Career & Resume Analysis:** one workspace combines resume upload, ATS scoring, job-description matching, keyword coverage, skill-gap analysis, and improvement suggestions. IBM Granite 4 is used for match analysis when configured; a resume/JD-derived local analysis remains available otherwise.
- **Aptitude Lab:** 113 original multiple-choice questions across every topic in the existing quantitative aptitude, logical reasoning, verbal ability, and data interpretation taxonomy. Includes explanations, configurable test size/duration/negative marking, review results, and per-account attempt history.
- **Real-time video voice interviewer:** clicking AI Interview Coach opens the room directly. The browser speaks a greeting, nine resume/role-aware question areas (introduction, education, experience/internships, HR, technical, projects, STAR behaviour, situational judgement, and closing), answer acknowledgements, relevant follow-ups, and the closing using speech synthesis. Spoken answers use browser speech recognition and are evaluated through IBM Granite 4 when configured. The camera/microphone stream remains active throughout the single-page session; pause, resume, replay, and end controls are available. Typed answers remain an accessibility fallback. Recording is separately consented and stores a private clip per answer; transcripts, question-wise feedback, STAR feedback, and clips appear in the report and can be deleted. Evaluation is transcript-based and does not infer emotion, personality, or facial confidence.
- **Streamlined navigation:** the sidebar exposes AI Interview Coach, Career & Resume Analysis, and Aptitude Lab; existing GraphRAG, analytics, learning-plan, STAR, and authentication routes remain available to preserve backend functionality.
- **GraphRAG:** fingerprint-based knowledge-base refresh, automatic entity/relation extraction from TXT/Markdown/PDF/DOCX sources, local graph persistence and multi-hop retrieval, and optional idempotent synchronization/querying against Neo4j. If Neo4j is unavailable, retrieval falls back to the local graph. Vector retrieval uses a persisted TF-IDF/FAISS index and does not download transformer models.
- **Accounts and privacy:** registration/sign-in/sign-out, Werkzeug password hashing, signed secure-configurable sessions, CSRF tokens on unsafe requests, owner-scoped SQL queries, per-user private session/upload paths, and user-scoped analytics. Existing legacy records without an owner are not exposed to newly registered accounts.

## Requirements and local setup

Python 3.11 is the deployment target. Install the pinned direct dependencies from `requirements.txt` in a virtual environment. PyTorch, sentence-transformers, LangChain, OpenCV, and unrelated packages are intentionally not installed by this version.

```bash
python3 -m venv .venv
source .venv/bin/activate       # Windows: .venv\\Scripts\\activate
pip install --no-cache-dir -r requirements.txt
cp .env.example .env
```

Set a high-entropy `FLASK_SECRET_KEY` before startup. Use `WATSONX_APIKEY`, `WATSONX_PROJECT_ID`, and `WATSONX_URL` for hosted interviewer evaluation and conversational follow-ups; without them, the existing explicit local evaluation fallback is used. A local SQLite database is used if `DATABASE_URL` is unset. Optional Neo4j synchronization uses `NEO4J_URI`, `NEO4J_USERNAME`, and `NEO4J_PASSWORD`; it is attempted automatically unless `GRAPH_BACKEND=local`. Optional private R2/S3-compatible recording storage uses `R2_ENDPOINT_URL`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET`, and `R2_REGION`. Do not commit `.env` or credentials.

The voice interview uses the browser's speech synthesis and speech recognition APIs, plus `getUserMedia`/`MediaRecorder` for the camera and consented clips. Use a current browser with camera/microphone permission; non-local deployments must use HTTPS. Speech recognition support varies by browser. If unavailable, the interviewer still uses speech synthesis where supported and offers typed answers; if text-to-speech itself is unavailable, the page explicitly reports that no audio played rather than implying otherwise.

Run the existing Flask app with:

```bash
python app.py
```

For local HTTP development, `SESSION_COOKIE_SECURE=false` may be set explicitly. Use HTTPS and secure cookies outside local development. Persistent paths can be set with `DATA_DIR`, `UPLOAD_DIR`, `VECTOR_DB_DIR`, and `GRAPH_PATH`. The app refuses to start without `FLASK_SECRET_KEY`.

## Render deployment

`render.yaml` provisions the existing Flask/Gunicorn service with a managed PostgreSQL database and a persistent `/var/data` disk for uploads, the FAISS index, and graph JSON. The service binds to Render's dynamic `$PORT`; the Dockerfile also uses the runtime port. Set watsonx.ai, Neo4j, and R2 secrets in Render's environment settings if those optional integrations are required. Neo4j sync is attempted when credentials are present; otherwise the local graph remains active. The local recording fallback is on the persistent disk; use a private object-storage bucket when recordings must survive disk/service replacement or need independent lifecycle controls.

Do not deploy with SQLite for multi-instance production. Review the Render plan, persistent disk cost/availability, database plan, upload limits, retention policy, and secrets before deploying. This repository has not been connected to or live-tested against an operator's Render, PostgreSQL, Neo4j, watsonx.ai, or R2 account.

## Storage and deletion

Aptitude and video-interview metadata/reports are persisted through SQLAlchemy. Local resume/session/recording files are below the configured upload root and separated by user; the recording route checks ownership before playback/deletion and restricts accepted media formats and sizes. When the R2/S3 adapter is configured, recording bytes use that private bucket. Deleting a video interview removes its database record from active history and attempts to delete its associated recording. Configure hosting and bucket retention/lifecycle rules to match your privacy requirements.

## Tests

A deterministic test suite covers the existing resume parser, vector retrieval, scoring and protected routes, plus registration/login, CSRF rejection, account isolation, aptitude submission/history, saved multi-answer video reports, recording upload/play/delete, the voice-interview turn/follow-up/report flow, GraphRAG extraction/freshness, and local retrieval. It uses isolated SQLite and filesystem paths and does not require live external credentials. Browser hardware, speech recognition/synthesis, and live watsonx.ai behavior require an interactive browser and configured operator credentials; the watsonx.ai connectivity test is skipped unless credentials are configured.

```bash
TESTROOT=$(mktemp -d /tmp/interviewtrainer-test.XXXXXX)
FLASK_SECRET_KEY='local-test-secret-change-me-123456789' \
DATABASE_URL="sqlite:///$TESTROOT/test.db" \
DATA_DIR="$TESTROOT/data" UPLOAD_DIR="$TESTROOT/data/uploads" \
VECTOR_DB_DIR="$TESTROOT/vector_db" GRAPH_PATH="$TESTROOT/vector_db/knowledge_graph.json" \
SESSION_COOKIE_SECURE=false GRAPH_BACKEND=local \
.venv/bin/python -m unittest -v run_tests test_e2e
```

The live IBM, PostgreSQL, Neo4j, Render, and R2 connections require real operator credentials/services and are not covered by the deterministic local test suite.

## Project structure

```text
app.py                 Flask routes, authentication, CSRF and session handling
aptitude.py            Original aptitude question bank and scoring
storage.py             SQLAlchemy users, aptitude and video-interview records
analytics.py           User-scoped analytics
rag.py                 Local TF-IDF/FAISS retrieval
 graph_rag.py           Entity/relation extraction, local graph and optional Neo4j
object_storage.py       Optional private S3/R2 recording adapter
requirements.txt       Pinned direct Python dependencies
render.yaml            Render PostgreSQL and persistent-disk blueprint
Dockerfile, Procfile   Container/process entrypoints
test_e2e.py            Deterministic security and feature integration tests
run_tests.py           Existing application regression tests
knowledge_base/        Source documents indexed by RAG and GraphRAG
templates/, static/    Existing Flask UI
```

## License

This project is licensed under the MIT License.
