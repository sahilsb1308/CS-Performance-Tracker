// Limechat → Google Sheets (Agent performance Raw Data tab)
// Deploy: Web app | Execute as: Me | Who has access: Anyone
// Paste the /exec URL into Limechat webhook settings

var SPREADSHEET_ID = '1ygomHocZA1erZeNCrQHAd6fXCSAZCCSKdjZ8-yJd0yE';
var RAW_DATA_TAB   = 'Raw Data';

// Agent name (lowercase) → 0-based column index (A=0)
var AGENT_COLUMNS = {
  'neetu bhadoria': 1,
  'riya saini':     7,
  'tanya':          13,
  'purnima':        19,
  'abheet jamwal':  27,
  'ayush':          33,
  'himanshi':       41,
  'fiza':           49,
  'neha nihalia':   57,
  'neha':           57,
};

// Offsets within each agent block
var COL_COUNT = 0;
var COL_FRT   = 4;
var COL_RES   = 5;

// Temporary cross-event store: convId → agentName
// (conversation_resolved fires before conversation_analytics_updated)
var cache = CacheService.getScriptCache();

function doPost(e) {
  try {
    var payload = JSON.parse(e.postData.contents);
    var event   = payload.event || '';

    logEvent(event, payload);

    if (event === 'conversation_resolved') {
      storeAgentName(payload);
    } else if (event === 'conversation_analytics_updated') {
      handleAnalytics(payload);
    }

    return ContentService.createTextOutput(JSON.stringify({ status: 'received' }))
      .setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    logError(err);
    return ContentService.createTextOutput(JSON.stringify({ status: 'error', message: err.toString() }))
      .setMimeType(ContentService.MimeType.JSON);
  }
}

function storeAgentName(payload) {
  var convId    = String(payload.id || payload.conversation_id || '');
  var assignee  = (payload.meta || {}).assignee || {};
  var agentName = assignee.name || '';
  if (convId && agentName) {
    cache.put('conv_' + convId, agentName, 3600); // store for 1 hour
  }
}

function handleAnalytics(payload) {
  if (!payload.is_resolved) return;

  var convId    = String(payload.conversation_id || payload.id || '');
  var agentName = cache.get('conv_' + convId) || '';

  if (!agentName) return;

  var agentCol = resolveAgentCol(agentName);
  if (agentCol === null) {
    logError('Unknown agent: ' + agentName);
    return;
  }

  // Date in IST
  var resolvedTs = payload.timestamp || payload.updated_at;
  var date = resolvedTs
    ? Utilities.formatDate(new Date(resolvedTs * 1000), 'Asia/Kolkata', 'yyyy-MM-dd')
    : Utilities.formatDate(new Date(), 'Asia/Kolkata', 'yyyy-MM-dd');

  var frtSec = payload.first_agent_frt || payload.adjusted_company_frt || null;
  var resSec = payload.overall_resolution_time || payload.adjusted_company_resolution_time || null;

  var ss    = SpreadsheetApp.openById(SPREADSHEET_ID);
  var sheet = ss.getSheetByName(RAW_DATA_TAB);
  var rowNum = findOrCreateDateRow(sheet, date);

  updateAgentCell(sheet, rowNum, agentCol, frtSec, resSec);
}

function resolveAgentCol(name) {
  var key = name.trim().toLowerCase();
  if (AGENT_COLUMNS[key] !== undefined) return AGENT_COLUMNS[key];
  for (var k in AGENT_COLUMNS) {
    if (key.indexOf(k) !== -1 || k.indexOf(key) !== -1) return AGENT_COLUMNS[k];
  }
  return null;
}

function findOrCreateDateRow(sheet, dateStr) {
  var colA = sheet.getRange('A:A').getValues();
  for (var i = 0; i < colA.length; i++) {
    if (colA[i][0] === dateStr) return i + 1; // 1-indexed
  }
  // Not found — write new date in next empty row
  var nextRow = colA.filter(function(r) { return r[0] !== ''; }).length + 1;
  sheet.getRange(nextRow, 1).setValue(dateStr);
  return nextRow;
}

function updateAgentCell(sheet, rowNum, agentColIdx, frtSec, resSec) {
  // Read current 6 cols for this agent
  var startCol = agentColIdx + 1; // Sheets API is 1-indexed
  var range    = sheet.getRange(rowNum, startCol, 1, 6);
  var vals     = range.getValues()[0];

  var oldCount = parseInt(vals[COL_COUNT]) || 0;
  var newCount = oldCount + 1;

  vals[COL_COUNT] = newCount;
  if (frtSec) vals[COL_FRT] = runningAvgHHMM(vals[COL_FRT], oldCount, frtSec);
  if (resSec) vals[COL_RES] = runningAvgHHMM(vals[COL_RES], oldCount, resSec);

  range.setValues([vals]);
}

function runningAvgHHMM(oldVal, oldCount, newSeconds) {
  try {
    var newSec = parseFloat(newSeconds);
    var oldSec = 0;
    if (oldVal && oldCount > 0) {
      var parts = String(oldVal).split(':');
      oldSec = parseInt(parts[0]) * 3600 + parseInt(parts[1] || 0) * 60;
    }
    var avgSec = oldCount > 0 ? (oldSec * oldCount + newSec) / (oldCount + 1) : newSec;
    var h = Math.floor(avgSec / 3600);
    var m = Math.floor((avgSec % 3600) / 60);
    return h + ':' + (m < 10 ? '0' : '') + m;
  } catch(e) {
    return oldVal || '';
  }
}

function logEvent(event, payload) {
  try {
    var ss   = SpreadsheetApp.openById(SPREADSHEET_ID);
    var log  = ss.getSheetByName('Webhook Log') || ss.insertSheet('Webhook Log');
    if (log.getLastRow() === 0) log.appendRow(['Timestamp', 'Event', 'Payload']);
    log.appendRow([new Date().toISOString(), event, JSON.stringify(payload)]);
  } catch(e) {}
}

function logError(err) {
  try {
    var ss  = SpreadsheetApp.openById(SPREADSHEET_ID);
    var log = ss.getSheetByName('Webhook Log') || ss.insertSheet('Webhook Log');
    log.appendRow([new Date().toISOString(), 'ERROR', err.toString()]);
  } catch(e) {}
}

function testSheetAccess() {
  var ss    = SpreadsheetApp.openById(SPREADSHEET_ID);
  var sheet = ss.getSheetByName(RAW_DATA_TAB);
  Logger.log('Sheet: ' + ss.getName());
  Logger.log('Raw Data tab: ' + (sheet ? 'found' : 'NOT FOUND'));
}
