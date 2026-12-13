# SpecLink software acceptance — 2026-11-22

## Requirements and written procedures ? 2026-12-12

The offscreen SpecLink suite passed 81 tests. It verifies editing and ordering
the written procedure, requirement links, case scope, saved revisions and
formal review. The live catalog retains 57 cases and 258 written steps.
Older projects and historical records remain readable. The current editor
contains the specification and its review records. Simlink's script inventory
and execution evidence are covered by its own software tests.

The following entries describe earlier releases and their historical
execution results.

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

Test cases must cover complete scenarios, not only diagnostic request
sequences. Written procedures may include signal or drive-mode changes, bench
setup, relay and power states, timing, reboot/reset setup, instrumentation,
manual observations and postconditions. Simlink automation mirrors executable
UDS, wait and operator-checkpoint steps; it does not require native host-test
steps or a separately uploaded CAN trace.

Executable exports use the exact test case title as the filename stem, for
example `SWRT_SENS_DIAG_SID10_SupportedSessions_PositiveResponse.py`.
The historical implementation parsed script metadata and `run(test)` calls;
legacy `.simlink-test.json` imports remain supported for existing exports.

The [working project](../project_management/project_management.json) links
all 28 active Communication requirements and 53 requirement/project pairs to
13 cases with executable steps. TC-019 through TC-027 cover CAN admission and
interrupts, transport v2, the RXU01 radio gateway, and control axes. TC-015
and TC-017 previously included native checks in their procedures.
Requirement 83 describes framed priority and the STOP request-ACK gate.

Historical verification below used native host-test steps in Simlink. Native
steps are no longer accepted by the current test-automation schema; those
results are historical and do not describe the current execution path.
TC-019, TC-027 and TC-017 retain their physical/manual observations in written
procedures, and TC-022 retains its operator source review. Bench checks remain
pending.

## Executable Python procedures — 2026-12-12

The prior Simlink loader parsed `run(test)` calls into metadata instead of
executing the procedure. Simlink now executes the restricted procedure and
consumes its allow-listed UDS, wait and operator-checkpoint operations through
the CAN test runner. The source is not unrestricted Python: imports and
unsupported statements are rejected, and the runner still enforces approval,
transmission ownership, expected-response matching and operator confirmation.
Legacy JSON import remains supported. The focused Simlink automation suite
passed 19 tests, including actual virtual-CAN execution of the generated
procedure and rejection of imports. No physical CAN or hardware test was run.

## Physical title-named script folders — 2026-12-12

The 57 title-named Python scripts are stored under
`test_scripts/<component>/<DID-or-SID>/`; Diagnostic cases without a linked
DID use their SID, while Communication cases without a DID remain under
`No linked DID`. SpecLink's default export path follows the same mapping.
SHA-256 checks confirmed the moves preserved every file's contents. The full
90-test SpecLink suite and 19-test Simlink automation suite passed.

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

## Requirement formal review (2026-12-08)

Use temporary projects for the review checks.

| Workflow | Expected result |
| --- | --- |
| Diagnostic and Communication requirements | A requirement in In Work can be submitted as Ready for review. Information and Heading entries have no formal review. |
| Decisions and comments | Each of the three reviewer roles can record a decision. Saving decisions leaves the item Ready for review. After all three are Reviewed, an explicit State change finalizes the same revision. |
| Revision history | Returning a released requirement to In Work and resubmitting starts a new round. Prior decisions and comments remain available after reopening the saved project. |
| Compatibility | Existing project files load with their original requirement IDs and states. An attempt to release an unreviewed requirement is rejected before the project file is written. |

An independent temporary-project check loaded and saved the working catalog
with all 37 existing releases intact. It verified that the application
rejected an unreviewed release and a material edit to a released requirement
without changing the saved copy. An offscreen Diagnostic check used the State
cell and Formal review action, then verified the released revision after
reopening the project. An offscreen Communication check submitted a
requirement, added a comment and saved a rejection. It then recorded all
three Reviewed decisions and verified the released revision and comment
after reopening the project.

The initial offscreen suite passed 75 of 76 tests. The remaining failure
matched the baseline VIN initialization requirement under the NRC heading.
After moving F190 requirement 57 under Read requirements → Functionality,
the offscreen suite passed all 76 tests. The requirement's text, acceptance
criteria, variants, state and revision were preserved.

## F190 requirements review (2026-12-08)

Codex performed the Embedded engineer and Test engineer reviews of
requirements 30 and 116. Requirement 30's invalid ranges match the
character checks in all four ECU sources. TC-014 now includes 0x00 and the
DCM120 settled-Neutral and idle ESC preconditions. Its test script
validated for each configured ECU. Requirement 116's criteria now include
the Default Session rejection and the existing Extended Session inhibit
and readback checks. The DCM120 native runner completed all 13 suites,
including 260 UDS checks, with zero failures. Physical bench checks and
execution of the revised TC-014 remain pending.

## Communication testability audit (2026-12-08)

The audit covered all 32 initially active Communication requirements.
The working project now has 30 Communication requirements across 39
requirement and ECU pairs. Each pair has a linked case with a host
fixture, a wire-level check, or an isolated bench observation.
TesterPresent and ECU Hard Reset now have 12 requirements under
Diagnostic → UDS services, with their original linked cases.

| Scope | Verification |
| --- | --- |
| Receive service and CAN faults | TC-019 through TC-021 link standard frame admission, two buffers under one interrupt, oversized DLC handling, and timed retries to application and register fixtures. |
| Command transport | TC-022 through TC-024 cover ordering, inactivity, dispatch, STOP and unassigned requests. TC-038 exercises DCM120's 10 s absolute timeout with a synthetic progressing response. The RXU01 absolute limit remains an Information entry because its current exchange cannot exercise that boundary. |
| Radio and control axes | TC-025 through TC-027 and TC-029 link peer validation, ACK behavior, axis publication and expiry, sequence recovery, and steering and throttle outputs to host or isolated bench checks. |
| ISO-TP and lighting | TC-015 and TC-028 cover address pairs and transmit faults. TC-030 covers lamp input boundaries and brake expiry. |
| Diagnostic services | TC-017 covers hard reset responses and reboot ordering. TesterPresent cases cover positive replies, suppression, NRCs and S3. TC-006 now crosses the original S3 deadline for both keepalive forms. |

The DCM120, RXU01, SCM110 and LMCU100 host runners completed with zero
failures in their maintained suites. Physical CAN, radio and PWM
observations and bench reset checks remain pending. Prior catalog
revisions retain obsolete Communication requirements 88–90.

## Service authoring and images (2026-12-08)

The UDS services and Communication workspaces use the DID page layout
with a navigator on the left, the selected topic in the center and
entry actions on the right. The Qt suite checks selection and searching
by requirement ID. It attaches a large PNG to each workspace, verifies
that the previews fit the Contents column, and reopens the saved JSON.

Requirements 154–164 and TC-039 through TC-049 cover session selection,
positive response suppression, unsupported session and truncated request
handling, and the service-level read and write response formats and
rejections. All new cases have separate, dollar-prefixed request and
expected response rows. The model checks links and script exports for
all four diagnostic ECUs. Bench execution of the new cases remains pending.

## SIDS case atomicity (2026-12-09)

Each SIDS case tests one scenario. Session selection can establish a
precondition, and F186 reads can observe the consequences of the request
under test. Use one case per malformed payload, suppression setting,
session or reset operating condition when each has a distinct verdict.

The working project preserves the previous cases and review comments in
history. Revisions of requirements 118 and 148 use supply current and
F186 as reset evidence. Revisions of 150 and 157 expect NRC `0x13` for
both short and long payloads, with separate cases for each. TC-053 covers
the trailing-byte rejection tracked in [SYS-FND-038](../../docs/FINDINGS.md#sys-fnd-038).

The model verifies case links, distinct scenarios, and the scripted S3
observations for 46 service cases across 151 applicable case and ECU pairs.
The existing DCM120 UDS review executable reported 247 checks and zero
failures. Hard-reset bench observations and ECU case execution remain pending.

### DID case reuse and inline State editing

The SID `0x22` and `0x2E` requirements now reuse existing DID coverage.
Obsolete duplicate cases retain their IDs and history. Their links are
displayed for obsolete requirements and excluded from active requirement backlinks.

| Requirement | Active cases |
| --- | --- |
| 158, read response format | TC-005 |
| 159, unsupported read DID | TC-044 |
| 160, invalid read length | TC-003 |
| 161, write response format | TC-046 |
| 162, unsupported write DID | TC-047 |
| 163, missing write data | TC-013 |
| 164, read-only DID write | TC-004 and TC-008 |

Qt exercises the State dropdown by clicking the cell in DIDs, SIDS and
Communication. The regression checks that saving review decisions leaves
the state at Ready for review, then releases the same revision using the
dropdown and verifies the saved review history.

The SIDS and Communication bulk-edit check uses the first-column
checkboxes to select two entries. It verifies that checking rows does
not modify the project, an invalid batch leaves all rows intact, and a
valid batch preserves unchecked rows. The check narrows the search to
one checked row and confirms that the hidden row keeps its original
state. Changes and review rounds survive saving and reopening.

## Diagnostic review and Communication bench coverage (2026-12-09)

The embedded and test engineers reviewed the current revisions of all
22 active SIDS requirements. The Owner had reviewed requirements 121, 124,
150, 151 and 154–164, which were released. Requirements 118–120, 122,
123, 148 and 149 remain Ready for review with both specialist decisions
recorded. F190 DID requirements 24 and 57 also moved to Ready for review
with both specialist decisions recorded. TC-010 exports for SCM110,
LMCU100 and RXU01. The review validates the specifications and their
test coverage. The updated SIDS catalog has
34 active cases and 115 applicable case and ECU pairs. Their current
revisions have no recorded physical execution.

The DCM120 [reset plan](../../DCM120/docs/UDS_ISO14229_TEST_PLAN.md#ecu-hard-reset-verification)
uses CAN and F186 observations before S3 expiry. Native fixtures provide
evidence for reset authorization and transmit ordering. Observing an early
return to Default Session establishes the diagnostic session behavior.
Requirements 152 and 78 became Information 165 and 166 at the Owner's
request. Their native evidence and original records are preserved.

### Communication checks by available evidence

The table assumes access to Simlink and the CAN adapter. Radio injection
and physical PWM measurement are separate capabilities.

| What the bench can observe | Requirement IDs | Evidence needed |
| --- | --- | --- |
| CAN traffic in Simlink | 92 | Capture the addressed ECU's F151 First Frame, tester Flow Control and ECU Consecutive Frame. Have another ECU connected when checking that it stays silent. The capture steps are in TC-015 and TC-028. |
| CAN protocol behavior with a controlled sender | 80, 81, 85 | A tester that can send and withhold the exact frames can check ordering, timeout recovery and the unassigned-command reply. The current cases use host fixtures to control the stimulus and verify exact boundaries and dispatch effects. |
| Lamp outputs | 130, 131, 147 | Observe the reverse and brake lamps while sending controlled mode and axes PDUs. The native fixture checks the exact 100 ms timeout and malformed-frame behavior. |
| Steering and throttle outputs | 113, 114, 128, 129, 146 | Use an isolated setup with propulsion disconnected. SCM110's generated-output telemetry can check commanded steering. A PWM capture is needed to verify the physical waveform and its timing. Native fixtures cover exact code values and boundary timing. |
| Radio and CAN correlation | 99, 101, 102, 104–106, 145 | Use a configurable ESP-NOW peer or a native fixture to generate the required sequence, timing, duplicate and malformed inputs. A CAN capture alone can confirm publication but cannot establish all radio admission and ACK outcomes. |
| Internal fault handling and dispatch | 71, 74, 76, 77, 82, 83, 87, 96, 143, 144 | Use host stimuli and register, dispatch or output evidence. A wire trace alone cannot verify buffer servicing, SPI failure recovery, fresh TX2IF, internal dispatch counts or the synthetic absolute-timeout case. |

The remaining Communication requirements retain their authoring states.
The host fixtures and the owner's bench observations provide different
parts of the acceptance evidence.

## Service case review follow-up (2026-12-10)

The Owner requested one normal and one suppressed session-control case.
TC-039 and TC-040 now cover both session transitions, with F186 readback.
TC-042 and TC-045 group short and long requests that share NRC 0x13.
TC-012 covers the Default Session VIN rejection and checks preserved VIN
contents. TC-046 covers positive F190 writes and exact readback on all
four diagnostic variants. Consolidated cases remain in history.

The embedded and test engineers reviewed the saved revisions of TC-012,
TC-039, TC-040, TC-042, TC-045, TC-046 and TC-047. TC-040 requires one
timestamped trace covering both physical CAN IDs to establish silence
after each suppressed request and verify the final F186 01 before S3
expiry. All 28 case and ECU exports validated. The seven cases await
the Owner's decision. Physical execution remains pending.
