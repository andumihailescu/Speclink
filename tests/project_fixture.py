"""Synthetic records for SpecLink tests, independent of the working file."""

from app.model import SCHEMA_VERSION, blank_did, blank_requirement


def diagnostic_workspace():
    did = blank_did("DCM120", "F151", "Software version")
    did.update(data_length="5", project_variants="DCM120, SCM110")
    sections = {
        1: (10, "Positive response"),
        4: (11, "Sessions"),
        6: (12, "Security"),
        7: (13, "Functionality"),
        8: (14, "Negative response codes"),
    }
    requirements = (
        "Return five data bytes.",
        "Accept the F151 read format.",
        "Use the F151 response format.",
        "Respond in Default Session.",
        "Respond in Extended Session.",
        "Allow the read without SecurityAccess.",
        "Report the running firmware version.",
        "Return NRC 0x13 for an invalid read length.",
        "Return NRC 0x31 for an unsupported write.",
    )
    for number, contents in enumerate(requirements, 1):
        if number in sections:
            identifier, title = sections[number]
            heading = blank_requirement(identifier, title)
            heading["type"] = "Heading"
            did["requirements"].append(heading)
        row = blank_requirement(number, contents)
        if number in (2, 3):
            message = "request" if number == 2 else "positive"
            row["catalog_layout"] = f"f151-read:{message}"
        did["requirements"].append(row)

    definition = {
        "id": "f151-read", "name": "Software Version", "service": "22", "did": "F151",
        "variants": ["DCM120"], "request": [],
        "positive": [
            {"name": name, "offset": offset, "length": 1, "encoding": "uint_be"}
            for offset, name in enumerate(("Major", "Minor", "Patch", "ISO build week", "Two-digit ISO build year"), 3)
        ],
    }
    cases = [
        {"id": f"TC-{number:03d}", "revision": 1, "title": f"Fixture case {number}",
         "requirements": links, "preconditions": "Virtual test setup", "steps": "Submit the request.",
         "expected": "Compare the recorded response.", "project_variants": ["DCM120"], "runs": []}
        for number, links in enumerate((["1", "2", "3", "4", "6", "7"], ["5", "6"], ["8"], ["9"]), 1)
    ]
    return {"schema_version": SCHEMA_VERSION, "title": "Test workspace", "dids": [did], "history": [],
            "catalog": {"schema_version": 1, "id": "tt02-diagnostics", "revision": 1, "definitions": [definition]},
            "test_cases": cases}
