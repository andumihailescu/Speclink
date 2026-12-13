"""Project data for catalog links, test specifications and recorded runs."""

import copy

from diagnostic_catalog import message_fields, validate_catalog


PROJECTS = ("DCM120", "SCM110", "LMCU100", "RXU01", "TXU01")
TOPIC_ENTRY_GROUPS = {"diagnostic_services": "UDS services", "communication": "Communication"}
CASE_FIELDS = ("id", "revision", "title", "requirements", "preconditions", "steps", "expected")
LEGACY_CASE_FIELDS = ("automation_steps", "automation_script", "automation_script_name")
OPTIONAL_CASE_FIELDS = ("project_variants", "description", "postconditions", "state",
                        "priority", "category", "automation_classification", "procedure_steps",
                        "security_safety_relevance", "testing_method", "formal_reviews")
RUN_FIELDS = ("timestamp", "build", "verdict", "actual", "evidence", "specification", "catalog")
VERDICTS = ("Pass", "Fail", "Blocked", "Inconclusive")
READY_FOR_REVIEW = "Ready for review"
TEST_STATES = ("New", "In Work", READY_FOR_REVIEW, "Approved", "Obsolete")
TEST_STATE_CHOICES = {
    "New": ("New", "In Work", "Obsolete"),
    "In Work": ("New", "In Work", READY_FOR_REVIEW, "Obsolete"),
    READY_FOR_REVIEW: (READY_FOR_REVIEW, "In Work"),
    "Approved": ("Approved", "In Work"),
    "Obsolete": ("Obsolete", "In Work"),
}
FORMAL_REVIEWERS = {"embedded_engineer": "Embedded engineer", "test_engineer": "Test engineer", "owner": "Owner (you)"}
OWNER_REVIEW_WAIVER = "Owner waived specialist review for this revision"
REVIEW_DECISIONS = ("Reviewed", "Rejected")
TEST_PRIORITIES = ("Unassigned", "Low", "Medium", "High", "Critical")
AUTOMATION_MODES = ("Unassigned", "Manual", "Semi-automated", "Automated")
TESTING_METHODS = ("Requirement-based testing", "Native testing")
TEST_CATEGORIES = ("Unclassified", "Functional", "Safety", "Security", "Safety and Security")
SECURITY_SAFETY_RELEVANCE = ("Not relevant", "Safety", "Security", "Safety and Security")
MESSAGES = ("request", "positive")


def service_codes(value):
    return tuple(code.strip().upper().removeprefix("0X") for code in value.split(","))


def did_supports_service(did, service, identifier):
    return identifier == did["did"] and service in service_codes(did["service"])


def _variant_names(value):
    names = {part.strip().upper() for part in value.split(",") if part.strip()}
    if "LMCU" in names:
        names.remove("LMCU")
        names.add("LMCU100")
    return names


def requirement_projects(did, row):
    explicit = set() if row.get("type") == "Heading" else _variant_names(row["project_variants"])
    return explicit or _variant_names(did["project_variants"]) or _variant_names(did["ecu"])


def did_in_project(did, project):
    return (project in requirement_projects(did, {"project_variants": ""})
            or any(project in requirement_projects(did, row) for row in did["requirements"]))


def requirement_variant_index(snapshot):
    variants = {row["id"]: requirement_projects(did, row)
                for did in snapshot.get("dids", []) for row in did["requirements"]
                if row["type"] == "Requirement"}
    variants.update({row["id"]: _variant_names(row["project_variants"])
                     for group in TOPIC_ENTRY_GROUPS for row in snapshot.get(group, [])
                     if row["type"] == "Requirement"})
    return variants


def case_projects(case, requirement_variants):
    if "project_variants" in case:
        return {name.upper() for name in case["project_variants"]}
    return {project for link in case["requirements"] for project in requirement_variants.get(link, ())}


def case_in_project(case, project, requirement_variants):
    variants = case_projects(case, requirement_variants)
    return not variants or project in variants


def case_display_id(identifier):
    return identifier.removeprefix("TC-")


def linked_cases(snapshot, project, requirement_id, *, include_obsolete=False):
    variants = requirement_variant_index(snapshot)
    return [case for case in snapshot.get("test_cases", [])
            if (include_obsolete or case.get("state") != "Obsolete")
            and requirement_id in case["requirements"] and case_in_project(case, project, variants)]


def case_component(case, communication_requirements):
    title = case["title"].upper()
    if title.startswith("SWRT_SENS_DIAG_"):
        return "Diagnostic"
    if title.startswith("SWRT_SENS_COMM_"):
        return "Communication"
    links = set(case["requirements"])
    if links and links <= communication_requirements:
        return "Communication"
    return "Diagnostic"


def case_dids(case, project):
    requirement_ids = set(case["requirements"])
    return [
        (did["did"], did["name"])
        for did in project.get("dids", [])
        if any(row["id"] in requirement_ids and row["type"] == "Requirement"
               for row in did.get("requirements", []))
    ]


def case_sid(case):
    for token in case["title"].upper().split("_"):
        if token.startswith("SID") and len(token) == 5:
            sid = token[3:]
            if all(character in "0123456789ABCDEF" for character in sid):
                return sid
    return None


def duplicate_test_procedure(case, cases):
    """Find an equivalent linked procedure irrespective of its project override."""
    if not case["requirements"]:
        return None

    def procedure(candidate):
        steps = candidate.get("procedure_steps")
        if steps is None:
            steps = (candidate["steps"], candidate["expected"])
        return (set(candidate["requirements"]),
                " ".join(candidate["preconditions"].split()).casefold(),
                candidate.get("postconditions", ""), steps)

    target = procedure(case)
    return next((candidate["id"] for candidate in cases
                 if candidate["id"] != case["id"] and procedure(candidate) == target), None)


def find_layout(project, reference):
    identifier, _, message = reference.partition(":")
    if message in MESSAGES:
        for definition in project.get("catalog", {}).get("definitions", []):
            if definition["id"] == identifier:
                return definition, message
    raise ValueError(f"Unknown catalog layout: {reference}.")


def format_rows(project, row):
    reference = row.get("catalog_layout", "")
    if not reference:
        return row["format"]
    definition, message = find_layout(project, reference)
    return [
        {"offset": str(field["offset"]), "length": str(field["length"]), "name": field["name"],
         "value": field.get("value", field["encoding"]),
         "notes": ", ".join(f"0x{code} = {name}" for code, name in field.get("values", {}).items())}
        for field in message_fields(definition, message)
    ]


def _validate_case(case):
    if any(not isinstance(case[key], str) or not case[key].strip()
           for key in ("id", "title", "preconditions", "steps", "expected")):
        raise ValueError("A test case needs an ID, title, preconditions, steps and expected result.")
    if type(case["revision"]) is not int or case["revision"] < 1:
        raise ValueError(f"{case['id']}: expected a positive test revision.")
    if "project_variants" in case:
        variants = case["project_variants"]
        if (not isinstance(variants, list) or not variants
                or any(not isinstance(name, str) or name.upper() not in PROJECTS for name in variants)
                or len({name.upper() for name in variants}) != len(variants)):
            raise ValueError(f"{case['id']}: list one or more distinct project names.")
    links = case["requirements"]
    if (not isinstance(links, list) or any(not isinstance(identifier, str) for identifier in links)
            or len(links) != len(set(links))):
        raise ValueError(f"{case['id']}: provide distinct requirement IDs.")
    for key in ("description", "postconditions"):
        if key in case and not isinstance(case[key], str):
            raise ValueError(f"{case['id']}: {key} must be text.")
    for key, choices in (("state", TEST_STATES), ("automation_classification", AUTOMATION_MODES), ("priority", TEST_PRIORITIES), ("category", TEST_CATEGORIES),
                         ("security_safety_relevance", (*SECURITY_SAFETY_RELEVANCE, "Neither"))):
        if key in case and case[key] not in choices:
            raise ValueError(f"{case['id']}: invalid test {key}.")
    _validate_formal_reviews(case)
    if case.get("testing_method", TESTING_METHODS[0]) not in TESTING_METHODS:
        raise ValueError(f"{case['id']}: select a supported testing method.")
    if case.get("testing_method") == TESTING_METHODS[1] and (
        not case["title"].startswith("SWRT_SENS_NATIVE_")
        or not case.get("description", "").strip()
        or not case["preconditions"].strip()
        or not isinstance(case.get("procedure_steps"), list)
        or len(case["procedure_steps"]) != 1
    ):
        raise ValueError(f"{case['id']}: a native case needs a SWRT_SENS_NATIVE_ name, description, preconditions and one written step.")
    if "procedure_steps" in case:
        steps = case["procedure_steps"]
        if not isinstance(steps, list) or not steps or any(
            not isinstance(step, dict) or set(step) != {"title", "expected"}
            or any(not isinstance(value, str) or not value.strip() for value in step.values())
            for step in steps
        ):
            raise ValueError(f"{case['id']}: each written step needs an instruction and expected result.")


def all_reviews_complete(decisions):
    return all(decisions.get(reviewer) in ("Reviewed", OWNER_REVIEW_WAIVER) for reviewer in FORMAL_REVIEWERS)


def current_review_complete(revision, reviews):
    return bool(reviews) and reviews[-1]["revision"] == revision and all_reviews_complete(reviews[-1]["decisions"])


def case_state_choices(case):
    state = case.get("state", "New")
    choices = TEST_STATE_CHOICES[state]
    if state == READY_FOR_REVIEW and current_review_complete(case["revision"], case.get("formal_reviews", [])):
        return (*choices, "Approved")
    return choices


def case_content_locked(case):
    return case.get("state") == "Approved"


def validate_case_edit(saved, proposed):
    if proposed.get("state", "New") not in case_state_choices(saved):
        raise ValueError(f"{saved['id']}: choose a state available for this test case.")
    if case_content_locked(saved):
        editable = {"state"}
        previous_reviews = [(review["revision"], review["decisions"]) for review in saved.get("formal_reviews", [])]
        proposed_reviews = [(review["revision"], review["decisions"]) for review in proposed.get("formal_reviews", [])]
        if previous_reviews == proposed_reviews:
            editable.add("formal_reviews")
        if any(saved.get(key) != proposed.get(key) for key in (saved.keys() | proposed.keys()) - editable):
            raise ValueError(f"{saved['id']}: set State to In Work and save before editing this case.")


def apply_case_edit(saved, proposed, cases):
    validate_case_edit(saved, proposed)
    if saved == proposed:
        return saved
    updated = dict(proposed)
    state = proposed.get("state", "New")
    same_reviewed_revision = saved.get("state") == READY_FOR_REVIEW and state in (READY_FOR_REVIEW, "Approved")
    updated["revision"] = saved["revision"]
    other_fields = (saved.keys() | proposed.keys()) - {"formal_reviews"}
    if any(saved.get(key) != proposed.get(key) for key in other_fields):
        duplicate = duplicate_test_procedure(updated, cases)
        if duplicate:
            raise ValueError(f"{saved['id']}: reuse {duplicate} for this procedure.")
        if not same_reviewed_revision:
            updated["revision"] = saved["revision"] + 1
            if state == READY_FOR_REVIEW:
                review = {"revision": updated["revision"], "decisions": {}, "comments": []}
                updated["formal_reviews"] = [*updated.get("formal_reviews", []), review]
    _validate_formal_reviews(updated)
    return updated


def _validate_formal_reviews(case):
    validate_formal_reviews(case["id"], case["revision"], case.get("state", "New"),
                            case.get("formal_reviews", []), "Approved")


def validate_formal_reviews(identifier, current_revision, state, reviews, accepted_state):
    message = f"{identifier}: invalid formal review history."
    if not isinstance(reviews, list):
        raise ValueError(message)
    previous_revision = 0
    for review in reviews:
        if not isinstance(review, dict) or set(review) != {"revision", "decisions", "comments"}:
            raise ValueError(message)
        revision, decisions, comments = review["revision"], review["decisions"], review["comments"]
        if (type(revision) is not int or not previous_revision < revision <= current_revision
                or not isinstance(decisions, dict) or set(decisions) - FORMAL_REVIEWERS.keys()
                or any(decision not in (*REVIEW_DECISIONS, OWNER_REVIEW_WAIVER) for decision in decisions.values())
                or (OWNER_REVIEW_WAIVER in decisions.values() and set(decisions) != FORMAL_REVIEWERS.keys())
                or not isinstance(comments, list)
                or any(not isinstance(comment, str) or not comment.strip() for comment in comments)):
            raise ValueError(message)
        previous_revision = revision
    current = bool(reviews) and previous_revision == current_revision
    complete = current and all_reviews_complete(reviews[-1]["decisions"])
    if state == READY_FOR_REVIEW and not current:
        raise ValueError(f"{identifier}: Ready for review requires a review of the current revision.")
    if state == accepted_state and reviews and not complete:
        raise ValueError(f"{identifier}: approval requires all three reviewers on the current revision.")


def case_snapshot(case):
    return {key: copy.deepcopy(case[key]) for key in (*CASE_FIELDS, *OPTIONAL_CASE_FIELDS) if key in case}


def catalog_label(project):
    catalog = project.get("catalog")
    return f"{catalog['id']} r{catalog['revision']}" if catalog else "None"


def validate_engineering_data(snapshot):
    if "catalog" in snapshot:
        validate_catalog(snapshot["catalog"])
    requirements = requirement_variant_index(snapshot)
    for did in snapshot["dids"]:
        for row in did["requirements"]:
            reference = row.get("catalog_layout")
            if reference:
                definition, _ = find_layout(snapshot, reference)
                if not did_supports_service(did, definition["service"], definition["did"]):
                    raise ValueError(f"Entry {row['id']}: catalog layout must match its service and DID.")
    cases = snapshot.get("test_cases", [])
    if not isinstance(cases, list):
        raise ValueError("Test cases must be a list.")
    ids = set()
    for case in cases:
        if not isinstance(case, dict) or set(case).difference(OPTIONAL_CASE_FIELDS, LEGACY_CASE_FIELDS, {"runs"}) != set(CASE_FIELDS):
            raise ValueError("Invalid test case fields.")
        _validate_case(case)
        identifier = case["id"]
        if identifier in ids:
            raise ValueError(f"Duplicate test case {identifier}.")
        ids.add(identifier)
        if any(link not in requirements for link in case["requirements"]):
            raise ValueError(f"{identifier}: test links must refer to existing Requirement entries.")
        if not isinstance(case.get("runs", []), list):
            raise ValueError(f"{identifier}: runs must be a list.")
        for run in case.get("runs", []):
            if not isinstance(run, dict) or set(run) - {"project"} != set(RUN_FIELDS):
                raise ValueError(f"{identifier}: invalid test run fields.")
            if any(not isinstance(run[key], str) or not run[key].strip()
                   for key in ("timestamp", "build", "actual", "evidence", "catalog")) or run["verdict"] not in VERDICTS:
                raise ValueError(f"{identifier}: record the build, actual result, verdict and evidence.")
            if "project" in run and run["project"] not in PROJECTS:
                raise ValueError(f"{identifier}: invalid project for recorded run.")
            specification = run["specification"]
            if (not isinstance(specification, dict)
                    or set(specification).difference(OPTIONAL_CASE_FIELDS, LEGACY_CASE_FIELDS) != set(CASE_FIELDS)):
                raise ValueError(f"{identifier}: missing test specification snapshot.")
            _validate_case(specification)
            if specification["id"] != identifier or specification["revision"] > case["revision"]:
                raise ValueError(f"{identifier}: invalid test snapshot identity or revision.")


def linked_test_ids(project, requirement_id):
    return [case["id"] for case in project.get("test_cases", []) if requirement_id in case["requirements"]]
