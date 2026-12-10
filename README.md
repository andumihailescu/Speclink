# SpecLink

Desktop engineering app for diagnostic and communication requirements,
test specifications and a shared diagnostic database.

## Launch

Run `powershell -NoProfile -File .\Create-AppShortcuts.ps1 -StartMenu` from the
workspace root to register SpecLink and Simlink in the Windows Start menu.
Search for **SpecLink** in Start and choose **Pin to taskbar**. The shortcut
opens the current Python source. Run the setup again if the workspace or virtual
environment moves.

Double-click [Launch-SpecLink.cmd](Launch-SpecLink.cmd). The launcher uses
`SpecLink/.venv` when present, otherwise the existing `Simlink/.venv` in this
workspace. Its pinned requirements match the installed Simlink versions:
PySide6 6.12.0 and qt-material 2.17. The launcher
reports missing environments and startup errors without closing the console.
The Windows [SpecLink icon](app/assets/speclink.ico) can also
be used for a desktop shortcut. Toolbar icons use Tabler outline SVGs, and
numeric requirement IDs and DID fields use IBM Plex Mono. Both are
[bundled locally](app/assets/README.md).

Keep the shared `diagnostic_catalog/` and `test_automation/` Python packages in
the parent workspace.
If Simlink's environment is unavailable, create a local Python 3.10+ environment
from the SpecLink folder:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

## Author requirements

1. Select **DCM120**, **SCM110**, **LMCU100**, **RXU01** or **TXU01** from
   **Project**. The selector filters all three workspaces within the open file.
   Shared records retain the same IDs and changes when you switch projects.
   SpecLink opens [project_management.json](project_management/project_management.json) on startup. To create a separate file, use **New file** in the **File** menu and **Add DID** in **Diagnostic Database**.
2. In **Diagnostic Database**, select a DID to edit its identity, data length,
   notes and **Project variants**. Use the database search to find DIDs and
   wire definitions in the selected project. Enter variants as a comma-separated list. A blank DID list uses its ECU owner. A blank
   requirement variant cell inherits the DID scope. Enter a list on a
   requirement to override it. New requirements start in the selected project.

   For example, set a requirement's **Project variants** to `DCM120, SCM110`
   to show the same ID in both projects. Both views edit the same record in
   the open JSON file. When behavior also applies to another ECU, extend
   **Project variants** on that entry. The working project's shared DID
   requirements list their variants explicitly. Save to retain the edit for
   all listed projects.
3. In **Requirements**, add or edit entries. Each ID is a unique positive
   whole number within the project. Enter a requirement ID in the Diagnostic
   search box to open its DID and select the requirement in the current ECU
   view. Set **Type** to **Requirement** or **Information**. Acceptance criteria
   are optional. Use Information for material that needs no test.
4. Select a row and choose **Edit entry** to edit multiline text,
   add or remove byte fields, or set its linked test. Request and response
   format tables appear inside their own **Contents** cells. You can leave
   the text blank when the table fully defines the requirement. Format offsets
   refer to the reassembled UDS payload.
5. Click **Open linked test** to open an HTTP(S) URL or preview a UTF-8 Markdown,
   text, JSON or CSV test file. Relative paths resolve from the saved project
   file's directory. Add the test destination through **Edit entry**. The link is optional for Requirement and unavailable for Information.
6. Drag the divider next to the left navigator to resize it. DIDs, SIDS, and
   Communication share that width across ECUs and retain it after you close
   SpecLink. Drag table column dividers to resize individual columns and
   right-click a DID column header to show or hide columns. SpecLink saves the
   DID and SID table layouts separately. Use the checkboxes at the
   left to select requirements, headings or information rows. To check a
   range of visible entries, click the first checkbox and **Shift-click**
   the last. With the grid focused, **Alt+Up** and **Alt+Down** move checked rows one
   position among the visible rows. To move
   an entire section, check its heading and the entries below it. Save to keep
   the new order.
7. Use **Save** (Ctrl+S) and **Open** in the **File** menu for JSON projects. Markdown export includes
   the inline format tables, and CSV includes those tables as text in Contents.

Use **Refresh project** beside **Diagnostic Database** to reload the open JSON
after an external edit. If you have unsaved edits, SpecLink asks before
discarding them.

A released entry keeps its numeric ID through later state changes. Use
**Obsolete** to retire it. SpecLink updates internal revisions for changes to
accepted entries and preserves previous snapshots in the JSON history.

Version 2 projects migrate existing states and section headings when opened.

Version 1 JSON projects open in the new layout. Their text IDs are mapped to
numbers across the catalog and revision history. Existing numeric IDs are retained. The migrated file preserves
the original document, including old IDs and removed metadata, under
`legacy_v1`. The original file is changed only when saved to the same path.

Use the small arrows at the left and right edges of Requirements to show
or hide the DID catalog and entry actions. In Actions, use **Add section** to insert a compact, bold Heading above the
selected row. Headings follow the DID's project scope. Their **Project variants**
and **State** cells are blank. Select the heading and use **Add entry** to
insert a requirement directly below it.

Select an entry and open **Images** in the entry actions panel to attach,
view or remove images. SpecLink embeds the attachments in the project
JSON and fits their previews to the Contents column. The image preview
is also available in the Images dialog on released entries.

For a DID with read and write requirements, enter both service IDs in
**Services**, such as `22, 2E` for F190. The requirement page shows the DID
length above the grid. Read and write layouts remain separately selectable in
the Diagnostic Database and both open the same requirement page.

## SIDS

Select **Diagnostic**, then open **SIDS** under **Requirements**.
Choose DiagnosticSessionControl (0x10), ECU Hard Reset (0x11),
ReadDataByIdentifier (0x22), WriteDataByIdentifier (0x2E), or
TesterPresent (0x3E) from the service list on the left. **All topics** shows
the services in ascending SID order. Each service has a heading, with
subsections such as **Negative responses** where applicable. Requirements and
test links appear in the center, with entry actions on the right.

## Communication

Select an ECU under **Project**, then choose **Communication** under
**Component**. Select a topic in the left navigator to open its entries.
The search box matches requirement IDs, CAN IDs, and entry text. Use
the right entry actions panel to edit or review the selected entry.

In **DIDs**, **SIDS**, and **Communication**, use **Delete entries** in the
right actions panel. Check multiple visible entries to delete them together,
or select one entry with no boxes checked. Confirm the listed IDs and save the
project. Save Released requirements as **In Work** before deleting them, and
unlink any active test cases first. SpecLink shows obsolete cases in **Linked
test** for obsolete requirements. The delete confirmation lists any obsolete
cases whose links it will remove. Saved project revisions retain the original
entries and links.

In **SIDS** and **Communication**, select the checkboxes in the first
column, then choose **Bulk edit** in the entry actions panel. You can
change State for the checked rows in the current view, and set project
variants when every selected entry is **In Work**. The State dropdown
offers transitions available to every selected row. Use **File → Save**
to write the changes to the project file.

The working project covers CAN addressing and receive handling, command
transport v2, control axes, automatic lighting, the TXU01 and RXU01 radio
link, and ISO-TP addressing and recovery. Hardware or implementation
details without a reproducible check appear as Information.
Each record includes links to its source. Use
**Add entry** or **Edit entry** to author a requirement with acceptance criteria
or to record information. Entries shared between projects retain one ID.
**Save**, **Export Markdown**, and **Export CSV** include Communication entries.

Diagnostic DID pages, catalog layouts and test procedures apply to each
configured variant. The
Communication section records the open bench checks and distinguishes the
retired RXU01 raw software-version request from the current UDS endpoint.

## Review requirements

The same review workflow applies to Diagnostic and Communication requirements.

1. Prepare the requirement in **In Work**, then set its state to
   **Ready for review**.
2. Open **Formal review** to record decisions for **Embedded engineer**,
   **Test engineer**, and **Owner**. Read the specification in the
   **Requirement** tab. Use **Add comment** to record the owner's requested
   changes, and use **Review round** to view earlier decisions and comments.
   While the requirement is **Ready for review**, edits keep the current
   review round and recorded decisions.
3. Save the decisions. Once all three roles are **Reviewed**, the Owner
   can explicitly set **State** to **Released**. The revision is preserved.
   To revise a released requirement, return it to **In Work** and submit
   it for a new review round.

Use **File → Save** to persist decisions and comments in the project JSON.
Existing released requirements keep their release status when opened.
Information and Heading entries have no formal review.

When the Owner reports a requirements review, Codex checks the identified
revisions against the implementation and verification evidence. Codex
records the Embedded engineer and Test engineer decisions after those checks.
The Owner records their own decision and finalizes each requirement or test
case, unless they explicitly delegate finalization for that item.

## Authoring pattern for new DIDs

Use the F190 page in [the working project](project_management/project_management.json)
as the template. Keep the supported services on one DID page. Lead with the
read data length and the table-only request and positive response formats, where
applicable. Group behavior under service-specific headings, with **Sessions**
and **Security access** under each applicable service. Use **Functionality**
for storage, initialization, or other state changes, and a **Negative response
codes (NRCs)** section for rejection and retained-state behavior. Keep write
wire layouts in the Diagnostic Database as on F190. Give each behavioral
requirement observable acceptance criteria and link it to a test case.

## Tests and Diagnostic Database

Use the arrow on the right edge of **Tests** to show **Add test case** and
the list actions. The panel starts collapsed.

**Tests** shows cases for the selected ECU and component. Switching components
keeps the Tests tab open. The `SWRT_SENS_DIAG_` and `SWRT_SENS_COMM_` prefixes
identify the component. For older titles, cases linked exclusively to
Communication requirements appear under Communication, and the rest appear
under Diagnostic.

Use the filter icon in the **Last build** header to narrow the list by
any of the eight columns. Text fields match partial values without regard to
case, and dropdowns match the selected value. Simultaneous filters must all
match. Use **Clear filters** to restore the list for the selected ECU and component.
Use the checkboxes beside case IDs to mark individual cases, or the checkbox
in the **ID** header to check or uncheck every visible case. Click the first
checkbox and **Shift-click** the last to check a range of visible cases.
Double-click a row to open its details. The case stays open when a saved edit
takes it out of the filtered list. The filters still apply when you return to
the list.

Choose **Delete test cases** in the right actions panel to remove the checked
visible cases, or select one case with no boxes checked. Confirm the listed IDs
and save the project. Save Approved cases as **In Work** before deleting them.

Open the right-hand actions panel and choose **Bulk edit** to update the checked
cases visible in the current list. Choose a state or set Automation, Priority,
Category, Security/Safety relevance, and Project Variant. Each field starts at
**Leave unchanged**. State choices apply to every selected case, and submitting
cases for review starts a separate round on each changed revision. Cases already
in **Ready for review** can be edited in place. Return Approved cases to **In Work**
before editing their attributes. The dialog applies a batch
only after all its changes validate. Use **File → Save** to write it to disk.

Use the [SWRT_SENS naming convention](../docs/testing/TEST_MATRIX.md#test-case-naming-convention)
for new test case titles.

Give each SIDS scenario its own test case and verdict. Separate positive
responses, suppression, individual NRC triggers, and session or operating
conditions with independent outcomes. Setup and readback steps can accompany
the request under test when they establish or verify that scenario.
Reuse an existing case for every requirement and ECU variant its evidence
covers. Link SID `0x22` and `0x2E` requirements to the existing DID cases when
they exercise the same behavior.

Open **Diagnostic Database** from the top-right corner of the File menu row.
Click the button again to return to Requirements and Tests.

- In **Tests**, choose **Add test case** to create a case. A new case starts
  with at least one written or automated step and
  initially applies to the selected ECU. Shared cases retain one ID and
  revision across the project views.
- The **Tests** list shows the case name, state, automation, priority,
  category and latest result and build for the selected project. Double-click a case
  to open **Summary** and edit **Attributes**. The description stays visible while you switch between
  **Linked requirements**, **Preconditions**, **Postconditions**, **Test steps**,
  any additional written or automated procedure, and **Execution history**.
  Click an ID or its preview under **Linked requirements** to read the full
  requirement while staying in the case. **Add requirement** opens a searchable
  picker. Select the checkboxes beside existing links and use **Remove checked**
  to unlink them. Use the controls in **Test steps** or the additional procedure
  tab to add, remove, or reorder steps. Click the **Test step** or
  **Expected result** cell to edit it separately. The expected result for an
  automated wait or operator checkpoint is generated from its action. Check multiple
  steps to remove or move them together. Moving keeps their relative order and
  selection.
- Edits to an existing case stay in a draft across its sections. Use **Save**
  at the top right to apply them, or **Cancel** to
  discard the draft. Use the project's **File → Save** to write the open
  project to disk.
  Click the case name or the **Test description**, **Preconditions**, or
  **Postconditions** box to open its text editor. The case ID is read-only.
  An **Approved** case stays read-only until you set its State to **In Work**
  and save. You can still open it in Simlink and record runs.
  The arrow beside the case ID returns to the same row. **Open in Simlink**
  appears beside **Record run**. The **Linked test** column in
  Requirements shows a wrapped link such as `001: SWRT_SENS_…` and opens
  the case directly. SpecLink displays numeric IDs with leading zeros.
  Saved records and Simlink scripts retain identifiers such as `TC-001`.
- **State** is editable above the description in every case section. The
  **Project Area** dropdown currently lists **TT02ULTRA**. Use **Attributes**
  on **Summary** to change Automation, Priority or Category.
  **Project Variant** lets you select one or more ECUs
  or inherit variants from the linked requirements. **Security/Safety relevant**
  offers **Not relevant**, **Safety**, **Security**, or **Safety and Security**. It defaults to the case's
  Category and can be set independently.
  **Auto-detect** classifies cases from their
  steps. Cases with an operator checkpoint are semi-automated. A manual
  classification override updates SpecLink's list and filters. Simlink
  continues to execute the authored automated steps.
- New cases follow **New → In Work → Ready for review → Approved**. From
  **In Work**, you can return a case to **New**. Cases in **New** or **In Work**
  can move directly to **Obsolete**. An **Approved** case must return to
  **In Work** before you can set it to **Obsolete**.
  Save the case as **Ready for review** to submit it for review. Edits in this state
  keep the revision and the recorded decisions. In **Formal review**, record
  **Reviewed** or **Rejected** for
  the Embedded engineer, Test engineer, and Owner. Use **Add comment** to record
  the owner's requested changes. Use **Delete** beside a comment to remove it
  from the active case, including comments from past review rounds. Save the
  case and project to persist the removal. **Save** records the decisions
  while the case remains **Ready for review**. Once all three reviewers have
  marked it **Reviewed**, the Owner can explicitly set **State** to
  **Approved** and save the case. If a reviewer rejects the
  revision, you can make changes while it is under review and update the decision.
  Moving to **In Work** and submitting again starts a separate review round and
  retains prior decisions and comments in the project.
- **Record run** records the build or environment, verdict, actual result and
  evidence reference. The run retains the active project, case specification
  and catalog revision used for the record. Use the exported Simlink result file
  as the evidence reference when recording an automated run.
- **Linked test** in Diagnostic and Communication requirements colors each
  case link by its latest report covering that requirement on the selected ECU.
  Green means passed, red means failed or blocked, brown means inconclusive,
  and teal means not executed. **Last result** in Tests uses a green check,
  red cross, red bar, brown question mark, or gray empty circle. It shows the
  latest run for the selected ECU, including runs on earlier case revisions.
  Hover over an icon for the verdict and the executed revision when it differs
  from the current revision, or use the **Last result** filter.
- In **Diagnostic Database**, select a wire definition or search for a DID to
  open its editable fields. Use the **Wire definitions** table to add or edit
  a definition for a service, DID and applicable ECU variants. The DID details
  above the table and the Requirements workspace share the DID selection. The editor supplies the SID and DID header. Define
  only the bytes that follow it. The first format supports Services 22 and 2E
  with fixed byte widths and hex, unsigned integer, ASCII or enum fields.
- In a requirement's **Edit entry** dialog, choose a **Format definition** to
  render the request or positive response table from the catalog.
- Choose **Publish catalog** to export the versioned catalog JSON for all
  projects in the open file. Simlink loads the catalog from the workspace's
  SpecLink project at startup. The DID definitions in the engineering project
  remain the source for subsequent revisions.

### Writing diagnostic test steps

Put each request, wait, or operator action on its own row. Keep setup
conditions in **Preconditions** and put the observable result in
**Expected result**. TT02ULTRA uses UDS over CAN with ISO-TP.
Keep session and security rules in their dedicated requirements. Where a
test needs a session transition, include its setup request once in the
sequence. Include security setup when it matters to the behavior under test.

| Test step | Expected result |
| --- | --- |
| Send a physically addressed UDS request:<br><br>`$22 $F1 $90` | Expect positive response:<br><br>`$62 $F1 $90 $XX … $XX` |
| Send a physically addressed UDS request:<br><br>`$22 $F1 $51` in Default Session | Expect negative response:<br><br>`$7F $22 $31` |
| Send a physically addressed UDS request:<br><br>`$3E $80` | Expect no response. |

`$XX` in the example represents a payload byte. For an executable check,
enter the exact expected bytes or named run-time parameters and state how
their values are obtained. SpecLink displays bytes with `$` prefixes and
keeps the existing hex input format for Simlink.

### Open a test in Simlink

1. Choose the ECU under **Project** and open the case in **Tests**. Author or
   reorder its automated steps in **Test steps** or **Automated steps**.
2. Use **Send UDS and check response** for a logical request and exact expected response. Enter
   space-separated hex bytes without ISO-TP framing. Each `$XX` in an expected
   response matches one byte of any value. Fixed bytes and total response length
   must still match. For F190 reads, use `62 F1 90` followed by seventeen `$XX`
   tokens to verify the positive response and length. Use `62 F1 90 $capture_vin` to capture a baseline
   in the current run and `62 F1 90 $stored_vin` to compare a later readback.
   Use **No response** for
   a suppress-positive request. Use **Wait** for a delay in
   milliseconds, or **Operator checkpoint** to pause for a stated action or prerequisite.
3. Complete **Formal review**, then use **File → Save** to make approved
   automated cases appear in Simlink under **Saved SpecLink cases** for the
   selected ECU. Check cases
   in the Simlink tree to run them in sequence. To load the
   current case directly, choose **Open in Simlink** from the test actions.
   Simlink launches if needed and loads the current case in
   **Automated Tests**. The transfer includes the revision, linked requirements,
   ordered steps, active project, and catalog revision. Use **Save** to retain
   edits in SpecLink.
4. Run the case when the bench is ready. See the [Simlink run guide](../Simlink/README.md#run-a-speclink-test).

Simlink automatically reports completed executions from saved SpecLink projects.
Open the case under **Tests** for the selected ECU to see its result, build or
environment, and evidence. The run history includes the executed revision.
Simlink stores the evidence next to the project file in
`<project filename>.simlink-runs/`. Keep that directory with the project when
moving or copying its evidence. **Record run** remains available for manual
tests or evidence from a portable script.

Use **Export test script** to save a portable JSON copy of an approved case
when transferring it to another workspace or machine.

All active Communication requirements have a linked case with executable
steps. F151, F186, F190 and TesterPresent apply to DCM120, LMCU100, RXU01 and
SCM110. TC-002, TC-015 and TC-028 use the **Software build** selected in
Simlink to check F151 major, minor and patch. The expected response pattern
`62 F1 51 $major $minor $patch $XX $XX` still requires eight bytes. The two
`$XX` positions capture CW and CY without comparing their values. TC-005 enters
Default Session directly. TC-010 includes an operator restart step and verifies the
volatile VIN behavior on SCM110, LMCU100 and RXU01. DCM120's TC-016 verifies
the write inhibit and VIN retention across reset. TC-017 runs DCM120 native
reset checks and retains the operator checkpoint for the physical reboot trace.
TC-006 verifies that both TesterPresent forms keep Extended Session active
past the original deadline and that inactivity returns it to Default Session.
TC-018 checks unsupported TesterPresent subfunctions. TC-033 through TC-036
separately check normal responses, suppression, malformed requests and S3 expiry
after rejection. TC-015 covers the
Communication requirements for physical ISO-TP addressing and transmit-failure
recovery on DCM120 and RXU01 with native fault injection and a CAN capture
checkpoint. TC-019 through TC-027 use **Run ECU host tests** for the selected
DCM120 or RXU01 variant. This starts the maintained Windows C++17 host-test
runner and stores its log under `build/communication-native`. A virtual Simlink
connection can run host-only cases. Operator checkpoints remain for physical
observations and the RXU01 absolute transport timeout review.

## F151 example and length convention

The initial F151 draft contained nine
requirements in order: data length, request format, response format, Default
Session, Extended Session, security level, functionality, NRC 13 and NRC 31. It preserves these distinct sources:

- Owner example on 2026-11-22: `00.01.00.cw.cy` represents five DID **data** bytes.
  `00 01 00` is an example version, not a frozen firmware release requirement.
- Existing [DCM120 UDS profile](../docs/interfaces/UDS_ISO14229.md#data-identifier-format)
  and [read/write implementation](../DCM120/src/app/uds_diagnostic_server.cpp):
  logical request `22 F1 51`; positive logical response
  `62 F1 51 <major> <minor> <patch> <CW> <CY>` contains **eight UDS bytes**.
  SID/DID echo and ISO-TP overhead are excluded from the five-byte data length.

CW/CY are the existing profile's ISO build week and two-digit ISO build year,
encoded as binary fields. Concrete expected version bytes depend on the build under test. The example includes four linked manual test cases with empty run histories. The example's functionality category describes DID behavior;
functional addressing remains outside the existing physical DCM120 bench
profile. Other session policy is explicitly TBD / outside that profile.

Startup and Save use the working project file. Automated tests generate their
own records without reading or writing the working file.

## Validation and limits

See [test plan and execution record](docs/TEST_PLAN.md). JSON loading/saving
checks schema, identity shape and uniqueness, numeric IDs, entry types, revisions
and format row structure. Failed writes preserve the previous
file. Validation does not prove the diagnostic contract, numeric format-table
consistency, NRC completeness, ECU behavior or the truth of authored evidence.
Malformed data cannot be saved until corrected; canceling that save preserves
the current edits in memory.
