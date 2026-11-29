"""Bounded checklist request validation against the canonical template."""
import base64
import binascii
import hashlib
import json
import re
from datetime import date, datetime
from pathlib import Path
from uuid import UUID

from backend.shiftly.identity.contracts import IdentityError

TEMPLATE = json.loads(Path(__file__).with_name("template.json").read_text(encoding="utf-8"))
ITEM_IDS = tuple(item["id"] for section in TEMPLATE["sections"] for item in section["items"])
NOTE_IDS = tuple(field["id"] for section in TEMPLATE["sections"] for field in section["noteFields"])
TASTING_LIMITS = {"flavor": 120, "consistency": 300, "notes": 600}
DRAFT_KEYS = ("checkedIds", "notes", "tastings")
WALKTHROUGHS = {"opening": "Opening", "midday": "Midday", "closing": "Closing"}


def walkthrough(value):
    if not isinstance(value, str) or value not in (*WALKTHROUGHS, "daily"):
        invalid("Walkthrough must be opening, midday, closing, or an existing legacy daily walkthrough.")
    return value


def invalid(message):
    raise IdentityError("invalid", message)


def day(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        invalid("Date must be YYYY-MM-DD.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        invalid("Date must be a valid calendar day.")


def empty():
    return {
        "checkedIds": [],
        "shift": "",
        "notes": dict.fromkeys(NOTE_IDS, ""),
        "tastings": [dict.fromkeys(TASTING_LIMITS, "") for _ in range(3)],
    }


def shape(value, keys, message):
    if not isinstance(value, dict) or set(value) != set(keys):
        invalid(message)


def bounded_text(value, maximum, label):
    if not isinstance(value, str) or len(value) > maximum or "\x00" in value:
        invalid(f"{label} must be text of at most {maximum} characters.")
    try:
        value.encode("utf-8")
    except UnicodeError:
        invalid(f"{label} must be valid text.")
    return value


CONTEXT_KEYS = ("expectedStoreId", "date", "walkthrough", "version", "requestId")


def context(fields):
    selected = fields["expectedStoreId"]
    if type(selected) is not int or not 1 <= selected <= 2**63 - 1:
        invalid("Expected store ID must be a positive integer.")
    version = fields["version"]
    if type(version) is not int or not 0 <= version < 2**53 - 1:
        invalid("Checklist version must be a nonnegative integer.")
    request_id = uuid(fields["requestId"], "Request ID")
    return selected, day(fields["date"]), walkthrough(fields["walkthrough"]), version, request_id


def uuid(value, label="Report ID"):
    try:
        if not isinstance(value, str) or len(value) != 36:
            raise ValueError
        return str(UUID(value))
    except ValueError:
        invalid(f"{label} must be a UUID.")


def fingerprint(*payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def submission(fields):
    shape(fields, (*DRAFT_KEYS, *CONTEXT_KEYS), "Invalid checklist request fields.")
    selected, daily_date, kind, version, request_id = context(fields)
    checked = fields["checkedIds"]
    if (not isinstance(checked, list) or len(checked) > len(ITEM_IDS)
            or any(not isinstance(item, str) or item not in ITEM_IDS for item in checked)
            or len(set(checked)) != len(checked)):
        invalid("Checked IDs must be distinct items in the daily checklist.")
    notes = fields["notes"]
    shape(notes, NOTE_IDS, "All checklist note fields are required.")
    tastings = fields["tastings"]
    if not isinstance(tastings, list) or len(tastings) != 3:
        invalid("Exactly three tasting entries are required.")
    for tasting in tastings:
        shape(tasting, TASTING_LIMITS, "Invalid tasting fields.")
    data = {
        "checkedIds": [item for item in ITEM_IDS if item in checked],
        "notes": {key: bounded_text(notes[key], 2000, key) for key in NOTE_IDS},
        "tastings": [
            {key: bounded_text(entry[key], maximum, key) for key, maximum in TASTING_LIMITS.items()}
            for entry in tastings
        ],
    }
    return selected, daily_date, kind, version, request_id, data


def completion(fields):
    shape(fields, CONTEXT_KEYS, "Invalid checklist completion request fields.")
    selected, daily_date, kind, version, request_id = context(fields)
    return selected, daily_date, kind, version, request_id


def report_cursor(value):
    if value is None:
        return None
    try:
        if not isinstance(value, str) or len(value) > 160 or not re.fullmatch(r"[A-Za-z0-9_-]+", value):
            raise ValueError
        decoded = json.loads(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4)))
        if not isinstance(decoded, list) or len(decoded) != 3:
            raise ValueError
        checklist_date, timestamp, report_id = decoded
        if not isinstance(timestamp, str) or len(timestamp) > 40:
            raise ValueError
        completed_at = datetime.fromisoformat(timestamp)
        if completed_at.tzinfo is None:
            raise ValueError
        return day(checklist_date), completed_at, uuid(report_id)
    except (ValueError, TypeError, UnicodeError, binascii.Error, RecursionError, IdentityError):
        invalid("Invalid checklist report cursor.")


def encode_cursor(checklist_date, completed_at, report_id):
    payload = json.dumps([checklist_date.isoformat(), completed_at.isoformat(), str(report_id)], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(payload).decode().rstrip("=")
