/**
 * onFormSubmit.gs  –  Google Apps Script for Google Forms → Python webhook
 *
 * Author: Lwando Tsomi
 *
 * SETUP INSTRUCTIONS
 * ──────────────────
 * 1. Open your Google Form → three-dot menu → Script editor
 * 2. Paste this entire file into the editor (replace any existing code)
 * 3. Replace WEBHOOK_URL and SHARED_SECRET with your real values
 * 4. Click the ▶ button next to "testSetup" to verify the trigger works
 * 5. Add a trigger: Triggers (clock icon) → Add Trigger
 *      Choose function:   onFormSubmit
 *      Event source:      From form
 *      Event type:        On form submit
 * 6. Authorize the script when prompted
 *
 * The script sends a POST to your Flask server every time the form is submitted.
 * The Flask /webhook/google-forms endpoint parses and processes the payload.
 */

// ─── Configuration ────────────────────────────────────────────────────────────

var WEBHOOK_URL    = "https://your-domain.com/webhook/google-forms";  // ← replace
var SHARED_SECRET  = "replace_with_real_secret";                        // ← matches X-Apps-Script-Secret in config
var POSITION       = "Software Engineer";  // ← change per form, or use a hidden field
var SOURCE         = "Google Forms";

// ─── Main trigger ─────────────────────────────────────────────────────────────

/**
 * Triggered on every Google Form submission.
 * Converts the form response into a normalised JSON payload and POSTs it
 * to the Python webhook server.
 *
 * @param {GoogleAppsScript.Events.FormsOnFormSubmit} e
 */
function onFormSubmit(e) {
  try {
    var response  = e.response;
    var itemResponses = response.getItemResponses();

    // Build a lookup of question title → answer text
    var answers = {};
    for (var i = 0; i < itemResponses.length; i++) {
      var item   = itemResponses[i];
      var title  = item.getItem().getTitle().toLowerCase().trim();
      var answer = item.getResponse();

      // Handle multi-select (checkbox) questions → join with comma
      if (Array.isArray(answer)) {
        answer = answer.join(", ");
      }
      answers[title] = answer ? String(answer).trim() : "";
    }

    // Extract known fields (adjust titles to match your actual form questions)
    var name     = answers["full name"]     || answers["name"]          || "";
    var email    = answers["email address"] || answers["email"]         || "";
    var phone    = answers["phone number"]  || answers["phone"]         || "";
    var linkedin = answers["linkedin url"]  || answers["linkedin"]      || "";
    var cvUrl    = answers["cv / resume (google drive link)"]
                || answers["cv url"]
                || answers["resume url"]
                || "";

    // Build normalised payload matching the GoogleFormsHandler.parse() schema
    var payload = {
      candidate_id:       generateId(name, email),
      name:               name,
      email:              email,
      phone:              phone,
      linkedin:           linkedin,
      position:           POSITION,
      source:             SOURCE,
      cv_url:             cvUrl,
      cv_filename:        "cv.pdf",
      screening_answers:  buildScreeningAnswers(answers, ["full name", "name",
                            "email address", "email", "phone number", "phone",
                            "linkedin url", "linkedin",
                            "cv / resume (google drive link)", "cv url", "resume url"]),
      submitted_at:       response.getTimestamp().toISOString()
    };

    var options = {
      method:             "post",
      contentType:        "application/json",
      payload:            JSON.stringify(payload),
      headers:            { "X-Apps-Script-Secret": SHARED_SECRET },
      muteHttpExceptions: true
    };

    var result = UrlFetchApp.fetch(WEBHOOK_URL, options);
    var code   = result.getResponseCode();

    if (code >= 200 && code < 300) {
      Logger.log("Webhook delivered for " + email + " → HTTP " + code);
    } else {
      Logger.log("Webhook FAILED for " + email + " → HTTP " + code + ": " + result.getContentText());
    }

  } catch (err) {
    Logger.log("onFormSubmit error: " + err.message);
  }
}

// ─── Helpers ──────────────────────────────────────────────────────────────────

/**
 * Build a key/value map of screening question answers, excluding mapped fields.
 */
function buildScreeningAnswers(answers, excludeTitles) {
  var screening = {};
  for (var key in answers) {
    if (excludeTitles.indexOf(key) === -1) {
      screening[key] = answers[key];
    }
  }
  return screening;
}

/**
 * Generate a deterministic candidate ID from name + email.
 * Matches the Python _generate_id logic (UUID v5 is Python-side; here we use
 * a simpler hash that is still deterministic and unique enough for deduplication).
 */
function generateId(name, email) {
  var seed  = name + "|" + email + "|" + new Date().toISOString().slice(0, 10);
  return Utilities.base64EncodeWebSafe(
    Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, seed)
  ).slice(0, 22);
}

// ─── Manual test function ─────────────────────────────────────────────────────

/**
 * Run this manually from the editor to confirm connectivity.
 * Click ▶ next to "testSetup" to execute.
 */
function testSetup() {
  var payload = {
    candidate_id:      "test-001",
    name:              "Test Candidate",
    email:             "test@example.com",
    phone:             "+27 00 000 0000",
    linkedin:          "https://linkedin.com/in/test",
    position:          POSITION,
    source:            SOURCE,
    cv_url:            "",
    cv_filename:       "cv.pdf",
    screening_answers: { "test question": "yes" },
    submitted_at:      new Date().toISOString()
  };

  var options = {
    method:             "post",
    contentType:        "application/json",
    payload:            JSON.stringify(payload),
    headers:            { "X-Apps-Script-Secret": SHARED_SECRET },
    muteHttpExceptions: true
  };

  var result = UrlFetchApp.fetch(WEBHOOK_URL, options);
  Logger.log("Test response: HTTP " + result.getResponseCode() + " — " + result.getContentText());
}
