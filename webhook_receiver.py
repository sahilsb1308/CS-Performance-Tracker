"""
Limechat webhook receiver
Writes daily per-agent stats to Raw Data tab (same structure as Agent performance sheet).
Each day gets one row per agent; metrics update as conversations are resolved.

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
SERVICE_ACCOUNT_FILE = r'C:\Users\Sahil Gaur\Downloads\limechat-chat-tracker-63514de1e644.json'
SCOPES               = ['https://www.googleapis.com/auth/spreadsheets']

# Agent name (lowercase) → 0-based column index in sheet (A=0)
# Must match names as they appear in Limechat meta.assignee.name
AGENT_COLUMNS = {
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
}

# Column offsets within each agent block
COL_COUNT      = 0
COL_SCORE5     = 1
COL_OVERALL    = 2
# COL_ACTIVE   = 3  (manual — not from webhook)
COL_FRT        = 4
COL_RESOLUTION = 5

# In-memory: conv_id → {agent_name, frt_sec, res_sec} from analytics event
pending = {}


def get_sheets_service():
    creds = service_account.Credentials.from_service_account_file(
        SERVICE_ACCOUNT_FILE, scopes=SCOPES
    )
    return build('sheets', 'v4', credentials=creds)


def col_index_to_letter(idx):
    letter = ''
    while True:
        letter = chr(65 + idx % 26) + letter
        idx = idx // 26 - 1
        if idx < 0:
            break
    return letter


def find_or_create_date_row(service, date_str):
    """Find the row number for date_str in col A (1-indexed). Creates it if missing."""
    result = service.spreadsheets().values().get(
        spreadsheetId=SPREADSHEET_ID,
        range=f"'{RAW_DATA_TAB}'!A:A"
    ).execute()
    rows = result.get('values', [])

    for i, row in enumerate(rows):
        if row and row[0] == date_str:
            return i + 1  # 1-indexed

    # Not found — append new row with date in col A
    new_row_num = len(rows) + 1
    service.spreadsheets().values().update(
        spreadsheetId=SPREADSHEET_ID,
        range=f"'{RAW_DATA_TAB}'!A{new_row_num}",
        valueInputOption='RAW',
        body={'values': [[date_str]]}
    ).execute()
    return new_row_num


def seconds_to_hhmm(seconds):
    if not seconds:
        return None
    try:
        s = float(seconds)
        h = int(s // 3600)
        m = int((s % 3600) // 60)
        return f"{h}:{m:02d}"
    except Exception:
        return None


def running_avg_hhmm(old_hhmm, old_count, new_seconds):
    """Compute new running average given old H:MM string, old count, and new value in seconds."""
    try:
        new_val = float(new_seconds)
        if old_hhmm and old_count > 0:
            parts = str(old_hhmm).split(':')
            old_sec = int(parts[0]) * 3600 + int(parts[1]) * 60
            avg_sec = (old_sec * old_count + new_val) / (old_count + 1)
        else:
            avg_sec = new_val
        h = int(avg_sec // 3600)
        m = int((avg_sec % 3600) // 60)
        return f"{h}:{m:02d}"
    except Exception:
        return seconds_to_hhmm(new_seconds)


def update_agent_metrics(service, row_num, agent_col_start, frt_sec, res_sec):
    """Read current values for agent, update count + running averages, write back."""
    count_col  = col_index_to_letter(agent_col_start + COL_COUNT)
    frt_col    = col_index_to_letter(agent_col_start + COL_FRT)
    res_col    = col_index_to_letter(agent_col_start + COL_RESOLUTION)

    # Read current values
    read_range = f"'{RAW_DATA_TAB}'!{count_col}{row_num}:{res_col}{row_num}"
    result = service.spreadsheets().values().get(
        spreadsheetId=SPREADSHEET_ID,
        range=read_range
    ).execute()
    current = (result.get('values') or [[]])[0]

    def get(idx):
        return current[idx] if idx < len(current) else None

    old_count  = int(get(COL_COUNT) or 0)
    old_frt    = get(COL_FRT)
    old_res    = get(COL_RESOLUTION)

    new_count  = old_count + 1
    new_frt    = running_avg_hhmm(old_frt, old_count, frt_sec) if frt_sec else old_frt
    new_res    = running_avg_hhmm(old_res, old_count, res_sec) if res_sec else old_res

    # Build update row (6 cols: Count, Score5, Overall, ActiveHrs, FRT, Resolution)
    row_vals = [get(0), get(1), get(2), get(3), get(4), get(5)]
    row_vals[COL_COUNT]      = new_count
    row_vals[COL_FRT]        = new_frt or ''
    row_vals[COL_RESOLUTION] = new_res or ''

    write_range = f"'{RAW_DATA_TAB}'!{count_col}{row_num}:{col_index_to_letter(agent_col_start + 5)}{row_num}"
    service.spreadsheets().values().update(
        spreadsheetId=SPREADSHEET_ID,
        range=write_range,
        valueInputOption='USER_ENTERED',
        body={'values': [row_vals]}
    ).execute()

    print(f"  → Updated row {row_num}: count={new_count} FRT={new_frt} Res={new_res}")


def resolve_agent_column(agent_name):
    key = agent_name.strip().lower()
    if key in AGENT_COLUMNS:
        return AGENT_COLUMNS[key]
    # Partial match fallback
    for k, v in AGENT_COLUMNS.items():
        if k in key or key in k:
            return v
    return None


def handle_resolved(payload):
    assignee   = (payload.get('meta') or {}).get('assignee') or {}
    agent_name = assignee.get('name') or ''
    conv_id    = str(payload.get('id') or '')
    pending[conv_id] = {'agent_name': agent_name}
    print(f"  → Stored resolved conv {conv_id}: {agent_name}")


def handle_analytics(payload):
    if not payload.get('is_resolved'):
        return

    conv_id  = str(payload.get('conversation_id') or payload.get('id') or '')
    info     = pending.pop(conv_id, {})
    agent_name = info.get('agent_name', '')

    if not agent_name:
        print(f"  → No agent name for conv {conv_id}, skipping")
        return

    agent_col = resolve_agent_column(agent_name)
    if agent_col is None:
        print(f"  → Unknown agent: '{agent_name}', skipping")
        return

    frt_sec = payload.get('first_agent_frt') or payload.get('adjusted_company_frt')
    res_sec = payload.get('overall_resolution_time') or payload.get('adjusted_company_resolution_time')

    resolved_ts = payload.get('timestamp') or payload.get('updated_at')
    if isinstance(resolved_ts, (int, float)):
        resolved_dt = datetime.fromtimestamp(resolved_ts, tz=timezone.utc)
    else:
        resolved_dt = datetime.now(timezone.utc)
    date_str = resolved_dt.astimezone(timezone.utc).strftime('%Y-%m-%d')

    svc = get_sheets_service()
    row_num = find_or_create_date_row(svc, date_str)
    update_agent_metrics(svc, row_num, agent_col, frt_sec, res_sec)
    print(f"  → {date_str} | {agent_name} | col {col_index_to_letter(agent_col)}")


@app.route("/webhook/limechat", methods=["POST"])
def limechat_webhook():
    payload = request.get_json(silent=True) or {}
    event   = payload.get('event', '')
    now     = datetime.now(timezone.utc).isoformat()
    print(f"\n[{now}] Event: {event}")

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
    print(f"Sheet: {SPREADSHEET_ID} → '{RAW_DATA_TAB}'\n")
    app.run(host="0.0.0.0", port=5055, debug=False)
