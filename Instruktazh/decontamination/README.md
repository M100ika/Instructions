# VHP Decontamination Briefing — Deployment Guide

## Prerequisites

- A Google account with access to Google Sheets and Google Drive.
- The repository published on GitHub Pages (static hosting, no server required).

---

## Step 1 — Create the Google Sheet

1. Go to [sheets.google.com](https://sheets.google.com) and create a new spreadsheet.
2. Name it something descriptive, e.g. **VHP Acknowledgements**.

---

## Step 2 — Add the Apps Script

1. Inside the spreadsheet, open **Extensions → Apps Script**.
2. Delete the default `myFunction()` placeholder.
3. Paste the entire contents of **`Code.gs`** into the editor.
4. Save the project (Ctrl + S). Give it a name, e.g. **VHP Ack Logger**.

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
6. Copy the **Web app URL** — it ends with `/exec`.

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
