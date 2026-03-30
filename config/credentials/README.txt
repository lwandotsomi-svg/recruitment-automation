GOOGLE SERVICE ACCOUNT SETUP
────────────────────────────

Place your Google service account JSON key in this folder.

  File must be named:  google_service_account.json


HOW TO CREATE IT (step-by-step)
───────────────────────────────

  1. Open https://console.cloud.google.com
  2. Select your project (or create a new one)
  3. Go to:  IAM & Admin  →  Service Accounts
  4. Click  "Create Service Account"
     - Name: recruitment-automation
     - Click "Done" (no extra project roles needed)
  5. Click on the service account you just created
  6. Go to the  Keys  tab
  7. Click  "Add Key"  →  "Create new key"  →  choose JSON  →  click "Create"
  8. A .json file downloads — rename it to:
         google_service_account.json
  9. Move it into this folder:
         config/credentials/google_service_account.json


SHARE YOUR GOOGLE SHEET & CALENDAR
───────────────────────────────────

  10. Open the JSON file in a text editor and find the "client_email" line.
      It looks like:  recruitment-automation@your-project.iam.gserviceaccount.com

  11. Open your Google Sheet  →  click "Share"
      →  paste the client_email  →  give "Editor" access

  12. Open Google Calendar  →  Settings  →  click your calendar
      →  "Share with specific people"  →  add the client_email
      →  set permission to "Make changes to events"


SECURITY NOTE
─────────────

  This folder is listed in .gitignore and .dockerignore.
  Your key file will NEVER be committed or pushed to version control.
  Keep this file safe — anyone with it has access to your Sheet and Calendar.
