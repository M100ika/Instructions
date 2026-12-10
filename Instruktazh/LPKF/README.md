# LPKF ProtoLaser U4 Access Briefing — Deployment Guide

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
2. Name it something descriptive, e.g. **LPKF Access Acknowledgements**.

---

## Step 2 — Add the Apps Script

1. Inside the spreadsheet, open **Extensions → Apps Script**.
2. Delete the default `myFunction()` placeholder.
3. Paste the entire contents of **`Code.gs`** into the editor.
4. Save the project (Ctrl + S). Give it a name, e.g. **LPKF Ack Logger**.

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

1. Open **`index.html`** in your editor.
2. Find this line near the top of the `<script>` block:

   ```js
   const WEB_APP_URL = "ВСТАВЬТЕ_СЮДА_URL_ВЕБ_ПРИЛОЖЕНИЯ";
   ```

3. Replace the placeholder string with the URL you copied:

   ```js
   const WEB_APP_URL = "https://script.google.com/macros/s/AKfycb.../exec";
   ```

4. Commit and push to GitHub. GitHub Pages will serve the updated file automatically.

---

## Updating the Script Later

> **Important:** do NOT create a new deployment every time you edit `Code.gs`.
> A new deployment generates a new URL, which would break the existing `index.html`.

To update the script without changing the URL:

1. Edit `Code.gs` in the Apps Script editor.
2. Click **Deploy → Manage deployments**.
3. Click the pencil (Edit) icon next to your active deployment.
4. In the **Version** dropdown, select **New version**.
5. Click **Deploy**. The URL stays the same.

---

## Checking Submissions

All acknowledgements are appended to the **Acknowledgements** sheet with six columns:

| Column | Content |
|--------|---------|
| A | Server timestamp |
| B | Full name |
| C | Position / Department |
| D | Email |
| E | Language used (ru / en / kk) |
| F | Client timestamp (ISO 8601) |

The header row is created automatically on the first submission.

---

## Source Reference

`how-to-guides-protolaser-u4-s4-r4-v4-0-en.pdf` in this folder is LPKF's **process
how-to guide** (step-by-step PCB production workflows in CircuitPro PL: double-sided
boards, multi-layer boards, blind/buried vias, polyimide stencils, flex-rigid PCBs,
Gerber/Excellon import). It explicitly defers safety instructions to "the applicable
user manual of your system" — a separate document not included here. The hazard
class, interlock behavior, and extraction requirements described in `index.html` are
based on the standard design of enclosed LPKF ProtoLaser systems; verify them against
the machine's type plate and dedicated safety manual, and adjust the page if they
differ.
