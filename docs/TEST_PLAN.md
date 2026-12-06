# SpecLink software acceptance — 2026-11-22

## Test list and case details

The offscreen suite passed 41 tests. The GUI checks open a case with one click,
preview a linked requirement within the case, return to the selected list row,
and verify the latest result and build. A save-and-reopen check covers attributes,
postconditions and numbered written steps with individual expectations. The
automation handoff regression still checks ordered execution data. The styled
list and case detail views were inspected at 1280 × 820.

## Simlink test script export — 2026-11-24

The offscreen suite passed 39 tests. It verified the typed step editor, step
order in exported JSON, case revision changes, legacy manual case behavior and
automation in saved run snapshots. A separate read-only check validated export
for all 14 working-project cases and confirmed that project history retained the
prior case specifications. See [test execution evidence](../../Simlink/docs/TEST_PLAN.md#speclink-test-automation--2026-11-24).

The suite also checks **Open in Simlink** with unsaved case edits. It verifies
that the launch-and-retry path sends the same case snapshot as the optional
file export while opening directly without a file chooser.

Scope: owner-requested offline desktop requirements authoring app, following
Simlink's UI. Goal -> [PROJ-007](../../docs/planning/BACKLOG.md) -> the acceptance
gates below -> [model](../app/model.py) /
[UI](../app/gui.py) -> maintained tests and this record.
Seeded F151 requirements are Draft examples and are not the requirements used
to claim ECU test execution.

| Gate | Observable acceptance | Maintained evidence |
| --- | --- | --- |
| RM-AC-01 | Select/search DIDs by owner/service; edit separate format, session, NRC and requirement tables | `test_gui`: sample tables, search/no-results, new project and unique draft IDs; parent offscreen styled render smoke |
| RM-AC-02 | Ctrl+S saves the active editor's current text; open reproduces all authored tables | `test_ctrl_s_commits_active_cell_and_reopens_exact_text`; model round-trip with prior snapshot |
| RM-AC-03 | Cancel close retains edits; invalid open and failed save retain current data; atomic replace failure preserves old disk file | GUI close/failure/import tests; model failed-replace test |
| RM-AC-04 | Reject duplicate/malformed identities, duplicate IDs, unsupported schema/fields/types and broken case references | Model validation tests |
| RM-AC-05 | Previously accepted IDs remain stable through later status changes; content and owner-identity edits need a new revision and rationale | Model accepted-revision, historical-status and owner-identity regressions; [SYS-FND-022](../../docs/FINDINGS.md#sys-fnd-022) |
| RM-AC-06 | Exports include current edits and all DIDs; Markdown cell data and CSV multiline/formula values are handled | Model Markdown/CSV tests and GUI active-edit export test |
| RM-AC-07 | F151 example clearly distinguishes five data bytes, eight positive UDS bytes and Draft / Not run status | Sample-content test; source/profile inspection; parent source review |

## Repeatable command

From `SpecLink/`, using the existing workspace UI environment:

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
..\Simlink\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

A standalone installation can substitute `.\.venv\Scripts\python.exe` after
installing the local requirements. Tests create temporary project/export files
and use Qt's offscreen platform; they do not start a CAN backend or ECU.

## Initial release execution record

- 2026-11-22, `project_manager` author: **19 tests passed**, exit 0, no skips,
  with Python 3.11 / existing Simlink environment, PySide6 6.12.0. Coverage is
  seven GUI tests and twelve model/persistence/export tests. The first run had
  16 passes and one test-only error: a test read an editor after Qt deleted it
  on successful save. Capturing the expected text before Ctrl+S fixed the test;
  the final active-editor assertion passes.
- Parent `/root` independently inspected the UI, generated styled offscreen
  Overview / Requirements screenshots in workspace `build/reqmanager-review/`,
  confirmed exact active-cell persistence/history and checked seeded F151
  NRC13/31 cases against the current source. This is desktop rendering and
  software/source evidence, not an observed ECU exchange.
- Parent review reproduced two development defects before acceptance: status
  downgrade could bypass accepted-ID protection, and changing the owning
  ECU/DID/service could bypass requirement revision checks. The author fixed
  both and added failing-path regressions plus valid revised-update coverage.
  Their permanent record is SYS-FND-022.
- Parent `/root` final independent acceptance on 2026-11-22: reran all **19
  maintained tests**, zero skips, exit 0; reran both original standalone
  save/reload reproductions and confirmed historical accepted-ID deletion and
  unrevised owner-DID changes are now rejected. Parent accepted the corrected
  implementation after source, persistence and styled-rendering review.

No physical CAN operation, firmware test/build/flash, electrical measurement,
motor/servo operation or diagnostic behavioral verification was performed by
this increment. F151 draft execution evidence remains **Not run**. Full manual
desktop user acceptance and fresh isolated dependency installation remain
unexecuted; the shared environment and offscreen checks are the executed scope.

## Two-tab requirements layout

The Requirements tab now contains the ordered DID entries and their format
tables. The earlier execution record applies to the initial layout.
The current suite covers these revised acceptance cases.

| Workflow | Executed evidence |
| --- | --- |
| Overview and Requirements tabs | GUI checks the two labels and both inline F151 tables. Styled offscreen render was visually reviewed. |
| Entry fields and columns | GUI checks the fixed column menu, resize and show/hide. A separate Qt smoke check saved and restored width and visibility. |
| Test links and entry type | GUI edits a test link and checks the URL passed to the desktop handler. The same test verifies that Information cannot retain a test link. A Qt smoke check previews a relative Markdown test file. |
| Numeric IDs and migration | Model migrates a version 1 file with linked cases, a byte table, an existing numeric ID and saved history. It preserves the original data and still rejects deletion of an accepted entry. |
| F151 sequence and exports | Model checks all nine draft entries in order, the 5-byte data length, the 3-byte request and 8-byte response tables. Markdown and CSV retain authored contents. |

Result on 2026-11-22 with the repeatable command above. **22 tests passed**
with zero skips. The F151 seed remains Draft.

## Shared catalog and test workspaces

| Workflow | Executed verification |
| --- | --- |
| Requirement to case | Qt test opens Extended Session case TC-002 from requirement 5, records a synthetic run, publishes a catalog and reopens the saved run with its test snapshot. |
| Catalog to format | Model checks derived layouts, catalog revision validation, and requirement revision protection. A styled Qt smoke check edited a field name and observed it in both the requirement table and Simlink. |
| Catalog to console | Simlink virtual peer returns literal F151 ISO-TP frames. The GUI test checks the assembled bytes, binary week and year values, trace pinning, NRC, unknown DID and invalid-length fallback. |
| Existing documents and tools | ReqManager exercises existing document migration and atomic saves. Simlink runs its existing trace, transport and session suites. |

On 2026-11-22 the ReqManager offscreen suite passed **24 tests** and the Simlink
offscreen suite passed **55 tests**. Run each app's documented unittest command.
The [F151 test fixture](../tests/project_fixture.py) has four manual cases with no
recorded runs. Verification used software fixtures and virtual CAN only.

## F186, F190 and requirement grid (2026-11-24)

- SpecLink's 31 Python tests passed with Qt offscreen. Coverage includes schema
  migration, Heading rendering and persistence, multiple checked requirements,
  variant filtering, DID layout lengths and requirement-to-case links.
- DCM120's native test runner passed all suites. The UDS review suite ran
  182 checks with zero failures, including F186 session state and timeout,
  malformed reads for both DIDs, F190 segmented VIN transfer, invalid
  character rejection, stored VIN readback and clearing on reinitialization.
  [Host tests](../../DCM120/test/uds_review_native.cpp).
- The [working project](../project_management/project_management.json) contains
  ten new DCM120 manual cases linked to the F186 and F190 requirements.
  Manual bench runs are pending.

## Shared diagnostic test cases (2026-11-29)

| Workflow | Executed software verification |
| --- | --- |
| Coverage and reuse | All 14 existing case IDs remain single definitions. TC-015 groups the two UDS transport requirements from Communication. The project test checks all 98 required variant and requirement pairs, exports every applicable case, and detects an equivalent procedure assigned to another project. |
| Project filtering and evidence | A Qt test switches across all five project views, checks that shared cases retain their IDs and verifies that run verdicts follow the recorded ECU. It also opens TC-015 directly from a Communication requirement. |
| Simlink routing | Virtual CAN exercises a common case on each of the four physical UDS address pairs, checks response correlation and confirms the selected project in exported evidence. |
| S3 and suppression | TC-006 includes a suppressed TesterPresent before S3 expiry, an F186 read after the original deadline and a final read after inactivity. The virtual runner verifies that a positive or negative reply fails a silence expectation. |

The offscreen suites passed 46 SpecLink tests and 67 Simlink tests.
The [working project](../project_management/project_management.json) preserves
the previous test revisions in its history. Physical test executions remain
pending.

### SCM110 and LMCU100 profile coverage

Catalog revision 4 assigns F151, F186 and F190 layouts to all four CAN ECUs.
The existing F186 and F190 cases now also run against SCM110 and LMCU100.
SpecLink passed 46 tests after the change. A separate catalog check found
15 case definitions, 152 covered requirement and variant pairs, and 58
valid case exports.

The SCM110 and LMCU100 native application suites passed 132,989 and 133,575
checks respectively, with 15 MCP2515 register checks per ECU. The added
checks verify Default Session timing bytes, the unset VIN response at
startup, session retention past the original S3 deadline after suppressed
TesterPresent, and VIN clearing on initialization. Physical runs remain
pending. [SCM110 results](../../build/uds-profile-2026-11-29/SCM110/results.log)
and [LMCU100 results](../../build/uds-profile-2026-11-29/LMCU100/results.log).

## Communication requirement coverage (2026-12-05)

The [working project](../project_management/project_management.json) links
all 28 active Communication requirements and 53 requirement/project pairs to
13 cases with executable steps. TC-019 through TC-027 cover CAN admission and
interrupts, transport v2, the RXU01 radio gateway, and control axes. TC-015
and TC-017 now execute native checks as part of their existing procedures.
Requirement 83 describes framed priority and the STOP request-ACK gate.

The native step runs the selected DCM120 or RXU01 host suite, captures its
exit code, and adds a local log path to the Simlink evidence. Use a virtual CAN
connection for host-only cases. Native tests exercise the real production
logic with simulated interfaces. TC-019 and TC-027 retain physical observation
checkpoints, TC-017 retains the physical reboot and timing checks, and TC-022
retains an operator source review of RXU01's absolute timeout. Bench checks
remain pending.

SpecLink passed 66 tests and the focused Simlink automation suite passed 11.
Simlink ran both ECU native suites through exported cases on virtual CAN.
The host runs passed and produced [DCM120 evidence](../../build/communication-native/DCM120-7qm8i0w4/evidence.json)
and [RXU01 evidence](../../build/communication-native/RXU01-nkt2nxla/evidence.json).

## Communication catalog review 2026-12-05

The independent `test_engineer` reviewed the then-current 50 records against
the [transport v2 contract](../../docs/interfaces/CAN_COMMAND_TRANSPORT_V2.md),
[CAN profile](../../docs/interfaces/LMCU100_SCM110_CAN.md) and
[axes and lighting contract](../../docs/interfaces/TXU01_RXU01_AXES.md).
[SYS-FND-031](../../docs/FINDINGS.md#sys-fnd-031) tracks the catalog discrepancies
and remaining variant-specific fault coverage.

The revised [working project](../project_management/project_management.json)
contains 32 active Communication requirements across 59 applicable
requirement/project pairs, all linked to cases. TC-028 adds physical ISO-TP
addressing and segmented F151 verification for SCM110 and LMCU100. TC-029
covers SCM110 steering and freshness. TC-030 covers LMCU100 automatic brake
and reverse lighting. TC-023 revision 2 adds an operator checkpoint for
missing, stale and fresh TX2IF. The prior
[targeted register-model run](../../build/dcm120-010001-review/native/bench_multiframe_driver_review_native/txb2_missing_completion_flag.log)
failed one of 27 checks. [DCM-FND-015](../../DCM120/docs/FINDINGS.md#dcm-fnd-015)
remains open.

The review validated 78 case exports and the source file targets for 18
new or revised Communication records. The maintained DCM120, RXU01, SCM110,
LMCU100 and TXU01 native runners exited successfully. SCM110 and LMCU100
application fixtures reported 132,012 and 133,600 checks respectively.
RXU01 Application/transport reported 334 checks, and TXU01 Application/Sender
reported 1,697 checks, all with zero failures. The 10 focused Simlink
automation tests passed. SpecLink passed 68 of 69 tests. The remaining
failure predates this review and concerns the placement of a VIN initialization
requirement under the NRC heading.

The application fixtures use simulated interfaces. No Communication case run
was written to the project. Physical UDS addressing, CAN arbitration, timing,
steering and lamp observations remain pending.
