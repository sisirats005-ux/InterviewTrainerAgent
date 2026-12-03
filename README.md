# Interview Trainer Agent

An AI-powered interview preparation platform that helps candidates improve their resumes, practise interviews, and prepare for aptitude assessments.

## Live Demo

**[Launch Interview Trainer Agent](https://interview-trainer-agent-gixk.onrender.com/)**

## Features

- **AI Interview Coach:** Voice-based mock interviews with spoken questions, answer transcription, follow-up questions, and feedback.
- **Career & Resume Analysis:** Resume parsing, ATS scoring, job-description matching, and skill-gap suggestions.
- **Aptitude Lab:** Practice questions and timed assessments across quantitative aptitude, logical reasoning, verbal ability, and data interpretation.
- **Interview Reports:** Review interview responses, feedback, and available recordings.
- **Secure Accounts:** User authentication and account-scoped data storage.

## Technology Stack

Python, Flask, SQLAlchemy, IBM watsonx.ai / Granite, FAISS, scikit-learn, GraphRAG, Supabase PostgreSQL, Supabase Storage, and Render.

## Run Locally

Requires Python 3.11.

```bash
git clone https://github.com/sisirats005-ux/InterviewTrainerAgent.git
cd InterviewTrainerAgent

python -m venv .venv
# Windows
.venv\\Scripts\\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

Copy `.env.example` to `.env` and configure the required values. Set a secure `FLASK_SECRET_KEY`. IBM watsonx.ai credentials enable hosted Granite-powered responses. Local development can use SQLite; production requires PostgreSQL and private object storage.

Start the application:

```bash
python app.py
```

Open http://127.0.0.1:5000 in your browser.

## Tests

```bash
python -m unittest -v test_e2e test_persistent_storage
```

## Deployment

The live application is hosted on Render, with Supabase PostgreSQL and private Supabase Storage for persistent data. The free hosting tier may sleep when inactive.

## License

MIT
