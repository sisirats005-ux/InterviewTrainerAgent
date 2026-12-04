<div align="center">

# Interview Trainer Agent

**AI-powered interview preparation: resume analysis, spoken mock interviews and placement aptitude practice in one place.**

[![Live Demo](https://img.shields.io/badge/Live%20Demo-Render-46E3B7?logo=render&logoColor=white)](https://interview-trainer-agent-gixk.onrender.com/)
![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.1-000000?logo=flask&logoColor=white)
![IBM Granite](https://img.shields.io/badge/IBM-Granite-052FAD)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

### [Try the live demo](https://interview-trainer-agent-gixk.onrender.com/)

</div>

> The demo runs on a free tier, so the first load may be slow after a period of inactivity.

## Overview

Upload a resume, choose a target role, company, experience level and difficulty, and the app builds a preparation dashboard with a readiness score, ATS score, skill gaps and a learning roadmap. You can then practise in a spoken interview room or take a timed aptitude test.

## Screenshots

| Preparation workspace | AI Interview Coach |
|:---:|:---:|
| ![Resume upload and role selection](Screenshot%202026-12-03%20185321.png) | ![Spoken mock interview room](Screenshot%202026-12-03%20185353.png) |
| **Timed aptitude test** | **Strengths and skill gaps** |
| ![Timed aptitude test](Screenshot%202026-12-03%20185411.png) | ![Core strengths, identified gaps and missing skills](Screenshot%202026-12-03%20185451.png) |

## Features

**Resume and career analysis**
- Resume parsing, ATS scoring and readiness score
- Job description matching and skill gap analysis
- Technical, behavioural and HR preparation with a learning roadmap
- Report export as PDF or JSON

**Interview practice**
- Spoken questions with answer transcription and follow-ups
- Feedback based on the transcript, never on facial expressions
- Optional video recording, only with explicit consent, which you can delete
- Mock interviews and behavioural practice with STAR evaluation

**Aptitude lab**
- Quantitative aptitude, logical reasoning, verbal ability and data interpretation
- Timed tests with company-style practice patterns and worked explanations

**Platform**
- User accounts with account-scoped data and CSRF protection
- Progress analytics and an interactive knowledge graph

## How it works

```mermaid
flowchart LR
    A[Resume and target role] --> B[Resume parser]
    B --> C[ATS, skill gap and readiness scoring]
    K[Knowledge base] --> R[FAISS and GraphRAG retrieval]
    B --> G[IBM Granite on watsonx.ai]
    R --> G
    C --> D[Preparation dashboard]
    G --> D
```

If IBM Granite is unavailable, the app uses local fallback responses.

## Tech stack

| Layer | Technology |
|---|---|
| Backend | Python, Flask, SQLAlchemy, Gunicorn |
| AI | IBM watsonx.ai (Granite) |
| Retrieval | TF-IDF, FAISS, GraphRAG (local JSON or Neo4j) |
| Database | PostgreSQL (Supabase), SQLite for local development |
| File storage | Supabase Storage (S3-compatible) |
| Deployment | Render |

## Run locally

Requires Python 3.11.

```bash
git clone https://github.com/sisirats005-ux/InterviewTrainerAgent.git
cd InterviewTrainerAgent
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env           # Windows: copy .env.example .env
python app.py
```

Open http://127.0.0.1:5000

Before starting, edit `.env`:

| Variable | Purpose |
|---|---|
| `FLASK_SECRET_KEY` | Required. Use a long random value |
| `WATSONX_APIKEY`, `WATSONX_PROJECT_ID`, `WATSONX_URL` | Enable Granite responses |
| `DATABASE_URL` | SQLite locally, PostgreSQL in production |
| `STORAGE_S3_*` | Private file storage, required in production |

## Tests

```bash
python -m unittest -v test_e2e test_persistent_storage
```

## Project structure

```text
├── app.py              # Flask routes
├── interview.py        # Question generation and answer evaluation
├── granite.py          # watsonx.ai client
├── rag.py              # FAISS retrieval
├── graph_rag.py        # Knowledge graph retrieval
├── aptitude.py         # Question bank and scoring
├── knowledge_base/     # Reference documents for retrieval
├── templates/          # HTML pages
└── static/             # CSS, JavaScript and charts
```

## Notes

- Voice features depend on browser support and microphone permission. Typed answers are also accepted.
- Scores are practice guidance and do not predict hiring outcomes.

## Author

**Sisira TS**, AI & ML Engineering student, Kerala, India
[GitHub](https://github.com/sisirats005-ux) · [LinkedIn](https://www.linkedin.com/in/sisirats/)

## License

Released under the [MIT License](LICENSE).
