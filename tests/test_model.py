import copy
import csv
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app.engineering import (FORMAL_REVIEWERS, READY_FOR_REVIEW, case_snapshot, format_rows, linked_case_reports,
                             requirement_projects, uds_step_text)
from app.model import (apply_requirement_review, blank_did, blank_requirement, change_requirement_state,
                       csv_export, load_project, markdown_export, save_project, validate_project)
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

    def test_requirements_release_only_on_a_current_formal_review(self):
        project = self.project
        project["communication"] = [
            {"id": "30", "section": "CAN", "title": "Synthetic timing", "type": "Requirement",
             "project_variants": "DCM120", "state": "In Work", "contents": "Report the timing.",
             "acceptance": "Capture timestamp.", "source": "Fixture", "revision": "1"}
        ]
        accepted = dict.fromkeys(FORMAL_REVIEWERS, "Reviewed")
        for component in ("Diagnostic", "Communication"):
            with self.subTest(component=component), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "project.json"

                def rows(document):
                    return document["dids"][0]["requirements"] if component == "Diagnostic" else document["communication"]

                baseline = copy.deepcopy(project)
                index = 1 if component == "Diagnostic" else 0
                initial = rows(baseline)[index]
                candidate = copy.deepcopy(baseline)
                rows(candidate)[index]["state"] = "Released"
                with self.assertRaisesRegex(ValueError, "all three formal reviews"):
                    save_project(path, candidate, baseline)
                self.assertFalse(path.exists())

                pending = change_requirement_state(initial, READY_FOR_REVIEW)
                rejected = dict(pending["formal_reviews"][0], comments=["Clarify the measurement."],
                                decisions=dict(accepted, owner="Rejected"))
                rows(candidate)[index] = apply_requirement_review(pending, [rejected])
                self.assertEqual(rows(candidate)[index]["state"], READY_FOR_REVIEW)
                with self.assertRaisesRegex(ValueError, "cannot move"):
                    change_requirement_state(rows(candidate)[index], "Released")
                saved = save_project(path, candidate, baseline)
                self.assertEqual(load_project(path), saved)

                candidate = copy.deepcopy(saved)
                draft = change_requirement_state(rows(saved)[index], "In Work")
                pending = change_requirement_state(dict(draft, contents="Record the measured timing."), READY_FOR_REVIEW)
                rounds = pending["formal_reviews"]
                complete = [rounds[0], dict(rounds[1], decisions=accepted)]
                reviewed = apply_requirement_review(pending, complete)
                self.assertEqual(reviewed["state"], READY_FOR_REVIEW)
                rows(candidate)[index] = reviewed
                saved_review = save_project(path, candidate, saved)
                self.assertEqual(rows(load_project(path))[index], reviewed)
                candidate = copy.deepcopy(saved_review)
                release = change_requirement_state(rows(candidate)[index], "Released")
                self.assertEqual(release["state"], "Released")
                self.assertEqual(release["revision"], pending["revision"])
                rows(candidate)[index] = release
                saved_release = save_project(path, candidate, saved_review)
                self.assertEqual(rows(load_project(path))[index], release)
                self.assertEqual(release["formal_reviews"], complete)

                candidate = copy.deepcopy(saved_release)
                rows(candidate)[index] = change_requirement_state(release, "In Work")
                reopened = save_project(path, candidate, saved_release)
                rows(candidate)[index] = release
                with self.assertRaisesRegex(ValueError, "submit a new review"):
                    save_project(path, candidate, reopened)
                self.assertEqual(load_project(path), reopened)

                rows(candidate)[index] = dict(release, formal_reviews=[complete[1]])
                with self.assertRaisesRegex(ValueError, "preserve previous formal review rounds"):
                    save_project(path, candidate, reopened)

    def test_released_information_cannot_become_a_released_requirement_without_review(self):
        baseline = copy.deepcopy(self.project)
        row = baseline["dids"][0]["requirements"][-1]
        row.update(type="Information", state="Released")
        for case in baseline["test_cases"]:
            case["requirements"] = [identifier for identifier in case["requirements"] if identifier != row["id"]]
        baseline["test_cases"] = [case for case in baseline["test_cases"] if case["requirements"]]
        candidate = copy.deepcopy(baseline)
        candidate["dids"][0]["requirements"][-1]["type"] = "Requirement"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.json"
            save_project(path, baseline, baseline)
            with self.assertRaisesRegex(ValueError, "all three formal reviews"):
                save_project(path, candidate, baseline)
            self.assertEqual(load_project(path), baseline)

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
        from app.engineering import build_test_script, duplicate_automated_case, linked_case_reports, requirement_variant_index
        active_dids = [dict(did, requirements=[row for row in did["requirements"] if row["state"] != "Obsolete"])
                       for did in project["dids"]]
        variants = requirement_variant_index(dict(
            project, dids=active_dids,
            communication=[row for row in project["communication"] if row["state"] != "Obsolete"],
            diagnostic_services=[row for row in project["diagnostic_services"] if row["state"] != "Obsolete"]))
        required = {(identifier, variant) for identifier, names in variants.items() for variant in names}
        covered = {(identifier, variant) for case in cases if case.get("state") != "Obsolete"
                   for identifier in case["requirements"] for variant in case["project_variants"]}
        self.assertEqual(covered, required)
        for case in cases:
            self.assertIsNone(duplicate_automated_case(case, cases))
            self.assertTrue(case.get("automation_steps"), case["id"])
            for project_name in case["project_variants"]:
                exported = build_test_script(project, case, project_name)
                self.assertEqual(exported["case"]["id"], case["id"])
                self.assertEqual(exported["case"]["revision"], case["revision"])
                self.assertEqual(exported["project"], project_name)
        drive_rejection = next(case for case in cases if case["id"] == "TC-037")
        self.assertEqual(drive_rejection["requirements"], ["136"])
        vin_writes = [(step, written) for step, written in
                      zip(drive_rejection["automation_steps"], drive_rejection["procedure_steps"])
                      if step.get("request", "").startswith("2E F1 90 ")]
        self.assertEqual(len(vin_writes), 2)
        for step, written in vin_writes:
            self.assertEqual(step["expected"], "7F 2E 22")
            self.assertEqual((written["title"], written["expected"]),
                             uds_step_text(step["request"], step["expected"]))
        reusable_did_cases = {
            "158": {"TC-005"}, "159": {"TC-044"}, "160": {"TC-003", "TC-045"}, "161": {"TC-046"},
            "162": {"TC-047"}, "163": {"TC-013"}, "164": {"TC-004", "TC-008"},
        }
        for identifier, expected in reusable_did_cases.items():
            for variant in variants[identifier]:
                reports = linked_case_reports(project, variant, identifier)
                self.assertEqual({case["id"] for case, _ in reports}, expected)
        length_requests = {step["request"] for case, _ in linked_case_reports(project, "DCM120", "160")
                           for step in case["automation_steps"] if step.get("expected") == "7F 22 13"}
        self.assertTrue({"22", "22 F1", "22 F1 51 00"} <= length_requests)
        default_vin_rejection = next(case for case in cases if case["id"] == "TC-012")
        self.assertEqual(default_vin_rejection["requirements"], ["63"])
        self.assertEqual([step["expected"] for step in default_vin_rejection["automation_steps"]
                          if step["request"].startswith("2E ")], ["7F 2E 31"])

        service_rows = {row["id"]: row for row in project["diagnostic_services"] if row["id"] not in reusable_did_cases}
        service_cases = [case for case in cases
                         if case.get("state") != "Obsolete" and set(case["requirements"]) & service_rows.keys()]
        tester_present_cases = {
            "119": {"TC-033"}, "120": {"TC-034"}, "122": {"TC-035", "TC-066"}, "123": {"TC-018", "TC-067"},
        }
        for requirement_id, case_ids in tester_present_cases.items():
            self.assertEqual({case["id"] for case in service_cases if requirement_id in case["requirements"]}, case_ids)
        checks_by_requirement = {}
        for case in service_cases:
            links = set(case["requirements"]) & service_rows.keys()
            self.assertEqual(len(links), 1, case["id"])
            requirement_id = links.pop()
            sid = service_rows[requirement_id]["section"].split("(0x")[1][:2]
            steps = case["automation_steps"]
            if sid == "11":
                reset_requests = [step["title"] for step in case["procedure_steps"] if "$11" in step["title"]]
                self.assertEqual(len(reset_requests), 1, case["id"])
                continue
            service_steps = [(index, step) for index, step in enumerate(steps)
                             if step.get("request", "").split()[:1] == [sid]
                             and not step["title"].startswith("Setup:")]
            if requirement_id in tester_present_cases:
                self.assertEqual([step["request"] for step in steps if step["title"].startswith("Setup:")],
                                 ["10 01", "10 03"])
                self.assertEqual(len({step["expected"] for _, step in service_steps}), 1, case["id"])
                checks_by_requirement.setdefault(requirement_id, []).extend(
                    (step["request"], step["expected"]) for _, step in service_steps)
                continue
            self.assertEqual(len(service_steps), 2 if requirement_id in {"154", "155", "157"} else 1, case["id"])
            index, step = service_steps[0]
            checks_by_requirement.setdefault(requirement_id, []).extend(
                (service_step["request"], service_step["expected"]) for _, service_step in service_steps)
            if requirement_id == "121":
                self.assertEqual(steps[index + 1]["duration_ms"], 2200)
                self.assertEqual(steps[index + 2]["expected"], "62 F1 86 03")
            if requirement_id in ("121", "124"):
                self.assertEqual(steps[-1]["expected"], "62 F1 86 01")

        self.assertCountEqual(checks_by_requirement["154"], [
            ("10 01", "50 01 00 32 01 F4"), ("10 03", "50 03 00 32 01 F4")])
        self.assertCountEqual(checks_by_requirement["155"], [("10 81", "No response"), ("10 83", "No response")])
        self.assertCountEqual(checks_by_requirement["157"], [("10", "7F 10 13"), ("10 01 00", "7F 10 13")])
        self.assertCountEqual(checks_by_requirement["119"], [("3E 00", "7E 00")] * 2)
        self.assertCountEqual(checks_by_requirement["120"], [("3E 80", "No response")] * 2)
        self.assertCountEqual(checks_by_requirement["121"], [("3E 00", "7E 00"), ("3E 80", "No response")])
        self.assertCountEqual(checks_by_requirement["122"],
                              [(request, "7F 3E 13") for request in ("3E", "3E 00 00", "3E 80 00")] * 2)
        self.assertCountEqual(checks_by_requirement["123"],
                              [(request, "7F 3E 12") for request in ("3E 01", "3E 81")] * 2)
        self.assertCountEqual(checks_by_requirement["124"], [("3E 00 00", "7F 3E 13"), ("3E 01", "7F 3E 12")])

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
            for entries in [snapshot.get("communication", []), snapshot.get("diagnostic_services", []),
                            *(did["requirements"] for did in snapshot["dids"])]
            for row in entries
        ]
        self.assertEqual(next_requirement_id(project), max(reserved_ids) + 1)
        invalid = copy.deepcopy(project)
        invalid["communication"][0]["id"] = project["dids"][0]["requirements"][0]["id"]
        with self.assertRaisesRegex(ValueError, "unique"):
            validate_project(invalid)
        exported = markdown_export(project)
        self.assertIn("## Communication", exported)
        self.assertIn("## UDS services", exported)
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
            "117": "DCM120",
            "136": "DCM120",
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

    def test_project_with_archived_vin_requirements_can_be_saved(self):
        from app.model import WORKING_PROJECT_PATH

        project = load_project(WORKING_PROJECT_PATH)
        archived_ids = {"116", "135", "137"}
        self.assertTrue(archived_ids.isdisjoint(row["id"] for did in project["dids"]
                                                for row in did["requirements"]))
        self.assertTrue(archived_ids.issubset({row["id"] for snapshot in project["history"]
                                              for did in snapshot["dids"] for row in did["requirements"]
                                              if row["state"] == "Obsolete"}))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.json"
            updated = save_project(path, dict(project, title="Updated after archival"), project)
            self.assertEqual(load_project(path), updated)
            self.assertEqual(updated["history"][:-1], project["history"])

    def test_working_project_places_nrcs_with_their_request_service(self):
        from app.model import WORKING_PROJECT_PATH

        project = load_project(WORKING_PROJECT_PATH)
        expected = {
            "F151": {"4", "8", "9", "36"},
            "F186": {"19", "20", "46"},
            "F190": {"24", "25", "29", "30", "63", "136"},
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
            with self.assertRaisesRegex(ValueError, "all three formal reviews"):
                save_project(path, self.project, baseline)
            row["state"] = "In Work"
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
                with self.assertRaisesRegex(ValueError, "all three formal reviews"):
                    save_project(path, candidate, baseline)
                for row in candidate["dids"][0]["requirements"]:
                    row["state"] = "In Work"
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
            with self.assertRaisesRegex(ValueError, "all three formal reviews"):
                save_project(path, candidate, baseline)
            candidate["dids"][0]["requirements"][3]["state"] = "In Work"
            saved = save_project(path, candidate, baseline)
            self.assertEqual(load_project(path), saved)
            self.assertEqual(saved["history"][0]["catalog"], baseline["catalog"])
            self.assertIn("Major release", markdown_export(saved))

        candidate["dids"][0]["requirements"][3]["type"] = "Information"
        with self.assertRaisesRegex(ValueError, "test links"):
            validate_project(candidate)


if __name__ == "__main__":
    unittest.main()
