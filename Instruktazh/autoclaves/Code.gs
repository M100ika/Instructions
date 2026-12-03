/**
 * Autoclave Access Briefing — Acknowledgement Log
 * Paste this file into Google Apps Script, then deploy as a Web App.
 *
 * Columns written to the sheet:
 *   A  Timestamp (server)
 *   B  Full Name
 *   C  Position / Department
 *   D  Email
 *   E  Autoclave(s) requested
 *   F  Language
 *   G  Client Timestamp
 *   H  ID Card Number (or a new column after existing custom columns)
 */

// Set SPREADSHEET_ID and SHEET_ID (the gid from the sheet URL) in
// Apps Script > Project Settings > Script Properties before deployment.
// The destination stays in project settings, outside the public source code.
var SCRIPT_VERSION = "autoclaves-explicit-sheet-v3";

var HEADERS = [
  "Метка времени (сервер)",
  "ФИО",
  "Должность / отдел",
  "Email",
  "Автоклав(ы)",
  "Язык",
  "Метка времени (клиент)",
  "Номер ID-карты",
];

// Open the deployed /exec URL to check which code version is published.
// This does not read personal data or modify the spreadsheet.
function doGet() {
  return ContentService
    .createTextOutput(JSON.stringify({ version: SCRIPT_VERSION }))
    .setMimeType(ContentService.MimeType.JSON);
}

function ensureColumns_(sheet, count) {
  var available = sheet.getMaxColumns();
  if (available < count) sheet.insertColumnsAfter(available, count - available);
}

function prepareAcknowledgements_() {
  var properties = PropertiesService.getScriptProperties();
  var spreadsheetId = String(properties.getProperty("SPREADSHEET_ID") || "").trim();
  var sheetIdText = String(properties.getProperty("SHEET_ID") || "").trim();
  if (!spreadsheetId || !/^\d+$/.test(sheetIdText)) {
    throw new Error("Укажите SPREADSHEET_ID и SHEET_ID (gid листа) в настройках проекта → Свойства скрипта.");
  }
  var ss = SpreadsheetApp.openById(spreadsheetId);
  var sheet = ss.getSheetById(Number(sheetIdText));
  if (!sheet) {
    throw new Error("Лист с указанным SHEET_ID не найден. Проверьте ссылку на лист; новый лист автоматически не создаётся.");
  }

  // Write headers if the sheet is empty.
  if (sheet.getLastRow() === 0) {
    ensureColumns_(sheet, HEADERS.length);
    sheet.appendRow(HEADERS);
    sheet.getRange(1, 1, 1, HEADERS.length)
         .setFontWeight("bold")
         .setBackground("#1a365d")
         .setFontColor("#ffffff");
    sheet.setFrozenRows(1);
  }

  // Extend existing response sheets without shifting their previous columns.
  var existingHeaders = sheet.getRange(1, 1, 1, sheet.getLastColumn()).getValues()[0];
  var cardColumn = existingHeaders.indexOf("Номер ID-карты") + 1;
  if (!cardColumn) {
    cardColumn = Math.max(HEADERS.length, sheet.getLastColumn() + 1);
    ensureColumns_(sheet, cardColumn);
    sheet.getRange(1, cardColumn)
         .setValue("Номер ID-карты")
         .setFontWeight("bold")
         .setBackground("#1a365d")
         .setFontColor("#ffffff");
  }
  return { spreadsheet: ss, sheet: sheet, cardColumn: cardColumn };
}

// Run this function manually once in the editor to create/check the ID column.
// It preserves existing answers and does not append a test submission.
function setupAcknowledgements() {
  var lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    var target = prepareAcknowledgements_();
    var cell = target.sheet.getRange(1, target.cardColumn).getA1Notation();
    var url = target.spreadsheet.getUrl() + "#gid=" + target.sheet.getSheetId();
    console.log("Версия: " + SCRIPT_VERSION);
    console.log("Таблица и лист: " + url);
    console.log("Лист: " + target.sheet.getName() + "; заголовок номера ID-карты: " + cell);
    return { version: SCRIPT_VERSION, sheetUrl: url, headerCell: cell };
  } finally {
    lock.releaseLock();
  }
}

function doPost(e) {
  var lock = LockService.getScriptLock();
  lock.waitLock(10000); // wait up to 10 s

  try {
    if (!e || !e.parameter) throw new Error("Отправьте данные через форму. Для настройки из редактора запустите setupAcknowledgements.");
    var target = prepareAcknowledgements_();
    var sheet = target.sheet;
    var cardColumn = target.cardColumn;

    var params = e.parameter;
    // Keep the value as text, including leading zeroes and long card numbers.
    var cardId = String(params.cardId || "").trim();

    sheet.appendRow([
      new Date(),                        // server timestamp
      params.fullName   || "",
      params.position   || "",
      params.email      || "",
      params.equipment  || "",
      params.lang       || "",
      params.clientTime || "",
    ]);

    sheet.getRange(sheet.getLastRow(), cardColumn)
         .setNumberFormat("@")
         .setRichTextValue(SpreadsheetApp.newRichTextValue().setText(cardId).build());

    return ContentService
      .createTextOutput(JSON.stringify({ result: "ok" }))
      .setMimeType(ContentService.MimeType.JSON);

  } catch (err) {
    console.error("Ошибка записи подтверждения: " + err.message);
    return ContentService
      .createTextOutput(JSON.stringify({ result: "error", message: err.message }))
      .setMimeType(ContentService.MimeType.JSON);

  } finally {
    lock.releaseLock();
  }
}
