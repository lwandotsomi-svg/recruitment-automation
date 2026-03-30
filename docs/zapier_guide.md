# Zapier Integration Guide

**Author: Lwando Tsomi**

Use this guide if you want to prototype without running the Python server,
or if you want to complement the Python system with additional no-code automations.

---

## When to Use Zapier vs. Python

| Task | Zapier | Python (this repo) |
|---|---|---|
| Simple form → sheet row | ✅ Easy | ✅ Supported |
| CV keyword scoring | ⚠️ Very limited | ✅ Full control |
| High volume (100+ CVs/day) | ⚠️ Rate limits apply | ✅ Scales cheaply on Cloud Run |
| Custom email templates | ⚠️ Basic | ✅ Full HTML templates |
| Calendar free/busy check | ✅ Via Zapier Google Cal | ✅ Direct API |
| Slack notifications | ✅ Native | ✅ Webhook |
| Data privacy (on-prem) | ❌ Data goes to Zapier | ✅ Your own infra |

**Recommendation:** Use Zapier to prototype quickly; migrate to the Python server for production.

---

## Zapier Flow 1 – New Application → Google Sheets Row

**Trigger:** New Typeform Entry  
**Actions:**
1. **Google Drive** → Find File (by name from Typeform CV upload answer)
2. **Formatter by Zapier** → Text → Count occurrences of keyword (e.g. "Python")
   - Repeat for each keyword (or use a Code by Zapier step with a JS snippet)
3. **Google Sheets** → Create Spreadsheet Row

```
Typeform fields to map to Sheet columns:
  Name         → Candidate Name
  Email        → Email
  Position     → Position  (hidden field)
  Source       → Source    (hidden field)
  CV File URL  → CV URL
  Score (manual calc) → Screening Score
  "Applied"    → Overall Stage
  NOW()        → Applied Date
```

---

## Zapier Flow 2 – Screening Pass → Send Assessment

**Trigger:** Updated Spreadsheet Row in Google Sheets  
  - Filter: "Screening Status" contains "Pass"

**Actions:**
1. **Email by Zapier** (or **Gmail**) → Send email  
   - To: `{{Email}}`  
   - Subject: `Next Step: Assessment for {{Position}}`  
   - Body: Paste the HTML from `templates/emails/assessment_invite.html`  
     Replace `{{ assessment_link }}` with your Typeform quiz URL.

> **Better option:** Use the Python server's `/webhook/typeform` endpoint instead.
> Zapier sends the webhook there and the Python code handles everything.

---

## Zapier Flow 3 – Assessment Pass → Calendly Link

**Trigger:** Updated Spreadsheet Row in Google Sheets  
  - Filter: "Assessment Status" = "Pass"

**Actions:**
1. **Google Sheets** → Update Row → set "Overall Stage" = "Interview Scheduling"
2. **Email by Zapier** → send email with Calendly link
   - Body example:
     ```
     Hi {{Name}}, congratulations on passing the assessment!
     Please book your interview slot here: https://calendly.com/yourname/interview?name={{Name}}&email={{Email}}
     ```

---

## Zapier Flow 4 – Calendly Booking → Update Sheet + Notify

**Trigger:** New Calendly Invitee  
**Actions:**
1. **Google Sheets** → Lookup Spreadsheet Row (match Email)
2. **Google Sheets** → Update Row  
   - Interview Date: `{{Scheduled Start Time}}`  
   - Interview Status: Scheduled  
   - Overall Stage: Interview  
3. **Google Calendar** → Create Event (if Calendly doesn't auto-create in team cal)
4. **Slack** → Send Channel Message  
   - `Interview booked: {{Name}} for {{Position}} on {{Scheduled Start Time}}`

---

## Zapier Flow 5 – Interview Reminder (24h before)

**Trigger:** Schedule by Zapier → Every Day at 08:00  
**Actions:**
1. **Google Sheets** → Lookup Rows where Interview Date = tomorrow's date  
   (Use Formatter to calculate tomorrow's date)
2. **Email by Zapier** → For each row, send reminder  
   - Body: plain text or paste HTML from `templates/emails/reminder.html`

> For multi-row iteration, use **Zapier's Looping** add-on (paid) or route to the Python
> `/internal/run-reminders` endpoint instead.

---

## Useful Zapier Tips

- **Formatter → Utilities → Line Itemizer**: split a list of keywords from a config field
- **Code by Zapier (JavaScript)**: count keyword occurrences in CV text if you use a text-parsing step
- **Paths by Zapier**: branch on score threshold to either send assessment email or rejection email
- **Zapier Webhooks → Catch Hook**: point your Typeform webhook here to log raw data before processing

---

## Sample Code Step for Keyword Counting (Zapier JS)

Paste this into a **Code by Zapier** action (JavaScript):

```javascript
const cvText = (inputData.cv_text || "").toLowerCase();
const keywords = ["python", "docker", "aws", "ci/cd", "rest api"];
let score = 0;
const found = [];

for (const kw of keywords) {
  if (cvText.includes(kw)) {
    score += 20;
    found.push(kw);
  }
}

return { score, found: found.join(", "), decision: score >= 60 ? "pass" : "reject" };
```

Replace `keywords` with your role-specific list and adjust the per-keyword weight.
