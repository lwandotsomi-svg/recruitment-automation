# Recruitment Automation System

**Author: Lwando Tsomi**

An end-to-end recruitment pipeline that automates CV screening, skill assessments, interview scheduling, and candidate communications — using Python, Google Sheets, Google Calendar, Typeform, and SendGrid.

---

## Table of Contents
1. [Architecture Overview](#architecture-overview)
2. [Project Structure](#project-structure)
3. [Quick Start](#quick-start)
   - [Step 1 – Clone and install](#step-1--clone-and-install)
   - [Step 2 – Set up Google credentials](#step-2--set-up-google-credentials)
   - [Step 3 – Create your pipeline Google Sheet](#step-3--create-your-pipeline-google-sheet)
   - [Step 4 – Configure environment variables](#step-4--configure-environment-variables)
   - [Step 5 – Run the server](#step-5--run-the-server)
   - [Step 6 – Expose to the internet](#step-6--expose-to-the-internet-for-development)
4. [Phase-by-Phase Setup](#phase-by-phase-setup)
   - [Phase 1 – Intake & CV Screening](#phase-1--intake--cv-screening)
   - [Phase 2 – Assessments](#phase-2--assessments)
   - [Phase 3 – Interview Scheduling](#phase-3--interview-scheduling)
   - [Phase 4 – Pipeline Tracking](#phase-4--pipeline-tracking)
5. [Configuration Reference](#configuration-reference)
6. [API Endpoints](#api-endpoints)
7. [Email Templates](#email-templates)
8. [Zapier Integration Guide](docs/zapier_guide.md)
9. [Deployment](#deployment)
   - [Option A – Google Cloud Run](#option-a--google-cloud-run-recommended-for-production)
   - [Option B – Docker](#option-b--local-development-with-docker)
   - [Option C – Python directly](#option-c--run-directly-with-python-simplest-for-development)
10. [Running Tests](#running-tests)
11. [Metrics to Track](#metrics-to-track)

---

## Architecture Overview

```
Typeform / Google Forms
        │
        │  POST webhook
        ▼
┌───────────────────────────────────────────┐
│           Flask Webhook Server             │
│           (src/main.py)                    │
│                                           │
│  /webhook/typeform         (new apps)     │
│  /webhook/google-forms     (new apps)     │
│  /webhook/calendly         (bookings)     │
│  /webhook/interview-confirm (custom slot) │
│  /internal/run-reminders   (daily cron)   │
└──────┬────────────┬──────────────┬────────┘
       │            │              │
       ▼            ▼              ▼
 CVParser      Scorer        SheetsManager
 (PDF/DOCX)  (keywords +    (Google Sheets
              NLP scoring)   pipeline CRM)
       │            │              │
       └────────────┴──────────────┘
                    │
          ┌─────────┴──────────┐
          │                    │
   AssessmentManager    CalendarManager
   (Typeform quiz +    (Google Calendar +
    email invite)       Calendly /custom)
          │                    │
          └─────────┬──────────┘
                    │
              EmailManager
           (SendGrid / Gmail)
                    │
           Slack notifications
```

---

## Project Structure

```
recruitment-automation/
├── src/
│   ├── main.py                   # Flask server – all webhook endpoints
│   ├── config_loader.py          # Reads config.yaml + .env
│   ├── intake/
│   │   ├── cv_parser.py          # Parse PDF / DOCX CVs
│   │   └── form_handler.py       # Typeform & Google Forms webhook parsing
│   ├── screening/
│   │   └── scorer.py             # Keyword + NLP CV scoring engine
│   ├── pipeline/
│   │   └── sheets_manager.py     # Google Sheets CRUD (pipeline CRM)
│   ├── assessment/
│   │   └── assessment_manager.py # Send & score Typeform assessments
│   ├── scheduling/
│   │   └── calendar_manager.py   # Google Calendar + Calendly integration
│   ├── communications/
│   │   └── email_manager.py      # SendGrid / Gmail email sending
│   └── utils/
│       └── helpers.py            # File download, sanitisation, logging
├── templates/emails/
│   ├── rejection.html
│   ├── assessment_invite.html
│   ├── interview_invite.html
│   ├── reminder.html
│   └── stage_update.html
├── config/
│   └── config.yaml               # Central configuration (no secrets)
├── tests/
│   ├── test_cv_parser.py
│   ├── test_scorer.py
│   └── test_pipeline.py
├── apps_script/
│   └── onFormSubmit.gs           # Google Apps Script for Forms → webhook
├── scripts/
│   └── deploy_cloud_run.sh       # One-command Cloud Run deployment
├── .env.example                  # Copy → .env and fill in secrets
├── .env                          # Local secrets (git-ignored)
├── .dockerignore
├── docker-compose.yml            # Local development stack
├── Makefile                      # Developer convenience commands
├── requirements.txt
└── pytest.ini
```

---

## Quick Start

### Prerequisites

You will need accounts on the following services (all have free tiers):

| Service | What it's used for | Sign-up link |
|---------|-------------------|--------------|
| **Google Cloud** | Sheets API, Calendar API, service account | [console.cloud.google.com](https://console.cloud.google.com/) |
| **Typeform** | Application forms + assessment quizzes | [typeform.com](https://typeform.com) |
| **SendGrid** | Sending emails (100 free/day) | [sendgrid.com](https://sendgrid.com) |

Software on your machine:
- Python 3.11 or newer
- Git
- (Optional) Docker, if you prefer running in a container

---

### Step 1 — Clone and install

```bash
git clone https://github.com/your-org/recruitment-automation.git
cd recruitment-automation

# Create a virtual environment
python -m venv .venv

# Activate it
.venv\Scripts\activate              # Windows
# source .venv/bin/activate         # macOS / Linux

# Install dependencies
pip install -r requirements.txt

# (Optional) Install the spaCy NLP model for smarter CV scoring
python -m spacy download en_core_web_sm
```

Or use the Makefile shortcuts:
```bash
make install        # install dependencies
make spacy          # download NLP model
```

---

### Step 2 — Set up Google credentials

This is the most important step. The system needs a Google **Service Account** to read/write Google Sheets and Google Calendar on your behalf.

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project (or select an existing one)
3. **Enable these APIs** — search for each in the APIs & Services Library:
   - Google Sheets API
   - Google Calendar API
   - Gmail API *(only if you plan to send emails via Gmail instead of SendGrid)*
4. **Create a Service Account:**
   - Go to **IAM & Admin → Service Accounts**
   - Click **Create Service Account**
   - Name it something like `recruitment-automation`
   - Click **Done** (no extra roles needed at the project level)
5. **Download the JSON key:**
   - Click on the service account you just created
   - Go to the **Keys** tab → **Add Key → Create new key → JSON**
   - Save the downloaded file as:
     ```
     config/credentials/google_service_account.json
     ```
6. **Share your Google Sheet** with the service account:
   - Open the JSON file and find the `"client_email"` value (looks like `recruitment-automation@your-project.iam.gserviceaccount.com`)
   - Open your Google Sheet → click **Share** → paste that email → give **Editor** access
7. **Share your Google Calendar** with the same email:
   - Google Calendar → Settings → click your calendar → **Share with specific people** → add the service account email → set permission to **Make changes to events**

> **Important:** The `config/credentials/` folder is git-ignored. Your key file will never be committed.

---

### Step 3 — Create your pipeline Google Sheet

1. Create a new Google Sheet in Google Drive
2. Copy the **spreadsheet ID** from the URL:
   ```
   https://docs.google.com/spreadsheets/d/  THIS_PART_IS_THE_ID  /edit
   ```
3. You'll paste this ID into your `.env` file in the next step
4. The system will automatically create the header row the first time it runs

---

### Step 4 — Configure environment variables

```bash
copy .env.example .env          # Windows
# cp .env.example .env          # macOS / Linux
```

Open `.env` in any text editor and fill in each value. Here's what each one means:

```bash
# ── REQUIRED ──────────────────────────────────────────────────

# A random secret string used for internal authentication.
# Generate one by running:  python -c "import secrets; print(secrets.token_hex(32))"
APP_SECRET_KEY=paste_your_generated_secret_here

# The public URL where this app will be accessible.
# For local dev with ngrok: https://abc123.ngrok.io
# For Cloud Run: https://recruitment-automation-xxxxx.run.app
APP_BASE_URL=https://your-domain.com

# The spreadsheet ID you copied in Step 3
SHEETS_SPREADSHEET_ID=your_google_sheet_id_here

# Your Google Calendar ID (use "primary" for your main calendar,
# or find the ID in Google Calendar → Settings → calendar → Calendar ID)
GOOGLE_CALENDAR_ID=primary

# SendGrid API key (get it from: sendgrid.com → Settings → API Keys → Create)
SENDGRID_API_KEY=SG.xxxxxxxxxxxx

# The "From" address shown in emails (must be a verified sender in SendGrid)
EMAIL_FROM_ADDRESS=talent@yourcompany.com
EMAIL_REPLY_TO=talent@yourcompany.com

# ── TYPEFORM ──────────────────────────────────────────────────

# Your Typeform workspace base URL (find in your Typeform dashboard URL)
TYPEFORM_BASE_URL=https://yourworkspace.typeform.com/to

# Typeform personal access token (Account → Personal tokens → Generate)
TYPEFORM_API_KEY=tfp_xxxxxxxxxxxx

# Webhook signing secret (Form → Connect → Webhooks → copy secret)
TYPEFORM_WEBHOOK_SECRET=your_typeform_signing_secret

# Assessment form IDs — one per role (from the form URL: typeform.com/to/THIS_ID)
ASSESSMENT_FORM_SE=abc123
ASSESSMENT_FORM_DA=def456
ASSESSMENT_FORM_PM=ghi789

# ── OPTIONAL ──────────────────────────────────────────────────

# Calendly (only needed if you set scheduling.use_calendly: true in config.yaml)
CALENDLY_API_KEY=
CALENDLY_EVENT_URL=
CALENDLY_WEBHOOK_SECRET=

# Slack notifications (paste an incoming webhook URL to enable)
SLACK_WEBHOOK_URL=
```

---

### Step 5 — Run the server

```bash
python -m src.main
# Server starts on http://0.0.0.0:8080
# Health check: open http://localhost:8080/health in your browser
```

---

### Step 6 — Expose to the internet (for development)

Typeform and Calendly need a public URL to send webhooks to. Use [ngrok](https://ngrok.com) during development:

```bash
ngrok http 8080
```

Copy the `https://` URL that ngrok gives you, then:
1. Update `APP_BASE_URL` in your `.env` with the ngrok URL
2. Register these webhook URLs in Typeform / Calendly:
   - `https://YOUR_NGROK_URL/webhook/typeform`
   - `https://YOUR_NGROK_URL/webhook/calendly` *(if using Calendly)*

---

## Phase-by-Phase Setup

### Phase 1 – Intake & CV Screening

#### a) Create your Typeform application form
Fields to include:
| Field | Type |
|---|---|
| Full Name | Short text |
| Email Address | Email |
| Phone Number | Phone |
| LinkedIn URL | Website |
| Upload your CV | File upload |
| How did you hear about us? | Multiple choice |

> **Tip:** Use Typeform **hidden fields** `position` and `source` — set them in the survey URL so you know which role and channel each applicant came from.

#### b) Configure a webhook in Typeform
1. Typeform dashboard → **Connect** → **Webhooks**
2. URL: `https://your-domain.com/webhook/typeform`
3. Enable **Verify Signature** and copy the secret to `.env` as `TYPEFORM_WEBHOOK_SECRET`.

#### c) Configure keyword profiles in `config.yaml`
Edit the `roles:` block to match your open positions:
```yaml
roles:
  software_engineer:
    must_have:
      - "Python"
      - "software development"
    nice_to_have:
      - "Docker"
      - "AWS"
    min_experience_years: 3
    assessment_form_id: "abc123"
```
Adjust `screening.pass_threshold` (default 60) and `rejection_threshold` (default 30).

---

### Phase 2 – Assessments

#### a) Create assessment forms in Typeform (Quiz mode)
1. New form → **Quiz** type
2. Add your technical / situational questions
3. Enable **Quiz scoring** for each question
4. Add **hidden fields**: `candidate_id`, `email`, `position`
5. Copy the form ID to `config.yaml` under the relevant role's `assessment_form_id`

#### b) Set up the result webhook
1. Typeform → same form → **Connect** → **Webhooks**
2. URL: `https://your-domain.com/webhook/typeform`
   (The server auto-detects assessment vs. application payloads)

Adjust `assessment.pass_threshold` in `config.yaml` (default 65%).

---

### Phase 3 – Interview Scheduling

#### Option A – Calendly (easiest)
1. Set up a Calendly event type with your available hours
2. In `.env`: set `CALENDLY_EVENT_URL` and `CALENDLY_API_KEY`
3. In `config.yaml`: set `scheduling.use_calendly: true`
4. In Calendly → **Integrations** → **Webhooks** → add `https://your-domain.com/webhook/calendly`

#### Option B – Custom slots (built-in)
1. Leave `scheduling.use_calendly: false`
2. Configure `calendar.working_hours` and `calendar.working_days` in `config.yaml`
3. The system queries Google Calendar freebusy, emails the candidate a list of slots
4. Candidate clicks a "Select" link → hits `POST /webhook/interview-confirm`
5. System creates the Google Meet event and sends confirmation

#### Set up 24-hour reminders
Deploy a daily Cloud Scheduler job to call:
```
POST https://your-domain.com/internal/run-reminders
Authorization: Bearer <APP_SECRET_KEY>
```

---

### Phase 4 – Pipeline Tracking

The Google Sheet is automatically maintained as the CRM. Columns:

| Column | Purpose |
|---|---|
| Candidate ID | Unique identifier |
| Name, Email, Phone, LinkedIn | Contact info |
| Position, Source | Role and channel |
| Applied Date | Timestamp |
| Screening Score | 0-100 |
| Screening Status | Pass / Manual Review / Reject |
| Assessment Score | % |
| Assessment Status | Sent / Pass / Fail |
| Interview Date, Interviewer | Scheduled details |
| Overall Stage | Applied → Screening → Assessment → Interview → Offer → Hired / Rejected |
| Notes | Auto-populated keyword match details |
| Last Updated | Auto-timestamp |

#### Reporting dashboards
Connect Google Sheets to **Looker Studio** (free):
1. Looker Studio → Create → Data Source → Google Sheets
2. Build charts for: time-to-hire, stage conversion rates, source effectiveness

---

## Configuration Reference

All settings live in `config/config.yaml`. Secrets are injected at runtime from `.env` via `${VAR}` placeholders.

Key settings:

| Path | Default | Description |
|---|---|---|
| `screening.pass_threshold` | 60 | Min score to auto-advance to assessment |
| `screening.rejection_threshold` | 30 | Below this → immediate rejection |
| `screening.use_spacy` | true | Use spaCy lemmatisation (more accurate) |
| `assessment.pass_threshold` | 65 | Min % to advance to interview |
| `assessment.deadline_days` | 3 | Days candidate has to complete assessment |
| `calendar.interview_duration_minutes` | 60 | Length of interview slot |
| `calendar.buffer_minutes` | 15 | Gap between interviews |
| `calendar.timezone` | Africa/Johannesburg | Timezone for slot display |
| `scheduling.use_calendly` | false | Use Calendly instead of custom slots |
| `email.provider` | sendgrid | `sendgrid` or `gmail` |

---

## API Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Service health check |
| `POST` | `/webhook/typeform` | New Typeform submission (application or assessment) |
| `POST` | `/webhook/google-forms` | New Google Forms submission |
| `POST` | `/webhook/calendly` | Calendly booking confirmation |
| `POST` | `/webhook/interview-confirm` | Candidate selects a custom time slot |
| `POST` | `/internal/run-reminders` | Trigger daily 24h reminder emails (protected) |

---

## Email Templates

All are Jinja2 HTML templates in `templates/emails/`:

| Template | Trigger |
|---|---|
| `rejection.html` | Score < rejection threshold OR assessment failed |
| `assessment_invite.html` | Screening passed – send assessment link |
| `interview_invite.html` | Interview event created |
| `reminder.html` | 24h before interview |
| `stage_update.html` | Generic stage change + scheduling slot picker |

Customise the branding, logo URL, and contact details directly in each HTML file.

---

## Deployment

### Option A — Google Cloud Run (recommended for production)

Cloud Run is a fully managed platform that scales to zero when idle (so you only pay when it's processing webhooks). The included deploy script handles everything.

#### First-time GCP setup

Run these once to enable the required APIs:
```bash
gcloud auth login
gcloud config set project YOUR_PROJECT_ID

gcloud services enable \
  run.googleapis.com \
  cloudbuild.googleapis.com \
  secretmanager.googleapis.com \
  sheets.googleapis.com \
  calendar-json.googleapis.com
```

#### Store your secrets in Secret Manager

Each `.env` variable must be stored as a secret in GCP Secret Manager. Run these commands (replace the placeholder values with your real ones):

```bash
# Required secrets
echo -n "your_actual_secret_key"              | gcloud secrets create APP_SECRET_KEY --data-file=-
echo -n "https://your-cloud-run-url.run.app"  | gcloud secrets create APP_BASE_URL --data-file=-
echo -n "your_sheet_id"                       | gcloud secrets create SHEETS_SPREADSHEET_ID --data-file=-
echo -n "primary"                             | gcloud secrets create GOOGLE_CALENDAR_ID --data-file=-
echo -n "SG.your_real_key"                    | gcloud secrets create SENDGRID_API_KEY --data-file=-
echo -n "talent@yourcompany.com"              | gcloud secrets create EMAIL_FROM_ADDRESS --data-file=-
echo -n "talent@yourcompany.com"              | gcloud secrets create EMAIL_REPLY_TO --data-file=-
echo -n "https://yourworkspace.typeform.com/to" | gcloud secrets create TYPEFORM_BASE_URL --data-file=-
echo -n "your_typeform_webhook_secret"        | gcloud secrets create TYPEFORM_WEBHOOK_SECRET --data-file=-

# Optional secrets (create empty ones if not using these services)
echo -n ""                                    | gcloud secrets create CALENDLY_WEBHOOK_SECRET --data-file=-
echo -n ""                                    | gcloud secrets create SLACK_WEBHOOK_URL --data-file=-
```

#### Upload the Google service account key

```bash
gcloud secrets create google-service-account-key \
  --data-file=config/credentials/google_service_account.json
```

#### Deploy

```bash
# One command — builds the Docker image, pushes it, and deploys to Cloud Run
PROJECT_ID=your-gcp-project ./scripts/deploy_cloud_run.sh

# Or use the Makefile shortcut
make deploy
```

After deploying, the script prints your live URL and the webhook endpoints to register:
```
✅  Deployed!  Service URL: https://recruitment-automation-xxxxx-xx.a.run.app

📋  Register these webhook URLs:
    Typeform     → https://...run.app/webhook/typeform
    Google Forms → https://...run.app/webhook/google-forms
    Calendly     → https://...run.app/webhook/calendly
    Health       → https://...run.app/health
```

> **Don't forget** to update the `APP_BASE_URL` secret with the actual Cloud Run URL after your first deploy:
> ```bash
> echo -n "https://recruitment-automation-xxxxx-xx.a.run.app" | \
>   gcloud secrets versions add APP_BASE_URL --data-file=-
> ```

#### Set up daily interview reminders

Create a Cloud Scheduler job to send 24-hour reminder emails every morning:
```bash
gcloud scheduler jobs create http daily-reminders \
  --schedule "0 8 * * *" \
  --uri "https://YOUR_CLOUD_RUN_URL/internal/run-reminders" \
  --message-body "{}" \
  --headers "Authorization=Bearer $(gcloud secrets versions access latest --secret=APP_SECRET_KEY),Content-Type=application/json" \
  --location africa-south1 \
  --time-zone "Africa/Johannesburg"
```

---

### Option B — Local development with Docker

If you just want to run the project locally without deploying:

```bash
# Start the server (builds the image automatically)
docker compose up --build

# The server is now running at http://localhost:8080

# Run the test suite inside the container
docker compose run --rm app pytest

# Stop everything
docker compose down
```

---

### Option C — Run directly with Python (simplest for development)

```bash
# Make sure your .env file is configured (see Step 4 above)
python -m src.main
# Server runs at http://localhost:8080
```

---

## Running Tests

```bash
# From the project root
pytest

# With coverage
pip install pytest-cov
pytest --cov=src --cov-report=term-missing
```

---

## Metrics to Track

| Metric | How to measure |
|---|---|
| **Time-to-hire** | `Applied Date` → `Interview Date` in Sheets |
| **Screening throughput** | Count rows processed per day |
| **Stage conversion rates** | Percentage advancing at each stage |
| **Candidate response time** | `Assessment Sent Date` → submission timestamp |
| **Recruiter time saved** | Log manual vs. automated actions |

Target improvements after automation:
- 30–50% reduction in time-to-hire
- 80%+ reduction in manual CV screening time
- Same-day responses to all candidates at every stage

---

## Extensions

- **Advanced screening** – integrate a more sophisticated scoring model to summarise and rate CVs beyond keyword matching
- **Video interviews** – trigger a Willo / HireVue invite after screening instead of (or before) the written assessment
- **Offer management** – automate DocuSign / PandaDoc offer letters after the interview stage
- **Teams integration** – replace Slack webhook with a Microsoft Teams incoming webhook URL
