#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
#  scripts/deploy_cloud_run.sh  –  Build & deploy to Google Cloud Run
#
#  Author: Lwando Tsomi
#
#  Prerequisites
#  ─────────────
#    1. gcloud CLI installed and authenticated:   gcloud auth login
#    2. A GCP project with billing enabled
#    3. APIs enabled (run once):
#         gcloud services enable \
#           run.googleapis.com \
#           cloudbuild.googleapis.com \
#           secretmanager.googleapis.com \
#           sheets.googleapis.com \
#           calendar-json.googleapis.com
#    4. Secrets stored in Secret Manager (see notes below)
#
#  Usage
#  ─────
#    chmod +x scripts/deploy_cloud_run.sh
#    ./scripts/deploy_cloud_run.sh
#
#  To override defaults:
#    PROJECT_ID=my-project REGION=us-central1 ./scripts/deploy_cloud_run.sh
# ─────────────────────────────────────────────────────────────────────────────

set -euo pipefail

# ── Configuration (override via environment variables) ───────────────────────
PROJECT_ID="${PROJECT_ID:-$(gcloud config get-value project 2>/dev/null)}"
REGION="${REGION:-africa-south1}"          # Johannesburg
SERVICE_NAME="${SERVICE_NAME:-recruitment-automation}"
IMAGE="gcr.io/${PROJECT_ID}/${SERVICE_NAME}:$(git rev-parse --short HEAD 2>/dev/null || echo latest)"
MIN_INSTANCES="${MIN_INSTANCES:-0}"        # scale to 0 when idle (cost saving)
MAX_INSTANCES="${MAX_INSTANCES:-3}"
MEMORY="${MEMORY:-512Mi}"
CPU="${CPU:-1}"

# ─────────────────────────────────────────────────────────────────────────────

echo "🚀  Deploying ${SERVICE_NAME} to Cloud Run"
echo "    Project : ${PROJECT_ID}"
echo "    Region  : ${REGION}"
echo "    Image   : ${IMAGE}"
echo ""

# ── 1. Set active project ─────────────────────────────────────────────────────
gcloud config set project "${PROJECT_ID}"

# ── 2. Build & push image via Cloud Build ─────────────────────────────────────
echo "🔨  Building image with Cloud Build..."
gcloud builds submit --tag "${IMAGE}" .

# ── 3. Deploy to Cloud Run ────────────────────────────────────────────────────
echo "☁️   Deploying to Cloud Run..."
gcloud run deploy "${SERVICE_NAME}" \
  --image "${IMAGE}" \
  --region "${REGION}" \
  --platform managed \
  --allow-unauthenticated \
  --min-instances "${MIN_INSTANCES}" \
  --max-instances "${MAX_INSTANCES}" \
  --memory "${MEMORY}" \
  --cpu "${CPU}" \
  --timeout 120 \
  --concurrency 80 \
  --port 8080 \
  --set-env-vars "LOG_LEVEL=INFO" \
  --set-secrets "\
APP_SECRET_KEY=APP_SECRET_KEY:latest,\
APP_BASE_URL=APP_BASE_URL:latest,\
SHEETS_SPREADSHEET_ID=SHEETS_SPREADSHEET_ID:latest,\
GOOGLE_CALENDAR_ID=GOOGLE_CALENDAR_ID:latest,\
SENDGRID_API_KEY=SENDGRID_API_KEY:latest,\
EMAIL_FROM_ADDRESS=EMAIL_FROM_ADDRESS:latest,\
EMAIL_REPLY_TO=EMAIL_REPLY_TO:latest,\
TYPEFORM_BASE_URL=TYPEFORM_BASE_URL:latest,\
TYPEFORM_WEBHOOK_SECRET=TYPEFORM_WEBHOOK_SECRET:latest,\
CALENDLY_WEBHOOK_SECRET=CALENDLY_WEBHOOK_SECRET:latest,\
SLACK_WEBHOOK_URL=SLACK_WEBHOOK_URL:latest"

# ── 4. Print service URL ──────────────────────────────────────────────────────
SERVICE_URL=$(gcloud run services describe "${SERVICE_NAME}" \
  --platform managed \
  --region "${REGION}" \
  --format "value(status.url)")

echo ""
echo "✅  Deployed!  Service URL: ${SERVICE_URL}"
echo ""
echo "📋  Register these webhook URLs:"
echo "    Typeform    → ${SERVICE_URL}/webhook/typeform"
echo "    Google Forms→ ${SERVICE_URL}/webhook/google-forms"
echo "    Calendly    → ${SERVICE_URL}/webhook/calendly"
echo "    Health      → ${SERVICE_URL}/health"
echo ""
echo "⏰   Cloud Scheduler job (daily reminders):"
echo "    gcloud scheduler jobs create http recruitment-reminders \\"
echo "      --schedule='0 7 * * *' \\"
echo "      --uri='${SERVICE_URL}/internal/run-reminders' \\"
echo "      --message-body='{}' \\"
echo "      --headers='Authorization=Bearer \$(gcloud secrets versions access latest --secret=APP_SECRET_KEY)' \\"
echo "      --location=${REGION} \\"
echo "      --time-zone='Africa/Johannesburg'"

# ── 5. Create credentials secret (first-time only) ───────────────────────────
# Uncomment and run once to upload your service account key:
#
# echo "🔑  Uploading Google service account key to Secret Manager..."
# gcloud secrets create google-service-account-key --data-file=config/credentials/google_service_account.json
# gcloud run services update "${SERVICE_NAME}" \
#   --region "${REGION}" \
#   --set-secrets "/app/config/credentials/google_service_account.json=google-service-account-key:latest"
