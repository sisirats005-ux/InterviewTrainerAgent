import os
import json
import logging
import uuid
import time
import re
import secrets
import hmac
from io import BytesIO
from datetime import timedelta
from typing import Any
from flask import Flask, render_template, request, redirect, url_for, flash, session, send_file, jsonify, g, abort
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.middleware.proxy_fix import ProxyFix
from resume_parser import parse_resume, extract_text
from interview import (
    generate_interview_prep,
    generate_jd_match,
    generate_mock_interview_questions,
    evaluate_mock_answer,
    evaluate_star_answer,
    compute_adaptive_difficulty,
    generate_adaptive_question,
    generate_behavioural_questions,
    evaluate_behavioural_answer,
    generate_learning_plan,
    COMPANY_PROFILES,
    BEHAVIOURAL_COMPETENCIES,
)
from rag import build_vector_db
from pdf_generator import generate_pdf_report
from ats_analyzer import calculate_ats_score
from skill_gap import analyse_skill_gap
from readiness_score import calculate_readiness_score
from analytics import record_session, get_dashboard_data
from graph_rag import build_knowledge_graph, hybrid_retrieve, graph_to_cytoscape
from aptitude import TOPICS, COMPANY_PATTERNS, make_test, score_test
from storage import (init_db, create_user, get_user, get_user_by_email, save_aptitude_attempt,
    list_aptitude_attempts, create_video_interview, update_video_interview,
    get_video_interview, list_video_interviews, delete_video_recording as remove_video_recording,
    delete_video_interview, check_database_connection)
from granite import generate_response
from object_storage import (
    PersistentStorageError,
    configured as object_storage_configured,
    delete as object_storage_delete,
    get as object_storage_get,
    is_remote_uri as object_storage_is_remote_uri,
    production_environment as production_environment,
    put as object_storage_put,
    uri_belongs_to_user as object_storage_uri_belongs_to_user,
    uri_for_key as object_storage_uri_for_key,
    validate_configuration as validate_object_storage_configuration,
)

# Configure Gunicorn-ready logging to app.log and stdout
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(name)s - %(message)s',
    handlers=[
        logging.FileHandler("app.log", encoding="utf-8"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("InterviewTrainer")

app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

# Flask Session & Directory Configurations
app.config["SECRET_KEY"] = os.getenv("FLASK_SECRET_KEY")
if not app.config["SECRET_KEY"]:
    raise RuntimeError("Set the FLASK_SECRET_KEY environment variable before starting the app.")
DATA_DIR = os.path.abspath(os.getenv("DATA_DIR", os.path.dirname(__file__)))
UPLOAD_FOLDER = os.path.abspath(os.getenv("UPLOAD_DIR", os.path.join(DATA_DIR, "uploads")))
ALLOWED_EXTENSIONS = {"pdf", "txt", "docx"}
SUPPORTED_COMPANIES = list(COMPANY_PROFILES.keys())
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = int(os.getenv("MAX_REQUEST_BYTES", str(42 * 1024 * 1024)))
app.config["MAX_RESUME_BYTES"] = 4 * 1024 * 1024
app.config["MAX_RECORDING_BYTES"] = int(os.getenv("MAX_RECORDING_BYTES", str(40 * 1024 * 1024)))
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.getenv("SESSION_COOKIE_SECURE", "true" if os.getenv("RENDER") else "false").lower() == "true"
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=14)

# Ensure runtime directories exist
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(os.getenv("VECTOR_DB_DIR", "vector_db"), exist_ok=True)
os.makedirs(os.path.join(UPLOAD_FOLDER, "recordings"), exist_ok=True)
def _safe_database_diagnostic(error: Exception) -> str:
    """Return the underlying database error without exposing connection secrets."""
    root = error
    seen = set()
    while getattr(root, "__cause__", None) is not None and id(root) not in seen:
        seen.add(id(root))
        root = root.__cause__
    message = str(root)
    # Hide credentials if a driver or URL parser includes a connection URI in its error.
    message = re.sub(
        r"(?i)(postgres(?:ql)?(?:\\+[^:/@]+)?://)[^@\\s]+@",
        r"\\1[REDACTED]@",
        message,
    )
    message = re.sub(
        r"(?i)(password\\s*[=:]\\s*)[^,\\s;]+",
        r"\\1[REDACTED]",
        message,
    )
    return f"{type(root).__name__}: {message[:700]}"


if production_environment():
    validate_object_storage_configuration(require_storage=True)
    try:
        check_database_connection(require_postgres=True)
    except Exception as exc:
        diagnostic = _safe_database_diagnostic(exc)
        logger.error("Supabase PostgreSQL startup check failed: %s", diagnostic)
        raise RuntimeError(
            "Production startup requires a reachable Supabase PostgreSQL database. "
            f"Database diagnostic: {diagnostic}"
        ) from None
else:
    try:
        init_db()
    except Exception as e:
        logger.warning("Local database unavailable during startup: %s", e)


@app.errorhandler(PersistentStorageError)
def handle_persistent_storage_error(error):
    logger.error("Persistent private storage operation failed: %s", error, exc_info=True)
    message = (
        "Private persistent storage is unavailable. Your report, analytics, or recording "
        "was not saved; please try again later."
    )
    if request.is_json or request.path.startswith("/api/") or request.path.startswith("/video-interview/recording"):
        return jsonify({"error": message}), 503
    return render_template("error.html", error_message=message), 503

def _csrf_value() -> str:
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token

@app.context_processor
def inject_security_context():
    return {"csrf_token": _csrf_value, "current_account": getattr(g, "user", None)}

@app.before_request
def enforce_authentication_and_csrf():
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        supplied = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")
        expected = session.get("csrf_token", "")
        if not expected or not supplied or not hmac.compare_digest(str(expected), str(supplied)):
            if request.path.startswith("/api/") or request.is_json:
                return jsonify({"error": "CSRF validation failed"}), 400
            return render_template("error.html", error_message="Your form expired. Reload the page and try again."), 400
    if request.endpoint in {"login", "register", "static", "health"} or request.endpoint is None:
        return None
    user_id = session.get("user_id")
    user = get_user(user_id) if user_id else None
    if not user:
        session.clear()
        if request.path.startswith("/api/") or request.is_json:
            return jsonify({"error": "authentication required"}), 401
        return redirect(url_for("login", next=request.full_path))
    g.user = user
    session.permanent = True
    return None

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or len(email) > 254:
            flash("Enter a valid email address.", "danger")
        elif len(password) < 12:
            flash("Use a password with at least 12 characters.", "danger")
        elif get_user_by_email(email):
            flash("An account with that email already exists. Sign in instead.", "warning")
        else:
            user = create_user(str(uuid.uuid4()), email, generate_password_hash(password))
            session.clear()
            session["user_id"] = user.id
            session["csrf_token"] = secrets.token_urlsafe(32)
            session.permanent = True
            flash("Account created. You are signed in.", "success")
            return redirect(url_for("home"))
    return render_template("register.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = get_user_by_email(email)
        if user and check_password_hash(user.password_hash, password):
            session.clear()
            session["user_id"] = user.id
            session["csrf_token"] = secrets.token_urlsafe(32)
            session.permanent = True
            target = request.args.get("next", "")
            if not target.startswith("/") or target.startswith("//"):
                target = url_for("home")
            return redirect(target)
        flash("Email or password is incorrect.", "danger")
    return render_template("login.html")

@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("login"))

def _user_dir(*parts: str) -> str:
    user_id = session.get("user_id")
    if not user_id:
        raise RuntimeError("Authenticated user required for private storage")
    root = os.path.realpath(os.path.join(app.config["UPLOAD_FOLDER"], "users", secure_filename(user_id)))
    path = os.path.realpath(os.path.join(root, *parts))
    if os.path.commonpath((root, path)) != root:
        raise ValueError("Unsafe private storage path")
    os.makedirs(os.path.dirname(path) if os.path.splitext(path)[1] else path, exist_ok=True)
    return path


def _recording_path_owned_by_user(path: str, owner_id: str) -> bool:
    if object_storage_is_remote_uri(path):
        return object_storage_uri_belongs_to_user(path, "recordings", owner_id)
    if production_environment() or not isinstance(path, str):
        return False
    try:
        root = os.path.realpath(_user_dir("recordings"))
        resolved = os.path.realpath(path)
        return os.path.commonpath((root, resolved)) == root and resolved != root
    except (OSError, ValueError):
        return False


# Build FAISS RAG index on startup (only in child worker process under Flask reloader)
if os.environ.get("WERKZEUG_RUN_MAIN") == "true" or not app.debug:
    logger.info("Initializing FAISS knowledge base index checker on application startup...")
    try:
        build_vector_db()
        logger.info("FAISS vector database check complete.")
    except Exception as e:
        logger.error(f"Failed to build vector database on startup: {e}", exc_info=True)
    try:
        graph = build_knowledge_graph()
        logger.info("GraphRAG startup check complete (%s backend, %d nodes).", graph.get("backend", "local"), len(graph.get("nodes", {})))
    except Exception as e:
        logger.error("GraphRAG startup check failed; local retrieval remains available: %s", e, exc_info=True)

# ====================================================
# FILESYSTEM-BASED SESSION CACHING (PREVENT LARGE COOKIES)
# ====================================================
def save_session_data(report_id, data):
    """
    Persists private session/report JSON by account.
    """
    if not report_id:
        return
    safe_id = secure_filename(str(report_id))
    if not safe_id or safe_id != str(report_id):
        raise ValueError("Invalid report identifier.")
    owner_id = session.get("user_id")
    if not owner_id:
        raise PersistentStorageError("An authenticated account is required to save private reports.")
    key = f"users/{secure_filename(str(owner_id))}/sessions/{safe_id}.json"
    payload = json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
    if object_storage_configured():
        object_storage_put(key, payload, "application/json")
        return
    if production_environment():
        raise PersistentStorageError(
            "Private object storage is not configured; report data will not be written to ephemeral disk."
        )

    file_path = _user_dir(f"session_{safe_id}.json")
    try:
        temp_path = file_path + ".tmp"
        with open(temp_path, "wb") as f:
            f.write(payload)
        os.replace(temp_path, file_path)
    except Exception as e:
        logger.exception("Failed to save local session data.")
        raise PersistentStorageError("Private session/report data could not be saved.") from e

def load_session_data(report_id):
    """
    Loads private session/report JSON for the current account.
    """
    if not report_id:
        return {}
    safe_id = secure_filename(str(report_id))
    if not safe_id or safe_id != str(report_id):
        raise ValueError("Invalid report identifier.")
    owner_id = session.get("user_id")
    if not owner_id:
        raise PersistentStorageError("An authenticated account is required to load private reports.")
    key = f"users/{secure_filename(str(owner_id))}/sessions/{safe_id}.json"
    if object_storage_configured():
        try:
            content, _ = object_storage_get(object_storage_uri_for_key(key))
            result = json.loads(content.decode("utf-8"))
            if not isinstance(result, dict):
                raise ValueError("Stored report JSON must be an object.")
            return result
        except FileNotFoundError:
            return {}
        except PersistentStorageError:
            raise
        except Exception as exc:
            logger.exception("Failed to load persistent session data.")
            raise PersistentStorageError("Private session/report data could not be loaded.") from exc
    if production_environment():
        raise PersistentStorageError(
            "Private object storage is not configured; report data cannot be loaded from ephemeral disk."
        )

    file_path = _user_dir(f"session_{safe_id}.json")
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            result = json.load(f)
        if not isinstance(result, dict):
            raise ValueError("Stored report JSON must be an object.")
        return result
    except FileNotFoundError:
        return {}
    except Exception as exc:
        logger.exception("Failed to load local session data.")
        raise PersistentStorageError("Private session/report data could not be loaded.") from exc

def cleanup_old_sessions():
    """
    Garbage collector that deletes cached files older than 2 hours.
    """
    try:
        if object_storage_configured():
            return
        if production_environment():
            raise PersistentStorageError("Private object storage is required for session cleanup.")
        now = time.time()
        user_root = os.path.dirname(_user_dir("placeholder"))
        for filename in os.listdir(user_root):
            if filename.startswith("session_") and filename.endswith(".json"):
                file_path = os.path.join(user_root, filename)
                if os.path.getmtime(file_path) < now - 2 * 3600:
                    os.remove(file_path)
                    logger.info(f"Cleaned up expired session file: {filename}")
    except Exception as e:
        logger.error(f"Error cleaning up old session files: {e}")

def verify_file_mime_signature(file_stream, expected_format):
    """
    Performs production-grade security signature checking on uploaded bytes.
    - PDF must start with %PDF- (50 44 46 2D)
    - DOCX (OpenXML zip) must start with PK (50 4B)
    - TXT files are checked for standard decode compatibility
    """
    file_stream.seek(0)
    header = file_stream.read(4)
    file_stream.seek(0) # Reset stream pointer
    
    if expected_format == "pdf":
        return header.startswith(b"%PDF")
    elif expected_format == "docx":
        return header.startswith(b"PK")
    elif expected_format == "txt":
        try:
            header.decode("utf-8")
            return True
        except UnicodeDecodeError:
            return False
    return False

@app.route("/", methods=["GET", "POST"])
def home():
    """
    Handles landing page (GET) and processes the form submission (POST)
    for generating the main Interview Trainer guide.
    Runs ATS analysis, skill gap analysis, and readiness scoring in addition
    to the existing Granite preparation guide generation.
    """
    watsonx_configured = bool(os.getenv("WATSONX_APIKEY") and os.getenv("WATSONX_PROJECT_ID"))

    if request.method == "POST":
        if not watsonx_configured:
            logger.warning("Submission blocked: watsonx.ai credentials missing in env.")
            flash("watsonx.ai credentials are not configured in your .env file.", "warning")
            return redirect(url_for("home"))
            
        # Parameter validation
        if "resume" not in request.files:
            flash("No resume file found in upload request.", "danger")
            return redirect(url_for("home"))
            
        file = request.files["resume"]
        job_role = request.form.get("job_role", "").strip()
        experience_level = request.form.get("experience_level", "").strip()
        company = request.form.get("company", "IBM").strip()
        difficulty = request.form.get("difficulty", "Medium").strip()
        
        if file.filename == "":
            flash("No resume file selected.", "danger")
            return redirect(url_for("home"))
            
        if not job_role or not experience_level:
            flash("Please complete target job role and experience selections.", "danger")
            return redirect(url_for("home"))

        # Verify extension and file headers
        filename = secure_filename(file.filename)
        _, ext = os.path.splitext(filename.lower())
        ext = ext.lstrip(".")
        
        if ext != "pdf" or not verify_file_mime_signature(file, "pdf"):
            logger.warning(f"Upload blocked: file '{filename}' failed security signature check.")
            flash("Security check failed: Only valid PDF resume uploads are supported.", "danger")
            return redirect(url_for("home"))

        file.stream.seek(0, os.SEEK_END)
        upload_size = file.stream.tell()
        file.stream.seek(0)
        if upload_size > app.config["MAX_RESUME_BYTES"]:
            flash("Resume files must be 4 MB or smaller.", "danger")
            return redirect(url_for("home"))

        file_path = None
        try:
            # Save file securely
            file_path = _user_dir(f"resume_{uuid.uuid4().hex}.pdf")
            file.save(file_path)
            logger.info(f"Resume uploaded successfully: {filename}")
            
            t_start = time.time()

            # --- Phase 1: Resume Parsing ---
            t_parse_start = time.time()
            candidate_data = parse_resume(file_path)
            parse_time = time.time() - t_parse_start
            
            if not candidate_data["skills"] and not candidate_data["raw_text"]:
                flash("Failed to parse text. Please ensure the PDF is not encrypted or blank.", "danger")
                return redirect(url_for("home"))

            # --- Phase 1.1: ATS Score (deterministic, no LLM) ---
            ats_result = calculate_ats_score(candidate_data, job_role)
            logger.info(f"ATS score: {ats_result['ats_score']}/100 for {candidate_data['name']}")

            # --- Phase 1.2: Skill Gap Analysis (deterministic, no LLM) ---
            gap_result = analyse_skill_gap(candidate_data, job_role)
            logger.info(f"Skill gap score: {gap_result['gap_score']}/100 for role '{job_role}'")

            # --- Phase 1.3: Readiness Score (deterministic, no LLM) ---
            readiness_result = calculate_readiness_score(candidate_data, gap_result["gap_score"])
            logger.info(f"Readiness score: {readiness_result['overall_score']}/100")
                
            # --- Granite Generation: Full Interview Prep Guide ---
            logger.info(f"Generating prep guide for {candidate_data['name']} (Role: {job_role}, Company: {company})")
            t_gen_start = time.time()
            report = generate_interview_prep(candidate_data, job_role, experience_level, company, difficulty)
            gen_time = time.time() - t_gen_start
            total_time = time.time() - t_start
            
            timings = report.get("timings", {})
            rag_time_str = timings.get("rag_time", "0.000s")
            llm_time_str = timings.get("llm_time", "0.000s")
            
            logger.info("--- Developer Performance Metrics ---")
            logger.info(f"Resume Parsing Time: {parse_time:.4f}s")
            logger.info(f"ATS/Gap/Readiness Time (deterministic): included in parse")
            logger.info(f"RAG Retrieval Time: {rag_time_str}")
            logger.info(f"Granite API Response Time: {llm_time_str}")
            logger.info(f"Total Request Execution Time: {total_time:.4f}s")
            
            metrics = {
                "parse_time": f"{parse_time:.3f}s",
                "rag_time": rag_time_str,
                "llm_time": llm_time_str,
                "total_time": f"{total_time:.3f}s",
            }
            
            # --- Record analytics ---
            report_id = str(uuid.uuid4())
            try:
                record_session(
                    session_id=report_id,
                    candidate_name=candidate_data.get("name", "Unknown"),
                    job_role=job_role,
                    company=company,
                    ats_score=ats_result["ats_score"],
                    readiness_score=readiness_result["overall_score"],
                    mock_avg_score=None,
                    strong_skills=gap_result["strong_skills"],
                    missing_skills=gap_result["missing_skills"],
                    category_scores=readiness_result["category_scores"],
                    owner_id=session["user_id"],
                )
            except PersistentStorageError:
                raise
            except Exception as analytics_err:
                logger.warning(f"Analytics recording failed (non-critical): {analytics_err}")

            # --- Save all session data to disk ---
            session_data = {
                "report": report,
                "candidate": candidate_data,
                "job_role": job_role,
                "experience_level": experience_level,
                "company": company,
                "difficulty": difficulty,
                "metrics": metrics,
                "ats_result": ats_result,
                "gap_result": gap_result,
                "readiness_result": readiness_result,
            }
            save_session_data(report_id, session_data)
            cleanup_old_sessions()
            
            # Store only lightweight references in cookie
            session["report_id"] = report_id
            session["current_job_role"] = job_role
            session["current_experience_level"] = experience_level
            session["current_company"] = company
            session["current_difficulty"] = difficulty
            
            return render_template(
                "result.html",
                report=report,
                candidate=candidate_data,
                job_role=job_role,
                experience_level=experience_level,
                company=company,
                difficulty=difficulty,
                metrics=metrics,
                ats_result=ats_result,
                gap_result=gap_result,
                readiness_result=readiness_result,
            )
        except PersistentStorageError:
            raise
        except Exception as ex:
            logger.error(f"Error serving interview generation route: {ex}", exc_info=True)
            flash(f"Generation failed: {ex}", "danger")
            return redirect(url_for("home"))
        finally:
            if file_path and os.path.exists(file_path):
                try:
                    os.remove(file_path)
                except OSError:
                    logger.exception("Could not remove temporary resume upload.")

    return render_template(
        "index.html",
        watsonx_configured=watsonx_configured,
        supported_companies=SUPPORTED_COMPANIES,
    )

# ====================================================
# JOB DESCRIPTION MATCHER MODULE (PHASE 6)
# ====================================================
@app.route("/jd_match", methods=["GET", "POST"])
def jd_match():
    """
    Renders double-upload Job Description matcher form (GET)
    and processes comparison evaluation (POST).
    """
    watsonx_configured = bool(os.getenv("WATSONX_APIKEY") and os.getenv("WATSONX_PROJECT_ID"))
    
    if request.method == "POST":
        if not watsonx_configured:
            flash("watsonx.ai credentials are not configured in your .env file.", "warning")
            return redirect(url_for("jd_match"))
            
        if "resume" not in request.files or "jd" not in request.files:
            flash("Please upload both your resume and the Job Description file.", "danger")
            return redirect(url_for("jd_match"))
            
        resume_file = request.files["resume"]
        jd_file = request.files["jd"]
        
        if resume_file.filename == "" or jd_file.filename == "":
            flash("Both files must be selected to perform matching.", "danger")
            return redirect(url_for("jd_match"))
            
        # File validations
        res_filename = secure_filename(resume_file.filename)
        _, res_ext = os.path.splitext(res_filename.lower())
        res_ext = res_ext.lstrip(".")
        
        jd_filename = secure_filename(jd_file.filename)
        _, jd_ext = os.path.splitext(jd_filename.lower())
        jd_ext = jd_ext.lstrip(".")
        
        if res_ext != "pdf" or not verify_file_mime_signature(resume_file, "pdf"):
            flash("Resume must be a valid PDF document.", "danger")
            return redirect(url_for("jd_match"))
            
        if jd_ext not in ALLOWED_EXTENSIONS or not verify_file_mime_signature(jd_file, jd_ext):
            flash("Job Description must be a valid PDF, DOCX, or TXT file.", "danger")
            return redirect(url_for("jd_match"))
            
        res_path = None
        jd_path = None
        try:
            # Save files
            res_path = _user_dir(f"resume_{uuid.uuid4().hex}.pdf")
            jd_path = _user_dir(f"job-description_{uuid.uuid4().hex}.{jd_ext}")
            resume_file.save(res_path)
            jd_file.save(jd_path)
            
            # Extract texts
            logger.info("Extracting text for Resume vs JD Matching...")
            resume_text = extract_text(res_path)
            
            jd_text = ""
            if jd_ext == "txt":
                with open(jd_path, "r", encoding="utf-8") as f:
                    jd_text = f.read()
            elif jd_ext == "pdf":
                jd_text = extract_text(jd_path)
            elif jd_ext == "docx":
                # lazy import to avoid overhead
                from rag import extract_text_from_docx
                jd_text = extract_text_from_docx(jd_path)
                
            # Perform match analysis via LLM
            logger.info("Calling IBM Granite for Job Description Match report...")
            match_report = generate_jd_match(resume_text, jd_text)
            
            return render_template("jd_match_result.html", report=match_report, filename=res_filename)
        except PersistentStorageError:
            raise
        except Exception as e:
            logger.error(f"Error matching resume against JD: {e}", exc_info=True)
            flash(f"Matcher evaluation failed: {e}", "danger")
            return redirect(url_for("jd_match"))
        finally:
            for path in (res_path, jd_path):
                if path and os.path.exists(path):
                    try:
                        os.remove(path)
                    except OSError:
                        logger.exception("Could not remove temporary job-matcher upload.")
            
    return redirect(url_for("career_analysis"))

# ====================================================
# INTERACTIVE MOCK INTERVIEW STATE ROUTER (PHASE 5)
# ====================================================
@app.route("/mock/start", methods=["GET", "POST"])
def mock_start():
    """
    Initializes mock interview state, generating questions via Granite.
    """
    report_id = session.get("report_id")
    sdata = load_session_data(report_id)
    candidate = sdata.get("candidate")
    job_role = session.get("current_job_role")
    company = session.get("current_company")
    difficulty = session.get("current_difficulty")
    
    if not candidate or not job_role:
        flash("Please upload a resume first to start the Mock Interview.", "warning")
        return redirect(url_for("home"))
        
    try:
        logger.info(f"Generating mock questions for candidate {candidate.get('name')} (Role: {job_role})...")
        skills_str = ", ".join(candidate.get("skills", []))
        questions = generate_mock_interview_questions(skills_str, job_role, company, difficulty)
        
        # Save state machine in file cache rather than Flask session
        sdata["mock"] = {
            "questions": questions,
            "current_index": 0,
            "history": [],
            "overall_score": 0,
            "active": True
        }
        save_session_data(report_id, sdata)
        
        session["mock_active"] = True
        return redirect(url_for("mock_question"))
    except Exception as e:
        logger.error(f"Failed to start mock interview session: {e}", exc_info=True)
        flash(f"Failed to start mock interview: {e}", "danger")
        return redirect(url_for("home"))

@app.route("/mock/question", methods=["GET"])
def mock_question():
    """
    Displays the current mock question card.
    """
    report_id = session.get("report_id")
    sdata = load_session_data(report_id)
    mock_state = sdata.get("mock")
    
    if not mock_state or not mock_state.get("active"):
        flash("No active mock interview session found.", "warning")
        return redirect(url_for("home"))
        
    idx = mock_state["current_index"]
    questions = mock_state["questions"]
    
    if idx >= len(questions):
        return redirect(url_for("mock_results"))
        
    q = questions[idx]
    return render_template(
        "mock_interview.html", 
        question=q, 
        index=idx + 1, 
        total=len(questions),
        evaluation=None
    )

@app.route("/mock/submit", methods=["POST"])
def mock_submit():
    """
    Evaluates candidate text answer for the current question using Granite.
    Applies adaptive difficulty adjustment after every 2 answers.
    """
    report_id = session.get("report_id")
    sdata = load_session_data(report_id)
    mock_state = sdata.get("mock")
    
    if not mock_state or not mock_state.get("active"):
        return redirect(url_for("home"))
        
    user_answer = request.form.get("answer", "").strip()
    if not user_answer:
        flash("Please type an answer before submitting.", "warning")
        return redirect(url_for("mock_question"))
        
    idx = mock_state["current_index"]
    question = mock_state["questions"][idx]
    
    job_role = session.get("current_job_role")
    company = session.get("current_company")
    difficulty = mock_state.get("current_difficulty", session.get("current_difficulty", "Medium"))
    
    try:
        logger.info(f"Submitting mock answer for question {idx+1} (difficulty={difficulty})...")
        evaluation = evaluate_mock_answer(question, user_answer, job_role, company, difficulty)
        
        answer_entry = {
            "question": question,
            "answer": user_answer,
            "score": evaluation.get("score", 70),
            "strengths": evaluation.get("strengths", ""),
            "weaknesses": evaluation.get("weaknesses", ""),
            "feedback": evaluation.get("feedback", ""),
            "ideal_answer": evaluation.get("ideal_answer", ""),
            "difficulty": difficulty,
        }
        mock_state["history"].append(answer_entry)

        # Phase 1.4 — Adaptive difficulty adjustment every 2 answers
        recent_scores = [h["score"] for h in mock_state["history"]]
        new_difficulty = compute_adaptive_difficulty(difficulty, recent_scores)
        if new_difficulty != difficulty:
            mock_state["current_difficulty"] = new_difficulty
            evaluation["difficulty_changed"] = True
            evaluation["new_difficulty"] = new_difficulty
            logger.info(f"Adaptive difficulty changed: {difficulty} → {new_difficulty}")

        save_session_data(report_id, sdata)
        
        return render_template(
            "mock_interview.html",
            question=question,
            index=idx + 1,
            total=len(mock_state["questions"]),
            evaluation=evaluation,
            current_difficulty=new_difficulty,
            user_answer=user_answer,
        )
    except Exception as e:
        logger.error(f"Error evaluating mock answer: {e}", exc_info=True)
        flash(f"Evaluation failed: {e}", "danger")
        return redirect(url_for("mock_question"))

@app.route("/mock/next", methods=["POST"])
def mock_next():
    """
    Increments index pointing to next question or routes to results.
    """
    report_id = session.get("report_id")
    sdata = load_session_data(report_id)
    mock_state = sdata.get("mock")
    
    if not mock_state:
        return redirect(url_for("home"))
        
    mock_state["current_index"] += 1
    save_session_data(report_id, sdata)
    
    if mock_state["current_index"] >= len(mock_state["questions"]):
        return redirect(url_for("mock_results"))
    return redirect(url_for("mock_question"))

@app.route("/mock/results", methods=["GET"])
def mock_results():
    """
    Aggregates full session feedback and renders summary dashboard.
    Updates analytics with the mock interview average score.
    """
    report_id = session.get("report_id")
    sdata = load_session_data(report_id)
    mock_state = sdata.get("mock")
    
    if not mock_state:
        return redirect(url_for("home"))
        
    history = mock_state.get("history", [])
    if not history:
        flash("Mock interview has no questions submitted.", "warning")
        return redirect(url_for("home"))
        
    # Calculate average score
    total_score = sum(item["score"] for item in history)
    avg_score = int(total_score / len(history)) if history else 0

    # Update analytics with mock performance
    try:
        candidate = sdata.get("candidate", {})
        ats_result = sdata.get("ats_result", {})
        readiness_result = sdata.get("readiness_result", {})
        gap_result = sdata.get("gap_result", {})
        record_session(
            session_id=report_id + "_mock",
            candidate_name=candidate.get("name", "Unknown"),
            job_role=session.get("current_job_role", ""),
            company=session.get("current_company", ""),
            ats_score=ats_result.get("ats_score", 0),
            readiness_score=readiness_result.get("overall_score", avg_score),
            mock_avg_score=avg_score,
            strong_skills=gap_result.get("strong_skills", []),
            missing_skills=gap_result.get("missing_skills", []),
            category_scores=readiness_result.get("category_scores", {}),
            owner_id=session["user_id"],
        )
    except PersistentStorageError:
        raise
    except Exception as e:
        logger.warning(f"Analytics update after mock failed (non-critical): {e}")
    
    # Clean up mock memory in file
    sdata.pop("mock", None)
    save_session_data(report_id, sdata)
    session.pop("mock_active", None)
    
    return render_template("mock_results.html", history=history, score=avg_score)

# ====================================================
# REPORT DOWNLOAD SERVICES (PHASE 10)
# ====================================================
@app.route("/download/json", methods=["GET"])
def download_json():
    """
    Sends the generated preparation report in raw JSON format.
    """
    report_id = session.get("report_id")
    sdata = load_session_data(report_id)
    report = sdata.get("report")
    
    if not report:
        flash("No generated report found in cache.", "warning")
        return redirect(url_for("home"))
        
    report_json = json.dumps(report, indent=2)
    
    # Serve directly in memory
    from io import BytesIO
    mem = BytesIO()
    mem.write(report_json.encode('utf-8'))
    mem.seek(0)
    
    return send_file(
        mem,
        mimetype="application/json",
        as_attachment=True,
        download_name="interview_report.json"
    )

@app.route("/download/pdf", methods=["GET"])
def download_pdf():
    """
    Triggers dynamic PDF manual compilation using pdf_generator.py.
    """
    report_id = session.get("report_id")
    sdata = load_session_data(report_id)
    report = sdata.get("report")
    candidate = sdata.get("candidate")
    
    job_role = session.get("current_job_role")
    experience_level = session.get("current_experience_level")
    company = session.get("current_company")
    difficulty = session.get("current_difficulty")
    
    if not report or not candidate:
        flash("No active profile session. Please upload your resume first.", "warning")
        return redirect(url_for("home"))
        
    try:
        temp_pdf = _user_dir("prep_manual.pdf")
        generate_pdf_report(
            report, candidate, job_role, experience_level, company, difficulty, temp_pdf,
            ats_result=sdata.get("ats_result"),
            gap_result=sdata.get("gap_result"),
            readiness_result=sdata.get("readiness_result"),
        )
        
        return send_file(
            temp_pdf,
            mimetype="application/pdf",
            as_attachment=True,
            download_name="interview_prep_manual.pdf"
        )
    except Exception as e:
        logger.error(f"Error compiling PDF for download: {e}", exc_info=True)
        flash(f"Failed to compile PDF report: {e}", "danger")
        return redirect(url_for("home"))

# ====================================================
# ANALYTICS DASHBOARD (PHASE 3.2)
# ====================================================
@app.route("/analytics")
def analytics_dashboard():
    """
    Renders the analytics dashboard with historical performance data.
    """
    data = get_dashboard_data(session["user_id"])
    return render_template("analytics.html", data=data)


# ====================================================
# BEHAVIOURAL INTERVIEW MODULE (PHASE 2.3)
# ====================================================
@app.route("/behavioural", methods=["GET", "POST"])
def behavioural_interview():
    """
    GET: Render company-specific behavioural interview question generator.
    POST: Generate and evaluate a behavioural answer using STAR scoring.
    """
    watsonx_configured = bool(os.getenv("WATSONX_APIKEY") and os.getenv("WATSONX_PROJECT_ID"))

    report_id = session.get("report_id")
    sdata = load_session_data(report_id)
    candidate = sdata.get("candidate", {})
    company = session.get("current_company", "IBM")
    job_role = session.get("current_job_role", "Software Engineer")

    if request.method == "POST":
        action = request.form.get("action", "generate")

        if action == "generate":
            if not watsonx_configured:
                flash("watsonx.ai credentials not configured.", "warning")
                return redirect(url_for("behavioural_interview"))
            try:
                questions = generate_behavioural_questions(candidate, company)
                sdata["behavioural_questions"] = questions
                save_session_data(report_id, sdata)
                return render_template(
                    "behavioural.html",
                    questions=questions,
                    company=company,
                    job_role=job_role,
                    supported_companies=SUPPORTED_COMPANIES,
                    watsonx_configured=watsonx_configured,
                )
            except Exception as e:
                logger.error(f"Behavioural question generation error: {e}", exc_info=True)
                flash(f"Generation failed: {e}", "danger")
                return redirect(url_for("behavioural_interview"))

        elif action == "evaluate":
            competency = request.form.get("competency", "Leadership")
            question = request.form.get("question", "")
            answer = request.form.get("answer", "").strip()
            if not answer:
                flash("Please write an answer before submitting.", "warning")
                return redirect(url_for("behavioural_interview"))
            try:
                result = evaluate_behavioural_answer(competency, question, answer, company)
                questions = sdata.get("behavioural_questions", [])
                return render_template(
                    "behavioural.html",
                    questions=questions,
                    company=company,
                    job_role=job_role,
                    supported_companies=SUPPORTED_COMPANIES,
                    watsonx_configured=watsonx_configured,
                    star_result=result,
                    evaluated_question=question,
                    evaluated_answer=answer,
                    evaluated_competency=competency,
                )
            except Exception as e:
                logger.error(f"Behavioural evaluation error: {e}", exc_info=True)
                flash(f"Evaluation failed: {e}", "danger")
                return redirect(url_for("behavioural_interview"))

    return render_template(
        "behavioural.html",
        questions=sdata.get("behavioural_questions"),
        company=company,
        job_role=job_role,
        supported_companies=SUPPORTED_COMPANIES,
        watsonx_configured=watsonx_configured,
    )


# ====================================================
# LEARNING PLAN (PHASE 3.3)
# ====================================================
@app.route("/learning_plan")
def learning_plan():
    """
    Generates a personalised learning plan from the current session data.
    """
    watsonx_configured = bool(os.getenv("WATSONX_APIKEY") and os.getenv("WATSONX_PROJECT_ID"))
    if not watsonx_configured:
        flash("watsonx.ai credentials not configured.", "warning")
        return redirect(url_for("home"))

    report_id = session.get("report_id")
    sdata = load_session_data(report_id)

    if not sdata:
        flash("No active session. Please upload your resume first.", "warning")
        return redirect(url_for("home"))

    candidate = sdata.get("candidate", {})
    job_role = session.get("current_job_role", "Software Engineer")
    company = session.get("current_company", "IBM")
    gap_result = sdata.get("gap_result", {})
    readiness_result = sdata.get("readiness_result", {})

    missing_skills = gap_result.get("missing_skills", []) + gap_result.get("recommended_skills", [])
    # Weak category: those below 65
    weak_cats = [
        cat for cat, score in readiness_result.get("category_scores", {}).items()
        if score < 65
    ]

    try:
        plan = generate_learning_plan(candidate, job_role, company, missing_skills, weak_cats)
        return render_template(
            "learning_plan.html",
            plan=plan,
            candidate=candidate,
            job_role=job_role,
            company=company,
            gap_result=gap_result,
            readiness_result=readiness_result,
        )
    except Exception as e:
        logger.error(f"Learning plan generation error: {e}", exc_info=True)
        flash(f"Learning plan generation failed: {e}", "danger")
        return redirect(url_for("home"))


# ====================================================
# ATS SCORE PAGE (PHASE 1.1 — dedicated view)
# ====================================================
@app.route("/ats")
def ats_score():
    return redirect(url_for("career_analysis"))


def _local_career_match(resume_text: str, jd_text: str, ats_result: dict[str, Any],
                        gap_result: dict[str, Any]) -> dict[str, Any]:
    jd_lower = jd_text.lower()
    resume_lower = resume_text.lower()
    keywords = sorted(set(ats_result.get("keyword_matches", []) + ats_result.get("missing_keywords", [])))
    required = [keyword for keyword in keywords if keyword.lower() in jd_lower]
    matched = [keyword for keyword in required if keyword.lower() in resume_lower]
    missing = [keyword for keyword in required if keyword not in matched]
    score = round(len(matched) / len(required) * 100) if required else gap_result.get("gap_score", 0)
    suggestions = []
    if missing:
        suggestions.append(
            "If supported by your experience, add clear evidence for: " + ", ".join(missing[:6]) + "."
        )
    if not suggestions:
        suggestions.append("Tailor the summary and project bullets to the strongest requirements in this job description.")
    return {
        "match_percentage": score,
        "missing_skills": missing,
        "required_technologies": required,
        "improvement_suggestions": suggestions,
        "learning_roadmap": gap_result.get("learning_roadmap", []),
        "evaluation_mode": "local deterministic analysis",
    }


@app.route("/career-analysis", methods=["GET", "POST"])
def career_analysis():
    watsonx_configured = bool(os.getenv("WATSONX_APIKEY") and os.getenv("WATSONX_PROJECT_ID"))
    if request.method == "GET":
        saved = load_session_data(session.get("report_id"))
        return render_template(
            "career_analysis.html", watsonx_configured=watsonx_configured,
            analysis=None,
            job_role=session.get("current_job_role", ""),
            experience_level=session.get("current_experience_level", ""),
            existing_candidate=saved.get("candidate", {}) if isinstance(saved, dict) else {},
        )

    job_role = request.form.get("job_role", "").strip()
    experience_level = request.form.get("experience_level", "").strip()
    jd_text = request.form.get("jd_text", "").strip()
    resume_file = request.files.get("resume")
    jd_file = request.files.get("jd")
    if not job_role or not resume_file or not resume_file.filename:
        flash("Upload a resume and enter the target job role.", "warning")
        return redirect(url_for("career_analysis"))
    resume_name = secure_filename(resume_file.filename)
    if not resume_name.lower().endswith(".pdf") or not verify_file_mime_signature(resume_file, "pdf"):
        flash("Resume must be a valid PDF document.", "danger")
        return redirect(url_for("career_analysis"))
    resume_file.stream.seek(0, os.SEEK_END)
    resume_size = resume_file.stream.tell()
    resume_file.stream.seek(0)
    if resume_size <= 0 or resume_size > app.config["MAX_RESUME_BYTES"]:
        flash("Resume files must be between 1 byte and 4 MB.", "danger")
        return redirect(url_for("career_analysis"))

    resume_path = _user_dir(f"career_resume_{uuid.uuid4().hex}.pdf")
    jd_path = None
    try:
        resume_file.save(resume_path)
        if jd_file and jd_file.filename:
            jd_name = secure_filename(jd_file.filename)
            _, jd_ext = os.path.splitext(jd_name.lower())
            jd_ext = jd_ext.lstrip(".")
            if jd_ext not in ALLOWED_EXTENSIONS or not verify_file_mime_signature(jd_file, jd_ext):
                flash("Job description must be a valid PDF, DOCX, or TXT file.", "danger")
                return redirect(url_for("career_analysis"))
            jd_file.stream.seek(0, os.SEEK_END)
            jd_size = jd_file.stream.tell()
            jd_file.stream.seek(0)
            if jd_size <= 0 or jd_size > app.config["MAX_RESUME_BYTES"]:
                flash("Job description files must be between 1 byte and 4 MB.", "danger")
                return redirect(url_for("career_analysis"))
            jd_path = _user_dir(f"career_jd_{uuid.uuid4().hex}.{jd_ext}")
            jd_file.save(jd_path)
            if jd_ext == "pdf":
                jd_text = extract_text(jd_path)
            elif jd_ext == "docx":
                from rag import extract_text_from_docx
                jd_text = extract_text_from_docx(jd_path)
            else:
                with open(jd_path, "r", encoding="utf-8") as source:
                    jd_text = source.read()
        if len(jd_text) < 20:
            flash("Paste a job description or upload a PDF, DOCX, or TXT file with at least 20 characters.", "warning")
            return redirect(url_for("career_analysis"))
        if len(jd_text) > 20000:
            flash("Job descriptions must be 20,000 characters or fewer.", "warning")
            return redirect(url_for("career_analysis"))

        candidate = parse_resume(resume_path)
        if not candidate.get("raw_text", "").strip():
            flash("The resume could not be read. Upload a text-based PDF and try again.", "danger")
            return redirect(url_for("career_analysis"))
        resume_text = candidate["raw_text"]
        ats_result = calculate_ats_score(candidate, job_role, jd_text)
        gap_result = analyse_skill_gap(candidate, job_role, jd_text)
        if watsonx_configured:
            match_report = generate_jd_match(resume_text, jd_text)
            match_report.setdefault("evaluation_mode", "IBM Granite 4")
        else:
            match_report = _local_career_match(resume_text, jd_text, ats_result, gap_result)
        readiness_result = calculate_readiness_score(candidate, gap_result["gap_score"])
        report_id = str(uuid.uuid4())
        session_data = {
            "candidate": candidate, "job_role": job_role,
            "experience_level": experience_level, "ats_result": ats_result,
            "gap_result": gap_result, "readiness_result": readiness_result,
            "career_match_report": match_report,
        }
        save_session_data(report_id, session_data)
        session["report_id"] = report_id
        session["current_job_role"] = job_role
        if experience_level:
            session["current_experience_level"] = experience_level
        try:
            record_session(
                session_id=report_id, candidate_name=candidate.get("name", "Unknown"),
                job_role=job_role, company="Career analysis",
                ats_score=ats_result["ats_score"],
                readiness_score=readiness_result["overall_score"],
                mock_avg_score=None, strong_skills=gap_result["strong_skills"],
                missing_skills=gap_result["missing_skills"],
                category_scores=readiness_result["category_scores"],
                owner_id=session["user_id"],
            )
        except PersistentStorageError:
            raise
        except Exception as exc:
            logger.warning("Career analysis analytics recording failed: %s", exc)
        return render_template(
            "career_analysis.html", watsonx_configured=watsonx_configured,
            analysis={
                "candidate": candidate, "ats_result": ats_result,
                "gap_result": gap_result, "match_report": match_report,
                "job_role": job_role, "experience_level": experience_level,
                "resume_name": resume_name,
            },
            job_role=job_role, experience_level=experience_level,
            existing_candidate=candidate,
        )
    except PersistentStorageError:
        raise
    except Exception as exc:
        logger.error("Career and resume analysis failed: %s", exc, exc_info=True)
        flash("Career analysis failed. Check the uploaded files and try again.", "danger")
        return redirect(url_for("career_analysis"))
    finally:
        for path in (resume_path, jd_path):
            if path and os.path.exists(path):
                try:
                    os.remove(path)
                except OSError:
                    logger.exception("Could not remove temporary career-analysis upload.")


# ====================================================
# STAR EVALUATOR API ENDPOINT (AJAX-compatible)
# ====================================================
@app.route("/api/star_evaluate", methods=["POST"])
def api_star_evaluate():
    """
    JSON API endpoint for STAR method evaluation.
    Accepts: { question, answer, job_role, company }
    Returns: STAR evaluation JSON
    """
    watsonx_configured = bool(os.getenv("WATSONX_APIKEY") and os.getenv("WATSONX_PROJECT_ID"))
    if not watsonx_configured:
        return jsonify({"error": "watsonx.ai credentials not configured"}), 503

    data = request.get_json(silent=True) or {}
    question = data.get("question", "")
    answer = data.get("answer", "")
    job_role = data.get("job_role", session.get("current_job_role", "Software Engineer"))
    company = data.get("company", session.get("current_company", "IBM"))

    if not question or not answer:
        return jsonify({"error": "question and answer are required"}), 400

    try:
        result = evaluate_star_answer(question, answer, job_role, company)
        return jsonify(result)
    except Exception as e:
        logger.error(f"STAR API evaluation error: {e}", exc_info=True)
        return jsonify({"error": str(e)}), 500


# ====================================================
# HYBRID GRAPHRAG EXPLORER
# ====================================================
@app.route("/knowledge-graph")
def knowledge_graph():
    query = request.args.get("q", "What should I learn to become an AI Engineer?").strip()
    retrieval = hybrid_retrieve(query, vector_k=3, hops=2)
    return render_template("knowledge_graph.html", query=query, retrieval=retrieval, graph_json=json.dumps(graph_to_cytoscape(retrieval["graph"])))


@app.route("/api/knowledge-graph")
def knowledge_graph_api():
    query = request.args.get("q", "AI Engineer").strip()
    return jsonify(hybrid_retrieve(query, vector_k=4, hops=2))


# ====================================================
# ORIGINAL PLACEMENT APTITUDE PRACTICE
# ====================================================
@app.route("/aptitude", methods=["GET", "POST"])
def aptitude_home():
    if request.method == "POST":
        category = request.form.get("category", "All")
        difficulty = request.form.get("difficulty", "All")
        company = request.form.get("company", "Practice simulation")
        try:
            count = max(4, min(100, int(request.form.get("count", 20))))
        except ValueError:
            count = 20
        test_id = str(uuid.uuid4())
        try:
            duration = max(1, min(180, int(request.form.get("duration", "30"))))
        except ValueError:
            duration = 30
        state = {"questions": make_test(category, difficulty, company, count), "answers": {}, "category": category, "difficulty": difficulty, "company": company, "negative_marking": float(request.form.get("negative_marking", "0.25")), "started_at": time.time(), "expires_at": time.time() + duration * 60, "duration": duration}
        save_session_data(test_id, {"aptitude": state})
        session["aptitude_id"] = test_id
        return redirect(url_for("aptitude_test"))
    return render_template("aptitude.html", topics=TOPICS, companies=COMPANY_PATTERNS)


@app.route("/aptitude/test", methods=["GET", "POST"])
def aptitude_test():
    test_id = session.get("aptitude_id")
    state_data = load_session_data(test_id).get("aptitude") if test_id else None
    if not state_data:
        return redirect(url_for("aptitude_home"))
    if time.time() >= state_data.get("expires_at", 0) and not state_data.get("result"):
        state_data["expired"] = True
        save_session_data(test_id, {"aptitude": state_data})
        return redirect(url_for("aptitude_results"))
    if request.method == "POST":
        for question in state_data["questions"]:
            if request.form.get(question["id"]) is not None:
                state_data["answers"][question["id"]] = request.form.get(question["id"])
        save_session_data(test_id, {"aptitude": state_data})
        return redirect(url_for("aptitude_results"))
    return render_template("aptitude_test.html", state=state_data)


@app.route("/aptitude/results")
def aptitude_results():
    test_id = session.get("aptitude_id")
    state_data = load_session_data(test_id).get("aptitude") if test_id else None
    if not state_data:
        return redirect(url_for("aptitude_home"))
    result = score_test(state_data["questions"], state_data["answers"], state_data["negative_marking"])
    result["expired"] = bool(state_data.get("expired"))
    state_data["result"] = result
    save_session_data(test_id, {"aptitude": state_data})
    try:
        save_aptitude_attempt(session["user_id"], test_id, state_data, result)
    except Exception as exc:
        logger.warning("Could not persist aptitude attempt: %s", exc)
    return render_template("aptitude_results.html", state=state_data, result=result)


# ====================================================
# CONSENT-FIRST BROWSER VIDEO INTERVIEW
# ====================================================
def _video_state(video_id: str | None = None) -> tuple[str | None, dict[str, Any] | None]:
    video_id = video_id or session.get("video_id")
    if not video_id or not re.fullmatch(r"[0-9a-f-]{36}", str(video_id), re.I):
        return None, None
    row = get_video_interview(session["user_id"], video_id)
    if not row or not row.result_json:
        return video_id, None
    try:
        return video_id, json.loads(row.result_json)
    except (TypeError, json.JSONDecodeError):
        logger.error("Video report JSON is invalid for interview %s", video_id)
        return video_id, None


def _video_candidate_profile() -> dict[str, Any]:
    saved = load_session_data(session.get("report_id"))
    candidate = saved.get("candidate", {})
    return candidate if isinstance(candidate, dict) else {}


def _generate_video_questions(setup: dict[str, Any], candidate: dict[str, Any]) -> list[str]:
    role = setup["role"]
    experience = setup.get("experience", "Entry Level")
    skills = candidate.get("skills", [])
    education = candidate.get("education", [])
    experience_items = candidate.get("experience", [])
    projects = candidate.get("projects", [])
    profile = {
        "skills": skills[:20],
        "education": education[:4],
        "experience_or_internships": experience_items[:5],
        "projects": projects[:5],
    }
    categories = [
        "introduction", "education", "professional experience or internship",
        "HR motivation and fit", "role-specific technical knowledge",
        "resume project", "behavioural STAR example", "situational judgement",
        "candidate's strengths and closing",
    ]
    if os.getenv("WATSONX_APIKEY") and os.getenv("WATSONX_PROJECT_ID"):
        rag_context: list[str] = []
        for query in (
            f"{role} {experience} technical interview questions and core concepts",
            "HR and behavioural interview STAR method situational interview questions",
        ):
            try:
                retrieval = hybrid_retrieve(query, vector_k=2, hops=1)
                rag_context.extend(item["text"] for item in retrieval.get("vector", []) if item.get("text"))
                rag_context.extend(retrieval.get("graph_context", []))
            except Exception as exc:
                logger.warning("Interview question RAG retrieval failed: %s", exc)
        prompt = (
            "You are IBM Granite 4 acting as a thoughtful human interviewer. Generate exactly nine "
            "distinct spoken questions in this order: " + ", ".join(categories) + ". "
            "Return JSON only as {\"questions\":[\"question 1\", ...]}. "
            "Personalize questions to the candidate's stated role, level, and the resume evidence below. "
            "Never invent resume facts; refer to a skill/project only if it is provided. "
            "Ask one concise question at a time and avoid duplicate topics. "
            f"Role: {role}. Experience level: {experience}. Company: {setup.get('company', 'Practice')}. "
            f"Interview focus: {setup.get('interview_type', 'Mixed')}. "
            f"Resume profile: {json.dumps(profile, ensure_ascii=True)}. "
            f"Retrieved interview guidance: {json.dumps(rag_context[:6], ensure_ascii=True)}"
        )
        try:
            raw = generate_response(prompt, temperature=0.4, max_tokens=1500)
            cleaned = raw[raw.find("{"):raw.rfind("}") + 1]
            result = json.loads(cleaned)
            questions = result.get("questions", [])
            if isinstance(questions, list):
                questions = [
                    str(item.get("question", "") if isinstance(item, dict) else item).strip()
                    for item in questions
                ]
                questions = [item for item in questions if item]
                if len(questions) >= 9:
                    return questions[:9]
            logger.warning("Granite interview question response did not contain nine valid questions.")
        except Exception as exc:
            logger.warning("Granite interview question generation failed; using personalized local questions: %s", exc)

    skills_text = ", ".join(skills[:4]) if skills else role
    education_ref = str(education[0])[:140] if education else "your education or training"
    experience_ref = str(experience_items[0])[:140] if experience_items else "your relevant experience or internships"
    project_ref = str(projects[0])[:140] if projects else "a project most relevant to this role"
    return [
        f"To start, could you introduce yourself and explain how your background prepares you for a {role} position?",
        f"How did {education_ref} prepare you for the work you want to do as a {role}?",
        f"Could you walk me through {experience_ref} and the contribution you are most proud of?",
        f"Why are you interested in this {role} opportunity, and what kind of team helps you do your best work?",
        f"Your profile includes {skills_text}. How would you apply the most relevant of those skills to a real challenge in this role?",
        f"For {project_ref}, what was the hardest technical decision you made and what was the outcome?",
        "Using the STAR method, tell me about a time you faced disagreement or difficult feedback: what was the situation, your task, your action, and the result?",
        f"Imagine a critical {role} deliverable is at risk because a dependency fails just before release. How would you assess the situation and decide what to do?",
        f"What is one strength or experience you would want the hiring team to remember, and what would you like to ask about this role?",
    ]


def _create_video_interview(setup: dict[str, Any], candidate: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    questions = _generate_video_questions(setup, candidate)
    video_id = str(uuid.uuid4())
    state = {
        "setup": setup, "questions": questions, "index": 0,
        "current_question": questions[0], "follow_up_count": 0,
        "history": [], "recordings": {}, "completed": False,
        "personalization_source": "resume" if candidate.get("raw_text") else "role and experience",
        "started_at": time.time(),
        "expires_at": time.time() + int(setup.get("duration", 15)) * 60,
    }
    row_id = create_video_interview(session["user_id"], video_id, setup, state)
    session["video_id"] = video_id
    session["video_db_id"] = row_id
    return video_id, state


def _evaluate_video_answer(question: str, answer: str, setup: dict[str, Any]) -> dict[str, Any]:
    """Use Granite when configured; retain an explicit deterministic fallback."""
    if os.getenv("WATSONX_APIKEY") and os.getenv("WATSONX_PROJECT_ID"):
        prompt = f'''Evaluate this interview answer as an evidence-based hiring coach. Do not infer emotion, personality, or facial confidence. Return JSON only with integer scores 0-100 for relevance, technical_correctness, communication_clarity, structure, examples, and overall, plus arrays strengths and improvements, and a suggested_answer string. Question: {question}\nRole: {setup.get("role")}\nAnswer: {answer}'''
        try:
            raw = generate_response(prompt, temperature=0.2, max_tokens=900)
            cleaned = raw[raw.find("{"):raw.rfind("}")+1]
            result = json.loads(cleaned)
            result["evaluation_mode"] = "IBM Granite"
            result["confidence_note"] = "No emotion or personality inference is made. Scores reflect the submitted words and structure only."
            return result
        except Exception as exc:
            logger.warning("Granite video evaluation failed; using transparent fallback: %s", exc)
    lower = answer.lower()
    structure = sum(term in lower for term in ("situation", "task", "action", "result", "because", "for example"))
    technical = min(90, 40 + sum(term in lower for term in ("design", "test", "trade-off", "api", "database", "performance")) * 8)
    clarity = min(90, 35 + min(len(answer.split()), 120) // 3)
    relevance = min(90, 45 + sum(term in lower for term in setup.get("role", "").lower().split() if len(term) > 3) * 8)
    overall = round((technical + clarity + relevance + min(90, 35 + structure * 10)) / 4)
    return {"overall": overall, "relevance": relevance, "technical_correctness": technical, "communication_clarity": clarity, "structure": min(90, 35 + structure * 10), "examples": min(90, 35 + (20 if "for example" in lower else 0) + (20 if any(ch.isdigit() for ch in answer) else 0)), "strengths": ["The answer is captured and assessed from its submitted evidence."], "improvements": ["Use Situation–Task–Action–Result headings.", "Add one concrete technical detail and measurable outcome."], "suggested_answer": "State the situation, your specific action, the technical reasoning, and the measurable result.", "confidence_note": "Fallback rubric used because IBM Granite is not configured or unavailable; no emotion or personality inference is made.", "evaluation_mode": "local fallback", "transcript": answer}


def _evaluate_video_star(question: str, answer: str, setup: dict[str, Any]) -> dict[str, Any]:
    if os.getenv("WATSONX_APIKEY") and os.getenv("WATSONX_PROJECT_ID"):
        return evaluate_star_answer(question, answer, setup["role"], setup.get("company", "Practice"))
    lower = answer.lower()
    situation = min(25, 8 + 8 * sum(term in lower for term in ("when ", "during ", "while ", "at my ", "in my ")))
    task = min(25, 8 + 8 * sum(term in lower for term in ("responsible", "task", "goal", "needed to", "my role")))
    action = min(25, 8 + 5 * sum(term in lower for term in ("i ", "designed", "built", "implemented", "tested", "led", "created")))
    result = min(25, 8 + 8 * sum(term in lower for term in ("result", "improved", "reduced", "increased", "delivered", "learned", "%")))
    scores = {"situation_score": situation, "task_score": task, "action_score": action, "result_score": result}
    missing = [label for label, key in (
        ("Situation", "situation_score"), ("Task", "task_score"),
        ("Action", "action_score"), ("Result", "result_score"),
    ) if scores[key] < 16]
    return {
        "star_score": sum(scores.values()), **scores,
        "missing_components": missing,
        "suggestions": [
            f"Add a specific {component.lower()} detail." for component in missing
        ] or ["Keep the Situation, Task, Action, and Result concise and evidence-based."],
        "improved_example": "Structure your response as the context, your responsibility, the actions you personally took, and the measurable result.",
        "evaluation_mode": "local STAR rubric",
    }


def _interviewer_response(question: str, answer: str, evaluation: dict[str, Any],
                          state: dict[str, Any]) -> dict[str, Any]:
    """Generate an answer-aware acknowledgement and, when useful, one follow-up."""
    follow_up_limit = 2
    if os.getenv("WATSONX_APIKEY") and os.getenv("WATSONX_PROJECT_ID"):
        recent_history = [
            {"question": item.get("question", ""), "answer": item.get("answer", "")[:700]}
            for item in state.get("history", [])[-4:]
        ]
        prompt = (
            "You are a warm, concise human-style interviewer conducting a live interview. "
            "The candidate's answer has already been evaluated. Do not invent answer evidence or "
            "comment on facial expression, confidence, or personality. Return JSON only with: "
            '{"interviewer_response":"brief specific acknowledgement",'
            '"follow_up":true_or_false,"follow_up_question":"one focused question or empty string"}. '
            f"Role: {state.get('setup', {}).get('role')}. "
            f"Interview type: {state.get('setup', {}).get('interview_type')}. "
            f"Previous turns: {json.dumps(recent_history, ensure_ascii=True)}. "
            f"Current question: {question}\nCandidate answer: {answer}\n"
            f"Evaluation: {json.dumps(evaluation, ensure_ascii=True)}\n"
            "Ask a relevant follow-up only if the answer contains a meaningful detail, decision, "
            "or result that merits clarification; avoid repeating the same question. Do not ask a "
            "follow-up if this question already had two follow-ups."
        )
        try:
            raw = generate_response(prompt, temperature=0.35, max_tokens=260)
            cleaned = raw[raw.find("{"):raw.rfind("}") + 1]
            result = json.loads(cleaned)
            acknowledgement = str(result.get("interviewer_response", "")).strip()
            follow_up_question = str(result.get("follow_up_question", "")).strip()
            follow_up = bool(result.get("follow_up")) and bool(follow_up_question)
            if acknowledgement and (not follow_up or state.get("follow_up_count", 0) < follow_up_limit):
                return {
                    "interviewer_response": acknowledgement[:500],
                    "follow_up": follow_up and state.get("follow_up_count", 0) < follow_up_limit,
                    "follow_up_question": follow_up_question[:500] if follow_up else "",
                }
        except Exception as exc:
            logger.warning("Watsonx interviewer response failed; using local interviewer transition: %s", exc)

    words = answer.split()
    should_follow_up = (
        state.get("follow_up_count", 0) < 1
        and (len(words) < 45 or evaluation.get("overall", 100) < 65)
    )
    excerpt = " ".join(words[:8]).rstrip(".,;:")
    return {
        "interviewer_response": "Thank you. I appreciate the detail you shared." if words else "Thanks for your response.",
        "follow_up": should_follow_up,
        "follow_up_question": (
            f"You mentioned {excerpt}. What specific steps did you take, and how did you measure the result?"
            if should_follow_up and excerpt else ""
        ),
    }


@app.route("/video-interview", methods=["GET", "POST"])
def video_interview():
    if request.method == "POST" and request.form.get("action") == "setup":
        setup = {key: request.form.get(key, "").strip() for key in ("role", "company", "experience", "interview_type", "difficulty", "duration")}
        if not setup["role"]:
            flash("Enter the role you are preparing for.", "warning")
            return redirect(url_for("video_interview"))
        setup["company"] = setup["company"] or "Practice"
        setup["experience"] = setup["experience"] or session.get("current_experience_level", "Entry Level / Fresher")
        setup["interview_type"] = setup["interview_type"] or "Mixed"
        setup["difficulty"] = setup["difficulty"] or "Medium"
        try: duration = max(5, min(90, int(setup["duration"])))
        except ValueError: duration = 15
        setup["duration"] = duration
        candidate = _video_candidate_profile()
        resume_file = request.files.get("resume")
        resume_path = None
        if resume_file and resume_file.filename:
            filename = secure_filename(resume_file.filename)
            if not filename.lower().endswith(".pdf") or not verify_file_mime_signature(resume_file, "pdf"):
                flash("Personalization resume must be a valid PDF.", "danger")
                return redirect(url_for("video_interview"))
            resume_file.stream.seek(0, os.SEEK_END)
            resume_size = resume_file.stream.tell()
            resume_file.stream.seek(0)
            if resume_size <= 0 or resume_size > app.config["MAX_RESUME_BYTES"]:
                flash("Personalization resumes must be between 1 byte and 4 MB.", "danger")
                return redirect(url_for("video_interview"))
            resume_path = _user_dir(f"video_resume_{uuid.uuid4().hex}.pdf")
            try:
                resume_file.save(resume_path)
                candidate = parse_resume(resume_path)
            finally:
                if os.path.exists(resume_path):
                    try:
                        os.remove(resume_path)
                    except OSError:
                        logger.exception("Could not remove temporary video-interview resume.")
        _create_video_interview(setup, candidate)
        session["current_job_role"] = setup["role"]
        session["current_experience_level"] = setup["experience"]
        session["current_company"] = setup["company"]
        session["current_difficulty"] = setup["difficulty"]
        return redirect(url_for("video_question"))

    video_id, state = _video_state()
    if state and not state.get("completed") and time.time() < state.get("expires_at", 0):
        return redirect(url_for("video_question"))
    saved = load_session_data(session.get("report_id"))
    setup = {
        "role": session.get("current_job_role", "Software Engineer"),
        "company": session.get("current_company", "Practice"),
        "experience": session.get("current_experience_level", "Entry Level / Fresher"),
        "interview_type": "Mixed", "difficulty": session.get("current_difficulty", "Medium"),
        "duration": 15,
    }
    candidate = saved.get("candidate", {}) if isinstance(saved, dict) else {}
    _create_video_interview(setup, candidate if isinstance(candidate, dict) else {})
    return redirect(url_for("video_question"))


@app.route("/video-interview/question")
def video_question():
    _, state = _video_state()
    if not state: return redirect(url_for("video_interview"))
    if time.time() >= state["expires_at"] or state.get("completed") or state["index"] >= len(state["questions"]): return redirect(url_for("video_report"))
    question = state.get("current_question") or state["questions"][state["index"]]
    return render_template(
        "video_interview.html", setup=state["setup"], state=state,
        question=question, result=None, history=[],
        watsonx_configured=bool(os.getenv("WATSONX_APIKEY") and os.getenv("WATSONX_PROJECT_ID")),
    )


@app.route("/video-interview/turn", methods=["POST"])
def video_interview_turn():
    video_id, state = _video_state()
    if not state:
        return jsonify({"error": "Interview not found"}), 404
    payload = request.get_json(silent=True) or {}
    if payload.get("action") == "end":
        state["completed"] = True
        if not update_video_interview(session["user_id"], video_id, state=state):
            return jsonify({"error": "Interview not found"}), 404
        return jsonify({"completed": True, "report_url": url_for("video_report", video_id=video_id)})
    if state.get("completed") or time.time() >= state["expires_at"]:
        state["completed"] = True
        update_video_interview(session["user_id"], video_id, state=state)
        return jsonify({"error": "This interview has ended.", "report_url": url_for("video_report", video_id=video_id)}), 410
    answer = str(payload.get("transcript", "")).strip()
    if not answer:
        return jsonify({"error": "Capture or enter your answer before continuing."}), 400
    if len(answer) > 12000:
        return jsonify({"error": "Answer is too long. Please keep it under 12,000 characters."}), 413
    turn_id = str(payload.get("turn_id", "")).strip()
    if not re.fullmatch(r"[0-9a-f-]{36}", turn_id, re.I):
        return jsonify({"error": "Invalid answer recording identifier."}), 400

    question = state.get("current_question") or state["questions"][state["index"]]
    evaluation = _evaluate_video_answer(question, answer, state["setup"])
    if state["index"] in {5, 6, 7}:
        evaluation["star_evaluation"] = _evaluate_video_star(question, answer, state["setup"])
    transition = _interviewer_response(question, answer, evaluation, state)
    state.setdefault("history", []).append({
        "question": question, "answer": answer, "evaluation": evaluation,
        "turn_id": turn_id,
        "recording_path": state.get("recordings", {}).get(turn_id),
        "follow_up": bool(state.get("follow_up_count", 0)),
    })
    if transition["follow_up"] and state.get("follow_up_count", 0) < 2:
        state["current_question"] = transition["follow_up_question"]
        state["follow_up_count"] = state.get("follow_up_count", 0) + 1
    else:
        state["index"] += 1
        state["follow_up_count"] = 0
        if state["index"] >= len(state["questions"]):
            state["completed"] = True
            state["current_question"] = None
        else:
            state["current_question"] = state["questions"][state["index"]]
    if not update_video_interview(session["user_id"], video_id, state=state):
        return jsonify({"error": "Interview not found"}), 404

    return jsonify({
        "evaluation": evaluation,
        "interviewer_response": transition["interviewer_response"],
        "next_question": state.get("current_question"),
        "follow_up": bool(transition["follow_up"] and not state["completed"]),
        "completed": state["completed"],
        "index": state["index"],
        "total": len(state["questions"]),
        "report_url": url_for("video_report", video_id=video_id) if state["completed"] else None,
    })


@app.route("/video-interview/answer", methods=["POST"])
def video_answer():
    video_id, state = _video_state()
    if not state: return redirect(url_for("video_interview"))
    if time.time() >= state["expires_at"] or state["index"] >= len(state["questions"]):
        return redirect(url_for("video_report"))
    answer = request.form.get("transcript", "").strip()
    if not answer: flash("Add or edit the transcript before submitting.", "warning"); return redirect(url_for("video_question"))
    question = state["questions"][state["index"]]
    evaluation = _evaluate_video_answer(question, answer, state["setup"])
    state["history"].append({"question": question, "answer": answer, "evaluation": evaluation})
    state["index"] += 1
    state["current_question"] = state["questions"][state["index"]] if state["index"] < len(state["questions"]) else None
    if state["index"] >= len(state["questions"]):
        state["completed"] = True
    if not update_video_interview(session["user_id"], video_id, state=state):
        return ("Interview not found", 404)
    return redirect(url_for("video_report") if state["index"] >= len(state["questions"]) else url_for("video_question"))


@app.route("/video-interview/report")
def video_report():
    video_id = request.args.get("video_id") or session.get("video_id")
    _, state = _video_state(video_id)
    if not state: return redirect(url_for("video_interview"))
    scores = [x["evaluation"].get("overall", 0) for x in state.get("history", [])]
    row = get_video_interview(session["user_id"], video_id)
    history = state.get("history", [])
    def average_score(key: str) -> int:
        values = [item.get("evaluation", {}).get(key, 0) for item in history]
        return round(sum(values) / len(values)) if values else 0
    strengths = list(dict.fromkeys(
        strength for item in history
        for strength in item.get("evaluation", {}).get("strengths", [])
    ))
    improvements = list(dict.fromkeys(
        improvement for item in history
        for improvement in item.get("evaluation", {}).get("improvements", [])
    ))
    report = {"overall": round(sum(scores)/len(scores)) if scores else 0,
              "answer_quality": average_score("overall"),
              "technical_accuracy": average_score("technical_correctness"),
              "communication": average_score("communication_clarity"),
              "strengths": strengths, "improvements": improvements,
              "history": history, "setup": state["setup"],
              "video_id": video_id, "recording_path": row.recording_path if row else None,
              "answer_recordings": bool(state.get("recordings"))}
    return render_template("video_report.html", report=report, state=state)


@app.route("/video-interview/recording", methods=["POST"])
def upload_video_recording():
    video_id, state = _video_state()
    if not state or request.form.get("consent") != "yes": return jsonify({"error": "explicit recording consent is required"}), 400
    recording = request.files.get("recording")
    if not recording or not recording.filename: return jsonify({"error": "recording file is required"}), 400
    mime = (recording.mimetype or "").split(";", 1)[0].lower()
    extensions = {"video/webm": "webm", "audio/webm": "webm", "video/mp4": "mp4", "audio/ogg": "ogg"}
    if mime not in extensions: return jsonify({"error": "unsupported recording type"}), 415
    recording.stream.seek(0, os.SEEK_END)
    size = recording.stream.tell()
    recording.stream.seek(0)
    if size <= 0 or size > app.config["MAX_RECORDING_BYTES"]:
        return jsonify({"error": "recording is empty or exceeds the configured size limit"}), 413
    header = recording.stream.read(12)
    recording.stream.seek(0)
    valid = (header.startswith(b"\x1aE\xdf\xa3") if mime in {"video/webm", "audio/webm"}
             else (b"ftyp" in header[:12] if mime == "video/mp4" else header.startswith(b"OggS")))
    if not valid: return jsonify({"error": "recording signature does not match its media type"}), 415
    safe_name = f"{video_id}_{uuid.uuid4().hex}.{extensions[mime]}"
    data = recording.read()
    try:
        if object_storage_configured():
            path = object_storage_put(f"recordings/{session['user_id']}/{safe_name}", data, mime)
        else:
            if production_environment():
                raise PersistentStorageError(
                    "Private object storage is not configured; video recordings cannot be saved to ephemeral disk."
                )
            path = _user_dir("recordings", safe_name)
            with open(path, "wb") as fh:
                fh.write(data)
        turn_id = request.form.get("turn_id", "").strip()
        if turn_id:
            if not re.fullmatch(r"[0-9a-f-]{36}", turn_id, re.I):
                object_storage_delete(path)
                return jsonify({"error": "invalid answer recording identifier"}), 400
            old_path = state.setdefault("recordings", {}).get(turn_id)
            state.setdefault("recordings", {})[turn_id] = path
            if not update_video_interview(session["user_id"], video_id, state=state):
                object_storage_delete(path)
                return jsonify({"error": "interview not found"}), 404
            if old_path and old_path != path and _recording_path_owned_by_user(old_path, session["user_id"]):
                object_storage_delete(old_path)
        else:
            row = get_video_interview(session["user_id"], video_id)
            old_path = row.recording_path if row else None
            if not update_video_interview(session["user_id"], video_id, recording_path=path):
                object_storage_delete(path)
                return jsonify({"error": "interview not found"}), 404
            if old_path and old_path != path and _recording_path_owned_by_user(old_path, session["user_id"]):
                object_storage_delete(old_path)
        return jsonify({"ok": True, "recording_id": safe_name})
    except PersistentStorageError:
        raise
    except Exception as exc:
        logger.exception("Recording storage failed")
        return jsonify({"error": "recording could not be stored"}), 500


@app.route("/video-interview/recording/<video_id>")
def play_video_recording(video_id):
    row = get_video_interview(session["user_id"], video_id)
    if not row or not row.recording_path: return ("Not found", 404)
    if not _recording_path_owned_by_user(row.recording_path, session["user_id"]):
        return ("Not found", 404)
    if object_storage_is_remote_uri(row.recording_path):
        content, mime = object_storage_get(row.recording_path)
        return send_file(BytesIO(content), mimetype=mime, as_attachment=False,
                         download_name=os.path.basename(row.recording_path.split(":", 1)[1]))
    allowed_root = os.path.realpath(_user_dir("recordings"))
    path = os.path.realpath(row.recording_path)
    if os.path.commonpath((allowed_root, path)) != allowed_root or not os.path.isfile(path):
        return ("Not found", 404)
    ext = os.path.splitext(path)[1].lower()
    mime = {".webm": "video/webm", ".mp4": "video/mp4", ".ogg": "audio/ogg"}.get(ext, "application/octet-stream")
    return send_file(path, mimetype=mime, as_attachment=False, conditional=True)


@app.route("/video-interview/recording/<video_id>/<turn_id>")
def play_video_answer_recording(video_id, turn_id):
    if not re.fullmatch(r"[0-9a-f-]{36}", turn_id, re.I):
        return ("Not found", 404)
    _, state = _video_state(video_id)
    path = (state or {}).get("recordings", {}).get(turn_id)
    if not path:
        return ("Not found", 404)
    if not _recording_path_owned_by_user(path, session["user_id"]):
        return ("Not found", 404)
    if object_storage_is_remote_uri(path):
        content, mime = object_storage_get(path)
        return send_file(BytesIO(content), mimetype=mime, as_attachment=False,
                         download_name=os.path.basename(path.split(":", 1)[1]))
    allowed_root = os.path.realpath(_user_dir("recordings"))
    safe_path = os.path.realpath(path)
    if os.path.commonpath((allowed_root, safe_path)) != allowed_root or not os.path.isfile(safe_path):
        return ("Not found", 404)
    ext = os.path.splitext(safe_path)[1].lower()
    mime = {".webm": "video/webm", ".mp4": "video/mp4", ".ogg": "audio/ogg"}.get(ext, "application/octet-stream")
    return send_file(safe_path, mimetype=mime, as_attachment=False, conditional=True)


@app.route("/video-interview/delete", methods=["POST"])
def delete_video_recording():
    video_id = request.form.get("video_id") or session.get("video_id", "")
    _, state = _video_state(video_id)
    paths = set((state or {}).get("recordings", {}).values())
    path = remove_video_recording(session["user_id"], video_id)
    if path:
        paths.add(path)
    if state:
        state["recordings"] = {}
        for item in state.get("history", []):
            item.pop("recording_path", None)
        update_video_interview(session["user_id"], video_id, state=state)
    for recording_path in paths:
        if _recording_path_owned_by_user(recording_path, session["user_id"]):
            object_storage_delete(recording_path)
    return jsonify({"ok": bool(paths)}), (200 if paths else 404)


@app.route("/video-interview/delete/<video_id>", methods=["POST"])
def delete_video_interview_route(video_id):
    _, state = _video_state(video_id)
    paths = set((state or {}).get("recordings", {}).values())
    path = delete_video_interview(session["user_id"], video_id)
    if path:
        paths.add(path)
    for recording_path in paths:
        if _recording_path_owned_by_user(recording_path, session["user_id"]):
            object_storage_delete(recording_path)
    if session.get("video_id") == video_id:
        session.pop("video_id", None)
        session.pop("video_db_id", None)
    return redirect(url_for("video_history"))


@app.route("/video-interview/history")
def video_history():
    history = []
    for row in list_video_interviews(session["user_id"]):
        try:
            state = json.loads(row.result_json or "{}")
        except json.JSONDecodeError:
            state = {}
        scores = [item.get("evaluation", {}).get("overall", 0) for item in state.get("history", [])]
        history.append({"id": row.id, "video_id": row.session_id, "setup": json.loads(row.setup_json),
            "created_at": row.created_at, "score": round(sum(scores)/len(scores)) if scores else None,
            "answer_count": len(state.get("history", [])),
            "recording": bool(row.recording_path or state.get("recordings"))})
    return render_template("video_history.html", history=history)


@app.route("/health")
def health():
    return jsonify({"status": "ok"})


# Global error page triggers
@app.errorhandler(500)
def server_error(error):
    logger.error(f"Internal 500 error triggered: {error}")
    return render_template("error.html", error_message="Internal Server Error. Please inspect app.log."), 500

@app.errorhandler(404)
def not_found(error):
    return render_template("error.html", error_message="Page Not Found"), 404

if __name__ == "__main__":
    # Serve localhost
    app.run(debug=True, host="127.0.0.1", port=5000)
