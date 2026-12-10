"""
Pulls the live flower workbook from Google Drive/Sheets.

No OAuth, no app registration, no login required at all -- Google never
locked down anonymous access the way Microsoft did for OneDrive, as long
as the file's sharing is set to "Anyone with the link" (Viewer is enough).

There are two possible cases for how the file is stored, and we don't
control which one the sheet owner has, so we try both automatically:

  1. It's a genuine native Google Sheet (File > Save as Google Sheets, or
     it was created directly in Sheets). Anonymous export URL:
       https://docs.google.com/spreadsheets/d/{id}/export?format=xlsx

  2. It's a raw .xlsx file just sitting in Drive (uploaded but never
     converted -- URLs for this case often contain "rtpof=true&sd=true").
     Anonymous download URL:
       https://drive.google.com/uc?export=download&id={id}

We try (1) first since it's the more common "hosted on Google" case, and
fall back to (2) if that doesn't return a real spreadsheet.
"""
import re
import logging

import aiohttp

logger = logging.getLogger("curby.gdrive")

FILE_ID_RE = re.compile(r'/d/([a-zA-Z0-9_-]+)')

XLSX_CONTENT_TYPES = (
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-excel",
    "application/octet-stream",  # Drive sometimes serves raw files under this
)


class GoogleDriveError(Exception):
    pass


def extract_file_id(url_or_id: str) -> str:
    """Pulls the Drive/Sheets file ID out of any share-link format, or passes through a bare ID."""
    m = FILE_ID_RE.search(url_or_id)
    if m:
        return m.group(1)
    if re.fullmatch(r'[a-zA-Z0-9_-]{20,}', url_or_id.strip()):
        return url_or_id.strip()
    raise GoogleDriveError(f"Couldn't find a file ID in: {url_or_id}")


async def _try_download(session: aiohttp.ClientSession, url: str) -> bytes | None:
    async with session.get(url, allow_redirects=True) as resp:
        content_type = resp.headers.get("Content-Type", "")
        body = await resp.read()

        if resp.status != 200:
            return None

        # Google's "can't scan this file for viruses, download anyway?" interstitial
        # for larger files comes back as an HTML page, not the real file.
        if "text/html" in content_type:
            confirm_match = re.search(rb'confirm=([0-9A-Za-z_-]+)', body)
            if confirm_match:
                confirm_token = confirm_match.group(1).decode()
                retry_url = f"{url}&confirm={confirm_token}"
                async with session.get(retry_url, allow_redirects=True) as retry_resp:
                    if retry_resp.status == 200:
                        retry_body = await retry_resp.read()
                        if "text/html" not in retry_resp.headers.get("Content-Type", ""):
                            return retry_body
            return None

        return body


async def download_workbook_bytes(share_url_or_id: str) -> bytes:
    """Downloads the current live .xlsx bytes, no auth required."""
    file_id = extract_file_id(share_url_or_id)

    sheets_export_url = f"https://docs.google.com/spreadsheets/d/{file_id}/export?format=xlsx"
    drive_download_url = f"https://drive.google.com/uc?export=download&id={file_id}"

    async with aiohttp.ClientSession() as session:
        result = await _try_download(session, sheets_export_url)
        if result:
            return result

        logger.info("Native Sheets export didn't work, falling back to raw Drive file download.")
        result = await _try_download(session, drive_download_url)
        if result:
            return result

    raise GoogleDriveError(
        "Couldn't download the file anonymously. Double-check the sheet's sharing "
        "is set to 'Anyone with the link' -> Viewer (not 'Restricted')."
    )
