// Limechat → Google Sheets webhook receiver
// Deploy as: Web app | Execute as: Me | Who has access: Anyone

var SPREADSHEET_ID = '1ygomHocZA1erZeNCrQHAd6fXCSAZCCSKdjZ8-yJd0yE';
var RAW_DATA_SHEET = 'Raw Data';

function doPost(e) {
  try {
    var payload = JSON.parse(e.postData.contents);
    logRawPayload(payload);

    var event = payload.event || '';
    if (event === 'conversation_resolved') {
      writeToRawData(payload);
    }

    return ContentService.createTextOutput(JSON.stringify({ status: 'received' }))
      .setMimeType(ContentService.MimeType.JSON);

  } catch (err) {
    logError(err, e);
    return ContentService.createTextOutput(JSON.stringify({ status: 'error', message: err.toString() }))
      .setMimeType(ContentService.MimeType.JSON);
  }
}

function writeToRawData(payload) {
  var ss = SpreadsheetApp.openById(SPREADSHEET_ID);
  var sheet = ss.getSheetByName(RAW_DATA_SHEET);

  // Agent name from meta.assignee
  var agentName = (payload.meta && payload.meta.assignee && payload.meta.assignee.name)
    ? payload.meta.assignee.name
    : 'Unassigned';

  // Channel — strip "Channel::" prefix
  var channel = (payload.channel || '').replace('Channel::', '');
  if (channel === 'Api') channel = 'WhatsApp';
  if (channel === 'WebWidget') channel = 'Web';

  // Resolved timestamp (Unix seconds → Date)
  var resolvedAt = payload.timestamp ? new Date(payload.timestamp * 1000) : new Date();
  var date  = Utilities.formatDate(resolvedAt, 'Asia/Kolkata', 'yyyy-MM-dd');
  var month = getMonthLabel(resolvedAt);

  var convId = payload.id || payload.conversation_id || '';

  // FRT: time between first customer message and first agent reply (minutes)
  var frtMin = calcFRT(payload.messages);

  // Resolution time: first customer message → resolved (minutes)
  var resMin = calcResolutionTime(payload.messages, payload.timestamp);

  sheet.appendRow([date, month, agentName, channel, convId, '', '', frtMin, resMin]);
}

function calcFRT(messages) {
  if (!messages || messages.length === 0) return '';
  // message_type 0 = customer, 1 = agent
  var customerMsg = null;
  var agentMsg = null;
  for (var i = 0; i < messages.length; i++) {
    var m = messages[i];
    if (m.message_type === 0 && !customerMsg) customerMsg = m;
    if (m.message_type === 1 && !agentMsg) agentMsg = m;
    if (customerMsg && agentMsg) break;
  }
  if (!customerMsg || !agentMsg) return '';
  var diff = (agentMsg.created_at - customerMsg.created_at) / 60;
  return Math.round(diff * 100) / 100;
}

function calcResolutionTime(messages, resolvedTimestamp) {
  if (!messages || messages.length === 0 || !resolvedTimestamp) return '';
  // Find first customer message
  var firstMsg = null;
  for (var i = 0; i < messages.length; i++) {
    if (messages[i].message_type === 0) { firstMsg = messages[i]; break; }
  }
  if (!firstMsg) return '';
  var diff = (resolvedTimestamp - firstMsg.created_at) / 60;
  return Math.round(diff * 100) / 100;
}

function getMonthLabel(date) {
  var months = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
  return months[date.getMonth()] + "'" + String(date.getFullYear()).slice(2);
}

function logRawPayload(payload) {
  var ss = SpreadsheetApp.openById(SPREADSHEET_ID);
  var logSheet = ss.getSheetByName('Webhook Log');
  if (!logSheet) {
    logSheet = ss.insertSheet('Webhook Log');
    logSheet.appendRow(['Timestamp', 'Event', 'Raw Payload']);
  }
  logSheet.appendRow([new Date().toISOString(), payload.event || '', JSON.stringify(payload)]);
}

function logError(err, e) {
  var ss = SpreadsheetApp.openById(SPREADSHEET_ID);
  var logSheet = ss.getSheetByName('Webhook Log');
  if (!logSheet) {
    logSheet = ss.insertSheet('Webhook Log');
    logSheet.appendRow(['Timestamp', 'Event', 'Raw Payload']);
  }
  logSheet.appendRow([new Date().toISOString(), 'ERROR: ' + err.toString(), e ? JSON.stringify(e.postData) : '']);
}

function testSheetAccess() {
  var ss = SpreadsheetApp.openById(SPREADSHEET_ID);
  Logger.log('Connected to: ' + ss.getName());
  var sheet = ss.getSheetByName(RAW_DATA_SHEET);
  Logger.log('Raw Data sheet: ' + (sheet ? 'found' : 'NOT FOUND'));
}

// Test with the sample payload Limechat provided
function testSamplePayload() {
  var samplePayload = {
    "event": "conversation_resolved",
    "id": 316,
    "conversation_id": 316,
    "channel": "Channel::WebWidget",
    "timestamp": 1657536100,
    "meta": { "assignee": null },
    "messages": [
      { "id": 916, "message_type": 0, "created_at": 1657063941 }
    ]
  };
  writeToRawData(samplePayload);
  Logger.log('Test row written to Raw Data');
}
