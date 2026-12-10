"""
utils/google_sheets_writer.py

Authenticated write access to the live "My Garden Tale" flower ownership
spreadsheet. This is separate from google_drive_client.py on purpose:

  - google_drive_client.py  -> anonymous READ (export URL, no credentials,
                                used for the periodic /sync_flowers cache).
  - google_sheets_writer.py -> authenticated WRITE (service account, used
                                only for the specific "add me as a new
                                owner" action in /flower_update_myflowers,
                                and only after the user has explicitly
                                confirmed a review list).

SETUP (one-time, by a server admin):
  1. Go to https://console.cloud.google.com/ -> create a project (or reuse
     one) -> "APIs & Services" -> Enable "Google Sheets API".
  2. "IAM & Admin" -> "Service Accounts" -> Create service account -> no
     roles needed at the project level -> Done.
  3. Open the new service account -> "Keys" -> "Add Key" -> "Create new key"
     -> JSON. This downloads a .json file — treat it like a password.
  4. Put that file somewhere the bot can read it (NOT in git), e.g.
     data/gsheets_service_account.json, and set in your .env:
         GOOGLE_SERVICE_ACCOUNT_JSON=data/gsheets_service_account.json
         GOOGLE_SHEET_ID=14qSXhQKyxHULMuGvRRMBhmze6DxW3FiZ
     (the sheet ID is the long string in the sheet's URL between /d/ and
     /edit).
  5. Open the actual Google Sheet -> Share -> paste in the service
     account's "client_email" (it's in the JSON file, looks like
     something@your-project.iam.gserviceaccount.com) -> give it **Editor**
     access. Without this share step, writes will fail with a permission
     error even though the credentials are valid.

  pip install google-api-python-client google-auth --user

WHAT THIS DOES / DOESN'T DO:
  - It only ever ADDS a new "S<server>.<owner>" line for a flower that's
    already on the sheet under some tab. It never deletes, edits, or
    reorders any existing owner line.
  - If the flower currently has zero owners (sits in the "NO OWNER" flat
    list), it moves that single line out of the flat list and appends a
    brand-new owner block at the very end of the same tab (verified safe:
    every tab in the reference workbook ends cleanly right after its last
    owner block, no trailing notes/footers to collide with).
  - If the flower already has 1+ owners, it inserts one new owner row
    directly into that existing block, leaving every other row untouched.
  - This does real, immediate edits to the live spreadsheet. Test against a
    duplicate/copy of the sheet first if you're not fully confident.
"""
import logging
import os
from typing import Optional

from utils.flower_sheet_parser import (
    HEADER_RE, UNKNOWN_HEADER_RE, NO_OWNER_MARKER_RE, OWNER_RE, canonical_key,
)

logger = logging.getLogger("gardentales.gsheets_writer")

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


class SheetWriteError(Exception):
    pass


def _service():
    try:
        from google.oauth2.service_account import Credentials
        from googleapiclient.discovery import build
    except ImportError as e:
        raise SheetWriteError(
            "Missing packages for sheet writing. Run: "
            "pip install google-api-python-client google-auth --user"
        ) from e

    creds_path = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON")
    if not creds_path or not os.path.exists(creds_path):
        raise SheetWriteError(
            "GOOGLE_SERVICE_ACCOUNT_JSON is not set or the file doesn't exist. "
            "See the setup instructions at the top of utils/google_sheets_writer.py."
        )

    creds = Credentials.from_service_account_file(creds_path, scopes=SCOPES)
    return build("sheets", "v4", credentials=creds)


def _candidate_tab_titles(service, spreadsheet_id: str) -> list[str]:
    meta = service.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
    titles = []
    for sheet in meta["sheets"]:
        title = sheet["properties"]["title"].strip()
        upper = title.upper()
        if upper == "UNKNOWN PTS" or upper.startswith("FLOWER LIST"):
            titles.append(title)
    return titles


def _sheet_id_for_title(service, spreadsheet_id: str, title: str) -> int:
    meta = service.spreadsheets().get(spreadsheetId=spreadsheet_id).execute()
    for sheet in meta["sheets"]:
        if sheet["properties"]["title"] == title:
            return sheet["properties"]["sheetId"]
    raise SheetWriteError(f"Tab '{title}' not found.")


def _get_column_b(service, spreadsheet_id: str, title: str) -> list[str]:
    """Column B values for a tab, 0-based list aligned to row (idx 0 = row 1).
    The Sheets API drops fully-empty trailing rows from the response, so this
    list's length is NOT a reliable "last used row" on its own — see
    _last_content_index below."""
    resp = service.spreadsheets().values().get(
        spreadsheetId=spreadsheet_id,
        range=f"'{title}'!B1:B5000",
    ).execute()
    rows = resp.get("values", [])
    return [(r[0].strip() if r and r[0] else "") for r in rows]


def _last_content_index(values: list[str]) -> int:
    """0-based index of the last non-blank row. -1 if the tab is empty."""
    idx = len(values) - 1
    while idx >= 0 and not values[idx]:
        idx -= 1
    return idx


class _Location:
    __slots__ = ("mode", "row_idx", "block_end_idx")

    def __init__(self, mode: str, row_idx: int, block_end_idx: Optional[int] = None):
        self.mode = mode  # 'no_owner' | 'owner'
        self.row_idx = row_idx
        self.block_end_idx = block_end_idx


def _locate_in_flower_list_tab(values: list[str], target_key: str) -> Optional[_Location]:
    """Mirrors flower_sheet_parser._parse_flower_list_sheet's state machine,
    but over a flat list of strings, and stops once it finds the target."""
    section = None
    current_key = None  # row index of the flower currently being read (owner mode)

    i = 0
    n = len(values)
    while i < n:
        text = values[i]
        if not text:
            current_key = None
            i += 1
            continue

        m = HEADER_RE.match(text)
        if m:
            section = 'no_owner' if 'NO OWNER' in m.group(1).upper() else 'owner'
            current_key = None
            i += 1
            continue

        if section == 'no_owner':
            if canonical_key(text) == target_key:
                return _Location(mode='no_owner', row_idx=i)
            i += 1
            continue

        if section == 'owner':
            om = OWNER_RE.match(text)
            if om:
                i += 1
                continue
            # This is a flower-name row starting a new block.
            if canonical_key(text) == target_key:
                block_start = i
                j = i + 1
                while j < n and (OWNER_RE.match(values[j] or "") or not values[j]):
                    if not values[j]:
                        break
                    j += 1
                return _Location(mode='owner', row_idx=block_start, block_end_idx=j)
            current_key = text
            i += 1
            continue

        i += 1

    return None


def _locate_in_unknown_pts_tab(values: list[str], target_key: str) -> Optional[_Location]:
    """Mirrors flower_sheet_parser._parse_unknown_pts_sheet's state machine."""
    section = None
    pending_no_owner_check = False

    i = 0
    n = len(values)
    while i < n:
        text = values[i]
        if not text:
            section = None
            pending_no_owner_check = False
            i += 1
            continue

        if UNKNOWN_HEADER_RE.match(text):
            section = 'owner'
            pending_no_owner_check = True
            i += 1
            continue

        if pending_no_owner_check:
            pending_no_owner_check = False
            if NO_OWNER_MARKER_RE.match(text):
                section = 'no_owner'
                i += 1
                continue

        if section == 'no_owner':
            if canonical_key(text) == target_key:
                return _Location(mode='no_owner', row_idx=i)
            i += 1
            continue

        if section == 'owner':
            om = OWNER_RE.match(text)
            if om:
                i += 1
                continue
            if canonical_key(text) == target_key:
                block_start = i
                j = i + 1
                while j < n and values[j] and OWNER_RE.match(values[j]):
                    j += 1
                return _Location(mode='owner', row_idx=block_start, block_end_idx=j)
            i += 1
            continue

        i += 1

    return None


def add_owner_to_flower(flower_name: str, server_number: int, owner_name: str) -> tuple[bool, str]:
    """
    Finds `flower_name` on the live sheet (searching every FLOWER LIST /
    UNKNOWN PTS tab) and adds "S<server_number>.<owner_name>" as a new
    owner for it. Returns (success, message).
    """
    spreadsheet_id = os.getenv("GOOGLE_SHEET_ID")
    if not spreadsheet_id:
        return False, "GOOGLE_SHEET_ID is not set in .env."

    try:
        service = _service()
    except SheetWriteError as e:
        return False, str(e)

    target_key = canonical_key(flower_name)
    new_line = f"S{server_number}.{owner_name}"

    try:
        titles = _candidate_tab_titles(service, spreadsheet_id)
    except Exception as e:
        return False, f"Couldn't read the spreadsheet's tabs: {e}"

    for title in titles:
        try:
            values = _get_column_b(service, spreadsheet_id, title)
        except Exception as e:
            logger.warning(f"Couldn't read tab '{title}': {e}")
            continue

        is_unknown = title.strip().upper() == "UNKNOWN PTS"
        loc = (
            _locate_in_unknown_pts_tab(values, target_key)
            if is_unknown
            else _locate_in_flower_list_tab(values, target_key)
        )
        if loc is None:
            continue

        try:
            if loc.mode == 'owner':
                return _insert_owner_row(service, spreadsheet_id, title, loc.block_end_idx, new_line)
            else:
                return _promote_no_owner_flower(
                    service, spreadsheet_id, title, values, loc.row_idx,
                    flower_name, new_line, is_unknown,
                )
        except Exception as e:
            logger.error(f"Sheet write failed for '{flower_name}' in tab '{title}': {e}")
            return False, f"Found '{flower_name}' in tab '{title}' but the write failed: {e}"

    return False, f"Couldn't find '{flower_name}' in any tab on the live sheet."


def _insert_owner_row(service, spreadsheet_id, title, insert_at_idx, new_line) -> tuple[bool, str]:
    """Inserts a single new owner row inside an existing owner block."""
    sheet_id = _sheet_id_for_title(service, spreadsheet_id, title)

    service.spreadsheets().batchUpdate(
        spreadsheetId=spreadsheet_id,
        body={"requests": [{
            "insertDimension": {
                "range": {
                    "sheetId": sheet_id,
                    "dimension": "ROWS",
                    "startIndex": insert_at_idx,
                    "endIndex": insert_at_idx + 1,
                },
                "inheritFromBefore": True,
            }
        }]},
    ).execute()

    row_1based = insert_at_idx + 1
    service.spreadsheets().values().update(
        spreadsheetId=spreadsheet_id,
        range=f"'{title}'!B{row_1based}",
        valueInputOption="RAW",
        body={"values": [[new_line]]},
    ).execute()

    return True, f"Added to the existing owner list on '{title}'."


def _promote_no_owner_flower(
    service, spreadsheet_id, title, values, no_owner_row_idx,
    flower_name, new_line, is_unknown,
) -> tuple[bool, str]:
    """Removes the flat 'no owner' line and appends a brand-new owner block
    (with its own header, for the UNKNOWN PTS tab style) at the end of the
    tab — this is the flower's first-ever owner."""
    sheet_id = _sheet_id_for_title(service, spreadsheet_id, title)
    last_idx = _last_content_index(values)
    append_start = last_idx  # 0-based; see docstring math in the module header

    if is_unknown:
        block_lines = ["", "FLOWER GC PTS UNKNOWN", flower_name, new_line]
    else:
        block_lines = ["", flower_name, new_line]

    requests = [
        {
            "deleteDimension": {
                "range": {
                    "sheetId": sheet_id,
                    "dimension": "ROWS",
                    "startIndex": no_owner_row_idx,
                    "endIndex": no_owner_row_idx + 1,
                }
            }
        },
        {
            "insertDimension": {
                "range": {
                    "sheetId": sheet_id,
                    "dimension": "ROWS",
                    "startIndex": append_start,
                    "endIndex": append_start + len(block_lines),
                },
                "inheritFromBefore": False,
            }
        },
    ]
    service.spreadsheets().batchUpdate(spreadsheetId=spreadsheet_id, body={"requests": requests}).execute()

    start_row_1based = append_start + 1
    service.spreadsheets().values().update(
        spreadsheetId=spreadsheet_id,
        range=f"'{title}'!B{start_row_1based}:B{start_row_1based + len(block_lines) - 1}",
        valueInputOption="RAW",
        body={"values": [[line] for line in block_lines]},
    ).execute()

    return True, f"Moved off the no-owner list and added as the first owner on '{title}'."
