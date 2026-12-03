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

Set a high-entropy `FLASK_SECRET_KEY` before local startup. Use `WATSONX_APIKEY`, `WATSONX_PROJECT_ID`, and `WATSONX_URL` for hosted interviewer evaluation and conversational follow-ups; without them, the existing explicit local evaluation fallback is used. A local SQLite database is used when `DATABASE_URL` is unset. `GRAPH_BACKEND=local` keeps GraphRAG local; Neo4j synchronization remains optional for other environments. Supabase S3-compatible storage is configured with `STORAGE_S3_ENDPOINT_URL`, `STORAGE_S3_ACCESS_KEY_ID`, `STORAGE_S3_SECRET_ACCESS_KEY`, `STORAGE_S3_BUCKET`, and `STORAGE_S3_REGION`. Legacy R2 configuration remains supported. Do not commit `.env` or credentials.

The voice interview uses the browser's speech synthesis and speech recognition APIs, plus `getUserMedia`/`MediaRecorder` for the camera and consented clips. Use a current browser with camera/microphone permission; non-local deployments must use HTTPS. Speech recognition support varies by browser. If unavailable, the interviewer still uses speech synthesis where supported and offers typed answers; if text-to-speech itself is unavailable, the page explicitly reports that no audio played rather than implying otherwise.

Run the existing Flask app with:

```bash
python app.py
```

For local HTTP development, `SESSION_COOKIE_SECURE=false` may be set explicitly. Use HTTPS and secure cookies outside local development. Persistent paths can be set with `DATA_DIR`, `UPLOAD_DIR`, `VECTOR_DB_DIR`, and `GRAPH_PATH`. The app refuses to start without `FLASK_SECRET_KEY`.

## Free Render + Supabase deployment

The `render.yaml` blueprint configures the Flask service on Render's free web-service plan. It creates no paid Render disk or database. Render's `/tmp` paths are temporary: the FAISS and local GraphRAG indexes are rebuilt from the included knowledge base at startup, and resume/JD uploads are deleted after processing. Production startup requires reachable PostgreSQL and configured private object storage; reports and analytics are never silently written to Render's ephemeral filesystem.

### Deployment checklist

1. **Create Supabase resources.** Create a PostgreSQL database and a private Storage bucket named `interview-trainer-private`. Keep the bucket private and set its per-file limit to at least 45 MB. Generate S3 access credentials restricted to the bucket.
2. **Deploy the Render blueprint.** Create a Render Blueprint from this repository and select the free web service. The blueprint sets the S3 endpoint to `https://adpibjaafeodvtjommxu.storage.supabase.co/storage/v1/s3`, region `ap-southeast-1`, bucket `interview-trainer-private`, GraphRAG local mode, `/tmp` runtime directories, and a 40 MiB recording cap. `MAX_REQUEST_BYTES` is 42 MiB to allow multipart overhead while staying below the bucket limit.
3. **Set Render secrets.** Enter `DATABASE_URL` manually using the Supabase PostgreSQL connection URI reachable from Render (use Supabase's session pooler URI if direct connectivity is unavailable). Enter `STORAGE_S3_ACCESS_KEY_ID` and `STORAGE_S3_SECRET_ACCESS_KEY` from Supabase. Add `WATSONX_APIKEY` and `WATSONX_PROJECT_ID`; keep the provided `WATSONX_URL` or set the endpoint for the IBM region in use. Render generates `FLASK_SECRET_KEY`; do not replace it with a committed value.
4. **Verify startup.** The app checks PostgreSQL connectivity and initializes its schema before serving requests. Missing database or private object-storage configuration fails startup. Check Render logs for a successful health check at `/health`; confirm the Render environment retains `APP_ENV=production` and `GRAPH_BACKEND=local`.
5. **Verify persistence and privacy.** Register two test accounts, save a report and analytics event for one, and confirm the other cannot retrieve them. Complete a consented video interview, verify recordings play only for their owner, then test deletion. Review Supabase bucket access and retention settings; do not make the bucket public.

The free Render service may sleep and its local filesystem is discarded between instances/restarts. PostgreSQL stores account and interview metadata; the private Supabase bucket stores user-scoped report/session JSON, analytics JSON, and consented recordings. Object keys are partitioned by user ID and recording playback/deletion verifies ownership. Resume and job-description uploads are temporary processing files. Live Supabase, PostgreSQL, Render, and watsonx.ai connectivity requires operator credentials and must be smoke-tested after deployment.

## Storage and deletion

Aptitude and video-interview metadata are persisted through SQLAlchemy. In production, report/session and analytics JSON and consented recording bytes use the configured private S3-compatible bucket; there is no local-disk fallback. Object paths are user-scoped and recording playback/deletion checks ownership. Local development may use isolated files under the configured upload root. Resume and job-description files are temporary and removed after processing. Deleting a video interview removes its database record from active history and deletes associated recording objects. Configure bucket retention/lifecycle rules to match your privacy requirements.

## Tests

A deterministic test suite covers resume parsing, vector retrieval, scoring and protected routes, authentication/CSRF, account isolation, aptitude history, video interview reports and recordings, voice-interview follow-ups, GraphRAG, report/analytics persistence, S3-compatible upload/download/delete configuration, and production no-fallback guards. Live Supabase S3 and PostgreSQL smoke tests are skipped unless their credentials are configured. Browser hardware, speech recognition/synthesis, and live watsonx.ai behavior require an interactive browser and configured operator credentials.

```bash
python -m unittest -v test_e2e test_persistent_storage
```

For isolated local test data, set `FLASK_SECRET_KEY`, `DATABASE_URL` (SQLite), `DATA_DIR`, `UPLOAD_DIR`, `VECTOR_DB_DIR`, `GRAPH_PATH`, `SESSION_COOKIE_SECURE=false`, and `GRAPH_BACKEND=local` before running the suite. On PowerShell, environment variables use `$env:NAME = 'value'`. Live IBM, PostgreSQL, Supabase, and Render services require operator credentials.

## Project structure

```text
app.py                 Flask routes, authentication, CSRF and session handling
aptitude.py            Original aptitude question bank and scoring
storage.py             SQLAlchemy users, aptitude and video-interview records
analytics.py           User-scoped analytics
rag.py                 Local TF-IDF/FAISS retrieval
 graph_rag.py           Entity/relation extraction, local graph and optional Neo4j
object_storage.py       Private Supabase S3 adapter with legacy R2 compatibility
requirements.txt       Pinned direct Python dependencies
render.yaml            Free Render + Supabase deployment blueprint
Dockerfile, Procfile   Container/process entrypoints
test_e2e.py            Deterministic security and feature integration tests
run_tests.py           Existing application regression tests
knowledge_base/        Source documents indexed by RAG and GraphRAG
templates/, static/    Existing Flask UI
```

## License

This project is licensed under the MIT License.
