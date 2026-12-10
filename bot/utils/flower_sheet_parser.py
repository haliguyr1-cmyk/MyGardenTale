"""
Parser for the "My Garden Tale" flower ownership workbook.

The workbook has one tab per point tier (e.g. "FLOWER LIST 28|30",
"FLOWER LIST 25", "FLOWER LIST 23", "FLOWER LIST 21", "FLOWER LIST 14")
plus an "UNKNOWN PTS" tab. We don't actually rely on the tab name for the
point value -- every section inside every tab is marked with a header row
like:

    FLOWER NO OWNER [30 GC PTS]
    FLOWER + OWNER [30 GC PTS]

so the parser reads the point value straight out of the header. This makes
it resilient to tabs being renamed, reordered, or split later.

Layout rules (reverse-engineered from the live sheet):
  - A header row switches the current "section" (no_owner / owner) and the
    current point value.
  - In a NO OWNER section: every non-blank row until the next header/blank
    gap is a flower name with no owner anywhere.
  - In a OWNER section: a flower name row is followed by 1+ owner rows in
    the form "S<server_number>.<owner name>" (case-insensitive S), then a
    blank row ends that flower's block.
  - The "UNKNOWN PTS" tab uses the header text "FLOWER GC PTS UNKNOWN"
    instead of a bracketed point value, and marks its no-owner block with
    a bare "NO OWNER" line right under the header instead of the header
    itself changing. Point value is stored as None for these.
"""
import re
from dataclasses import dataclass, field
from typing import Optional
from openpyxl import load_workbook

HEADER_RE = re.compile(r'^FLOWER\s+(NO OWNER|\+\s*OWNER)\s*\[\s*(\d+)\s*GC\s*PTS\s*\]$', re.IGNORECASE)
UNKNOWN_HEADER_RE = re.compile(r'^FLOWER\s+GC\s+PTS\s+UNKNOWN$', re.IGNORECASE)
NO_OWNER_MARKER_RE = re.compile(r'^NO\s+OWNER$', re.IGNORECASE)
OWNER_RE = re.compile(r'^[Ss](\d+)\.\s*(.+)$')


def tokenize(name: str) -> list[str]:
    """Break a name into lowercase word tokens, ignoring punctuation entirely
    (commas, hyphens, apostrophes-as-separators, etc). Shared by the parser,
    the collection cog's matching, and the sheet writer so they all agree on
    what counts as "the same flower name"."""
    name = name.replace(",", " ").replace("-", " ").replace("_", " ")
    return re.findall(r"[a-z0-9]+", name.lower())


def canonical_key(name: str) -> str:
    """
    Order-independent match key: same set of words = same flower, no matter
    what order they're printed in or where the comma (if any) goes —
    'Peach Moon', 'Moon, Peach', and 'Moon Peach' all produce the same key.
    """
    return " ".join(sorted(tokenize(name)))


@dataclass
class FlowerEntry:
    name: str
    points: Optional[int]  # None means unknown point value
    owners: list = field(default_factory=list)  # list of (server_number, owner_name)
    # False for entries sourced from the GREENS placeholder tab: recognized
    # species that aren't point-tracked yet and were never meant to have
    # owner rows written for them. True for everything from a real
    # FLOWER LIST / UNKNOWN PTS tab.
    trackable: bool = True

    @property
    def has_owner(self) -> bool:
        return len(self.owners) > 0


def _parse_flower_list_sheet(ws, flowers: dict):
    """Handles tabs that use the '[XX GC PTS]' bracketed header style."""
    section = None       # 'no_owner' | 'owner'
    current_points = None
    current_key = None   # key into `flowers` dict for the flower currently being read

    for row in ws.iter_rows(min_col=2, max_col=2):
        cell = row[0]
        val = cell.value
        if val is None:
            current_key = None
            continue

        text = str(val).strip()
        if not text:
            current_key = None
            continue

        m = HEADER_RE.match(text)
        if m:
            section = 'no_owner' if 'NO OWNER' in m.group(1).upper() else 'owner'
            current_points = int(m.group(2))
            current_key = None
            continue

        if section == 'no_owner':
            key = (text.lower(), current_points)
            if key not in flowers:
                flowers[key] = FlowerEntry(name=text, points=current_points)
            continue

        if section == 'owner':
            om = OWNER_RE.match(text)
            if om and current_key is not None:
                server_num = int(om.group(1))
                owner_name = om.group(2).strip()
                flowers[current_key].owners.append((server_num, owner_name))
            else:
                current_key = (text.lower(), current_points)
                if current_key not in flowers:
                    flowers[current_key] = FlowerEntry(name=text, points=current_points)


def _parse_unknown_pts_sheet(ws, flowers: dict):
    """Handles the 'UNKNOWN PTS' tab (no bracketed point value)."""
    section = None
    current_key = None
    pending_no_owner_check = False

    for row in ws.iter_rows(min_col=2, max_col=2):
        cell = row[0]
        val = cell.value
        if val is None:
            current_key = None
            pending_no_owner_check = False
            continue

        text = str(val).strip()
        if not text:
            current_key = None
            pending_no_owner_check = False
            continue

        if UNKNOWN_HEADER_RE.match(text):
            section = 'owner'  # default; may flip to no_owner on the very next line
            current_key = None
            pending_no_owner_check = True
            continue

        if pending_no_owner_check:
            pending_no_owner_check = False
            if NO_OWNER_MARKER_RE.match(text):
                section = 'no_owner'
                continue
            # else fall through: this line is already the first flower/owner row

        if section == 'no_owner':
            key = (text.lower(), None)
            if key not in flowers:
                flowers[key] = FlowerEntry(name=text, points=None)
            continue

        if section == 'owner':
            om = OWNER_RE.match(text)
            if om and current_key is not None:
                server_num = int(om.group(1))
                owner_name = om.group(2).strip()
                flowers[current_key].owners.append((server_num, owner_name))
            else:
                current_key = (text.lower(), None)
                if current_key not in flowers:
                    flowers[current_key] = FlowerEntry(name=text, points=None)


def _parse_greens_sheet(ws, flowers: dict):
    """
    Handles the 'GREENS' placeholder tab: a flat list of recognized species
    names in column A (not B, unlike every other tab), no point value, no
    owner sections at all. These exist purely so scans recognize the name
    instead of reporting "not found in the sheet" -- they're explicitly not
    point-tracked yet, so entries from here never get an owner or a sheet
    write attempted against them (see FlowerEntry.trackable).
    """
    for row in ws.iter_rows(min_col=1, max_col=1):
        cell = row[0]
        val = cell.value
        if val is None:
            continue
        text = str(val).strip()
        if not text:
            continue
        key = (text.lower(), None)
        if key not in flowers:
            flowers[key] = FlowerEntry(name=text, points=None, trackable=False)


def parse_workbook(path_or_bytes) -> list[FlowerEntry]:
    """
    Parses the full workbook and returns a flat list of FlowerEntry.
    `path_or_bytes` can be a filesystem path or a BytesIO of the .xlsx content.
    """
    wb = load_workbook(path_or_bytes, data_only=True, read_only=True)
    flowers: dict = {}

    for sheet_name in wb.sheetnames:
        upper = sheet_name.strip().upper()
        if upper == 'UNKNOWN PTS':
            _parse_unknown_pts_sheet(wb[sheet_name], flowers)
        elif upper.startswith('FLOWER LIST'):
            _parse_flower_list_sheet(wb[sheet_name], flowers)
        elif upper == 'GREENS':
            _parse_greens_sheet(wb[sheet_name], flowers)
        # other tabs (CONTRIBUTION, COMP PT AVG, GONE, ALPHABETICAL, etc.) are ignored

    wb.close()
    return list(flowers.values())
