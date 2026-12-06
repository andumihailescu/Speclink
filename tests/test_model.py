import copy
import csv
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app.engineering import case_snapshot, format_rows, linked_case_reports, requirement_projects, uds_step_text
from app.model import (blank_did, blank_requirement, csv_export,
                                        load_project, markdown_export,
                                        save_project, validate_project)
from project_fixture import diagnostic_workspace


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.project = diagnostic_workspace()

    def test_uds_step_text_labels_responses_and_preserves_named_parameters(self):
        self.assertEqual(uds_step_text("22 f1 51", "62 f1 51 $major"),
                         ("Send a physically addressed UDS request:\n\n$22 $F1 $51",
                          "Expect positive response:\n\n$62 $F1 $51 $major"))
        self.assertEqual(uds_step_text("22 F1 51", "7F 22 31")[1],
                         "Expect negative response:\n\n$7F $22 $31")
        self.assertEqual(uds_step_text("3E 80", "No response")[1], "Expect no response.")
        self.assertEqual(uds_step_text("22 F1 86", "62 F1 86 ??")[1],
                         "Expect positive response:\n\n$62 $F1 $86 $XX\n\n"
                         "$XX matches any one byte. Response length must match the pattern.")

    def test_sample_distinguishes_data_and_uds_lengths_and_in_work_state(self):
        did = self.project["dids"][0]
        self.assertEqual(did["data_length"], "5")
        headings = [row for row in did["requirements"] if row["type"] == "Heading"]
        self.assertEqual([row["contents"] for row in headings],
                         ["Positive response", "Sessions", "Security", "Functionality", "Negative response codes"])
        self.assertTrue(all(row["type"] == "Heading" for row in headings))
        rows = [row for row in did["requirements"] if row["type"] == "Requirement"]
        self.assertEqual([row["id"] for row in rows], [str(number) for number in range(1, 10)])
        self.assertEqual(sum(int(row["length"]) for row in format_rows(self.project, rows[1])), 3)
        self.assertEqual(sum(int(row["length"]) for row in format_rows(self.project, rows[2])), 8)
        self.assertEqual({row["state"] for row in rows}, {"In Work"})
        for row, phrase in zip(rows[3:], ("Default Session", "Extended Session", "SecurityAccess",
                                         "running firmware", "NRC 0x13", "NRC 0x31")):
            self.assertIn(phrase, row["contents"])
        self.assertEqual(did["project_variants"], "DCM120, SCM110")

    def test_case_and_historical_run_validate_stored_automation(self):
        project = self.project
        case = project["test_cases"][0]
        malformed_step = {"action": "uds", "title": "Read software version", "request": "22 F1", "expected": "62 ZZ"}
        case["automation_steps"] = [malformed_step]
        with self.assertRaisesRegex(ValueError, "TC-001: Automation step 1"):
            validate_project(project)
        snapshot = {key: copy.deepcopy(value) for key, value in case.items() if key != "runs"}
        del case["automation_steps"]
        case["runs"].append({"timestamp": "2026-11-24T12:00:00Z", "build": "Virtual fixture",
                             "verdict": "Blocked", "actual": "Fixture offline", "evidence": "Test note",
                             "catalog": "None", "specification": snapshot})
        with self.assertRaisesRegex(ValueError, "TC-001: Automation step 1"):
            validate_project(project)
        snapshot["automation_steps"][0]["expected"] = "7F 22 13"
        validate_project(project)

    def test_round_trip_all_tables_and_history(self):
        baseline = copy.deepcopy(self.project)
        self.project["dids"][0]["requirements"][1]["contents"] += " Updated."
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "project.json"
            saved = save_project(target, self.project, baseline)
            self.assertEqual(load_project(target), saved)
        self.assertEqual(saved["history"][0]["dids"], baseline["dids"])
        self.assertEqual(self.project["history"], [])

    def test_formal_review_validation_blocks_approval_without_current_decisions(self):
        baseline = copy.deepcopy(self.project)
        case = self.project["test_cases"][0]
        case["state"] = "Approved"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.json"
            with self.assertRaisesRegex(ValueError, "all three formal reviews"):
                save_project(path, self.project, baseline)
            self.assertFalse(path.exists())

        case["state"] = "Ready for review"
        with self.assertRaisesRegex(ValueError, "current revision"):
            validate_project(self.project)
        decisions = {"embedded_engineer": "Reviewed", "test_engineer": "Reviewed", "owner": "Rejected"}
        case["formal_reviews"] = [{"revision": case["revision"], "decisions": decisions, "comments": []}]
        validate_project(self.project)
        case["state"] = "Approved"
        with self.assertRaisesRegex(ValueError, "all three reviewers"):
            validate_project(self.project)
        decisions["owner"] = "Reviewed"
        validate_project(self.project)
        case["revision"] += 1
        with self.assertRaisesRegex(ValueError, "current revision"):
            validate_project(self.project)

    def test_requirement_links_keep_latest_relevant_report_per_applicable_case(self):
        first, second = self.project["test_cases"][:2]
        requirement_id = first["requirements"][0]
        second["requirements"] = [requirement_id]
        self.project["test_cases"] = [first, second]

        def record(case, verdict, *, requirements=None):
            snapshot = case_snapshot(case)
            if requirements is not None:
                snapshot["requirements"] = requirements
            case["runs"].append(dict(project="DCM120", verdict=verdict, build="Synthetic", specification=snapshot))

        def result():
            return {case["id"]: run["verdict"] if run else None for case, run in
                    linked_case_reports(self.project, "DCM120", requirement_id)}

        record(first, "Pass", requirements=[])
        self.assertEqual(result(), {first["id"]: None, second["id"]: None})
        record(first, "Pass")
        self.assertEqual(result(), {first["id"]: "Pass", second["id"]: None})
        record(second, "Inconclusive")
        self.assertEqual(result(), {first["id"]: "Pass", second["id"]: "Inconclusive"})
        record(first, "Blocked")
        record(second, "Fail")
        record(first, "Pass", requirements=[])
        self.assertEqual(result(), {first["id"]: "Blocked", second["id"]: "Fail"})

    def test_failed_replace_preserves_old_file_and_cleans_temp(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "project.json"
            target.write_text("original", encoding="utf-8")
            with patch("app.model.os.replace", side_effect=OSError("Disk unavailable")):
                with self.assertRaises(OSError):
                    save_project(target, self.project)
            self.assertEqual(target.read_text(encoding="utf-8"), "original")
            self.assertEqual(list(Path(directory).iterdir()), [target])

    def test_invalid_did_duplicate_identity_and_duplicate_requirement(self):
        for mutation in (
            lambda p: p["dids"][0].update(did="F15Z"),
            lambda p: p["dids"].append(copy.deepcopy(p["dids"][0])),
            lambda p: p["dids"][0]["requirements"].append(copy.deepcopy(p["dids"][0]["requirements"][1])),
        ):
            candidate = copy.deepcopy(self.project)
            mutation(candidate)
            with self.assertRaises(ValueError):
                validate_project(candidate)

    def test_same_did_can_belong_to_different_ecu_and_service(self):
        self.project["dids"].extend([blank_did("SCM110", "0xf151", "Version"), blank_did("DCM120", "F151", "Write", "2E")])
        validate_project(self.project)

    def test_invalid_types_unknown_schema_and_unknown_fields_are_rejected(self):
        for mutation in (
            lambda p: p.update(schema_version=True),
            lambda p: p.update(schema_version=999),
            lambda p: p.update(extra="authored data"),
            lambda p: p["dids"][0].update(data_length=5),
            lambda p: p["catalog"]["definitions"][0]["positive"][0].update(extra="data"),
            lambda p: p["dids"][0]["requirements"][1].update(revision="0"),
            lambda p: p["dids"][0]["requirements"][1].update(state="PASS"),
        ):
            candidate = copy.deepcopy(self.project)
            mutation(candidate)
            with self.assertRaises(ValueError):
                validate_project(candidate)

    def test_invalid_id_information_link_and_history_are_rejected(self):
        for change in ({"id": "DCM-DRAFT-1"}, {"type": "Information", "linked_test": "case.md"}):
            candidate = copy.deepcopy(self.project)
            candidate["dids"][0]["requirements"][1].update(change)
            with self.assertRaises(ValueError):
                validate_project(candidate)
        self.project["history"] = [{"saved_at_utc": "date", "title": "old", "dids": [{"did": "F151"}]}]
        with self.assertRaises(ValueError):
            validate_project(self.project)

    def test_v1_import_preserves_tables_cases_history_and_original_content(self):
        entry = {"id": "DCM-DRAFT-F151-001", "category": "Request format",
                 "statement": "Read F151.", "acceptance": "", "status": "Approved",
                 "source": "Original source", "method": "Test", "rationale": "Original rationale",
                 "tests": "case.md", "evidence": "Original evidence", "revision": "1",
                 "change_reason": "Original reason"}
        old = {"ecu": "DCM120", "did": "F151", "service": "22", "name": "Version",
               "data_length": "5", "notes": "", "requirements": [entry, dict(entry, id="1", category="Functionality")],
               "request": [{"offset": "0", "length": "1", "name": "SID", "value": "22", "notes": ""}],
               "response": [], "sessions": [{"session": "Default", "condition": "Valid read",
                   "outcome": "Positive", "response": "62 F1 51", "requirement": entry["id"], "source": ""}],
               "nrcs": [{"service": "22", "condition": "Bad length", "nrc": "13",
                         "response": "7F 22 13", "requirement": "TBD", "source": ""}]}
        legacy = {"schema_version": 1, "title": "Legacy", "dids": [old],
                  "history": [{"title": "Prior", "dids": [copy.deepcopy(old)], "saved_at_utc": "before"}]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.json"
            path.write_text(json.dumps(legacy), encoding="utf-8")
            migrated = load_project(path)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), legacy)
            self.assertEqual(migrated["legacy_v1"], legacy)
            first, numeric, second = migrated["dids"][0]["requirements"]
            self.assertEqual(numeric["id"], "1")
            self.assertNotEqual(first["id"], numeric["id"])
            self.assertEqual(first["id"], migrated["history"][0]["dids"][0]["requirements"][0]["id"])
            self.assertEqual(first["format"], old["request"])
            self.assertEqual(first["linked_test"], "case.md")
            self.assertIn("Session: Default", first["contents"])
            self.assertIn("NRC: 13", second["contents"])
            self.assertEqual(second["type"], "Information")
            save_project(path, migrated, migrated)
            self.assertEqual(load_project(path), migrated)
            candidate = copy.deepcopy(migrated)
            del candidate["dids"][0]["requirements"][0]
            with self.assertRaisesRegex(ValueError, "Preserve accepted ID"):
                save_project(path, candidate, migrated)

    def test_v2_migration_converts_headings_and_states_in_history(self):
        legacy = copy.deepcopy(self.project)
        legacy["schema_version"] = 2
        rows = legacy["dids"][0]["requirements"]
        for row in rows:
            del row["state"]
            row["status"] = "Draft"
        rows[0].update(type="Information", section_heading=True, status="In review")
        rows[1]["status"] = "Approved"
        rows[2]["status"] = "Retired"
        legacy["history"].append(dict(saved_at_utc="before", title=legacy["title"],
                                      dids=copy.deepcopy(legacy["dids"]), catalog=legacy["catalog"],
                                      test_cases=legacy["test_cases"]))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "v2.json"
            path.write_text(json.dumps(legacy), encoding="utf-8")
            migrated = load_project(path)
        for snapshot in (migrated, migrated["history"][0]):
            rows = snapshot["dids"][0]["requirements"]
            self.assertEqual(rows[0]["type"], "Heading")
            self.assertEqual([row["state"] for row in rows[:3]], ["In Work", "Released", "Obsolete"])
            self.assertNotIn("section_heading", rows[0])

    def test_bundled_dids_have_matching_layouts_and_test_coverage(self):
        from app.model import WORKING_PROJECT_PATH
        project = load_project(WORKING_PROJECT_PATH)
        cases = project["test_cases"]
        entries = {did["did"]: did for did in project["dids"]}
        self.assertEqual(sum(did["did"] == "F190" for did in project["dids"]), 1)
        self.assertEqual(entries["F190"]["service"], "22, 2E")
        self.assertEqual(entries["F151"]["requirements"][0]["id"], "1")
        self.assertEqual(entries["F151"]["project_variants"], "DCM120, SCM110, LMCU100, RXU01")
        for item in project["catalog"]["definitions"]:
            self.assertEqual(set(item["variants"]), {"DCM120", "SCM110", "LMCU100", "RXU01"})
        self.assertEqual(requirement_projects(entries["F151"], {"project_variants": "LMCU"}),
                         {"LMCU100"})
        operations = (
            ("F151", "f151-read", 3, 8),
            ("F186", "f186-read", 3, 4),
            ("F190", "f190-read", 3, 20),
            ("F190", "f190-write", 20, 3),
        )
        for did, prefix, request_length, response_length in operations:
            with self.subTest(operation=prefix):
                rows = entries[did]["requirements"]
                for message, size in (("request", request_length), ("positive", response_length)):
                    fields = format_rows(project, {"catalog_layout": f"{prefix}:{message}"})
                    self.assertEqual(sum(int(field["length"]) for field in fields), size)
                if did == "F190":
                    service = "22" if prefix.endswith("-read") else "2E"
                    operation = "Read" if service == "22" else "Write"
                    start = next(i for i, row in enumerate(rows)
                                 if row["contents"] == f"{operation} requirements (SID 0x{service})")
                    sections = [row["contents"] for row in rows[start + 1:] if row["type"] == "Heading"]
                    self.assertEqual(sections[:2], ["Sessions", "Security access"])
                    self.assertIn("Negative response codes (NRCs)", sections)
                    if service == "2E":
                        self.assertEqual(sections[2], "Functionality")
                        continue
                request_index = next(i for i, row in enumerate(rows)
                                     if row.get("catalog_layout") == f"{prefix}:request")
                self.assertEqual(rows[request_index - 1]["contents"], "Request format")
                self.assertIn(f"exactly {response_length} bytes", rows[request_index - 2]["acceptance"])
                positive_index = next(i for i, row in enumerate(rows)
                                      if row.get("catalog_layout") == f"{prefix}:positive")
                self.assertEqual(rows[positive_index - 1]["contents"], "Positive response format")
                for index, size in ((request_index, request_length), (positive_index, response_length)):
                    self.assertEqual(sum(int(field["length"]) for field in format_rows(project, rows[index])), size)
                if did == "F190":
                    self.assertLess(positive_index, start)
                    continue
                self.assertEqual(rows[positive_index + 1]["contents"], "Sessions")
                security_index = next(i for i, row in enumerate(rows) if row["contents"] == "Security access")
                sessions = [row["id"] for row in rows[positive_index + 2:security_index]]
                self.assertEqual(sessions, ["5"] if did == "F151" else ["41", "42"])
                self.assertIn("without a security unlock", rows[security_index + 1]["contents"])
                self.assertEqual(rows[security_index + 2]["contents"], "Functionality")
                self.assertTrue(any(row["contents"] == "Negative response codes (NRCs)" for row in rows))
        from app.engineering import build_test_script, duplicate_automated_case, requirement_variant_index
        variants = requirement_variant_index(dict(project, communication=[
            row for row in project["communication"] if row["state"] != "Obsolete"]))
        required = {(identifier, variant) for identifier, names in variants.items() for variant in names}
        covered = {(identifier, variant) for case in cases
                   for identifier in case["requirements"] for variant in case["project_variants"]}
        self.assertEqual(covered, required)
        self.assertEqual(len(cases), 36)
        for case in cases:
            self.assertIsNone(duplicate_automated_case(case, cases))
            self.assertTrue(case.get("automation_steps"), case["id"])
            for project_name in case["project_variants"]:
                exported = build_test_script(project, case, project_name)
                self.assertEqual(exported["case"]["id"], case["id"])
                self.assertEqual(exported["case"]["revision"], case["revision"])
                self.assertEqual(exported["project"], project_name)
        timing = next(case for case in cases if case["id"] == "TC-006")["automation_steps"]
        suppressed = next(i for i, step in enumerate(timing) if step.get("request") == "3E 80")
        self.assertEqual(timing[suppressed]["expected"], "No response")
        self.assertEqual(timing[suppressed + 2]["expected"], "62 F1 86 03")
        positive = next(i for i, step in enumerate(timing) if step.get("request") == "3E 00")
        self.assertEqual(timing[positive]["expected"], "7E 00")
        self.assertEqual(timing[positive + 2]["expected"], "62 F1 86 03")
        self.assertEqual(timing[-1]["expected"], "62 F1 86 01")
        expected_checks = {
            "TC-018": {"3E 01": "7F 3E 12", "3E 81": "7F 3E 12"},
            "TC-033": {"3E 00": "7E 00"},
            "TC-034": {"3E 80": "No response"},
            "TC-035": {"3E": "7F 3E 13", "3E 00 00": "7F 3E 13", "3E 80 00": "7F 3E 13"},
            "TC-036": {"3E 00 00": "7F 3E 13", "3E 01": "7F 3E 12"},
        }
        for identifier, expected in expected_checks.items():
            steps = next(case for case in cases if case["id"] == identifier)["automation_steps"]
            actual = {step["request"]: step["expected"] for step in steps
                      if step.get("request", "").startswith("3E")}
            self.assertEqual(actual, expected)
        expiry = next(case for case in cases if case["id"] == "TC-036")["automation_steps"]
        self.assertEqual(sum(step.get("expected") == "62 F1 86 01" for step in expiry), 2)

    def test_shared_case_uses_requirement_variants_and_identifies_project_copies(self):
        from app.engineering import (build_test_script, case_in_project, duplicate_automated_case,
                                     requirement_variant_index)
        case = {"id": "TC-001", "revision": 1, "title": "Read firmware", "requirements": ["1"],
                "preconditions": "Use an isolated bench.", "steps": "Read F151.", "expected": "Read the version.",
                "automation_steps": [{"action": "uds", "title": "Read version", "request": "22 F1 51",
                                      "expected": "62 F1 51 00 01 00 30 1A"}]}
        did = blank_did("DCM120", "F151", "Software version")
        did["requirements"].append(blank_requirement("1", "Read software version."))
        did["project_variants"] = "DCM120, SCM110"
        project = {"dids": [did]}
        variants = requirement_variant_index(project)
        self.assertTrue(case_in_project(case, "SCM110", variants))
        self.assertFalse(case_in_project(case, "RXU01", variants))
        self.assertEqual(build_test_script(project, case, "SCM110")["case"]["project_variants"],
                         ["DCM120", "SCM110"])
        with self.assertRaises(ValueError):
            build_test_script(project, case, "RXU01")
        copy_of_case = dict(case, id="TC-002", project_variants=["SCM110"])
        self.assertEqual(duplicate_automated_case(copy_of_case, [case]), "TC-001")
        different_procedure = dict(copy_of_case, preconditions="Start in Extended Session.")
        self.assertIsNone(duplicate_automated_case(different_procedure, [case]))

    def test_communication_validation_history_and_exports(self):
        from app.model import WORKING_PROJECT_PATH, next_requirement_id
        project = load_project(WORKING_PROJECT_PATH)
        rows = project["communication"]
        self.assertTrue(any(row["type"] == "Requirement" for row in rows))
        self.assertTrue(any(row["type"] == "Information" and row["state"] == "Obsolete" for row in rows))
        reserved_ids = [
            int(row["id"])
            for snapshot in [*project["history"], project]
            for entries in [snapshot.get("communication", []), *(did["requirements"] for did in snapshot["dids"])]
            for row in entries
        ]
        self.assertEqual(next_requirement_id(project), max(reserved_ids) + 1)
        invalid = copy.deepcopy(project)
        invalid["communication"][0]["id"] = project["dids"][0]["requirements"][0]["id"]
        with self.assertRaisesRegex(ValueError, "unique"):
            validate_project(invalid)
        exported = markdown_export(project)
        self.assertIn("## Communication", exported)
        self.assertIn("7E1#0322F151", exported)
        self.assertIn("Radio-to-CAN route table", csv_export(project))
        baseline = copy.deepcopy(project)
        baseline["communication"][0]["state"] = "Released"
        changed = copy.deepcopy(baseline)
        changed["communication"][0]["title"] += " reviewed"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "communication.json"
            saved = save_project(path, changed, baseline)
            self.assertEqual(load_project(path), saved)
            self.assertEqual(int(saved["communication"][0]["revision"]),
                             int(baseline["communication"][0]["revision"]) + 1)
            self.assertEqual(saved["history"][-1]["communication"], baseline["communication"])
            changed["communication"].pop(0)
            with self.assertRaisesRegex(ValueError, "Preserve accepted ID"):
                save_project(path, changed, baseline)

    def test_working_project_stores_shared_requirements_once(self):
        from app.model import WORKING_PROJECT_PATH, communication_projects
        project = load_project(WORKING_PROJECT_PATH)
        self.assertEqual([did["did"] for did in project["dids"]], ["F151", "F186", "F190"])
        variant_scope = {
            "24": "SCM110, LMCU100, RXU01",
            "57": "SCM110, LMCU100, RXU01",
            "115": "DCM120",
            "116": "DCM120",
            "117": "DCM120",
        }
        for did in project["dids"]:
            for entry in did["requirements"]:
                if entry["type"] == "Requirement":
                    self.assertEqual(entry["project_variants"], variant_scope.get(entry["id"], did["project_variants"]))
        by_id = {row["id"]: row for row in project["communication"]}
        self.assertNotIn("75", by_id)
        self.assertNotIn("94", by_id)
        for identifier in ("74", "96"):
            self.assertEqual(communication_projects(by_id[identifier]), ["DCM120", "RXU01"])
        f186 = next(did for did in project["dids"] if did["did"] == "F186")
        timeout = next(row for row in f186["requirements"] if row["id"] == "17")
        self.assertEqual(timeout["project_variants"], "DCM120, SCM110, LMCU100, RXU01")
        self.assertIn("TesterPresent", timeout["acceptance"])

    def test_working_project_places_nrcs_with_their_request_service(self):
        from app.model import WORKING_PROJECT_PATH

        project = load_project(WORKING_PROJECT_PATH)
        expected = {
            "F151": {"4", "8", "9", "36"},
            "F186": {"19", "20", "46"},
            "F190": {"24", "25", "29", "30", "63"},
        }
        for did in project["dids"]:
            heading = None
            service = None
            found = set()
            for entry in did["requirements"]:
                if entry["type"] == "Heading":
                    heading = entry["contents"]
                    if heading.startswith(("Read requirements", "Write requirements")):
                        service = heading
                elif heading == "Negative response codes (NRCs)":
                    found.add(entry["id"])
                    self.assertIn("NRC", entry["contents"])
                    if did["did"] == "F190":
                        self.assertEqual(service, "Read requirements (SID 0x22)" if entry["id"] in {"24", "25"}
                                         else "Write requirements (SID 0x2E)")
            self.assertEqual(found, expected[did["did"]])

    def test_multi_service_did_rejects_overlapping_pages_and_unlisted_layouts(self):
        from app.model import WORKING_PROJECT_PATH
        project = load_project(WORKING_PROJECT_PATH)
        candidate = copy.deepcopy(project)
        candidate["dids"].append(blank_did("DCM120", "F190", "VIN write", "2E"))
        with self.assertRaisesRegex(ValueError, "Duplicate ECU / service / DID"):
            validate_project(candidate)
        vin = next(did for did in project["dids"] if did["did"] == "F190")
        vin["service"] = "22"
        request = next(row for row in vin["requirements"] if row.get("catalog_layout") == "f190-read:request")
        request["catalog_layout"] = "f190-write:request"
        with self.assertRaisesRegex(ValueError, "catalog layout must match"):
            validate_project(project)

    def test_accepted_revision_requires_stable_id_and_generates_higher_revision(self):
        baseline = copy.deepcopy(self.project)
        baseline["dids"][0]["requirements"][1]["state"] = "Released"
        self.project = copy.deepcopy(baseline)
        row = self.project["dids"][0]["requirements"][1]
        row["contents"] += " Updated."
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.json"
            saved = save_project(path, self.project, baseline)
            self.assertEqual(saved["history"][0]["dids"][0]["requirements"][1]["revision"], "1")
            self.assertEqual(saved["dids"][0]["requirements"][1]["revision"], "2")
            row["id"] = "100"
            for case in self.project["test_cases"]:
                case["requirements"] = [link for link in case["requirements"] if link != "1"]
            with self.assertRaisesRegex(ValueError, "Preserve accepted ID"):
                save_project(path, self.project, baseline)

    def test_markdown_exports_all_dids_and_escapes_cells(self):
        self.project["dids"][0]["requirements"][1]["acceptance"] = "A | B\n<script>"
        self.project["dids"].append(blank_did("SCM110", "F151", "Version"))
        output = markdown_export(self.project)
        for text in ("### 2 \u00b7 Requirement", "### 3 \u00b7 Requirement", "Byte(s)", "| 0 | Positive response SID | 0x62 |",
                     "| 1\u20132 | DID echo | 0xF151 |", "| 3 | Major | uint_be |", "NRC 0x13", "SCM110", "A &#124; B<br>&lt;script&gt;"):
            self.assertIn(text, output)
        heading_section = output.split("### 10 \u00b7 Heading", 1)[1].split("### ", 1)[0]
        self.assertIn("Positive response", heading_section)
        self.assertNotIn("**State**", heading_section)

    def test_csv_keeps_multiline_values_and_neutralizes_formulas(self):
        self.project["dids"][0]["requirements"][1]["acceptance"] = '=formula,\n"quoted"'
        rows = list(csv.reader(io.StringIO(csv_export(self.project))))
        self.assertEqual(len(rows), 15)
        self.assertEqual(rows[1][-1], "")
        self.assertEqual(rows[2][-1], "In Work")
        self.assertIn('\'=formula,\n"quoted"', rows[2])
        self.assertEqual(self.project["dids"][0]["requirements"][1]["acceptance"][0], "=")

    def test_previously_released_id_is_protected_after_in_work_save_and_reload(self):
        baseline = copy.deepcopy(self.project)
        baseline["dids"][0]["requirements"][1]["state"] = "Released"
        self.project = copy.deepcopy(baseline)
        self.project["dids"][0]["requirements"][1].update(state="In Work")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.json"
            save_project(path, self.project, baseline)
            reloaded = load_project(path)
            candidate = copy.deepcopy(reloaded)
            del candidate["dids"][0]["requirements"][1]
            for case in candidate["test_cases"]:
                case["requirements"] = [link for link in case["requirements"] if link != "1"]
            with self.assertRaisesRegex(ValueError, "Preserve accepted ID"):
                save_project(path, candidate, reloaded)
            self.assertEqual(load_project(path), reloaded)

    def test_accepted_owner_identity_changes_are_revisioned(self):
        baseline = copy.deepcopy(self.project)
        for row in baseline["dids"][0]["requirements"]:
            row["state"] = "Released"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.json"
            for field, value in (("ecu", "SCM110"), ("did", "F152"), ("service", "2E")):
                candidate = copy.deepcopy(baseline)
                candidate["dids"][0][field] = value
                if field in ("did", "service"):
                    candidate["catalog"]["definitions"][0][field] = value
                    candidate["catalog"]["revision"] += 1
                saved = save_project(path, candidate, baseline)
                self.assertEqual(saved["history"][0]["dids"], baseline["dids"])
                self.assertTrue(all(row["revision"] == "2" for row in saved["dids"][0]["requirements"]))

    def test_catalog_update_protects_accepted_format_and_preserves_snapshot(self):
        baseline = copy.deepcopy(self.project)
        baseline["dids"][0]["requirements"][3]["state"] = "Released"
        candidate = copy.deepcopy(baseline)
        candidate["catalog"]["definitions"][0]["positive"][0]["name"] = "Major release"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.json"
            with self.assertRaisesRegex(ValueError, "higher catalog revision"):
                save_project(path, candidate, baseline)
            candidate["catalog"]["revision"] += 1
            saved = save_project(path, candidate, baseline)
            self.assertEqual(load_project(path), saved)
            self.assertEqual(saved["history"][0]["catalog"], baseline["catalog"])
            self.assertIn("Major release", markdown_export(saved))

        candidate["dids"][0]["requirements"][3]["type"] = "Information"
        with self.assertRaisesRegex(ValueError, "test links"):
            validate_project(candidate)


if __name__ == "__main__":
    unittest.main()
