# Visit Insights (Django + Ollama)

Medical Advisors log their doctor visits (typed notes, Word/PDF documents or voice
recordings) and an AI agent turns the notes into a structured, evidence-checked
visit summary report. Everything runs on your own server: Django, one database,
a local Ollama model for the reports and offline Whisper for speech-to-text.

## Data model

All data lives in one database (SQLite by default, PostgreSQL recommended for production).

| Model | What it holds |
|---|---|
| `Doctor` | Name, specialty, hospital/clinic. Added from the app (no edit/delete there). |
| `Visit` | A visit by one Medical Advisor (`advisor` = user) on a date. |
| `VisitDoctor` | The doctors of a visit: one or several; position 0 is the main doctor. |
| `VisitNote` | The advisor's notes. **Permanent**: the model refuses changes and deletion. |
| `NoteAttachment` | Original document or recording a note was created from, linked to its note. |
| `VisitReport` | AI summary reports, versioned; linked to their visit. |

## Roles

* **Medical Advisor**: a user in the **"Medical Advisors"** group (Admin → Users → Groups).
  Logs visits, adds notes and doctors, generates reports; sees only their own visits.
* **Manager**: a staff user, or a user with the `visit_reports.view_all_visits` permission.
  Sees every visit and report (read-only) and can add doctors.

## Screens

| Page | URL |
|---|---|
| Sign in | `/login/` |
| My visits / All visits (search by any doctor) | `/` |
| Log a visit: one or several doctors, typed / document / voice notes | `/visits/new/` |
| Visit: notes, add a note, generate report | `/visits/<id>/` |
| Summary report (print / save as PDF) | `/reports/<id>/` |
| Doctors, Add doctor | `/doctors/`, `/doctors/new/` |
| Administration | `/admin/` |

## How a report is made

1. `visit_reports/source.py` reads the visit, its doctors and notes.
2. `agent/llm.py` asks Ollama for JSON matching `agent/schema.py` (temperature 0). Every
   statement must carry a verbatim quote from the notes.
3. `agent/grounding.py` checks each quote against the notes and drops anything that can't be
   found or contains numbers not in the notes. Missing sections are listed as "not provided".
4. The result is saved as a new `VisitReport` version.

## Quick start

```bash
python -m venv .venv && .venv\Scripts\activate      # Windows
pip install -r requirements.txt
ollama pull llama3.2
python manage.py migrate
python manage.py download_speech_model   # one-time ~460 MB download for voice notes
python manage.py createsuperuser
python manage.py seed_demo_data          # optional: demo users, doctors and visits (never deletes data)
python manage.py runserver               # http://localhost:8000
```

Demo logins created by `seed_demo_data`: `sara.adel`, `omar.khaled` (advisors), `manager`;
password `Demo@2026` (only for accounts it creates).

CLI: `python manage.py generate_visit_report <visit_id> --print` · Tests: `python -m pytest`

## Configuration

See `.env.example`. Most important:

| Variable | Default | Notes |
|---|---|---|
| `APP_DATABASE_URL` | SQLite `app.sqlite3` | Use PostgreSQL in production |
| `OLLAMA_HOST` | `http://localhost:11434` | A GPU server makes reports take seconds instead of minutes |
| `OLLAMA_MODEL` | `llama3.2` | A 7–8B model (e.g. `qwen2.5:7b`) writes better reports |
| `OLLAMA_TIMEOUT` | `900` | Seconds to wait for one report |
| `WHISPER_MODEL` | `small` | `medium` is better for Arabic, slower |
| `REPORT_LANGUAGE` | `English` | Evidence quotes stay in the original language |

Changing the prompt or report sections? Bump `PROMPT_VERSION` in `agent/prompts.py`.
