"""JSON document validation and exports; no CAN or firmware dependencies."""

import base64
import copy
import csv
import io
import json
import os
from pathlib import Path
import re
import tempfile
from datetime import datetime, timezone
from itertools import chain

from .engineering import (
    PROJECTS, READY_FOR_REVIEW, TOPIC_ENTRY_GROUPS, current_review_complete, format_rows, linked_test_ids, service_codes,
    validate_engineering_data, validate_formal_reviews,
)


SCHEMA_VERSION = 3
COLUMNS = (
    ("id", "ID"), ("type", "Type"), ("contents", "Contents"),
    ("acceptance", "Acceptance criteria"), ("linked_test", "Linked test"),
    ("project_variants", "Project variants"), ("state", "State"),
)
FORMAT_COLUMNS = (
    ("offset", "Byte offset"), ("length", "Bytes"), ("name", "Field"),
    ("value", "Value / encoding"), ("notes", "Notes"),
)
WORKING_PROJECT_PATH = Path(__file__).resolve().parents[1] / "project_management" / "project_management.json"
REQUIREMENT_IMAGE_MAX_EDGE = 1600
REQUIREMENT_IMAGE_MAX_BYTES = 12 * 1024 * 1024
STATES = ("Released", "In Work", "Obsolete")
REQUIREMENT_STATE_CHOICES = {
    "In Work": ("In Work", READY_FOR_REVIEW, "Obsolete"),
    READY_FOR_REVIEW: (READY_FOR_REVIEW, "In Work"),
    "Released": ("Released", "In Work"),
    "Obsolete": ("Obsolete", "In Work"),
}
LEGACY_STATES = {"Draft": "In Work", "In review": "In Work", "Approved": "Released", "Retired": "Obsolete"}
TYPES = ("Requirement", "Information", "Heading")
COMMUNICATION_FIELDS = ("id", "section", "title", "type", "project_variants", "state",
                        "contents", "acceptance", "source", "revision")
DID_REQUIREMENT_CONTEXT = ("ecu", "did", "service", "project_variants", "data_length")


def communication_projects(row):
    return [part.strip().upper() for part in row["project_variants"].split(",") if part.strip()]


def blank_did(ecu, did, name, service="22"):
    return {
        "ecu": ecu.strip(), "did": did.strip().upper().removeprefix("0X"),
        "service": ", ".join(service_codes(service)), "name": name.strip(),
        "data_length": "TBD", "notes": "", "project_variants": "", "requirements": [],
    }


def blank_requirement(number, contents="TBD"):
    return {
        "id": str(number), "type": "Requirement", "contents": contents,
        "acceptance": "", "linked_test": "", "revision": "1",
        "project_variants": "", "state": "In Work", "format": [],
    }


def requirement_state_choices(row):
    if row["type"] == "Requirement":
        state = row["state"]
        choices = REQUIREMENT_STATE_CHOICES[state]
        if state == READY_FOR_REVIEW and current_review_complete(int(row["revision"]), row.get("formal_reviews", [])):
            return (*choices, "Released")
        return choices
    return STATES


def change_requirement_state(row, state):
    if state not in requirement_state_choices(row):
        raise ValueError(f"Entry {row['id']} cannot move from {row['state']} to {state}.")
    updated = dict(row, state=state)
    if state == READY_FOR_REVIEW and row["state"] != state:
        revision = int(row["revision"]) + 1
        review = {"revision": revision, "decisions": {}, "comments": []}
        updated.update(revision=str(revision), formal_reviews=[*row.get("formal_reviews", []), review])
    return updated


def apply_requirement_review(row, reviews):
    updated = dict(row, formal_reviews=reviews)
    _validate_requirement_review(updated)
    return updated


def _validate_requirement_review(row):
    if row["type"] != "Requirement":
        if "formal_reviews" in row or row["state"] == READY_FOR_REVIEW:
            raise ValueError(f"Entry {row['id']}: formal review applies to requirements.")
        return
    if "formal_reviews" in row and not row["formal_reviews"]:
        raise ValueError(f"Entry {row['id']}: formal review history cannot be empty.")
    validate_formal_reviews(row["id"], int(row["revision"]), row["state"],
                            row.get("formal_reviews", []), "Released")


def requirement_image_data(attachment):
    encoded = attachment["png"]
    if not isinstance(encoded, str) or len(encoded) > (REQUIREMENT_IMAGE_MAX_BYTES + 2) // 3 * 4:
        raise ValueError("The attachment exceeds the supported image size.")
    try:
        data = base64.b64decode(encoded, validate=True)
    except ValueError as error:
        raise ValueError("The attachment has invalid image data.") from error
    if len(data) < 33 or not data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"):
        raise ValueError("The attachment must contain a PNG image.")
    width = int.from_bytes(data[16:20], "big")
    height = int.from_bytes(data[20:24], "big")
    if (len(data) > REQUIREMENT_IMAGE_MAX_BYTES or not 1 <= width <= REQUIREMENT_IMAGE_MAX_EDGE
            or not 1 <= height <= REQUIREMENT_IMAGE_MAX_EDGE):
        raise ValueError("The attachment exceeds the supported image size.")
    return data, width, height


def _validate_requirement_images(row):
    images = row.get("images", [])
    if not isinstance(images, list) or (images and row["type"] == "Heading"):
        raise ValueError(f"Entry {row['id']} has invalid image attachments.")
    for attachment in images:
        if (not isinstance(attachment, dict) or set(attachment) != {"name", "png"}
                or not isinstance(attachment["name"], str) or not attachment["name"].strip()):
            raise ValueError(f"Entry {row['id']} has an invalid image attachment.")
        requirement_image_data(attachment)


def next_requirement_id(project, reserved_ids=()):
    identifiers = (row["id"] for snapshot in [*project["history"], project]
                   for rows in [*(snapshot.get(group, []) for group in TOPIC_ENTRY_GROUPS),
                                *(did["requirements"] for did in snapshot["dids"])]
                   for row in rows)
    return 1 + max((int(identifier) for identifier in chain(identifiers, reserved_ids)
                    if re.fullmatch(r"[1-9][0-9]*", identifier)),
                   default=0)


def validate_project(project):
    required = {"schema_version", "title", "dids", "history"}
    optional = {"legacy_v1", "catalog", "test_cases", *TOPIC_ENTRY_GROUPS}
    if not isinstance(project, dict) or set(project) - optional != required:
        raise ValueError("Expected a SpecLink project with schema_version, title, dids and history.")
    if type(project["schema_version"]) is not int or project["schema_version"] != SCHEMA_VERSION:
        raise ValueError("Unsupported project schema version.")
    if not isinstance(project["title"], str) or not project["title"].strip():
        raise ValueError("Project title is required.")
    if not isinstance(project["dids"], list) or not isinstance(project["history"], list):
        raise ValueError("DIDs and history must be lists.")
    identities, ids = set(), set()
    for did in project["dids"]:
        fields = {"ecu", "did", "service", "name", "data_length", "notes", "project_variants"}
        if not isinstance(did, dict) or set(did) != fields | {"requirements"}:
            raise ValueError("A DID has missing or unsupported fields.")
        if any(not isinstance(did[field], str) for field in fields):
            raise ValueError("DID fields must be text.")
        if not did["ecu"].strip() or not did["name"].strip():
            raise ValueError("Every DID needs an ECU and name.")
        if not re.fullmatch(r"[0-9A-F]{4}", did["did"]):
            raise ValueError("DID must contain four hexadecimal digits, for example F151.")
        services = service_codes(did["service"])
        if any(not re.fullmatch(r"[0-9A-F]{2}", code) for code in services) or len(services) != len(set(services)):
            raise ValueError("Enter distinct two-digit hexadecimal services, for example 22, 2E.")
        for code in services:
            identity = (did["ecu"].strip().casefold(), code, did["did"])
            if identity in identities:
                raise ValueError("Duplicate ECU / service / DID combination.")
            identities.add(identity)
        if did["data_length"] != "TBD" and not re.fullmatch(r"0|[1-9][0-9]*", did["data_length"]):
            raise ValueError("Data length must be a nonnegative byte count or TBD.")
        if not isinstance(did["requirements"], list):
            raise ValueError("Requirements must be a list.")
        for row in did["requirements"]:
            fields = {field for field, _ in COLUMNS} | {"revision"}
            if not isinstance(row, dict) or set(row) - {"catalog_layout", "formal_reviews", "images"} != fields | {"format"}:
                raise ValueError("A requirement has missing or unsupported fields.")
            if any(not isinstance(row[field], str) for field in fields):
                raise ValueError("Requirement fields must be text.")
            identifier = row["id"]
            if not re.fullmatch(r"[1-9][0-9]*", identifier) or identifier in ids:
                raise ValueError("IDs must be positive whole numbers and unique across the project.")
            ids.add(identifier)
            if row["state"] not in REQUIREMENT_STATE_CHOICES or row["type"] not in TYPES:
                raise ValueError(f"Entry {identifier} has an invalid state or type.")
            has_wire_table = row["type"] == "Requirement" and (row["format"] or row.get("catalog_layout"))
            if not row["contents"].strip() and not has_wire_table:
                raise ValueError(f"Entry {identifier} needs contents.")
            if not re.fullmatch(r"[1-9][0-9]*", row["revision"]):
                raise ValueError(f"Entry {identifier} needs a positive whole-number revision.")
            _validate_requirement_review(row)
            _validate_requirement_images(row)
            if row["type"] == "Heading" and (
                    len(row["contents"].splitlines()) != 1 or row["format"] or row.get("catalog_layout")):
                raise ValueError(f"Entry {identifier}: a heading needs a one-line title without a format.")
            if row["type"] != "Requirement" and row["linked_test"].strip():
                raise ValueError(f"Clear the linked test for entry {identifier}.")
            if "catalog_layout" in row and (not isinstance(row["catalog_layout"], str)
                                            or row["format"]):
                raise ValueError(f"Entry {identifier} must use one catalog layout or a local table.")
            if not isinstance(row["format"], list):
                raise ValueError(f"Entry {identifier} needs a list of format rows.")
            for field_row in row["format"]:
                if (not isinstance(field_row, dict) or set(field_row) != {key for key, _ in FORMAT_COLUMNS}
                        or any(not isinstance(value, str) for value in field_row.values())):
                    raise ValueError(f"Entry {identifier} has an invalid format row.")
    for group, label in TOPIC_ENTRY_GROUPS.items():
        _validate_topic_entries(project.get(group, []), label, ids)
    validate_engineering_data(project)
    for event in project["history"]:
        if not isinstance(event, dict) or set(event) - {"catalog", "test_cases", *TOPIC_ENTRY_GROUPS} != {"saved_at_utc", "title", "dids"}:
            raise ValueError("Invalid saved revision history.")
        if not isinstance(event["saved_at_utc"], str):
            raise ValueError("History timestamp must be text.")
        snapshot = {key: value for key, value in event.items() if key != "saved_at_utc"}
        validate_project(dict(snapshot, schema_version=SCHEMA_VERSION, history=[]))
    return project


def _validate_topic_entries(entries, label, ids):
    if not isinstance(entries, list):
        raise ValueError(f"{label} entries must be a list.")
    for row in entries:
        if (not isinstance(row, dict) or set(row) - {"formal_reviews", "images"} != set(COMMUNICATION_FIELDS)
                or any(not isinstance(row[field], str) for field in COMMUNICATION_FIELDS)):
            raise ValueError(f"Invalid {label} entry fields.")
        identifier = row["id"]
        if not re.fullmatch(r"[1-9][0-9]*", identifier) or identifier in ids:
            raise ValueError("IDs must be positive whole numbers and unique across the project.")
        ids.add(identifier)
        if row["type"] not in TYPES[:2] or row["state"] not in REQUIREMENT_STATE_CHOICES:
            raise ValueError(f"Entry {identifier} has an invalid state or type.")
        variants = communication_projects(row)
        if not variants or len(variants) != len(set(variants)) or not set(variants) <= set(PROJECTS):
            raise ValueError(f"Entry {identifier} needs distinct SpecLink project variants.")
        required_text = ("section", "title", "contents")
        if row["type"] == "Requirement":
            required_text += ("acceptance",)
        if any(not row[field].strip() for field in required_text):
            raise ValueError(f"Entry {identifier} needs {', '.join(required_text)}.")
        if not re.fullmatch(r"[1-9][0-9]*", row["revision"]):
            raise ValueError(f"Entry {identifier} needs a positive whole-number revision.")
        _validate_requirement_review(row)
        _validate_requirement_images(row)


def migrate_v1(project):
    """Keep the original document and map its IDs across all revision snapshots."""
    ids = {}
    reserved = set()
    next_number = 1

    def number(key):
        nonlocal next_number
        if key not in ids:
            while str(next_number) in reserved:
                next_number += 1
            ids[key] = str(next_number)
            next_number += 1
        return ids[key]

    def catalog(old_dids):
        dids = []
        for old in old_dids:
            did = blank_did(old["ecu"], old["did"], old["name"], old["service"])
            did.update(data_length=old["data_length"], notes=old["notes"])
            rows = did["requirements"]
            by_id, formats = {}, {}
            identity = (did["ecu"].casefold(), did["did"], did["service"])
            for entry in old["requirements"]:
                old_id = entry["id"].strip()
                if old_id in by_id:
                    raise ValueError("Duplicate requirement ID in version 1 project.")
                row = blank_requirement(number(("entry", old_id)), entry["statement"])
                row.update(acceptance=entry["acceptance"], state=LEGACY_STATES[entry["status"]],
                           revision=entry["revision"], linked_test="" if entry["tests"] == "TBD" else entry["tests"])
                rows.append(row)
                by_id[old_id] = row
                formats[entry["category"].casefold()] = row
            for key, label in (("request", "Request format"), ("response", "Response format")):
                if not old[key]:
                    continue
                row = formats.get(label.casefold())
                if row is None:
                    row = blank_requirement(number((identity, key)), label)
                    row["type"] = "Information"
                    rows.append(row)
                row["format"] = copy.deepcopy(old[key])
            for key, fields in (("sessions", ("session", "condition", "outcome", "response")),
                                ("nrcs", ("service", "condition", "nrc", "response"))):
                labels = {"session": "Session", "condition": "Condition", "outcome": "Outcome",
                          "response": "Response", "service": "Service", "nrc": "NRC"}
                for index, case in enumerate(old[key]):
                    details = "\n".join(f"{labels[field]}: {case[field]}" for field in fields if case[field])
                    row = by_id.get(case["requirement"])
                    if row is None:
                        row = blank_requirement(number((identity, key, index)), details or labels[fields[0]])
                        row["type"] = "Information"
                        rows.append(row)
                    else:
                        row["contents"] += "\n\n" + details
            dids.append(did)
        return dids

    try:
        for snapshot in [*project["history"], project]:
            for did in snapshot["dids"]:
                for row in did["requirements"]:
                    old_id = row["id"].strip()
                    if re.fullmatch(r"[1-9][0-9]*", old_id):
                        reserved.add(old_id)
                        ids[("entry", old_id)] = old_id
        history = [{"saved_at_utc": event["saved_at_utc"], "title": event["title"],
                    "dids": catalog(event["dids"])} for event in project["history"]]
        migrated = {"schema_version": SCHEMA_VERSION, "title": project["title"],
                    "dids": catalog(project["dids"]), "history": history, "legacy_v1": project}
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("Invalid version 1 SpecLink project.") from error
    return migrated


def load_project(path):
    with Path(path).open(encoding="utf-8") as stream:
        project = json.load(stream)
    if isinstance(project, dict) and type(project.get("schema_version")) is int and project["schema_version"] == 1:
        project = migrate_v1(project)
    elif isinstance(project, dict) and type(project.get("schema_version")) is int and project["schema_version"] == 2:
        try:
            for snapshot in [*project["history"], project]:
                for did in snapshot["dids"]:
                    for row in did["requirements"]:
                        row["state"] = LEGACY_STATES[row.pop("status")]
                        if row.pop("section_heading", False):
                            row["type"] = "Heading"
            project["schema_version"] = SCHEMA_VERSION
        except (KeyError, TypeError, AttributeError) as error:
            raise ValueError("Invalid version 2 SpecLink project.") from error
    return validate_project(project)


def atomic_write(path, text):
    """Replace only after a complete UTF-8 write to the destination directory."""
    path = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=path.parent,
                                         prefix=f".{path.name}.", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def _indexed_requirements(snapshot):
    records = {
        row["id"]: (row, tuple(did[key] for key in DID_REQUIREMENT_CONTEXT), format_rows(snapshot, row))
        for did in snapshot["dids"] for row in did["requirements"]
    }
    records.update({row["id"]: (row, (group,), []) for group in TOPIC_ENTRY_GROUPS for row in snapshot.get(group, [])})
    return records


def _requirement_specification(record):
    row, context, fields = record
    specification = {key: value for key, value in row.items()
                     if key not in {"state", "revision", "formal_reviews"}}
    return specification, context, fields


def _check_requirement_release(current, previous):
    row = current[0]
    original = previous[0] if previous else None
    if original is not None:
        old_reviews = original.get("formal_reviews", [])
        new_reviews = row.get("formal_reviews", [])
        if len(new_reviews) < len(old_reviews):
            raise ValueError(f"Entry {row['id']}: preserve previous formal review rounds.")
        for index, old_review in enumerate(old_reviews):
            new_review = new_reviews[index]
            was_open = index == len(old_reviews) - 1 and original["state"] == READY_FOR_REVIEW
            if (new_review["revision"] != old_review["revision"]
                    or (not was_open and new_review["decisions"] != old_review["decisions"])):
                raise ValueError(f"Entry {row['id']}: preserve previous formal review decisions.")
    if row["type"] != "Requirement" or row["state"] not in ("Released", READY_FOR_REVIEW):
        return
    if (original and original["type"] == "Requirement" and
            original["state"] == row["state"] == "Released"):
        if (row["revision"] == original["revision"]
                and _requirement_specification(current) == _requirement_specification(previous)):
            return
    if not row.get("formal_reviews"):
        raise ValueError(f"Entry {row['id']}: release requires all three formal reviews.")
    if original and (int(row["revision"]) < int(original["revision"]) or
                     (original["state"] != READY_FOR_REVIEW and row["revision"] == original["revision"])):
        raise ValueError(f"Entry {row['id']}: return the requirement to In Work and submit a new review, "
                         "including changes to its DID context or referenced format.")


def _retains_requirement_id(row):
    return row["state"] in ("Released", "Obsolete") or row.get("formal_reviews")


def protected_requirement_ids(project):
    return {row["id"] for snapshot in [*project["history"], project]
            for rows in [*(snapshot.get(group, []) for group in TOPIC_ENTRY_GROUPS),
                         *(did["requirements"] for did in snapshot["dids"])]
            for row in rows if _retains_requirement_id(row)}


def released_requirement_ids(project):
    return {identifier for identifier, (row, _, _) in _indexed_requirements(project).items()
            if row["state"] == "Released"}


def validate_released_catalog_formats(project, candidate):
    for did in project["dids"]:
        for row in did["requirements"]:
            if (row["type"] == "Requirement" and row["state"] == "Released" and row.get("catalog_layout")
                    and format_rows(project, row) != format_rows(candidate, row)):
                raise ValueError(f"Entry {row['id']}: return the released requirement to In Work before "
                                 "changing its referenced format.")


def _version_requirements(saved, baseline, confirmed_deletions):
    current = _indexed_requirements(saved)
    previous_records = {}
    # Acceptance and review history keep an ID reserved after its state changes.
    for snapshot in baseline["history"]:
        previous_records.update(_indexed_requirements(snapshot))
    baseline_records = _indexed_requirements(baseline)
    previous_records.update(baseline_records)
    protected_ids = protected_requirement_ids(baseline)
    # A previously archived row can remain absent from the current catalog.
    for identifier in baseline_records.keys() - current.keys():
        if baseline_records[identifier][0]["state"] == "Released":
            raise ValueError(f"Preserve accepted ID {identifier}. Save the entry in In Work before deleting it.")
        if identifier in protected_ids and identifier not in confirmed_deletions:
            raise ValueError(f"Preserve accepted ID {identifier}; set its state to Obsolete instead of deleting or renaming it.")
    for identifier, record in current.items():
        previous = previous_records.get(identifier)
        _check_requirement_release(record, previous)
        if identifier not in protected_ids:
            continue
        row = record[0]
        original = previous[0]
        # Formal decisions reference the revision assigned when review opened.
        has_review_revision = row["type"] == "Requirement" and row["state"] in ("Released", READY_FOR_REVIEW)
        if (not has_review_revision and (row["state"] != original["state"]
                                        or _requirement_specification(record) != _requirement_specification(previous))
                and int(row["revision"]) <= int(original["revision"])):
            row["revision"] = str(int(original["revision"]) + 1)


def save_project(path, project, baseline=None, *, confirmed_requirement_deletions=()):
    validate_project(project)
    saved = copy.deepcopy(project)
    if baseline is not None:
        previously_approved = {case["id"] for case in baseline.get("test_cases", [])
                               if case.get("state") == "Approved"}
        missing_approved = previously_approved - {case["id"] for case in saved.get("test_cases", [])}
        if missing_approved:
            raise ValueError(f"{', '.join(sorted(missing_approved))}: save the test case in In Work before deleting it.")
        for case in saved.get("test_cases", []):
            if (case.get("state") == "Approved" and case["id"] not in previously_approved
                    and not case.get("formal_reviews")):
                raise ValueError(f"{case['id']}: approval requires all three formal reviews.")
        catalog, previous_catalog = project.get("catalog"), baseline.get("catalog")
        if catalog and previous_catalog and catalog["id"] == previous_catalog["id"] and (
                catalog != previous_catalog and catalog["revision"] <= previous_catalog["revision"]):
            raise ValueError("Catalog changes require a higher catalog revision.")

        _version_requirements(saved, baseline, confirmed_requirement_deletions)
        keys = ("title", "dids", "catalog", "test_cases", *TOPIC_ENTRY_GROUPS)
        if any(baseline.get(key) != project.get(key) for key in keys):
            snapshot = {key: copy.deepcopy(baseline[key]) for key in keys if key in baseline}
            saved["history"].append(dict(snapshot, saved_at_utc=datetime.now(timezone.utc).isoformat()))
    atomic_write(path, json.dumps(saved, indent=2, ensure_ascii=False) + "\n")
    return saved


def format_table(fields):
    """Build display rows from stored offsets, lengths and values."""
    include_notes = any(field["notes"] for field in fields)
    headings = ("Byte(s)", "Field", "Value / encoding")
    if include_notes:
        headings += ("Notes",)
    rows = []
    for field in fields:
        offset, length = field["offset"], field["length"]
        try:
            first, count = int(offset), int(length)
            if first < 0 or count < 1:
                raise ValueError
        except ValueError:
            position = f"{offset} / {length} bytes"
        else:
            position = str(first) if count == 1 else f"{first}\u2013{first + count - 1}"

        value = field["value"]
        words = value.split()
        if words and all(re.fullmatch(r"(?:0[xX])?(?:[0-9a-fA-F]{2})+", word) for word in words):
            value = "0x" + "".join(word.upper().removeprefix("0X") for word in words)
        row = (position, field["name"], value)
        rows.append(row + (field["notes"],) if include_notes else row)
    return headings, rows


def markdown_export(project):
    validate_project(project)

    def cell(value):
        return (value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                .replace("|", "&#124;").replace("\r", "").replace("\n", "<br>"))

    lines = [f"# {cell(project['title'])}", ""]
    for did in project["dids"]:
        services = ", ".join(f"0x{code}" for code in service_codes(did["service"]))
        lines.extend([f"## {cell(did['ecu'])} / 0x{did['did']} / Services {services} \u2014 {cell(did['name'])}",
                      "", f"DID data: {did['data_length']} bytes", "",
                      f"Project variants: {cell(did['project_variants']) or 'none'}", "", cell(did["notes"]), ""])
        for row in did["requirements"]:
            lines.extend([f"### {row['id']} \u00b7 {row['type']}", ""])
            if row["contents"].strip():
                lines.extend([cell(row["contents"]), ""])
            for key, label in COLUMNS:
                if row["type"] == "Heading" and key in ("project_variants", "state"):
                    continue
                if key not in ("id", "type", "contents") and row[key]:
                    lines.append(f"- **{label}**: {cell(row[key])}")
            cases = linked_test_ids(project, row["id"])
            if cases:
                lines.append(f"- **Test cases**: {cell(', '.join(cases))}")
            lines.append("")
            fields = format_rows(project, row)
            if fields:
                headings, rows = format_table(fields)
                lines.extend(["| " + " | ".join(headings) + " |",
                              "| " + " | ".join("---" for _ in headings) + " |"])
                lines.extend("| " + " | ".join(cell(value) for value in field_row) + " |"
                             for field_row in rows)
                lines.append("")
    for group, heading in TOPIC_ENTRY_GROUPS.items():
        if project.get(group):
            lines.extend([f"## {heading}", ""])
        for row in project.get(group, []):
            lines.extend([f"### {row['id']} · {cell(row['title'])}", "", cell(row["contents"]), ""])
            for key, label in (("section", "Topic"), ("type", "Type"), ("project_variants", "Projects"),
                               ("state", "State"), ("revision", "Revision"), ("acceptance", "Acceptance criteria"),
                               ("source", "Sources")):
                if row[key]:
                    lines.append(f"- **{label}** {cell(row[key])}")
            cases = linked_test_ids(project, row["id"])
            if cases:
                lines.append(f"- **Test cases**: {cell(', '.join(cases))}")
            lines.append("")
    return "\n".join(lines)


def csv_export(project):
    validate_project(project)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["ECU", "DID", "Service", *[label for _, label in COLUMNS]])
    for did in project["dids"]:
        for row in did["requirements"]:
            values = dict(row)
            values["linked_test"] = ", ".join(filter(None, [*linked_test_ids(project, row["id"]), row["linked_test"]]))
            fields = format_rows(project, row)
            if fields:
                headings, rows = format_table(fields)
                table = [" | ".join(headings), *(" | ".join(field_row) for field_row in rows)]
                contents = values["contents"]
                values["contents"] = (contents + "\n\n" if contents.strip() else "") + "\n".join(table)
            if row["type"] == "Heading":
                values["project_variants"] = ""
                values["state"] = ""
            else:
                values["project_variants"] = row["project_variants"] or did["project_variants"]
            cells = [did["ecu"], did["did"], did["service"], *[values[key] for key, _ in COLUMNS]]
            writer.writerow(["'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value
                             for value in cells])
    for group in TOPIC_ENTRY_GROUPS:
        for row in project.get(group, []):
            contents = f"{row['section']} — {row['title']}\n{row['contents']}"
            if row["source"]:
                contents += "\nSources\n" + row["source"]
            tests = ", ".join(linked_test_ids(project, row["id"]))
            cells = [row["project_variants"], "", "", row["id"], row["type"], contents,
                     row["acceptance"], tests, row["project_variants"], row["state"]]
            writer.writerow(["'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value
                             for value in cells])
    return output.getvalue()
