"""Deterministic local integration tests (no external IBM, Neo4j, or R2 credentials)."""
import io
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import app, _generate_video_questions
import graph_rag
import rag
from analytics import get_dashboard_data
from aptitude import QUESTION_BANK, TOPICS
from rag import retrieve_context
from storage import list_aptitude_attempts, list_video_interviews


class InterviewTrainerEndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)
        cls.one = app.test_client()
        cls.two = app.test_client()
        cls.user_one = cls._register(cls.one, "owner.one@example.test")
        cls.user_two = cls._register(cls.two, "owner.two@example.test")

    @staticmethod
    def _token(client):
        with client.session_transaction() as session:
            return session["csrf_token"]

    @classmethod
    def _register(cls, client, email):
        response = client.get("/register")
        token = re.search(rb'name="csrf_token" value="([^"]+)"', response.data).group(1).decode()
        response = client.post("/register", data={
            "csrf_token": token, "email": email, "password": "correct-horse-battery-12"
        })
        if response.status_code != 302:
            raise AssertionError(f"registration failed: {response.status_code}")
        with client.session_transaction() as session:
            return session["user_id"]

    def test_csrf_and_login(self):
        anon = app.test_client()
        self.assertEqual(anon.get("/analytics").status_code, 302)
        register = anon.get("/register")
        self.assertEqual(register.status_code, 200)
        self.assertEqual(anon.post("/register", data={
            "email": "csrf.fail@example.test", "password": "correct-horse-battery-12"
        }).status_code, 400)
        client = app.test_client()
        page = client.get("/login")
        token = re.search(rb'name="csrf_token" value="([^"]+)"', page.data).group(1).decode()
        self.assertEqual(client.post("/login", data={"email": "owner.one@example.test", "password": "correct-horse-battery-12"}).status_code, 400)
        self.assertEqual(client.post("/login", data={"csrf_token": token, "email": "owner.one@example.test", "password": "correct-horse-battery-12"}).status_code, 302)
        self.assertEqual(client.get("/analytics").status_code, 200)

    def test_aptitude_persistence_and_account_scope(self):
        token = self._token(self.one)
        self.assertEqual(self.one.post("/aptitude", data={"category": "All", "difficulty": "All", "company": "Practice simulation", "count": "4", "duration": "10", "negative_marking": "0.25"}).status_code, 400)
        start = self.one.post("/aptitude", data={"csrf_token": token, "category": "All", "difficulty": "All", "company": "Practice simulation", "count": "4", "duration": "10", "negative_marking": "0.25"})
        self.assertEqual(start.status_code, 302)
        test_page = self.one.get("/aptitude/test")
        self.assertEqual(test_page.status_code, 200)
        self.assertIn(b"Submit", test_page.data)
        submit = self.one.post("/aptitude/test", data={"csrf_token": token})
        self.assertEqual(submit.status_code, 302)
        result = self.one.get("/aptitude/results")
        self.assertEqual(result.status_code, 200)
        self.assertIn(b"Correct answer:", result.data)
        mine = list_aptitude_attempts(self.user_one)
        theirs = list_aptitude_attempts(self.user_two)
        self.assertEqual(len(mine), 1)
        self.assertEqual(len(theirs), 0)
        self.assertEqual(mine[0]["score"], 0)
        self.assertEqual(get_dashboard_data(self.user_two).get("total_sessions", 0), 0)

    def test_video_report_storage_recording_and_isolation(self):
        token = self._token(self.one)
        denied = self.one.post("/video-interview", data={"action": "setup", "role": "Backend Engineer"})
        self.assertEqual(denied.status_code, 400)
        with patch("app._generate_video_questions", return_value=["Question"] * 5):
            setup = self.one.post("/video-interview", data={"csrf_token": token, "action": "setup", "role": "Backend Engineer", "company": "Practice", "experience": "Mid-Level", "interview_type": "Technical", "difficulty": "Medium", "duration": "15"})
        self.assertEqual(setup.status_code, 302)
        question_page = self.one.get("/video-interview/question")
        self.assertEqual(question_page.status_code, 200)
        self.assertIn(b"Submit answer", question_page.data)
        with self.one.session_transaction() as session:
            video_id = session["video_id"]
        video_dir = Path(app.config["UPLOAD_FOLDER"]) / "users" / self.user_one / "recordings"
        upload = self.one.post("/video-interview/recording", data={
            "csrf_token": token, "consent": "yes",
            "recording": (io.BytesIO(b"\x1a\x45\xdf\xa3" + b"unit-test-video"), "practice.webm", "video/webm")
        }, content_type="multipart/form-data")
        self.assertEqual(upload.status_code, 200, upload.get_data(as_text=True))
        self.assertTrue(video_dir.exists())
        playback = self.one.get(f"/video-interview/recording/{video_id}")
        self.assertEqual(playback.status_code, 200)
        playback.close()
        local_evaluation = {
            "overall": 70, "relevance": 70, "technical_correctness": 70,
            "communication_clarity": 70, "structure": 70, "examples": 70,
            "strengths": [], "improvements": [], "suggested_answer": "Add detail.",
            "evaluation_mode": "local fallback", "confidence_note": "Local test."
        }
        with patch("app._evaluate_video_answer", return_value=local_evaluation):
            for idx in range(5):
                response = self.one.post("/video-interview/answer", data={
                    "csrf_token": token,
                    "transcript": f"Situation: I built a database API, tested performance and improved the result by {idx + 1} percent."
                })
                self.assertEqual(response.status_code, 302)
        report = self.one.get(f"/video-interview/report?video_id={video_id}")
        self.assertEqual(report.status_code, 200)
        self.assertIn(b"Question 5", report.data)
        self.assertIn(b"local fallback", report.data)
        history = self.one.get("/video-interview/history")
        self.assertEqual(history.status_code, 200)
        self.assertIn(video_id.encode(), history.data)
        self.assertEqual(len(list_video_interviews(self.user_one)), 1)
        self.assertEqual(len(list_video_interviews(self.user_two)), 0)
        self.assertEqual(self.two.get(f"/video-interview/report?video_id={video_id}").status_code, 302)
        self.assertEqual(self.two.get(f"/video-interview/recording/{video_id}").status_code, 404)
        deleted = self.one.post("/video-interview/delete", data={"csrf_token": token, "video_id": video_id})
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.one.get(f"/video-interview/recording/{video_id}").status_code, 404)
        removed = self.one.post(f"/video-interview/delete/{video_id}", data={"csrf_token": token})
        self.assertEqual(removed.status_code, 302)
        self.assertEqual(len(list_video_interviews(self.user_one)), 0)

    def test_video_voice_turn_follow_up_recording_and_report(self):
        token = self._token(self.one)
        questions = ["How did you design the service?", "How did you test its reliability?"]
        with patch("app._generate_video_questions", return_value=questions):
            setup = self.one.post("/video-interview", data={
                "csrf_token": token, "action": "setup", "role": "Backend Engineer",
                "company": "Practice", "experience": "Mid-Level", "interview_type": "Technical",
                "difficulty": "Medium", "duration": "15"
            })
        self.assertEqual(setup.status_code, 302)
        page = self.one.get("/video-interview/question")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"speechSynthesis", page.data)
        self.assertIn(b"SpeechRecognition", page.data)
        self.assertIn(b"Pause", page.data)
        with self.one.session_transaction() as browser_session:
            video_id = browser_session["video_id"]

        evaluation = {
            "overall": 82, "relevance": 85, "technical_correctness": 80,
            "communication_clarity": 82, "structure": 78, "examples": 80,
            "strengths": ["Clear technical explanation."],
            "improvements": ["Add a measurable result."],
            "suggested_answer": "Describe the design and its impact.",
            "evaluation_mode": "IBM Granite",
            "confidence_note": "Transcript-based evaluation only."
        }
        transitions = [
            {"interviewer_response": "Thanks for describing the architecture.", "follow_up": True,
             "follow_up_question": "What trade-off did that design introduce?"},
            {"interviewer_response": "That helps clarify your decision.", "follow_up": False,
             "follow_up_question": ""},
            {"interviewer_response": "Thank you. That concludes the interview.", "follow_up": False,
             "follow_up_question": ""}
        ]
        turn_id = "09a3a60c-8a4c-4d6b-9eef-b81731ab43ce"
        upload = self.one.post("/video-interview/recording", data={
            "csrf_token": token, "consent": "yes", "turn_id": turn_id,
            "recording": (io.BytesIO(b"\x1a\x45\xdf\xa3" + b"answer-video"), "answer.webm", "video/webm")
        }, content_type="multipart/form-data")
        self.assertEqual(upload.status_code, 200, upload.get_data(as_text=True))
        with patch("app._evaluate_video_answer", return_value=evaluation), \
             patch("app._interviewer_response", side_effect=transitions):
            first = self.one.post("/video-interview/turn", headers={"X-CSRF-Token": token},
                                 json={"transcript": "I designed a queue-based service to isolate workloads.", "turn_id": turn_id})
            self.assertEqual(first.status_code, 200, first.get_data(as_text=True))
            first_result = first.get_json()
            self.assertTrue(first_result["follow_up"])
            self.assertEqual(first_result["next_question"], transitions[0]["follow_up_question"])
            second = self.one.post("/video-interview/turn", headers={"X-CSRF-Token": token},
                                  json={"transcript": "The trade-off was added latency, which I measured in tests.", "turn_id": "2748e73c-ecb7-4fa2-a7f1-bc8f09e2f851"})
            self.assertEqual(second.status_code, 200)
            self.assertEqual(second.get_json()["next_question"], questions[1])
            final = self.one.post("/video-interview/turn", headers={"X-CSRF-Token": token},
                                 json={"transcript": "I load-tested failures and verified recovery.", "turn_id": "c1b2dcbb-40fc-47d3-bab0-459ff97eb290"})
            self.assertEqual(final.status_code, 200)
            self.assertTrue(final.get_json()["completed"])

        playback = self.one.get(f"/video-interview/recording/{video_id}/{turn_id}")
        self.assertEqual(playback.status_code, 200)
        playback.close()
        report = self.one.get(final.get_json()["report_url"])
        self.assertEqual(report.status_code, 200)
        self.assertIn(b"Answer quality", report.data)
        self.assertIn(b"Technical accuracy", report.data)
        self.assertIn(b"What trade-off did that design introduce?", report.data)
        self.assertIn(b"Video for this answer", report.data)

    def test_primary_navigation_and_combined_career_analysis(self):
        token = self._token(self.one)
        career_page = self.one.get("/career-analysis")
        self.assertEqual(career_page.status_code, 200)
        for removed_label in (b"Knowledge Graph", b"Learning Plan", b"Analytics", b"Video Interview", b"Interview Simulator"):
            self.assertNotIn(removed_label, career_page.data)
        self.assertIn(b"Career & Resume Analysis", career_page.data)
        self.assertEqual(self.one.get("/ats").status_code, 302)
        self.assertEqual(self.one.get("/jd_match").status_code, 302)

        sample_resume = Path(app.root_path) / "sample_resume.pdf"
        with patch.dict(os.environ, {"WATSONX_APIKEY": "", "WATSONX_PROJECT_ID": ""}):
            with sample_resume.open("rb") as resume:
                response = self.one.post("/career-analysis", data={
                    "csrf_token": token, "job_role": "Software Engineer",
                    "experience_level": "Entry Level / Fresher",
                    "jd_text": "We need Python, SQL, RESTful APIs, teamwork, and clear communication.",
                    "resume": (resume, "candidate.pdf", "application/pdf"),
                }, content_type="multipart/form-data")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Analysis results", response.data)
        self.assertIn(b"ATS score", response.data)
        self.assertIn(b"Job description match", response.data)
        self.assertIn(b"Skill gaps", response.data)

        with patch("app._generate_video_questions", return_value=["Tell me about your background."] * 9):
            room = self.one.get("/video-interview", follow_redirects=True)
        self.assertEqual(room.status_code, 200)
        self.assertIn(b"AI Interviewer", room.data)
        self.assertIn(b"AI Interview Coach", room.data)
        self.assertEqual(room.data.count(b"startButton.addEventListener"), 1)
        self.assertIn(b"Connect camera & start interview", room.data)
        with self.one.session_transaction() as browser_session:
            room_video_id = browser_session["video_id"]
        cleanup = self.one.post(f"/video-interview/delete/{room_video_id}", data={
            "csrf_token": token,
        })
        self.assertEqual(cleanup.status_code, 302)

    def test_video_questions_personalize_all_interview_areas(self):
        setup = {
            "role": "Backend Engineer", "experience": "Junior (1-2 years)",
            "company": "Practice", "interview_type": "Mixed",
        }
        candidate = {
            "skills": ["Python", "Flask", "PostgreSQL"],
            "education": ["BSc Computer Science"],
            "experience": ["Backend internship at a small team"],
            "projects": ["Order service built with Flask"],
            "raw_text": "private resume context",
        }
        with patch.dict(os.environ, {"WATSONX_APIKEY": "", "WATSONX_PROJECT_ID": ""}):
            questions = _generate_video_questions(setup, candidate)
        self.assertEqual(len(questions), 9)
        self.assertIn("Backend Engineer", questions[0])
        self.assertNotIn("a Junior (1-2 years)-level", questions[0])
        self.assertIn("BSc Computer Science", questions[1])
        self.assertIn("internship", questions[2])
        self.assertIn("Python", questions[4])
        self.assertIn("Order service", questions[5])
        self.assertIn("STAR", questions[6])
        self.assertTrue(any("Imagine" in question for question in questions))

    def test_aptitude_bank_and_local_rag(self):
        self.assertGreaterEqual(len(QUESTION_BANK), 100)
        for category, topics in TOPICS.items():
            self.assertEqual({q["topic"] for q in QUESTION_BANK if q["category"] == category}, set(topics))
        docs = retrieve_context("ACID properties in database transactions", k=2)
        self.assertTrue(docs)
        self.assertTrue(any("sql.txt" in d.metadata.get("source", "") for d in docs))

    def test_graph_extraction_freshness_and_local_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "knowledge"
            source.mkdir()
            (source / "sample.txt").write_text("Python uses PostgreSQL. A Backend Developer requires SQL.", encoding="utf-8")
            graph_path = Path(tmp) / "graph.json"
            old_kb, old_graph = graph_rag.KNOWLEDGE_BASE_DIR, graph_rag.GRAPH_PATH
            graph_rag.KNOWLEDGE_BASE_DIR, graph_rag.GRAPH_PATH = str(source), graph_path
            try:
                graph = graph_rag.build_knowledge_graph(force=True)
                self.assertIn("Python", graph["nodes"])
                self.assertIn("PostgreSQL", graph["nodes"])
                self.assertTrue(any(e["relation"] == "uses" and e["source_file"] == "sample.txt" for e in graph["edges"]))
                self.assertTrue(graph_path.exists())
                (source / "sample.txt").write_text("Java uses Redis.", encoding="utf-8")
                refreshed = graph_rag.build_knowledge_graph()
                self.assertIn("Redis", refreshed["nodes"])
                self.assertNotEqual(refreshed["source_fingerprints"], graph["source_fingerprints"])
                self.assertEqual(refreshed["backend"], "local")
            finally:
                graph_rag.KNOWLEDGE_BASE_DIR, graph_rag.GRAPH_PATH = old_kb, old_graph

    def test_empty_knowledge_base_clears_stale_vector_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            knowledge = Path(tmp) / "knowledge"
            vector_dir = Path(tmp) / "vectors"
            knowledge.mkdir()
            (knowledge / "only.txt").write_text("Unique regression token quasar retrieval.", encoding="utf-8")
            old_kb, old_vector_dir = rag.KNOWLEDGE_BASE_DIR, rag.VECTOR_DB_DIR
            old_state = rag._index, rag._docs, rag._vectorizer
            rag.KNOWLEDGE_BASE_DIR, rag.VECTOR_DB_DIR = str(knowledge), str(vector_dir)
            rag.INDEX_PATH = str(vector_dir / "index.faiss")
            rag.DOCS_PATH = str(vector_dir / "docs.pkl")
            rag.VECTORIZER_PATH = str(vector_dir / "vectorizer.pkl")
            rag.MANIFEST_PATH = str(vector_dir / "rag_manifest.json")
            try:
                self.assertTrue(rag.retrieve_context("quasar retrieval", k=1))
                (knowledge / "only.txt").unlink()
                self.assertEqual(rag.retrieve_context("quasar retrieval", k=1), [])
                self.assertFalse(Path(rag.INDEX_PATH).exists())
            finally:
                rag.KNOWLEDGE_BASE_DIR, rag.VECTOR_DB_DIR = old_kb, old_vector_dir
                rag.INDEX_PATH = str(Path(old_vector_dir) / "index.faiss")
                rag.DOCS_PATH = str(Path(old_vector_dir) / "docs.pkl")
                rag.VECTORIZER_PATH = str(Path(old_vector_dir) / "vectorizer.pkl")
                rag.MANIFEST_PATH = str(Path(old_vector_dir) / "rag_manifest.json")
                rag._index, rag._docs, rag._vectorizer = old_state


if __name__ == "__main__":
    unittest.main(verbosity=2)
