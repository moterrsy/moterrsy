#!/usr/bin/env python3
"""Phone Line Inventory — a retro amber-phosphor terminal (TUI) application.

Manages mobile phone lines assigned to employees across countries: GID
(employee number), assigned employee (first/last name), area, cost center,
data/voice plan, device OS/brand/model, and provider. Pure Python standard
library only (curses + xml.etree.ElementTree) — no third-party dependencies,
single monolithic file by design.

Design additions beyond the literal field list (documented here since they
are not part of the original spec but are required for the app to work
correctly):
  * Each line gets an internal `record_id` (uuid4) as a stable primary key,
    independent of mutable fields like GID or name, so CRUD/edit/delete
    always target the right record even if GID or name changes.
  * `created_at` / `updated_at` / `updated_by_*` timestamps and operator
    attribution are stored on every record for audit purposes.
  * An `ownership_history` list is kept on every record, appended to by the
    dedicated "Transfer Ownership" action, recording every hand-off of a
    line from one employee to another (who, from, to, when).
  * An "operator" (the person operating the app, captured once per session
    via first/last name) is attached to every logged change and every
    record update, satisfying the audit-trail requirement.

Storage model:
  * XML is the storage format. Every mutating action (create, update,
    delete, transfer, import) writes a brand-new, timestamped, full-state
    snapshot file under `snapshots/`, named
    `inventory_YYYYMMDD_HHMMSS_ffffff.xml` (microsecond-suffixed so no two
    saves collide). This is a deliberate choice: the timestamped filename
    keeps a full version history of the inventory over time. On startup
    the most recent snapshot (lexicographic == chronological sort of the
    fixed-width timestamp) is loaded automatically.
  * "Export at will" writes a full snapshot to any path the user chooses,
    independent of the `snapshots/` autosave history.
  * "Import at will" loads any XML file the user points at; import always
    *replaces* the in-memory dataset (never merges) and only swaps in the
    new data after the file has fully parsed and validated, so a malformed
    file never corrupts the current in-memory dataset. Import re-triggers
    autosave so the on-disk snapshot history stays consistent.
  * Duplicate GIDs are *warned about, not blocked* — an employee can
    legitimately be issued more than one line.

Every major change (create/update/delete/transfer/import/export) is also
appended, one line per event, to `logs/changes.log` (plain text, human
readable, naming the operator and the resulting snapshot file) — this is
the detailed audit trail. The in-app "Activity Log" screen and the
Dashboard's "Recent Activity" panel both read from this same log file.

XML schema (root `<phone_inventory version="1">`, one `<line>` per record,
metadata as attributes, user-facing fields as child elements in a fixed
order, ownership transfers as a nested block):

  <phone_inventory version="1">
    <line record_id="..." created_at="..." updated_at="..."
          updated_by_first="John" updated_by_last="Smith">
      <gid>E20455</gid>
      <first_name>Mark</first_name>
      <last_name>Lee</last_name>
      <area>EMEA</area>
      <country>Germany</country>
      <cost_center>CC-4021</cost_center>
      <plan_data>10GB</plan_data>
      <plan_voice>Unlimited</plan_voice>
      <device_os>iOS</device_os>
      <device_brand>Apple</device_brand>
      <device_model>iPhone 15</device_model>
      <provider>Vodafone</provider>
      <ownership_history>
        <transfer date="..." from_gid="..." from_first="..." from_last="..."
                  to_gid="..." to_first="..." to_last="..."
                  transferred_by_first="..." transferred_by_last="..." note="..."/>
      </ownership_history>
    </line>
  </phone_inventory>

Run `python3 phone_inventory_tui.py` to launch the TUI, or
`python3 phone_inventory_tui.py --selftest` to run a headless smoke test of
the data layer (no terminal required).
"""

import csv
import curses
import locale
import os
import sys
import textwrap
import traceback
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum, auto
from xml.dom import minidom
from xml.etree import ElementTree as ET

# ===================================================================== #
# CONSTANTS
# ===================================================================== #

MIN_ROWS = 24
MIN_COLS = 80
SNAPSHOT_DIR = "snapshots"
LOG_DIR = "logs"
LOG_FILE = os.path.join(LOG_DIR, "changes.log")
STALE_DAYS = 180

try:
    locale.setlocale(locale.LC_ALL, "")
except locale.Error:
    pass


def _detect_unicode():
    enc = (locale.getpreferredencoding() or "").lower()
    return "utf" in enc


UNICODE_OK = _detect_unicode()

BOX_UNICODE = dict(tl="┌", tr="┐", bl="└", br="┘", h="─", v="│",
                    dtl="╔", dtr="╗", dbl="╚", dbr="╝", dh="═", dv="║")
BOX_ASCII = dict(tl="+", tr="+", bl="+", br="+", h="-", v="|",
                  dtl="+", dtr="+", dbl="+", dbr="+", dh="=", dv="|")
BOX = BOX_UNICODE if UNICODE_OK else BOX_ASCII


def _now_iso():
    return datetime.now().replace(microsecond=0).isoformat()


def _curs_set(visibility):
    try:
        curses.curs_set(visibility)
    except curses.error:
        pass


# ===================================================================== #
# DATA MODEL
# ===================================================================== #

class RecordParseError(Exception):
    """Raised when a single <line> element in an imported XML file is malformed."""


class SchemaValidationError(Exception):
    """Raised when an imported XML document's overall structure is invalid."""


class StoreIOError(Exception):
    """Raised when writing/reading inventory data to/from disk fails."""


USER_FIELDS = [
    ("gid", "GID"),
    ("first_name", "First Name"),
    ("last_name", "Last Name"),
    ("area", "Area"),
    ("country", "Country"),
    ("cost_center", "Cost Center"),
    ("plan_data", "Plan Data"),
    ("plan_voice", "Plan Voice"),
    ("device_os", "Device OS"),
    ("device_brand", "Device Brand"),
    ("device_model", "Device Model"),
    ("provider", "Provider"),
]


@dataclass
class OwnershipTransfer:
    date: str
    from_gid: str
    from_first: str
    from_last: str
    to_gid: str
    to_first: str
    to_last: str
    transferred_by_first: str
    transferred_by_last: str
    note: str = ""

    def to_xml_element(self):
        e = ET.Element("transfer")
        e.set("date", self.date)
        e.set("from_gid", self.from_gid)
        e.set("from_first", self.from_first)
        e.set("from_last", self.from_last)
        e.set("to_gid", self.to_gid)
        e.set("to_first", self.to_first)
        e.set("to_last", self.to_last)
        e.set("transferred_by_first", self.transferred_by_first)
        e.set("transferred_by_last", self.transferred_by_last)
        if self.note:
            e.set("note", self.note)
        return e

    @classmethod
    def from_xml_element(cls, elem):
        required = ["date", "from_gid", "from_first", "from_last", "to_gid",
                    "to_first", "to_last", "transferred_by_first", "transferred_by_last"]
        for r in required:
            if elem.get(r) is None:
                raise RecordParseError(f"ownership transfer entry missing attribute '{r}'")
        return cls(
            date=elem.get("date"),
            from_gid=elem.get("from_gid"), from_first=elem.get("from_first"), from_last=elem.get("from_last"),
            to_gid=elem.get("to_gid"), to_first=elem.get("to_first"), to_last=elem.get("to_last"),
            transferred_by_first=elem.get("transferred_by_first"),
            transferred_by_last=elem.get("transferred_by_last"),
            note=elem.get("note", ""),
        )


@dataclass
class PhoneLine:
    record_id: str
    gid: str
    first_name: str
    last_name: str
    area: str
    country: str
    cost_center: str
    plan_data: str
    plan_voice: str
    device_os: str
    device_brand: str
    device_model: str
    provider: str
    created_at: str
    updated_at: str
    updated_by_first: str = ""
    updated_by_last: str = ""
    ownership_history: list = field(default_factory=list)

    FIELDS = USER_FIELDS

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    def matches(self, query):
        q = query.lower()
        haystack = " ".join([
            self.gid, self.first_name, self.last_name, self.area, self.country,
            self.cost_center, self.plan_data, self.plan_voice, self.device_os,
            self.device_brand, self.device_model, self.provider,
        ]).lower()
        return q in haystack

    def to_xml_element(self):
        e = ET.Element("line")
        e.set("record_id", self.record_id)
        e.set("created_at", self.created_at)
        e.set("updated_at", self.updated_at)
        e.set("updated_by_first", self.updated_by_first)
        e.set("updated_by_last", self.updated_by_last)
        for attr, _label in self.FIELDS:
            child = ET.SubElement(e, attr)
            child.text = getattr(self, attr)
        hist = ET.SubElement(e, "ownership_history")
        for t in self.ownership_history:
            hist.append(t.to_xml_element())
        return e

    @classmethod
    def from_xml_element(cls, elem, index):
        record_id = elem.get("record_id") or str(uuid.uuid4())
        created_at = elem.get("created_at") or _now_iso()
        updated_at = elem.get("updated_at") or created_at
        updated_by_first = elem.get("updated_by_first", "")
        updated_by_last = elem.get("updated_by_last", "")
        values = {}
        for attr, label in cls.FIELDS:
            child = elem.find(attr)
            if child is None or child.text is None:
                raise RecordParseError(f"Line {index}: missing required field '{attr}' ({label})")
            values[attr] = child.text
        if values["device_os"] not in ("iOS", "Android"):
            raise RecordParseError(
                f"Line {index}: device_os must be 'iOS' or 'Android', got '{values['device_os']}'"
            )
        history = []
        hist_elem = elem.find("ownership_history")
        if hist_elem is not None:
            for t_elem in hist_elem.findall("transfer"):
                history.append(OwnershipTransfer.from_xml_element(t_elem))
        return cls(
            record_id=record_id, created_at=created_at, updated_at=updated_at,
            updated_by_first=updated_by_first, updated_by_last=updated_by_last,
            ownership_history=history, **values,
        )


# ===================================================================== #
# INVENTORY STORE (data layer — no curses dependency)
# ===================================================================== #

class InventoryStore:
    def __init__(self, snapshot_dir=SNAPSHOT_DIR, log_path=LOG_FILE):
        self.lines = []
        self.snapshot_dir = snapshot_dir
        self.log_path = log_path
        self.last_snapshot_path = None
        os.makedirs(self.snapshot_dir, exist_ok=True)
        log_dir = os.path.dirname(self.log_path)
        if log_dir:
            os.makedirs(log_dir, exist_ok=True)

    # ---- persistence ----------------------------------------------- #

    def _new_snapshot_path(self):
        ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        return os.path.join(self.snapshot_dir, f"inventory_{ts}.xml")

    def to_xml_tree(self):
        root = ET.Element("phone_inventory")
        root.set("version", "1")
        for line in self.lines:
            root.append(line.to_xml_element())
        return ET.ElementTree(root)

    def save_to(self, path):
        tree = self.to_xml_tree()
        rough = ET.tostring(tree.getroot(), encoding="unicode")
        try:
            pretty = minidom.parseString(rough).toprettyxml(indent="  ")
        except Exception:
            pretty = rough
        pretty = "\n".join(l for l in pretty.splitlines() if l.strip())
        tmp_path = path + ".tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(pretty)
                f.write("\n")
            os.replace(tmp_path, path)
        except OSError as e:
            raise StoreIOError(f"Failed to write '{path}': {e}") from e

    def autosave(self):
        path = self._new_snapshot_path()
        self.save_to(path)
        self.last_snapshot_path = path
        return path

    def find_latest_snapshot(self):
        if not os.path.isdir(self.snapshot_dir):
            return None
        files = sorted(
            f for f in os.listdir(self.snapshot_dir)
            if f.startswith("inventory_") and f.endswith(".xml")
        )
        if not files:
            return None
        return os.path.join(self.snapshot_dir, files[-1])

    def load_startup_snapshot(self):
        latest = self.find_latest_snapshot()
        if latest:
            try:
                self.lines = self.load_from(latest)
                self.last_snapshot_path = latest
            except (SchemaValidationError, RecordParseError):
                self.lines = []
        return latest

    def load_from(self, path):
        try:
            tree = ET.parse(path)
        except ET.ParseError as e:
            raise SchemaValidationError(f"'{path}' is not well-formed XML: {e}") from e
        except OSError as e:
            raise SchemaValidationError(f"Could not read '{path}': {e}") from e
        root = tree.getroot()
        if root.tag != "phone_inventory":
            raise SchemaValidationError(
                f"Root element must be 'phone_inventory', found '{root.tag}'"
            )
        lines = []
        for i, elem in enumerate(root.findall("line"), start=1):
            lines.append(PhoneLine.from_xml_element(elem, i))
        return lines

    def replace_all(self, new_lines, operator):
        self.lines = new_lines
        path = self.autosave()
        self._log("IMPORT", operator, f"Replaced dataset with {len(new_lines)} record(s)", path)
        return path

    def export_to(self, path, records=None):
        records_to_write = records if records is not None else self.lines
        original = self.lines
        try:
            self.lines = records_to_write
            self.save_to(path)
        finally:
            self.lines = original
        self._log("EXPORT", ("", ""), f"Exported {len(records_to_write)} record(s) to '{path}'", None)

    def export_filtered_csv(self, records, path):
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([label for _, label in PhoneLine.FIELDS])
            for r in records:
                writer.writerow([getattr(r, attr) for attr, _ in PhoneLine.FIELDS])
        self._log("EXPORT", ("", ""), f"Exported {len(records)} record(s) to CSV '{path}'", None)

    # ---- CRUD -------------------------------------------------------- #

    def add(self, fields, operator):
        now = _now_iso()
        rid = str(uuid.uuid4())
        line = PhoneLine(
            record_id=rid, created_at=now, updated_at=now,
            updated_by_first=operator[0], updated_by_last=operator[1],
            ownership_history=[], **fields,
        )
        self.lines.append(line)
        path = self.autosave()
        self._log("CREATE", operator,
                   f"GID={line.gid} {line.full_name} ({line.device_brand} {line.device_model})", path)
        return line

    def update(self, record_id, fields, operator):
        line = self.get(record_id)
        if line is None:
            raise KeyError(record_id)
        for k, v in fields.items():
            setattr(line, k, v)
        line.updated_at = _now_iso()
        line.updated_by_first, line.updated_by_last = operator
        path = self.autosave()
        self._log("UPDATE", operator, f"GID={line.gid} {line.full_name}", path)
        return line

    def delete(self, record_id, operator):
        line = self.get(record_id)
        if line is None:
            return False
        self.lines.remove(line)
        path = self.autosave()
        self._log("DELETE", operator,
                   f"GID={line.gid} {line.full_name} ({line.device_brand} {line.device_model})", path)
        return True

    def transfer_ownership(self, record_id, to_gid, to_first, to_last, note, operator):
        line = self.get(record_id)
        if line is None:
            raise KeyError(record_id)
        transfer = OwnershipTransfer(
            date=_now_iso(),
            from_gid=line.gid, from_first=line.first_name, from_last=line.last_name,
            to_gid=to_gid, to_first=to_first, to_last=to_last,
            transferred_by_first=operator[0], transferred_by_last=operator[1], note=note,
        )
        line.ownership_history.append(transfer)
        line.gid, line.first_name, line.last_name = to_gid, to_first, to_last
        line.updated_at = _now_iso()
        line.updated_by_first, line.updated_by_last = operator
        path = self.autosave()
        self._log("TRANSFER", operator,
                   f"{transfer.from_first} {transfer.from_last} ({transfer.from_gid}) -> "
                   f"{to_first} {to_last} ({to_gid})", path)
        return line

    def get(self, record_id):
        for l in self.lines:
            if l.record_id == record_id:
                return l
        return None

    def list_all(self):
        return list(self.lines)

    def search(self, query):
        if not query:
            return list(self.lines)
        return [l for l in self.lines if l.matches(query)]

    def filter_records(self, area=None, country=None, cost_center=None,
                        device_os=None, provider=None, brand=None):
        result = self.lines
        if area:
            result = [l for l in result if l.area.lower() == area.lower()]
        if country:
            result = [l for l in result if l.country.lower() == country.lower()]
        if cost_center:
            result = [l for l in result if l.cost_center.lower() == cost_center.lower()]
        if device_os:
            result = [l for l in result if l.device_os.lower() == device_os.lower()]
        if provider:
            result = [l for l in result if l.provider.lower() == provider.lower()]
        if brand:
            result = [l for l in result if l.device_brand.lower() == brand.lower()]
        return list(result)

    def sort_records(self, records, column, reverse=False):
        def key(l):
            v = getattr(l, column, "")
            return v.lower() if isinstance(v, str) else v
        return sorted(records, key=key, reverse=reverse)

    def check_duplicate_gid(self, gid, exclude_record_id=None):
        return sum(1 for l in self.lines if l.gid == gid and l.record_id != exclude_record_id)

    # ---- aggregation / dashboard -------------------------------------- #

    def aggregate_by(self, field_name):
        return Counter(getattr(l, field_name) for l in self.lines)

    def dashboard_stats(self):
        total = len(self.lines)
        now = datetime.now()
        stats = {"total": total}
        stats["by_os"] = self.aggregate_by("device_os")
        stats["by_country"] = self.aggregate_by("country")
        stats["by_area"] = self.aggregate_by("area")
        stats["by_cost_center"] = self.aggregate_by("cost_center")
        stats["by_provider"] = self.aggregate_by("provider")
        stats["by_brand"] = self.aggregate_by("device_brand")
        stats["by_model"] = self.aggregate_by("device_model")

        def _parse(ts):
            try:
                return datetime.fromisoformat(ts)
            except (ValueError, TypeError):
                return None

        added_7d = added_30d = added_prev_30d = 0
        cutoff_7 = now - timedelta(days=7)
        cutoff_30 = now - timedelta(days=30)
        cutoff_60 = now - timedelta(days=60)
        for l in self.lines:
            dt = _parse(l.created_at)
            if dt is None:
                continue
            if dt >= cutoff_7:
                added_7d += 1
            if dt >= cutoff_30:
                added_30d += 1
            if cutoff_60 <= dt < cutoff_30:
                added_prev_30d += 1
        stats["added_7d"] = added_7d
        stats["added_30d"] = added_30d
        stats["added_prev_30d"] = added_prev_30d

        transfers_7d = transfers_30d = 0
        for l in self.lines:
            for t in l.ownership_history:
                dt = _parse(t.date)
                if dt is None:
                    continue
                if dt >= cutoff_7:
                    transfers_7d += 1
                if dt >= cutoff_30:
                    transfers_30d += 1
        stats["transfers_7d"] = transfers_7d
        stats["transfers_30d"] = transfers_30d

        name_counts = Counter(l.full_name for l in self.lines)
        stats["multi_line_employees"] = {n: c for n, c in name_counts.items() if c > 1}

        stale_cutoff = now - timedelta(days=STALE_DAYS)
        stale = []
        for l in self.lines:
            dt = _parse(l.updated_at)
            if dt is not None and dt < stale_cutoff:
                stale.append(l)
        stats["stale_records"] = stale

        if stats["by_provider"] and total:
            top_provider, top_count = stats["by_provider"].most_common(1)[0]
            stats["top_provider_pct"] = (top_provider, round(100 * top_count / total, 1))
        else:
            stats["top_provider_pct"] = (None, 0.0)

        return stats

    # ---- change log ---------------------------------------------------- #

    def _log(self, action, operator, detail, snapshot_path):
        ts = _now_iso()
        first, last = operator
        operator_name = f"{first} {last}".strip() or "(unknown)"
        snapshot_name = os.path.basename(snapshot_path) if snapshot_path else "-"
        line = f"{ts} | {action:8s} | by={operator_name:24s} | {detail} | snapshot={snapshot_name}\n"
        try:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(line)
        except OSError:
            pass  # logging must never crash the app

    def tail_log(self, n=5):
        if not os.path.exists(self.log_path):
            return []
        try:
            with open(self.log_path, "r", encoding="utf-8") as f:
                lines = f.readlines()
        except OSError:
            return []
        return [l.rstrip("\n") for l in lines[-n:]][::-1]

    def snapshot_count(self):
        if not os.path.isdir(self.snapshot_dir):
            return 0
        return len([f for f in os.listdir(self.snapshot_dir)
                    if f.startswith("inventory_") and f.endswith(".xml")])

    def log_file_size(self):
        try:
            return os.path.getsize(self.log_path)
        except OSError:
            return 0


# ===================================================================== #
# CURSES PRIMITIVES
# ===================================================================== #

def safe_addstr(win, y, x, text, attr=0):
    try:
        h, w = win.getmaxyx()
    except curses.error:
        return
    if y < 0 or y >= h or x < 0 or x >= w:
        return
    max_len = w - x - 1
    if max_len <= 0:
        return
    text = text[:max_len]
    try:
        win.addstr(y, x, text, attr)
    except curses.error:
        pass


def _truncate(text, width):
    if width <= 0:
        return ""
    if len(text) <= width:
        return text
    ell = "…" if UNICODE_OK else "..."
    cut = max(0, width - len(ell))
    return text[:cut] + ell


def draw_box(win, y, x, h, w, style="single", title=None, attr=0):
    if h < 2 or w < 2:
        return
    if style == "double":
        tl, tr, bl, br, hc, vc = BOX["dtl"], BOX["dtr"], BOX["dbl"], BOX["dbr"], BOX["dh"], BOX["dv"]
    else:
        tl, tr, bl, br, hc, vc = BOX["tl"], BOX["tr"], BOX["bl"], BOX["br"], BOX["h"], BOX["v"]
    safe_addstr(win, y, x, tl + hc * (w - 2) + tr, attr)
    for row in range(1, h - 1):
        safe_addstr(win, y + row, x, vc, attr)
        safe_addstr(win, y + row, x + w - 1, vc, attr)
    safe_addstr(win, y + h - 1, x, bl + hc * (w - 2) + br, attr)
    if title:
        t = f" {title} "
        tx = x + max(2, (w - len(t)) // 2)
        safe_addstr(win, y, tx, t, attr | curses.A_BOLD)


def center_text(win, y, text, attr=0, width=None):
    try:
        _h, w = win.getmaxyx()
    except curses.error:
        return
    width = width or w
    x = max(0, (width - len(text)) // 2)
    safe_addstr(win, y, x, text, attr)


def draw_status_bar(win, y, hints, attr_key, attr_label, width=None):
    try:
        _h, w = win.getmaxyx()
    except curses.error:
        return
    width = width or w
    x = 1
    for key, label in hints:
        seg = f" {key} "
        if x + len(seg) >= width - 1:
            break
        safe_addstr(win, y, x, seg, attr_key)
        x += len(seg)
        seg2 = f"{label}  "
        if x + len(seg2) >= width - 1:
            safe_addstr(win, y, x, seg2[:max(0, width - 1 - x)], attr_label)
            break
        safe_addstr(win, y, x, seg2, attr_label)
        x += len(seg2)


def draw_table(win, y, x, h, w, columns, rows, selected_index, scroll_offset,
                attr_normal, attr_header, attr_selected):
    """columns: list of (label, width). rows: list of lists of cell values."""
    cx = x
    for label, cw in columns:
        safe_addstr(win, y, cx, _truncate(label, cw), attr_header | curses.A_BOLD)
        cx += cw + 1
    page_h = max(0, h - 1)
    for i in range(page_h):
        idx = scroll_offset + i
        if idx >= len(rows):
            break
        row_y = y + 1 + i
        row = rows[idx]
        attr = attr_selected if idx == selected_index else attr_normal
        cx = x
        for (label, cw), val in zip(columns, row):
            safe_addstr(win, row_y, cx, _truncate(str(val), cw), attr)
            cx += cw + 1


def draw_bar_chart(win, y, x, w, data, attr_bar, attr_label, max_bars=8):
    """data: list of (label, count) tuples, e.g. Counter.most_common(). Returns next free row."""
    if not data:
        safe_addstr(win, y, x, "No data yet", attr_label)
        return y + 1
    items = list(data)[:max_bars]
    total = sum(c for _l, c in data) or 1
    max_count = max((c for _l, c in items), default=1) or 1
    label_w = min(16, max((len(l) for l, _c in items), default=8))
    bar_area = max(4, w - label_w - 12)
    fill = "█" if UNICODE_OK else "#"
    for i, (label, count) in enumerate(items):
        bar_len = max(1, int((count / max_count) * bar_area)) if count > 0 else 0
        row_y = y + i
        safe_addstr(win, row_y, x, _truncate(str(label), label_w).ljust(label_w), attr_label)
        safe_addstr(win, row_y, x + label_w + 1, fill * bar_len, attr_bar)
        pct = round(100 * count / total, 1)
        safe_addstr(win, row_y, x + label_w + 1 + bar_area + 1, f"{count} ({pct}%)", attr_label)
    return y + len(items)


class LineEditor:
    """Hand-rolled single-line text input widget (curses.textpad is too limited)."""

    def __init__(self, text="", max_len=200):
        self.text = text
        self.cursor = len(text)
        self.max_len = max_len

    def handle_key(self, key):
        if key in (curses.KEY_BACKSPACE, 127, 8):
            if self.cursor > 0:
                self.text = self.text[:self.cursor - 1] + self.text[self.cursor:]
                self.cursor -= 1
            return "handled"
        if key == curses.KEY_DC:
            self.text = self.text[:self.cursor] + self.text[self.cursor + 1:]
            return "handled"
        if key == curses.KEY_LEFT:
            self.cursor = max(0, self.cursor - 1)
            return "handled"
        if key == curses.KEY_RIGHT:
            self.cursor = min(len(self.text), self.cursor + 1)
            return "handled"
        if key == curses.KEY_HOME:
            self.cursor = 0
            return "handled"
        if key == curses.KEY_END:
            self.cursor = len(self.text)
            return "handled"
        if key in (10, 13, curses.KEY_ENTER):
            return "submit"
        if key == 27:
            return "cancel"
        if key == 9:
            return "next"
        if key == curses.KEY_BTAB:
            return "prev"
        if 32 <= key < 127 and len(self.text) < self.max_len:
            ch = chr(key)
            self.text = self.text[:self.cursor] + ch + self.text[self.cursor:]
            self.cursor += 1
            return "handled"
        return None

    def render(self, win, y, x, width, attr, active=False):
        if width <= 0:
            return
        offset = 0
        if len(self.text) >= width:
            offset = max(0, self.cursor - width + 1)
        visible = self.text[offset:offset + width]
        safe_addstr(win, y, x, visible.ljust(width), attr)
        if active:
            try:
                win.move(y, x + (self.cursor - offset))
            except curses.error:
                pass


class ToggleField:
    """Constrained-choice widget, used for Device OS (iOS / Android)."""

    def __init__(self, options, index=0):
        self.options = options
        self.index = index

    @property
    def value(self):
        return self.options[self.index]

    def handle_key(self, key):
        if key in (curses.KEY_LEFT, curses.KEY_RIGHT, ord(" ")):
            self.index = (self.index + 1) % len(self.options)
            return "handled"
        if key in (10, 13, curses.KEY_ENTER):
            return "submit"
        if key == 27:
            return "cancel"
        if key == 9:
            return "next"
        if key == curses.KEY_BTAB:
            return "prev"
        return None

    def render(self, win, y, x, attr_normal, attr_selected):
        cx = x
        for i, opt in enumerate(self.options):
            attr = attr_selected if i == self.index else attr_normal
            text = f"[{opt}]" if i == self.index else f" {opt} "
            safe_addstr(win, y, cx, text, attr)
            cx += len(text) + 1


# ===================================================================== #
# SCREEN STATE MACHINE — TUIApp
# ===================================================================== #

class ScreenID(Enum):
    SPLASH = auto()
    OPERATOR_LOGIN = auto()
    MAIN_MENU = auto()
    LIST = auto()
    SEARCH = auto()
    DETAIL = auto()
    ADD_FORM = auto()
    EDIT_FORM = auto()
    TRANSFER_FORM = auto()
    REPORTS_FILTER = auto()
    REPORTS_RESULT = auto()
    DASHBOARD = auto()
    ACTIVITY_LOG = auto()
    HELP = auto()


class TUIApp:
    LIST_COLUMNS = [
        ("GID", "gid", 10),
        ("Name", "full_name", 20),
        ("Area", "area", 10),
        ("Country", "country", 12),
        ("OS", "device_os", 8),
        ("Provider", "provider", 12),
        ("Cost Ctr", "cost_center", 10),
    ]

    MENU_ITEMS = [
        ("D", "Dashboard", ScreenID.DASHBOARD),
        ("L", "List / Browse", ScreenID.LIST),
        ("A", "Add Line", ScreenID.ADD_FORM),
        ("S", "Search", ScreenID.SEARCH),
        ("R", "Reports", ScreenID.REPORTS_FILTER),
        ("V", "Activity Log", ScreenID.ACTIVITY_LOG),
        ("I", "Import", None),
        ("X", "Export", None),
        ("H", "Help", ScreenID.HELP),
        ("Q", "Quit", None),
    ]

    REPORT_FIELDS = [
        ("area", "Area"), ("country", "Country"), ("cost_center", "Cost Center"),
        ("device_os", "Device OS (iOS/Android)"), ("provider", "Provider"), ("brand", "Brand"),
    ]

    HELP_TEXT = [
        "D Dashboard   L List/Browse   A Add   S Search   R Reports",
        "V Activity Log   I Import   X Export   H Help   Q Quit",
        "",
        "Inside List:  Enter=Detail   E=Edit   T=Transfer Ownership   Del=Delete",
        "              Up/Down/PgUp/PgDn navigate   O=cycle sort column   R=reverse sort",
        "Inside forms: Tab/Down next field, Shift-Tab/Up previous,",
        "              Enter/F10 save, Esc cancel",
        "",
        "Esc goes back one screen from (almost) anywhere.",
    ]

    def __init__(self, stdscr, store):
        self.stdscr = stdscr
        self.store = store
        self.operator = ("", "")
        self.screen = ScreenID.SPLASH
        self.running = True
        self.message = None

        self.list_records = []
        self.selected_index = 0
        self.scroll_offset = 0
        self.search_query = ""
        self.sort_column = "gid"
        self.sort_reverse = False

        self.form_values = {}
        self.form_editors = {}
        self.form_field_index = 0
        self.form_mode = None
        self.form_record_id = None
        self.form_error = None

        self.transfer_editors = {}
        self.transfer_field_index = 0
        self.transfer_record_id = None

        self.reports_filters = {attr: "" for attr, _ in self.REPORT_FIELDS}
        self.reports_editors = {}
        self.reports_field_index = 0
        self.reports_results = []
        self.reports_selected = 0
        self.reports_scroll = 0

        self._login_editors = [LineEditor(), LineEditor()]
        self._login_index = 0

        self._init_colors()
        self.dispatch = {
            ScreenID.SPLASH: self.screen_splash,
            ScreenID.OPERATOR_LOGIN: self.screen_operator_login,
            ScreenID.MAIN_MENU: self.screen_main_menu,
            ScreenID.LIST: self.screen_list,
            ScreenID.SEARCH: self.screen_list,
            ScreenID.DETAIL: self.screen_detail,
            ScreenID.ADD_FORM: self.screen_form,
            ScreenID.EDIT_FORM: self.screen_form,
            ScreenID.TRANSFER_FORM: self.screen_transfer_form,
            ScreenID.REPORTS_FILTER: self.screen_reports_filter,
            ScreenID.REPORTS_RESULT: self.screen_reports_result,
            ScreenID.DASHBOARD: self.screen_dashboard,
            ScreenID.ACTIVITY_LOG: self.screen_activity_log,
            ScreenID.HELP: self.screen_help,
        }

    def _init_colors(self):
        try:
            curses.start_color()
        except curses.error:
            pass
        try:
            curses.use_default_colors()
        except curses.error:
            pass
        amber = curses.COLOR_YELLOW
        try:
            if curses.can_change_color():
                curses.init_color(amber, 1000, 690, 0)
        except curses.error:
            pass
        try:
            curses.init_pair(1, amber, curses.COLOR_BLACK)
            curses.init_pair(2, curses.COLOR_BLACK, amber)
            curses.init_pair(3, curses.COLOR_WHITE, curses.COLOR_RED)
            self.A_NORMAL = curses.color_pair(1) | curses.A_BOLD
            self.A_DIM = curses.color_pair(1)
            self.A_SELECTED = curses.color_pair(2) | curses.A_BOLD
            self.A_ERROR = curses.color_pair(3) | curses.A_BOLD
        except curses.error:
            self.A_NORMAL = curses.A_BOLD
            self.A_DIM = curses.A_NORMAL
            self.A_SELECTED = curses.A_REVERSE | curses.A_BOLD
            self.A_ERROR = curses.A_REVERSE
        _curs_set(0)

    # ---- main loop ---------------------------------------------------- #

    def run(self):
        self.store.load_startup_snapshot()
        try:
            self.stdscr.keypad(True)
        except curses.error:
            pass
        while self.running:
            h, w = self.stdscr.getmaxyx()
            self.stdscr.erase()
            if h < MIN_ROWS or w < MIN_COLS:
                self._draw_too_small(h, w)
                self.stdscr.refresh()
                key = self.stdscr.getch()
                if key == curses.KEY_RESIZE:
                    continue
                if key in (ord("q"), ord("Q"), 3):
                    self.running = False
                continue
            if self.screen != ScreenID.SPLASH:
                self._draw_chrome()
            handler = self.dispatch.get(self.screen)
            if handler:
                handler()
            self.stdscr.refresh()
            key = self.stdscr.getch()
            if key == curses.KEY_RESIZE:
                try:
                    curses.update_lines_cols()
                except curses.error:
                    pass
                continue
            self._handle_key(key)

    def _draw_too_small(self, h, w):
        msg = f"Terminal too small - resize to at least {MIN_COLS}x{MIN_ROWS} (current {w}x{h})"
        try:
            self.stdscr.addstr(max(0, h // 2), max(0, (w - len(msg)) // 2), msg[:max(0, w - 1)])
        except curses.error:
            pass

    def _draw_chrome(self):
        h, w = self.stdscr.getmaxyx()
        safe_addstr(self.stdscr, 0, 0, " " * w, self.A_SELECTED)
        title = "PHONE LINE INVENTORY -- AMBER TERMINAL"
        center_text(self.stdscr, 0, title, self.A_SELECTED, width=w)
        clock = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        safe_addstr(self.stdscr, 0, max(0, w - len(clock) - 1), clock, self.A_SELECTED)
        safe_addstr(self.stdscr, 1, 0, BOX["dh"] * w, self.A_DIM)
        if self.operator[0]:
            safe_addstr(self.stdscr, 2, 1, f"Operator: {self.operator[0]} {self.operator[1]}", self.A_DIM)
        if self.message:
            safe_addstr(self.stdscr, 2, max(0, w - len(self.message) - 1), self.message, self.A_SELECTED)
        hints = self._status_hints()
        draw_status_bar(self.stdscr, h - 1, hints, self.A_SELECTED, self.A_DIM, width=w)

    def _status_hints(self):
        s = self.screen
        table = {
            ScreenID.MAIN_MENU: [("Letter", "Select"), ("Q", "Quit")],
            ScreenID.LIST: [("Enter", "Detail"), ("A", "Add"), ("E", "Edit"), ("T", "Transfer"),
                             ("Del", "Delete"), ("O", "Sort"), ("Esc", "Menu")],
            ScreenID.SEARCH: [("Type", "Query"), ("Enter", "Detail"), ("Esc", "Menu")],
            ScreenID.DETAIL: [("E", "Edit"), ("T", "Transfer"), ("Del", "Delete"), ("Esc", "Back")],
            ScreenID.ADD_FORM: [("Tab", "Next"), ("F10", "Save"), ("Esc", "Cancel")],
            ScreenID.EDIT_FORM: [("Tab", "Next"), ("F10", "Save"), ("Esc", "Cancel")],
            ScreenID.TRANSFER_FORM: [("Tab", "Next"), ("Enter", "Confirm"), ("Esc", "Cancel")],
            ScreenID.REPORTS_FILTER: [("Tab", "Next"), ("F10", "Run"), ("Esc", "Back")],
            ScreenID.REPORTS_RESULT: [("X", "Export XML"), ("C", "Export CSV"), ("F", "Refilter"), ("Esc", "Menu")],
            ScreenID.DASHBOARD: [("Esc", "Menu")],
            ScreenID.ACTIVITY_LOG: [("Esc", "Menu")],
            ScreenID.HELP: [("Esc", "Menu")],
        }
        return table.get(s, [("Esc", "Back")])

    # ---- modals -------------------------------------------------------- #

    def _centered_win(self, h, w):
        H, W = self.stdscr.getmaxyx()
        y = max(0, H // 2 - h // 2)
        x = max(0, W // 2 - w // 2)
        h = min(h, H)
        w = min(w, W)
        return curses.newwin(h, w, y, x)

    def confirm(self, prompt):
        w = min(70, max(30, len(prompt) + 6))
        h = 6
        win = self._centered_win(h, w)
        _curs_set(0)
        while True:
            win.erase()
            draw_box(win, 0, 0, h, w, style="double", title="CONFIRM", attr=self.A_NORMAL)
            safe_addstr(win, 2, 2, prompt[:w - 4], self.A_NORMAL)
            safe_addstr(win, 4, 2, "[Y]es    [N]o", self.A_SELECTED)
            win.refresh()
            k = win.getch()
            if k in (ord("y"), ord("Y")):
                return True
            if k in (ord("n"), ord("N"), 27):
                return False

    def show_error(self, message):
        lines = textwrap.wrap(message, 60) or [message]
        h = min(20, len(lines) + 5)
        w = 68
        win = self._centered_win(h, w)
        _curs_set(0)
        win.erase()
        draw_box(win, 0, 0, h, w, style="double", title="ERROR", attr=self.A_ERROR)
        for i, ln in enumerate(lines[:h - 4]):
            safe_addstr(win, 2 + i, 2, ln, self.A_ERROR)
        safe_addstr(win, h - 2, 2, "Press any key to continue", self.A_DIM)
        win.refresh()
        win.getch()

    def toast(self, message):
        self.message = message

    def prompt_text(self, title, initial=""):
        w = 70
        h = 6
        win = self._centered_win(h, w)
        editor = LineEditor(initial)
        _curs_set(1)
        while True:
            win.erase()
            draw_box(win, 0, 0, h, w, style="single", title=title, attr=self.A_NORMAL)
            editor.render(win, 2, 2, w - 4, self.A_SELECTED, active=True)
            safe_addstr(win, 4, 2, "Enter=OK   Esc=Cancel", self.A_DIM)
            win.refresh()
            k = win.getch()
            result = editor.handle_key(k)
            if result == "submit":
                _curs_set(0)
                return editor.text.strip()
            if result == "cancel":
                _curs_set(0)
                return None

    # ---- SPLASH -------------------------------------------------------- #

    def screen_splash(self):
        _curs_set(0)
        h, w = self.stdscr.getmaxyx()
        art = [
            " ____  _   _  ___  _   _ _____   _     ___ _   _ _____ ",
            "|  _ \\| | | |/ _ \\| \\ | | ____| | |   |_ _| \\ | | ____|",
            "| |_) | |_| | | | |  \\| |  _|   | |    | ||  \\| |  _|  ",
            "|  __/|  _  | |_| | |\\  | |___  | |___ | || |\\  | |___ ",
            "|_|   |_| |_|\\___/|_| \\_|_____| |_____|___|_| \\_|_____|",
            "",
            "         M O B I L E   L I N E   I N V E N T O R Y",
        ]
        top = max(1, h // 2 - len(art) - 2)
        for i, line in enumerate(art):
            center_text(self.stdscr, top + i, line, self.A_NORMAL, width=w)
        center_text(self.stdscr, top + len(art) + 2, "Booting terminal session...", self.A_DIM, width=w)
        center_text(self.stdscr, h - 3, "Press any key to continue", self.A_DIM | curses.A_BOLD, width=w)

    # ---- OPERATOR LOGIN -------------------------------------------------- #

    def screen_operator_login(self):
        h, w = self.stdscr.getmaxyx()
        box_w, box_h = 50, 9
        y, x = h // 2 - box_h // 2, w // 2 - box_w // 2
        draw_box(self.stdscr, y, x, box_h, box_w, style="double", title="OPERATOR LOGIN", attr=self.A_NORMAL)
        safe_addstr(self.stdscr, y + 2, x + 3, "First Name:", self.A_DIM)
        self._login_editors[0].render(
            self.stdscr, y + 2, x + 16, box_w - 20,
            self.A_SELECTED if self._login_index == 0 else self.A_NORMAL, active=(self._login_index == 0))
        safe_addstr(self.stdscr, y + 4, x + 3, "Last Name:", self.A_DIM)
        self._login_editors[1].render(
            self.stdscr, y + 4, x + 16, box_w - 20,
            self.A_SELECTED if self._login_index == 1 else self.A_NORMAL, active=(self._login_index == 1))
        safe_addstr(self.stdscr, y + 6, x + 3, "Enter your name to begin the session", self.A_DIM)
        _curs_set(1)

    # ---- MAIN MENU -------------------------------------------------------- #

    def screen_main_menu(self):
        _curs_set(0)
        h, w = self.stdscr.getmaxyx()
        box_w, box_h = 46, len(self.MENU_ITEMS) + 4
        y, x = h // 2 - box_h // 2, w // 2 - box_w // 2
        draw_box(self.stdscr, y, x, box_h, box_w, style="double", title="MAIN MENU", attr=self.A_NORMAL)
        for i, (key, label, _target) in enumerate(self.MENU_ITEMS):
            row_y = y + 2 + i
            safe_addstr(self.stdscr, row_y, x + 3, f"[{key}]", self.A_SELECTED)
            safe_addstr(self.stdscr, row_y, x + 8, label, self.A_NORMAL)
        total = len(self.store.lines)
        center_text(self.stdscr, y + box_h, f"{total} line(s) on file", self.A_DIM, width=w)

    # ---- LIST / SEARCH -------------------------------------------------------- #

    def _refresh_list(self):
        if self.screen == ScreenID.SEARCH:
            base = self.store.search(self.search_query)
        else:
            base = self.store.list_all()
        self.list_records = self.store.sort_records(base, self.sort_column, self.sort_reverse)
        self.selected_index = min(self.selected_index, max(0, len(self.list_records) - 1))
        self.scroll_offset = min(self.scroll_offset, max(0, len(self.list_records) - 1))

    def screen_list(self):
        _curs_set(1 if self.screen == ScreenID.SEARCH else 0)
        h, w = self.stdscr.getmaxyx()
        title = "SEARCH RESULTS" if self.screen == ScreenID.SEARCH else "ALL LINES"
        top = 3
        table_h = max(6, h - top - 2)
        draw_box(self.stdscr, top, 1, table_h, w - 2, style="single", title=title, attr=self.A_NORMAL)
        if self.screen == ScreenID.SEARCH:
            safe_addstr(self.stdscr, top + 1, 3, f"Search: {self.search_query}", self.A_SELECTED)
            table_top = top + 2
        else:
            table_top = top + 1
        columns = [(label, cw) for label, _attr, cw in self.LIST_COLUMNS]
        rows = [[getattr(rec, attr) for _l, attr, _w in self.LIST_COLUMNS] for rec in self.list_records]
        page_h = max(1, (top + table_h - 1) - table_top)
        if self.selected_index < self.scroll_offset:
            self.scroll_offset = self.selected_index
        if self.selected_index >= self.scroll_offset + page_h:
            self.scroll_offset = self.selected_index - page_h + 1
        self.scroll_offset = max(0, self.scroll_offset)
        draw_table(self.stdscr, table_top, 3, page_h + 1, w - 6, columns, rows,
                   self.selected_index, self.scroll_offset, self.A_NORMAL, self.A_DIM, self.A_SELECTED)
        footer = f"{len(self.list_records)} record(s)  |  sort: {self.sort_column} {'desc' if self.sort_reverse else 'asc'}"
        safe_addstr(self.stdscr, top + table_h + 1, 3, footer, self.A_DIM)

    def _delete_selected(self):
        rec = self.list_records[self.selected_index]
        if self.confirm(f"Delete line {rec.gid} ({rec.full_name})? This cannot be undone."):
            try:
                self.store.delete(rec.record_id, self.operator)
                self.toast("Line deleted.")
            except StoreIOError as e:
                self.show_error(str(e))
            self._refresh_list()

    def _handle_list_key(self, key):
        in_search = self.screen == ScreenID.SEARCH

        if in_search:
            if key == 27:
                _curs_set(0)
                self.screen = ScreenID.MAIN_MENU
                return
            if key in (curses.KEY_BACKSPACE, 127, 8):
                self.search_query = self.search_query[:-1]
                self._refresh_list()
                return
            if 32 <= key < 127:
                self.search_query += chr(key)
                self._refresh_list()
                return
        else:
            if key == 27:
                self.screen = ScreenID.MAIN_MENU
                return

        if key == curses.KEY_DOWN:
            if self.selected_index < len(self.list_records) - 1:
                self.selected_index += 1
            return
        if key == curses.KEY_UP:
            if self.selected_index > 0:
                self.selected_index -= 1
            return
        if key == curses.KEY_NPAGE:
            self.selected_index = min(max(0, len(self.list_records) - 1), self.selected_index + 10)
            return
        if key == curses.KEY_PPAGE:
            self.selected_index = max(0, self.selected_index - 10)
            return
        if key in (10, 13, curses.KEY_ENTER):
            if self.list_records:
                self.form_record_id = self.list_records[self.selected_index].record_id
                _curs_set(0)
                self.screen = ScreenID.DETAIL
            return

        if in_search:
            return  # no further hotkeys while composing a search query

        if key in (ord("a"), ord("A")):
            self._enter_form("add")
        elif key in (ord("e"), ord("E")):
            if self.list_records:
                self._enter_form("edit", self.list_records[self.selected_index].record_id)
        elif key in (ord("t"), ord("T")):
            if self.list_records:
                self._enter_transfer(self.list_records[self.selected_index].record_id)
        elif key in (curses.KEY_DC, ord("d"), ord("D")):
            if self.list_records:
                self._delete_selected()
        elif key in (ord("o"), ord("O")):
            cols = [a for _l, a, _w in self.LIST_COLUMNS]
            cur = cols.index(self.sort_column) if self.sort_column in cols else 0
            self.sort_column = cols[(cur + 1) % len(cols)]
            self.sort_reverse = False
            self._refresh_list()
        elif key in (ord("r"), ord("R")):
            self.sort_reverse = not self.sort_reverse
            self._refresh_list()

    # ---- DETAIL -------------------------------------------------------- #

    def screen_detail(self):
        _curs_set(0)
        h, w = self.stdscr.getmaxyx()
        rec = self.store.get(self.form_record_id) if self.form_record_id else None
        box_h, box_w = min(h - 4, len(PhoneLine.FIELDS) + 14), w - 10
        y, x = 2, 5
        draw_box(self.stdscr, y, x, box_h, box_w, style="double", title="LINE DETAIL", attr=self.A_NORMAL)
        if rec is None:
            center_text(self.stdscr, y + box_h // 2, "Record not found", self.A_ERROR, width=w)
            return
        row = y + 2
        for attr, label in PhoneLine.FIELDS:
            safe_addstr(self.stdscr, row, x + 3, f"{label}:", self.A_DIM)
            safe_addstr(self.stdscr, row, x + 22, str(getattr(rec, attr)), self.A_NORMAL)
            row += 1
        safe_addstr(self.stdscr, row, x + 3, "Created:", self.A_DIM)
        safe_addstr(self.stdscr, row, x + 22, rec.created_at, self.A_NORMAL)
        row += 1
        safe_addstr(self.stdscr, row, x + 3, "Last Updated:", self.A_DIM)
        safe_addstr(self.stdscr, row, x + 22, f"{rec.updated_at} by {rec.updated_by_first} {rec.updated_by_last}",
                    self.A_NORMAL)
        row += 2
        safe_addstr(self.stdscr, row, x + 3, f"Ownership History ({len(rec.ownership_history)}):",
                    self.A_DIM | curses.A_BOLD)
        row += 1
        if not rec.ownership_history:
            safe_addstr(self.stdscr, row, x + 5, "(no transfers on record)", self.A_DIM)
        else:
            for t in reversed(rec.ownership_history):
                if row >= y + box_h - 1:
                    break
                line = (f"{t.date}: {t.from_first} {t.from_last} ({t.from_gid}) -> "
                        f"{t.to_first} {t.to_last} ({t.to_gid}) by "
                        f"{t.transferred_by_first} {t.transferred_by_last}")
                safe_addstr(self.stdscr, row, x + 5, line, self.A_DIM)
                row += 1

    def _handle_detail_key(self, key):
        rec = self.store.get(self.form_record_id) if self.form_record_id else None
        if key == 27:
            self.screen = ScreenID.LIST
            self._refresh_list()
        elif key in (ord("e"), ord("E")) and rec:
            self._enter_form("edit", rec.record_id)
        elif key in (ord("t"), ord("T")) and rec:
            self._enter_transfer(rec.record_id)
        elif key in (ord("d"), ord("D"), curses.KEY_DC) and rec:
            if self.confirm(f"Delete line {rec.gid} ({rec.full_name})? This cannot be undone."):
                try:
                    self.store.delete(rec.record_id, self.operator)
                    self.toast("Line deleted.")
                except StoreIOError as e:
                    self.show_error(str(e))
                self.screen = ScreenID.LIST
                self._refresh_list()

    # ---- ADD / EDIT FORM -------------------------------------------------------- #

    def _enter_form(self, mode, record_id=None):
        self.form_mode = mode
        self.form_record_id = record_id
        self.form_field_index = 0
        self.form_error = None
        self.form_editors = {}
        rec = self.store.get(record_id) if record_id else None
        for attr, _label in PhoneLine.FIELDS:
            if attr == "device_os":
                idx = 0 if (rec is None or rec.device_os == "iOS") else 1
                self.form_editors[attr] = ToggleField(["iOS", "Android"], idx)
            else:
                initial = getattr(rec, attr) if rec else ""
                self.form_editors[attr] = LineEditor(initial)
        self.screen = ScreenID.ADD_FORM if mode == "add" else ScreenID.EDIT_FORM
        _curs_set(1)

    def screen_form(self):
        h, w = self.stdscr.getmaxyx()
        box_h = min(h - 2, len(PhoneLine.FIELDS) + 6)
        box_w = min(w - 6, 74)
        y = max(1, h // 2 - box_h // 2)
        x = max(1, w // 2 - box_w // 2)
        title = "ADD NEW LINE" if self.form_mode == "add" else "EDIT LINE"
        draw_box(self.stdscr, y, x, box_h, box_w, style="double", title=title, attr=self.A_NORMAL)
        row = y + 1
        for i, (attr, label) in enumerate(PhoneLine.FIELDS):
            active = i == self.form_field_index
            safe_addstr(self.stdscr, row, x + 2, f"{label}:", self.A_SELECTED if active else self.A_DIM)
            field_widget = self.form_editors[attr]
            field_x = x + 20
            field_w = box_w - 23
            if isinstance(field_widget, ToggleField):
                field_widget.render(self.stdscr, row, field_x, self.A_NORMAL, self.A_SELECTED)
            else:
                field_widget.render(self.stdscr, row, field_x, field_w,
                                     self.A_SELECTED if active else self.A_NORMAL, active=active)
            row += 1
        if self.form_error:
            safe_addstr(self.stdscr, y + box_h - 3, x + 2, self.form_error[:box_w - 4], self.A_ERROR)
        safe_addstr(self.stdscr, y + box_h - 2, x + 2,
                    "Tab/Down next  Shift-Tab/Up prev  Enter/F10 save  Esc cancel", self.A_DIM)
        _curs_set(1)

    def _handle_form_key(self, key):
        fields = PhoneLine.FIELDS
        attr, _label = fields[self.form_field_index]
        field_widget = self.form_editors[attr]
        if key == curses.KEY_DOWN:
            self.form_field_index = (self.form_field_index + 1) % len(fields)
            return
        if key == curses.KEY_UP:
            self.form_field_index = (self.form_field_index - 1) % len(fields)
            return
        if key == curses.KEY_F10:
            self._submit_form()
            return
        result = field_widget.handle_key(key)
        if result == "next":
            self.form_field_index = (self.form_field_index + 1) % len(fields)
        elif result == "prev":
            self.form_field_index = (self.form_field_index - 1) % len(fields)
        elif result == "submit":
            if self.form_field_index == len(fields) - 1:
                self._submit_form()
            else:
                self.form_field_index += 1
        elif result == "cancel":
            if self.confirm("Discard changes and go back?"):
                _curs_set(0)
                self.screen = ScreenID.LIST
                self._refresh_list()

    def _submit_form(self):
        self.form_error = None
        values = {}
        for attr, label in PhoneLine.FIELDS:
            field_widget = self.form_editors[attr]
            val = field_widget.value if isinstance(field_widget, ToggleField) else field_widget.text.strip()
            if not val:
                self.form_error = f"'{label}' is required."
                return
            values[attr] = val
        gid = values["gid"]
        dup = self.store.check_duplicate_gid(gid, exclude_record_id=self.form_record_id)
        if dup:
            if not self.confirm(f"GID '{gid}' already exists on {dup} other line(s). Continue anyway?"):
                return
        try:
            if self.form_mode == "add":
                self.store.add(values, self.operator)
                self.toast("Line added.")
            else:
                self.store.update(self.form_record_id, values, self.operator)
                self.toast("Line updated.")
        except StoreIOError as e:
            self.show_error(str(e))
            return
        _curs_set(0)
        self.screen = ScreenID.LIST
        self._refresh_list()

    # ---- TRANSFER OWNERSHIP -------------------------------------------------------- #

    def _enter_transfer(self, record_id):
        self.transfer_record_id = record_id
        self.transfer_field_index = 0
        self.transfer_editors = {
            "to_gid": LineEditor(""),
            "to_first": LineEditor(""),
            "to_last": LineEditor(""),
            "note": LineEditor(""),
        }
        self.screen = ScreenID.TRANSFER_FORM
        _curs_set(1)

    def screen_transfer_form(self):
        h, w = self.stdscr.getmaxyx()
        rec = self.store.get(self.transfer_record_id)
        box_h, box_w = 12, min(w - 6, 64)
        y, x = h // 2 - box_h // 2, w // 2 - box_w // 2
        draw_box(self.stdscr, y, x, box_h, box_w, style="double", title="TRANSFER OWNERSHIP", attr=self.A_NORMAL)
        if rec is None:
            center_text(self.stdscr, y + box_h // 2, "Record not found", self.A_ERROR, width=w)
            return
        safe_addstr(self.stdscr, y + 1, x + 2, f"Current owner: {rec.full_name} ({rec.gid})", self.A_DIM)
        order = [("to_gid", "New Owner GID"), ("to_first", "New First Name"),
                 ("to_last", "New Last Name"), ("note", "Note (optional)")]
        row = y + 3
        for i, (attr, label) in enumerate(order):
            active = i == self.transfer_field_index
            safe_addstr(self.stdscr, row, x + 2, f"{label}:", self.A_SELECTED if active else self.A_DIM)
            self.transfer_editors[attr].render(self.stdscr, row, x + 22, box_w - 25,
                                                self.A_SELECTED if active else self.A_NORMAL, active=active)
            row += 1
        safe_addstr(self.stdscr, y + box_h - 2, x + 2, "Tab next  Enter confirm(on last)  Esc cancel", self.A_DIM)
        _curs_set(1)

    def _handle_transfer_key(self, key):
        order = ["to_gid", "to_first", "to_last", "note"]
        attr = order[self.transfer_field_index]
        field_widget = self.transfer_editors[attr]
        if key == curses.KEY_DOWN:
            self.transfer_field_index = (self.transfer_field_index + 1) % len(order)
            return
        if key == curses.KEY_UP:
            self.transfer_field_index = (self.transfer_field_index - 1) % len(order)
            return
        result = field_widget.handle_key(key)
        if result == "next":
            self.transfer_field_index = (self.transfer_field_index + 1) % len(order)
        elif result == "prev":
            self.transfer_field_index = (self.transfer_field_index - 1) % len(order)
        elif result == "submit":
            if self.transfer_field_index == len(order) - 1:
                self._submit_transfer()
            else:
                self.transfer_field_index += 1
        elif result == "cancel":
            _curs_set(0)
            self.screen = ScreenID.LIST
            self._refresh_list()

    def _submit_transfer(self):
        to_gid = self.transfer_editors["to_gid"].text.strip()
        to_first = self.transfer_editors["to_first"].text.strip()
        to_last = self.transfer_editors["to_last"].text.strip()
        note = self.transfer_editors["note"].text.strip()
        if not (to_gid and to_first and to_last):
            self.show_error("New Owner GID, First Name and Last Name are all required.")
            return
        if not self.confirm(f"Transfer this line to {to_first} {to_last} ({to_gid})?"):
            return
        try:
            self.store.transfer_ownership(self.transfer_record_id, to_gid, to_first, to_last, note, self.operator)
            self.toast("Ownership transferred.")
        except (KeyError, StoreIOError) as e:
            self.show_error(str(e))
            return
        _curs_set(0)
        self.screen = ScreenID.LIST
        self._refresh_list()

    # ---- REPORTS -------------------------------------------------------- #

    def _enter_reports_filter(self):
        self.reports_field_index = 0
        self.reports_editors = {attr: LineEditor(self.reports_filters.get(attr, ""))
                                 for attr, _ in self.REPORT_FIELDS}
        self.screen = ScreenID.REPORTS_FILTER
        _curs_set(1)

    def screen_reports_filter(self):
        h, w = self.stdscr.getmaxyx()
        box_h = len(self.REPORT_FIELDS) + 6
        box_w = min(w - 6, 60)
        y, x = h // 2 - box_h // 2, w // 2 - box_w // 2
        draw_box(self.stdscr, y, x, box_h, box_w, style="double", title="REPORT FILTERS", attr=self.A_NORMAL)
        row = y + 1
        for i, (attr, label) in enumerate(self.REPORT_FIELDS):
            active = i == self.reports_field_index
            safe_addstr(self.stdscr, row, x + 2, f"{label}:", self.A_SELECTED if active else self.A_DIM)
            self.reports_editors[attr].render(self.stdscr, row, x + 26, box_w - 29,
                                               self.A_SELECTED if active else self.A_NORMAL, active=active)
            row += 1
        safe_addstr(self.stdscr, y + box_h - 2, x + 2,
                    "Blank = no filter. Enter/F10 run. Esc back.", self.A_DIM)
        _curs_set(1)

    def _handle_reports_filter_key(self, key):
        fields = self.REPORT_FIELDS
        attr, _label = fields[self.reports_field_index]
        field_widget = self.reports_editors[attr]
        if key == curses.KEY_DOWN:
            self.reports_field_index = (self.reports_field_index + 1) % len(fields)
            return
        if key == curses.KEY_UP:
            self.reports_field_index = (self.reports_field_index - 1) % len(fields)
            return
        if key == curses.KEY_F10:
            self._run_report()
            return
        result = field_widget.handle_key(key)
        if result == "next":
            self.reports_field_index = (self.reports_field_index + 1) % len(fields)
        elif result == "prev":
            self.reports_field_index = (self.reports_field_index - 1) % len(fields)
        elif result == "submit":
            if self.reports_field_index == len(fields) - 1:
                self._run_report()
            else:
                self.reports_field_index += 1
        elif result == "cancel":
            _curs_set(0)
            self.screen = ScreenID.MAIN_MENU

    def _run_report(self):
        for attr, _label in self.REPORT_FIELDS:
            self.reports_filters[attr] = self.reports_editors[attr].text.strip()
        kwargs = {k: (v if v else None) for k, v in self.reports_filters.items()}
        self.reports_results = self.store.filter_records(**kwargs)
        self.reports_selected = 0
        self.reports_scroll = 0
        _curs_set(0)
        self.screen = ScreenID.REPORTS_RESULT

    def screen_reports_result(self):
        _curs_set(0)
        h, w = self.stdscr.getmaxyx()
        top = 3
        table_h = max(6, h - top - 2)
        draw_box(self.stdscr, top, 1, table_h, w - 2, style="single", title="REPORT RESULTS", attr=self.A_NORMAL)
        active_filters = ", ".join(f"{k}={v}" for k, v in self.reports_filters.items() if v) or "none"
        safe_addstr(self.stdscr, top + 1, 3, f"Filters: {active_filters}", self.A_DIM)
        columns = [(label, cw) for label, _a, cw in self.LIST_COLUMNS]
        rows = [[getattr(rec, a) for _l, a, _w in self.LIST_COLUMNS] for rec in self.reports_results]
        table_top = top + 2
        page_h = max(1, (top + table_h - 1) - table_top)
        if self.reports_selected < self.reports_scroll:
            self.reports_scroll = self.reports_selected
        if self.reports_selected >= self.reports_scroll + page_h:
            self.reports_scroll = self.reports_selected - page_h + 1
        self.reports_scroll = max(0, self.reports_scroll)
        draw_table(self.stdscr, table_top, 3, page_h + 1, w - 6, columns, rows,
                   self.reports_selected, self.reports_scroll, self.A_NORMAL, self.A_DIM, self.A_SELECTED)
        summary = f"{len(self.reports_results)} record(s) matched"
        safe_addstr(self.stdscr, top + table_h + 1, 3, summary, self.A_DIM)

    def _handle_reports_result_key(self, key):
        if key == 27:
            self.screen = ScreenID.MAIN_MENU
            return
        if key in (ord("f"), ord("F")):
            self._enter_reports_filter()
            return
        if key in (ord("x"), ord("X")):
            suggested = os.path.join("snapshots", f"report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xml")
            path = self.prompt_text("EXPORT REPORT (XML) - enter file path", initial=suggested)
            if path:
                try:
                    self.store.export_to(path, records=self.reports_results)
                    self.toast(f"Report exported to {path}")
                except StoreIOError as e:
                    self.show_error(str(e))
            return
        if key in (ord("c"), ord("C")):
            suggested = f"report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
            path = self.prompt_text("EXPORT REPORT (CSV) - enter file path", initial=suggested)
            if path:
                try:
                    self.store.export_filtered_csv(self.reports_results, path)
                    self.toast(f"Report exported to {path}")
                except OSError as e:
                    self.show_error(str(e))
            return
        if key == curses.KEY_DOWN:
            if self.reports_results:
                self.reports_selected = min(len(self.reports_results) - 1, self.reports_selected + 1)
        elif key == curses.KEY_UP:
            self.reports_selected = max(0, self.reports_selected - 1)

    # ---- DASHBOARD -------------------------------------------------------- #

    def screen_dashboard(self):
        _curs_set(0)
        h, w = self.stdscr.getmaxyx()
        stats = self.store.dashboard_stats()
        col_w = max(30, (w - 6) // 2)
        left_x, right_x = 2, 4 + col_w
        y = 2
        box_h = max(10, h - 6)

        draw_box(self.stdscr, y, left_x, box_h, col_w, style="single", title="OVERVIEW", attr=self.A_NORMAL)
        row = y + 1
        safe_addstr(self.stdscr, row, left_x + 2, f"Total Lines: {stats['total']}",
                    self.A_NORMAL | curses.A_BOLD)
        row += 2
        safe_addstr(self.stdscr, row, left_x + 2, f"Added last 7 days:  {stats['added_7d']}", self.A_DIM)
        row += 1
        trend = stats["added_30d"] - stats["added_prev_30d"]
        arrow = ("+" if trend > 0 else ("-" if trend < 0 else "="))
        safe_addstr(self.stdscr, row, left_x + 2,
                    f"Added last 30 days: {stats['added_30d']} ({arrow}{abs(trend)} vs prior 30d)", self.A_DIM)
        row += 1
        safe_addstr(self.stdscr, row, left_x + 2,
                    f"Transfers last 7d/30d: {stats['transfers_7d']} / {stats['transfers_30d']}", self.A_DIM)
        row += 2
        top_prov, top_pct = stats["top_provider_pct"]
        if top_prov:
            safe_addstr(self.stdscr, row, left_x + 2,
                        f"Top provider: {top_prov} ({top_pct}% of fleet)", self.A_DIM)
            row += 1
        multi = stats["multi_line_employees"]
        safe_addstr(self.stdscr, row, left_x + 2, f"Employees with 2+ lines: {len(multi)}", self.A_DIM)
        row += 1
        stale = stats["stale_records"]
        safe_addstr(self.stdscr, row, left_x + 2,
                    f"Stale records (>{STALE_DAYS}d untouched): {len(stale)}", self.A_DIM)
        row += 2

        safe_addstr(self.stdscr, row, left_x + 2, "Device OS Split:", self.A_DIM | curses.A_BOLD)
        row += 1
        row = draw_bar_chart(self.stdscr, row, left_x + 2, col_w - 4,
                              stats["by_os"].most_common(), self.A_SELECTED, self.A_DIM) + 1

        if row < y + box_h - 3:
            safe_addstr(self.stdscr, row, left_x + 2, "Recent Activity:", self.A_DIM | curses.A_BOLD)
            row += 1
            for entry in self.store.tail_log(5):
                if row >= y + box_h - 1:
                    break
                safe_addstr(self.stdscr, row, left_x + 2, _truncate(entry, col_w - 4), self.A_DIM)
                row += 1

        draw_box(self.stdscr, y, right_x, box_h, col_w, style="single", title="BREAKDOWNS", attr=self.A_NORMAL)
        row = y + 1
        safe_addstr(self.stdscr, row, right_x + 2, "Top Cost Centers:", self.A_DIM | curses.A_BOLD)
        row += 1
        row = draw_bar_chart(self.stdscr, row, right_x + 2, col_w - 4,
                              stats["by_cost_center"].most_common(5), self.A_SELECTED, self.A_DIM) + 1
        if row < y + box_h - 8:
            safe_addstr(self.stdscr, row, right_x + 2, "Top Countries:", self.A_DIM | curses.A_BOLD)
            row += 1
            row = draw_bar_chart(self.stdscr, row, right_x + 2, col_w - 4,
                                  stats["by_country"].most_common(5), self.A_SELECTED, self.A_DIM) + 1
        if row < y + box_h - 3:
            safe_addstr(self.stdscr, row, right_x + 2, "Top Device Models:", self.A_DIM | curses.A_BOLD)
            row += 1
            row = draw_bar_chart(self.stdscr, row, right_x + 2, col_w - 4,
                                  stats["by_model"].most_common(5), self.A_SELECTED, self.A_DIM) + 1
        footer = f"Snapshots on disk: {self.store.snapshot_count()}  |  Log size: {self.store.log_file_size()}B"
        safe_addstr(self.stdscr, y + box_h - 1, right_x + 2, _truncate(footer, col_w - 4), self.A_DIM)

    # ---- ACTIVITY LOG -------------------------------------------------------- #

    def screen_activity_log(self):
        _curs_set(0)
        h, w = self.stdscr.getmaxyx()
        top = 3
        box_h = max(6, h - top - 2)
        draw_box(self.stdscr, top, 1, box_h, w - 2, style="single",
                 title="ACTIVITY LOG (most recent first)", attr=self.A_NORMAL)
        entries = self.store.tail_log(box_h - 2)
        row = top + 1
        for entry in entries:
            safe_addstr(self.stdscr, row, 3, _truncate(entry, w - 6), self.A_DIM)
            row += 1
        if not entries:
            center_text(self.stdscr, top + box_h // 2, "No activity recorded yet", self.A_DIM, width=w)

    # ---- HELP -------------------------------------------------------- #

    def screen_help(self):
        _curs_set(0)
        h, w = self.stdscr.getmaxyx()
        box_h, box_w = len(self.HELP_TEXT) + 4, min(w - 6, 70)
        y, x = h // 2 - box_h // 2, w // 2 - box_w // 2
        draw_box(self.stdscr, y, x, box_h, box_w, style="double", title="HELP", attr=self.A_NORMAL)
        for i, line in enumerate(self.HELP_TEXT):
            safe_addstr(self.stdscr, y + 2 + i, x + 2, line, self.A_DIM)

    # ---- IMPORT / EXPORT (invoked from main menu) -------------------------------------------------------- #

    def _do_import(self):
        path = self.prompt_text("IMPORT - enter file path")
        if not path:
            return
        try:
            new_lines = self.store.load_from(path)
        except (SchemaValidationError, RecordParseError) as e:
            self.show_error(f"Import failed:\n{e}")
            return
        if not self.confirm(f"Replace current {len(self.store.lines)} record(s) with "
                             f"{len(new_lines)} from file?"):
            return
        try:
            self.store.replace_all(new_lines, self.operator)
        except StoreIOError as e:
            self.show_error(str(e))
            return
        self.toast(f"Imported {len(new_lines)} record(s).")

    def _do_export(self):
        suggested = os.path.join("snapshots", f"export_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xml")
        path = self.prompt_text("EXPORT - enter file path", initial=suggested)
        if not path:
            return
        try:
            self.store.export_to(path)
        except StoreIOError as e:
            self.show_error(str(e))
            return
        self.toast(f"Exported to {path}")

    # ---- key dispatch -------------------------------------------------------- #

    def _handle_login_key(self, key):
        idx = self._login_index
        editor = self._login_editors[idx]
        result = editor.handle_key(key)
        if result == "next":
            self._login_index = (idx + 1) % 2
        elif result == "prev":
            self._login_index = (idx - 1) % 2
        elif result == "submit":
            if idx == 0:
                self._login_index = 1
            else:
                first = self._login_editors[0].text.strip()
                last = self._login_editors[1].text.strip()
                if first and last:
                    self.operator = (first, last)
                    _curs_set(0)
                    self.screen = ScreenID.MAIN_MENU

    def _handle_menu_key(self, key):
        c = chr(key).upper() if 0 <= key < 256 else ""
        for hk, _label, target in self.MENU_ITEMS:
            if c != hk:
                continue
            if hk == "I":
                self._do_import()
            elif hk == "X":
                self._do_export()
            elif hk == "Q":
                self.running = False
            elif hk == "A":
                self._enter_form("add")
            elif target in (ScreenID.LIST, ScreenID.SEARCH):
                self.screen = target
                self.search_query = ""
                self._refresh_list()
            elif target == ScreenID.REPORTS_FILTER:
                self._enter_reports_filter()
            elif target:
                self.screen = target
            return

    def _handle_key(self, key):
        self.message = None
        if self.screen == ScreenID.SPLASH:
            if key != -1:
                self.screen = ScreenID.OPERATOR_LOGIN
            return
        if self.screen == ScreenID.OPERATOR_LOGIN:
            self._handle_login_key(key)
            return
        if self.screen == ScreenID.MAIN_MENU:
            self._handle_menu_key(key)
            return
        if self.screen in (ScreenID.LIST, ScreenID.SEARCH):
            self._handle_list_key(key)
            return
        if self.screen == ScreenID.DETAIL:
            self._handle_detail_key(key)
            return
        if self.screen in (ScreenID.ADD_FORM, ScreenID.EDIT_FORM):
            self._handle_form_key(key)
            return
        if self.screen == ScreenID.TRANSFER_FORM:
            self._handle_transfer_key(key)
            return
        if self.screen == ScreenID.REPORTS_FILTER:
            self._handle_reports_filter_key(key)
            return
        if self.screen == ScreenID.REPORTS_RESULT:
            self._handle_reports_result_key(key)
            return
        if self.screen in (ScreenID.DASHBOARD, ScreenID.ACTIVITY_LOG, ScreenID.HELP):
            if key in (27, ord("q"), ord("Q")):
                self.screen = ScreenID.MAIN_MENU
            return


# ===================================================================== #
# ENTRY POINT
# ===================================================================== #

def main(stdscr):
    store = InventoryStore()
    app = TUIApp(stdscr, store)
    app.run()


# ===================================================================== #
# HEADLESS SMOKE TEST (no curses required)
# ===================================================================== #

def run_selftest():
    import shutil
    import tempfile

    tmp = tempfile.mkdtemp(prefix="phoneinv_selftest_")
    try:
        store = InventoryStore(
            snapshot_dir=os.path.join(tmp, "snapshots"),
            log_path=os.path.join(tmp, "logs", "changes.log"),
        )
        operator = ("Test", "Operator")
        fields = dict(
            gid="E0001", first_name="Jane", last_name="Doe", area="EMEA", country="Germany",
            cost_center="CC-1", plan_data="10GB", plan_voice="Unlimited", device_os="iOS",
            device_brand="Apple", device_model="iPhone 15", provider="Vodafone",
        )
        line = store.add(fields, operator)
        assert len(store.list_all()) == 1, "add() failed"
        assert store.get(line.record_id) is not None, "get() failed"

        fields2 = dict(fields, gid="E0002", first_name="Mark", last_name="Lee", device_os="Android")
        store.add(fields2, operator)
        assert len(store.list_all()) == 2, "second add() failed"

        store.update(line.record_id, {"plan_data": "20GB"}, operator)
        assert store.get(line.record_id).plan_data == "20GB", "update() failed"

        store.transfer_ownership(line.record_id, "E0099", "New", "Owner", "unit test", operator)
        updated = store.get(line.record_id)
        assert updated.gid == "E0099", "transfer_ownership did not update gid"
        assert len(updated.ownership_history) == 1, "ownership_history not recorded"
        assert updated.ownership_history[0].from_gid == "E0001", "transfer history from_gid wrong"

        dup = store.check_duplicate_gid("E0099")
        assert dup == 1, "check_duplicate_gid failed"

        results = store.search("Lee")
        assert len(results) == 1 and results[0].gid == "E0002", "search() failed"

        filtered = store.filter_records(country="Germany")
        assert len(filtered) == 2, "filter_records() failed"

        snap = store.last_snapshot_path
        assert snap and os.path.exists(snap), "autosave snapshot missing"
        reloaded = store.load_from(snap)
        assert len(reloaded) == 2, "round-trip record count mismatch"
        reloaded_rec = next(r for r in reloaded if r.record_id == line.record_id)
        assert reloaded_rec.gid == "E0099", "round-trip gid mismatch"
        assert len(reloaded_rec.ownership_history) == 1, "round-trip lost ownership history"
        assert reloaded_rec.ownership_history[0].to_first == "New", "round-trip transfer field wrong"

        deleted = store.delete(line.record_id, operator)
        assert deleted and len(store.list_all()) == 1, "delete() failed"

        bad_path = os.path.join(tmp, "bad_root.xml")
        with open(bad_path, "w", encoding="utf-8") as f:
            f.write("<not_phone_inventory></not_phone_inventory>")
        try:
            store.load_from(bad_path)
            raise AssertionError("expected SchemaValidationError for wrong root tag")
        except SchemaValidationError:
            pass

        bad_path2 = os.path.join(tmp, "bad_field.xml")
        with open(bad_path2, "w", encoding="utf-8") as f:
            f.write('<phone_inventory version="1"><line record_id="x"><gid>1</gid></line></phone_inventory>')
        try:
            store.load_from(bad_path2)
            raise AssertionError("expected RecordParseError for missing fields")
        except RecordParseError:
            pass

        bad_path3 = os.path.join(tmp, "bad_os.xml")
        line_fields = "".join(f"<{a}>{v}</{a}>" for a, v in fields.items())
        line_fields_bad_os = line_fields.replace("<device_os>iOS</device_os>", "<device_os>WindowsPhone</device_os>")
        with open(bad_path3, "w", encoding="utf-8") as f:
            f.write(f'<phone_inventory version="1"><line record_id="y" created_at="{_now_iso()}" '
                     f'updated_at="{_now_iso()}">{line_fields_bad_os}</line></phone_inventory>')
        try:
            store.load_from(bad_path3)
            raise AssertionError("expected RecordParseError for invalid device_os")
        except RecordParseError:
            pass

        assert os.path.exists(store.log_path), "log file not created"
        with open(store.log_path, encoding="utf-8") as f:
            log_contents = f.read()
        for action in ("CREATE", "UPDATE", "TRANSFER", "DELETE"):
            assert action in log_contents, f"log missing {action} entry"
        tail = store.tail_log(2)
        assert len(tail) == 2, "tail_log() failed"

        stats = store.dashboard_stats()
        assert stats["total"] == 1, "dashboard total wrong after delete"
        assert stats["by_os"]["Android"] == 1, "dashboard by_os wrong"

        print("ALL SELFTESTS PASSED")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        try:
            run_selftest()
        except AssertionError as e:
            print(f"SELFTEST FAILED: {e}", file=sys.stderr)
            sys.exit(1)
        sys.exit(0)

    try:
        curses.wrapper(main)
    except Exception:
        try:
            curses.endwin()
        except curses.error:
            pass
        traceback.print_exc()
        sys.exit(1)
