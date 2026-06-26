"""
Limechat webhook receiver
- conversation_resolved         → captures agent name
- conversation_analytics_updated → captures FRT + resolution time
Joins both on conversation_id and writes to Raw Data sheet.

Run: python webhook_receiver.py
Tunnel: cloudflared tunnel --url http://localhost:5055
"""

import json
from datetime import datetime, timezone
from flask import Flask, request, jsonify
from google.oauth2 import service_account
from googleapiclient.discovery import build

app = Flask(__name__)

SPREADSHEET_ID       = '1ygomHocZA1erZeNCrQHAd6fXCSAZCCSKdjZ8-yJd0yE'
RAW_DATA_TAB         = 'Raw Data'
LOG_TAB              = 'Webhook Log'
SERVICE_ACCOUNT_FILE = r'C:\Users\Sahil Gaur\Downloads\limechat-chat-tracker-63514de1e644.json'
SCOPES               = ['https://www.googleapis.com/auth/spreadsheets']

# In-memory store: conversation_id → {agent_name, channel, date, month}
# Populated by conversation_resolved, consumed by conversation_analytics_updated
pending = {}


def get_sheets_service():
    creds = service_account.Credentials.from_service_account_file(
        SERVICE_ACCOUNT_FILE, scopes=SCOPES
    )
    return build('sheets', 'v4', credentials=creds)


def get_month_label(dt):
    months = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"]
    return f"{months[dt.month - 1]}'{str(dt.year)[2:]}"


def parse_channel(raw):
    ch = (raw or '').replace('Channel::', '')
    return {'Api': 'WhatsApp', 'WebWidget': 'Web'}.get(ch, ch)


def seconds_to_hhmm(seconds):
    if seconds is None or seconds == '':
        return ''
    try:
        s = float(seconds)
        h = int(s // 3600)
        m = int((s % 3600) // 60)
        return f"{h}:{m:02d}"
    except Exception:
        return ''


def write_row(row):
    svc = get_sheets_service()
    svc.spreadsheets().values().append(
        spreadsheetId=SPREADSHEET_ID,
        range=f"'{RAW_DATA_TAB}'!A:I",
        valueInputOption='USER_ENTERED',
        insertDataOption='INSERT_ROWS',
        body={'values': [row]}
    ).execute()


def log_to_sheet(event, payload):
    try:
        svc = get_sheets_service()
        # Ensure log tab exists
        meta = svc.spreadsheets().get(spreadsheetId=SPREADSHEET_ID).execute()
        tabs = [s['properties']['title'] for s in meta['sheets']]
        if LOG_TAB not in tabs:
            svc.spreadsheets().batchUpdate(
                spreadsheetId=SPREADSHEET_ID,
                body={'requests': [{'addSheet': {'properties': {'title': LOG_TAB}}}]}
            ).execute()
            svc.spreadsheets().values().update(
                spreadsheetId=SPREADSHEET_ID,
                range=f"'{LOG_TAB}'!A1:C1",
                valueInputOption='RAW',
                body={'values': [['Timestamp', 'Event', 'Raw Payload']]}
            ).execute()
        svc.spreadsheets().values().append(
            spreadsheetId=SPREADSHEET_ID,
            range=f"'{LOG_TAB}'!A:C",
            valueInputOption='USER_ENTERED',
            insertDataOption='INSERT_ROWS',
            body={'values': [[datetime.now(timezone.utc).isoformat(), event, json.dumps(payload)]]}
        ).execute()
    except Exception as e:
        print(f"  [log error] {e}")


def handle_resolved(payload):
    conv_id    = str(payload.get('id') or payload.get('conversation_id') or '')
    assignee   = (payload.get('meta') or {}).get('assignee') or {}
    agent_name = assignee.get('name') or 'Unassigned'
    channel    = parse_channel(payload.get('channel', ''))

    resolved_unix = payload.get('timestamp')
    resolved_dt   = datetime.fromtimestamp(resolved_unix, tz=timezone.utc) if resolved_unix else datetime.now(timezone.utc)
    date_str      = resolved_dt.strftime('%Y-%m-%d')
    month_label   = get_month_label(resolved_dt)

    pending[conv_id] = {
        'agent_name': agent_name,
        'channel':    channel,
        'date':       date_str,
        'month':      month_label,
        'conv_id':    conv_id,
    }
    print(f"  → Stored resolved: {conv_id} | {agent_name} | {channel}")


def handle_analytics(payload):
    if not payload.get('is_resolved'):
        return  # skip unresolved analytics updates

    conv_id = str(payload.get('conversation_id') or payload.get('id') or '')
    info    = pending.pop(conv_id, {})

    agent_name  = info.get('agent_name', 'Unknown')
    channel     = info.get('channel', '')
    date_str    = info.get('date', datetime.now(timezone.utc).strftime('%Y-%m-%d'))
    month_label = info.get('month', '')

    frt_sec = payload.get('first_agent_frt') or payload.get('adjusted_company_frt')
    res_sec = payload.get('overall_resolution_time') or payload.get('adjusted_company_resolution_time')

    frt_fmt = seconds_to_hhmm(frt_sec)
    res_fmt = seconds_to_hhmm(res_sec)

    row = [date_str, month_label, agent_name, channel, conv_id, '', '', frt_fmt, res_fmt]
    write_row(row)
    print(f"  → Written to sheet: {date_str} | {agent_name} | {channel} | FRT {frt_fmt} | Res {res_fmt}")


@app.route("/webhook/limechat", methods=["POST"])
def limechat_webhook():
    payload = request.get_json(silent=True) or {}
    event   = payload.get('event', '')

    now = datetime.now(timezone.utc).isoformat()
    print(f"\n[{now}] Event: {event}")

    log_to_sheet(event, payload)

    try:
        if event == 'conversation_resolved':
            handle_resolved(payload)
        elif event == 'conversation_analytics_updated':
            handle_analytics(payload)
    except Exception as e:
        print(f"  ERROR: {e}")

    return jsonify({"status": "received"}), 200


@app.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok"}), 200


if __name__ == "__main__":
    print("Limechat webhook receiver running on http://0.0.0.0:5055")
    print(f"Writing to sheet: {SPREADSHEET_ID} → '{RAW_DATA_TAB}'\n")
    app.run(host="0.0.0.0", port=5055, debug=False)
