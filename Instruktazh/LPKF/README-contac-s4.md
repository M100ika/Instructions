# LPKF Contac S4 Access Briefing — Deployment Guide

This is a separate page and a separate form endpoint from the ProtoLaser U4 briefing
that also lives in this folder (`index.html` / `Code.gs`). Use **this** guide and
**`Code-contac-s4.gs`** for `contac-s4.html` — do not point both pages at the same
Google Sheet, or you won't be able to tell which machine an acknowledgement is for.

## Prerequisites

- A Google account with access to Google Sheets and Google Drive.
- The repository published on GitHub Pages (static hosting, no server required).

> **Use a personal Google account, not an `nu.edu.kz` Workspace account.**
> Workspace admins commonly restrict web apps to "Anyone within the organization"
> regardless of what you pick at deploy time. An anonymous visitor from GitHub
> Pages then gets silently redirected to a Google sign-in page instead of
> reaching `doPost` — and because the page calls `fetch(..., {mode:'no-cors'})`,
> the form still shows "Подтверждение записано ✓" even though nothing was
> written to the sheet. Deploying from a personal account avoids this. To
> verify a deployment is truly public, open its `/exec` URL in a private/
> incognito window that isn't signed into any `nu.edu.kz` account — a `403` or
> a script error page means it's reachable; a redirect to `accounts.google.com`
> means it's still restricted.

---

## Step 1 — Create the Google Sheet

1. Go to [sheets.google.com](https://sheets.google.com) and create a new spreadsheet.
2. Name it something descriptive, e.g. **Contac S4 Access Acknowledgements**.

---

## Step 2 — Add the Apps Script

1. Inside the spreadsheet, open **Extensions → Apps Script**.
2. Delete the default `myFunction()` placeholder.
3. Paste the entire contents of **`Code-contac-s4.gs`** into the editor.
4. Save the project (Ctrl + S). Give it a name, e.g. **Contac S4 Ack Logger**.

---

## Step 3 — Deploy as a Web App

1. Click **Deploy → New deployment**.
2. Click the gear icon next to *Select type* and choose **Web app**.
3. Fill in the fields:
   - **Description**: `v1` (or any label)
   - **Execute as**: `Me`
   - **Who has access**: `Anyone`
4. Click **Deploy**.
5. Authorize the script when prompted (Google will ask for permissions to access Sheets).
6. Copy the **Web app URL** — it ends with `/exec`. The "Deployment ID" is the token
   embedded in that URL; it stays the same as long as you push updates via
   **Manage deployments → Edit → New version** instead of creating a brand-new deployment.

---

## Step 4 — Wire the URL into the page

1. Open **`contac-s4.html`** in your editor.
2. Find this line near the top of the `<script>` block:

   ```js
   const WEB_APP_URL = "ВСТАВЬТЕ_СЮДА_URL_ВЕБ_ПРИЛОЖЕНИЯ";
   ```

3. Replace the placeholder string with the URL you copied.
4. Commit and push to GitHub. GitHub Pages will serve the updated file automatically.

---

## Updating the Script Later

> **Important:** do NOT create a new deployment every time you edit the script.
> A new deployment generates a new URL, which would break the existing page.

Edit `Code-contac-s4.gs` → **Deploy → Manage deployments** → pencil icon → **Version:
New version** → **Deploy**. The URL stays the same.

---

## Checking Submissions

All acknowledgements are appended to the **Acknowledgements** sheet with six columns:
server timestamp, full name, position/department, email, language (ru/en/kk), and
client timestamp (ISO 8601). The header row is created automatically on the first
submission.

---

## Source Reference

`contac-s4-v3-0-en.pdf` in this folder is LPKF's actual **user manual** (not a
process cookbook), including a full safety chapter (electrical/thermal/chemical/
mechanical hazards, PPE, safety devices, emergency actions, environmental
protection) and the operating chapter (tank sequence, profiles, typical production
process). The safety and process content in `contac-s4.html` is drawn directly from
that manual. Two things intentionally were **not** carried over to the public page:

- The password used to unlock protected settings on the touchscreen (chapter 6,
  "Setting the copper plating rate") — access to change process parameters should
  stay something ETS hands out directly, not something published on a public page.
- The exact tank-number-to-chemical mapping was cross-checked between the tank
  table (section 3.4.1) and the step-by-step process sequence (section 6.3) and they
  agree, but verify it against the physical labeling on the machine before relying
  on it — a numbering mismatch here means someone could dose the wrong tank.

No public manual link (Google Drive share, etc.) has been added to `contac-s4.html`
yet — only a local file path was provided. Add one via the `manualLine` translation
key (see how `index.html` in this folder does it for the ProtoLaser U4) once a
shareable link exists.
