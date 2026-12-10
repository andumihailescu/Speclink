"""Catalog and test workspaces for the engineering desktop app."""

import copy
from datetime import datetime, timezone
from html import escape
import json
from math import ceil
from pathlib import Path
import sys
import time

from PySide6.QtCore import QFileSystemWatcher, QEvent, QPoint, QProcess, QSignalBlocker, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QTextOption
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QFrame, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLayout, QLineEdit, QListWidget,
    QListWidgetItem, QMenu, QMessageBox,
    QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QSplitter, QStackedWidget, QStyle, QStyleOptionViewItem,
    QTableWidget, QTableWidgetItem,
    QTabWidget, QTextBrowser, QToolButton, QVBoxLayout, QWidget, QWidgetAction,
)

from diagnostic_catalog import SERVICES, empty_catalog
from test_automation import F151_BUILD_RESPONSE, MAX_WAIT_MS, format_response_pattern, script_specification, validate_steps
from test_automation.handoff import notify_simlink
from test_automation.results import read_results, result_directory
from .engineering import (
    AUTOMATION_MODES, FORMAL_REVIEWERS, PROJECTS, READY_FOR_REVIEW, REVIEW_DECISIONS,
    SECURITY_SAFETY_RELEVANCE, TEST_CATEGORIES, TEST_PRIORITIES, TEST_RESULT_LABELS, TEST_STATES, TOPIC_ENTRY_GROUPS,
    VERDICTS, all_reviews_complete, apply_case_edit, automation_status,
    build_executable_test_script, build_test_script, case_component, case_content_locked, case_display_id,
    case_in_project, case_projects, case_snapshot, case_state_choices, catalog_label, did_in_project, did_supports_service,
    detected_automation_status, format_rows, linked_case_reports, project_case_runs,
    requirement_variant_index, service_codes, uds_step_text, validate_case_edit, validate_engineering_data,
)
from .icons import ACCENT, TEST_RESULT_COLORS, action_button, action_icon, test_result_icon
from .requirement_cells import CheckRangeTable
from .model import WORKING_PROJECT_PATH, atomic_write, validate_released_catalog_formats
from .requirement_cells import WrappedRequirementDelegate

CASE_RESULT_COLUMN = 6
STEP_ACTION_COLUMN = 1
STEP_EXPECTED_COLUMN = 2
STEP_CHECK_COLUMN = 3
SIMLINK_VERDICTS = {"Passed": "Pass", "Failed": "Fail", "Error": "Inconclusive", "Cancelled": "Inconclusive"}
CASE_STATE_ICONS = {
    "New": ("plus", "#72B9F2"),
    "In Work": ("pencil", "#F2BA62"),
    READY_FOR_REVIEW: ("clipboard-check", "#72B9F2"),
    "Approved": ("clipboard-check", "#75F18A"),
    "Obsolete": ("archive", "#A1AAB5"),
}
CASE_ATTRIBUTE_FIELDS = (
    ("automation_classification", "Automation", ("Auto-detect", *AUTOMATION_MODES)),
    ("priority", "Priority", TEST_PRIORITIES),
    ("category", "Category", TEST_CATEGORIES),
    ("security_safety_relevance", "Security/Safety relevant", ("From category", *SECURITY_SAFETY_RELEVANCE)),
)
LEAVE_UNCHANGED = "Leave unchanged"


class LinkedTestCell(QTextBrowser):
    def __init__(self, anchors):
        super().__init__()
        self.setOpenLinks(False)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet("QTextBrowser { background: transparent; border: 0; padding: 0; }")
        self.document().setDocumentMargin(5)
        self.set_anchors(anchors)

    def set_anchors(self, anchors):
        self.setHtml("<br>".join(anchors))

    def height_for_cell(self, table, row, column):
        self.ensurePolished()
        option = QStyleOptionViewItem()
        option.initFrom(table)
        option.rect = table.visualItemRect(table.item(row, column))
        area = table.style().subElementRect(QStyle.SubElement.SE_ItemViewItemText, option, table)
        document = self.document().clone()
        document.setTextWidth(max(1, area.width()))
        return ceil(document.size().height()) + table.rowHeight(row) - area.height()

    def sizeHint(self):
        # The table measures the wrapped document at the column width separately.
        return self.minimumSizeHint()

    def wheelEvent(self, event):
        event.ignore()


def _table(labels, editable=False, *, check_column=None):
    table = QTableWidget(0, len(labels)) if check_column is None else CheckRangeTable(len(labels), check_column)
    table.setHorizontalHeaderLabels(labels)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    if not editable:
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    return table


def _append(table, values):
    row = table.rowCount()
    table.insertRow(row)
    for column, value in enumerate(values):
        table.setItem(row, column, QTableWidgetItem(str(value)))


def _buttons(layout, actions):
    row = QHBoxLayout()
    buttons = []
    for caption, icon, description, handler in actions:
        button = action_button(caption, icon, description)
        button.clicked.connect(handler)
        row.addWidget(button)
        buttons.append(button)
    row.addStretch()
    layout.addLayout(row)
    return buttons


def _edit(owner, title, fields, on_save, extra=None, form_tab=None):
    dialog = QDialog(owner)
    dialog.setWindowTitle(title)
    single_text = extra is None and len(fields) == 1 and fields[0][3] in ("", "multiline")
    inline_panel = extra is not None and form_tab is None
    if single_text:
        dialog.resize(640, 172 if fields[0][3] == "multiline" else 86)
    elif not inline_panel:
        dialog.resize(860 if extra else 670, 620 if extra else 540)
    layout = QVBoxLayout(dialog)
    if inline_panel:
        layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
    form = QFormLayout()
    widgets = {}
    for key, label, value, kind in fields:
        if kind == "multiline":
            widget = QPlainTextEdit(value)
            if not single_text:
                widget.setMaximumHeight(95)
        elif kind == "verdict" or isinstance(kind, tuple):
            widget = QComboBox()
            widget.addItems(VERDICTS if kind == "verdict" else kind)
            widget.setCurrentText(value)
        else:
            widget = QLineEdit(value)
            widget.setReadOnly(kind == "readonly")
        if single_text:
            widget.setAccessibleName(label)
            layout.addWidget(widget, 1)
        else:
            form.addRow(label, widget)
        widgets[key] = widget
    if single_text:
        widgets[fields[0][0]].setFocus()
    elif form_tab is None:
        layout.addLayout(form)
    else:
        details = QWidget()
        details.setLayout(form)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(details)
        extra.insertTab(0, scroll, form_tab)
        extra.setCurrentIndex(0)
    if extra is not None:
        layout.addWidget(extra, 0 if inline_panel else 1)
    error = QLabel()
    error.setWordWrap(True)
    layout.addWidget(error)
    if single_text or inline_panel:
        error.hide()
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setToolTip(
        "Apply this text to the case draft." if single_text else "Apply the values in this form to the open file."
    )
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setToolTip("Close the form and discard these edits.")
    layout.addWidget(buttons)

    def accept():
        values = {}
        for key, widget in widgets.items():
            if isinstance(widget, QPlainTextEdit):
                value = widget.toPlainText()
            elif isinstance(widget, QComboBox):
                value = widget.currentText()
            else:
                value = widget.text()
            values[key] = value.strip()
        try:
            on_save(values)
        except ValueError as exc:
            error.setText(str(exc))
            error.show()
            return
        dialog.accept()

    buttons.accepted.connect(accept)
    buttons.rejected.connect(dialog.reject)
    dialog.exec()


STEP_ACTIONS = {"uds": "Send UDS and check response", "wait": "Wait",
                "native": "Run ECU host tests", "operator": "Operator checkpoint"}


def _step_cells(step):
    action = step.get("action")
    if action == "uds":
        return f"{step['title']}\nSend {step['request']}", step["expected"]
    if action == "wait":
        return f"{step['title']}\nWait {step['duration_ms']:,} ms", "Wait completes."
    if action == "native":
        return step["title"], "The selected ECU host-test runner exits successfully."
    if action == "operator":
        return step["title"], "Operator confirms completion."
    return step["title"], step["expected"]


def _step_summaries(steps):
    rows = [_step_cells(step) for step in steps]
    return tuple("\n".join(f"{number}. {text}" for number, text in enumerate(column, 1))
                 for column in zip(*rows))


def _written_steps(case):
    if "procedure_steps" in case:
        return case["procedure_steps"]
    summary = case["steps"], case["expected"]
    if case["steps"] and summary != _step_summaries(case.get("automation_steps", [])):
        return [{"title": summary[0], "expected": summary[1]}]
    return []


def _steps_table():
    table = _table(("Step No.", "Test step", "Expected result", ""))
    table.verticalHeader().hide()
    header = table.horizontalHeader()
    header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
    header.setSectionResizeMode(STEP_CHECK_COLUMN, QHeaderView.ResizeMode.Fixed)
    header.moveSection(STEP_CHECK_COLUMN, 0)
    header.setStyleSheet("QHeaderView::section { padding-left: 8px; padding-right: 8px; }")
    table.setColumnWidth(0, 98)
    table.setColumnWidth(STEP_CHECK_COLUMN, 30)
    return table


def _fill_steps(table, steps, *, read_only=False):
    table.setRowCount(0)
    for number, step in enumerate(steps, 1):
        action, expected = (
            uds_step_text(step["request"], step["expected"])
            if step.get("action") == "uds" else _step_cells(step)
        )
        _append(table, (number, action, format_response_pattern(expected)))
        if step.get("action") == "uds":
            table.item(number - 1, STEP_ACTION_COLUMN).setToolTip(step["title"])
        elif step.get("action") in ("wait", "operator"):
            table.item(number - 1, STEP_EXPECTED_COLUMN).setToolTip("This result is determined by the automated action.")
        checkbox = QTableWidgetItem()
        checkbox.setFlags(Qt.ItemFlag.NoItemFlags if read_only
                          else Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
        checkbox.setCheckState(Qt.CheckState.Unchecked)
        checkbox.setToolTip(f"Select step {number}")
        table.setItem(number - 1, STEP_CHECK_COLUMN, checkbox)
    table.resizeRowsToContents()


def _fit_detail_table(table):
    rows = sum(table.rowHeight(row) for row in range(table.rowCount()))
    table.setFixedHeight(table.horizontalHeader().height() + rows + 2 * table.frameWidth() + 2)


def _fit_step_rows(table):
    table.resizeRowsToContents()
    _fit_detail_table(table)


def _text_label(label=None):
    if label is None:
        label = QLabel()
    label.setWordWrap(True)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return label


class EditableCaseText(QLabel):
    edit_requested = Signal()

    def __init__(self, title):
        super().__init__()
        _text_label(self)
        self.editable = True
        self.edit_box = None
        self.setAccessibleName(f"Edit {title.lower()}")
        self.edit_tip = f"Click to edit {title.lower()}."
        self.setToolTip(self.edit_tip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def make_box_editable(self, box):
        self.edit_box = box
        box.setCursor(Qt.CursorShape.PointingHandCursor)
        box.installEventFilter(self)

    def set_editable(self, editable):
        self.editable = editable
        self.setCursor(Qt.CursorShape.PointingHandCursor if editable else Qt.CursorShape.IBeamCursor)
        self.setToolTip(self.edit_tip if editable else "Set State to In Work and save to edit.")
        if self.edit_box is not None:
            self.edit_box.setCursor(Qt.CursorShape.PointingHandCursor if editable else Qt.CursorShape.ArrowCursor)

    def eventFilter(self, watched, event):
        if (self.editable and event.type() == QEvent.Type.MouseButtonRelease
                and event.button() == Qt.MouseButton.LeftButton):
            self.edit_requested.emit()
            return True
        return super().eventFilter(watched, event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            if self.editable and not self.hasSelectedText():
                self.edit_requested.emit()

    def keyPressEvent(self, event):
        if self.editable and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            event.accept()
            self.edit_requested.emit()
        else:
            super().keyPressEvent(event)


class CaseDescriptionScroll(QScrollArea):
    def fit_description(self):
        label = self.widget()
        if label is not None:
            width = max(1, self.contentsRect().width())
            height = min(144, max(28, label.heightForWidth(width) + 4))
            if self.minimumHeight() != height:
                self.setFixedHeight(height)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_description()


def _section(layout, title, widget, stretch=0):
    group = QGroupBox(title)
    content = QVBoxLayout(group)
    content.setContentsMargins(7, 4, 7, 4)
    content.addWidget(widget)
    layout.addWidget(group, stretch)
    return group


class TestStepsEditor(QWidget):
    def __init__(self, steps, *, automated=False, on_change=None):
        super().__init__()
        self.automated = automated
        self.on_change = on_change
        self.allow_empty = True
        self.read_only = False
        self.steps = copy.deepcopy(steps)
        layout = QVBoxLayout(self)
        self.table = _steps_table()
        self.table.setAccessibleName("Automated steps" if automated else "Written test steps")
        layout.addWidget(self.table)
        toolbar = QHBoxLayout()
        self.add_button = QPushButton("Add step")
        self.add_button.clicked.connect(lambda: self.edit_step(new=True))
        toolbar.addWidget(self.add_button)
        self.remove_button = QPushButton("Remove selected")
        self.up_button = QPushButton("Move up")
        self.down_button = QPushButton("Move down")
        for button, handler in (
            (self.remove_button, self.remove),
            (self.up_button, lambda: self.move(-1)), (self.down_button, lambda: self.move(1)),
        ):
            button.clicked.connect(handler)
            toolbar.addWidget(button)
        toolbar.addStretch()
        layout.addLayout(toolbar)
        self.table.itemSelectionChanged.connect(self.update_actions)
        self.table.itemChanged.connect(self.update_actions)
        self.table.cellClicked.connect(self._open_step)
        if self.on_change is not None:
            self.table.horizontalHeader().sectionResized.connect(lambda *_: _fit_step_rows(self.table))
        self.refresh(0)

    def load_steps(self, steps, *, automated, allow_empty, read_only=False):
        self.steps = copy.deepcopy(steps)
        self.automated = automated
        self.allow_empty = allow_empty
        self.read_only = read_only
        self.table.setAccessibleName("Automated steps" if automated else "Written test steps")
        self.refresh(max(0, self.table.currentRow()))

    def refresh(self, row, checked_rows=()):
        with QSignalBlocker(self.table):
            _fill_steps(self.table, self.steps, read_only=self.read_only)
            for checked in checked_rows:
                self.table.item(checked, STEP_CHECK_COLUMN).setCheckState(Qt.CheckState.Checked)
            if self.on_change is not None:
                _fit_detail_table(self.table)
            if self.steps:
                self.table.selectRow(min(row, len(self.steps) - 1))
        self.update_actions()

    def _selected_rows(self):
        checked = [row for row in range(self.table.rowCount())
                   if self.table.item(row, STEP_CHECK_COLUMN).checkState() == Qt.CheckState.Checked]
        if checked:
            return checked
        row = self.table.currentRow()
        return [row] if 0 <= row < len(self.steps) else []

    def update_actions(self):
        rows = self._selected_rows()
        self.add_button.setEnabled(not self.read_only)
        self.remove_button.setEnabled(not self.read_only and bool(rows)
                                      and (self.allow_empty or len(rows) < len(self.steps)))
        selected = set(rows)
        self.up_button.setEnabled(not self.read_only and self._can_move(selected, -1))
        self.down_button.setEnabled(not self.read_only and self._can_move(selected, 1))

    def _can_move(self, rows, offset):
        return any(0 <= row + offset < len(self.steps) and row + offset not in rows for row in rows)

    def remove(self):
        if self.read_only:
            return
        rows = self._selected_rows()
        if rows and (self.allow_empty or len(rows) < len(self.steps)):
            removed = set(rows)
            self._apply_toolbar_change([step for row, step in enumerate(self.steps) if row not in removed], rows[0])

    def move(self, offset):
        if self.read_only:
            return
        rows = self._selected_rows()
        selected = set(rows)
        if not self._can_move(selected, offset):
            return
        keep_checks = self.table.item(rows[0], STEP_CHECK_COLUMN).checkState() == Qt.CheckState.Checked
        steps = self.steps.copy()
        # Start at the leading edge so adjacent selected rows move together.
        for row in rows if offset < 0 else reversed(rows):
            destination = row + offset
            if 0 <= destination < len(steps) and destination not in selected:
                steps[row], steps[destination] = steps[destination], steps[row]
                selected.remove(row)
                selected.add(destination)
        self._apply_toolbar_change(steps, min(selected), selected if keep_checks else ())

    def _apply_toolbar_change(self, steps, row, checked_rows=()):
        try:
            self._apply_steps(steps, row, checked_rows)
        except ValueError as error:
            QMessageBox.warning(self, "Test steps", str(error))

    def _apply_steps(self, steps, row, checked_rows=()):
        if self.on_change is None:
            self.steps = steps
        else:
            self.on_change(self.automated, steps)
        self.refresh(row, checked_rows)

    def _open_step(self, row, column):
        if column == STEP_ACTION_COLUMN:
            self.edit_step(row=row, field="title")
        elif column == STEP_EXPECTED_COLUMN:
            self.edit_step(row=row, field="expected")

    def _apply_step(self, row, step):
        if self.automated:
            validate_steps([step])
        self._apply_steps(self.steps[:row] + [step] + self.steps[row + 1:], row)

    @staticmethod
    def _expected_payload(value):
        return " ".join(token if token.startswith("$") else token.upper() for token in value.split())

    def edit_step(self, new=False, *, row=None, field=None):
        if self.read_only:
            return
        if new:
            row = len(self.steps)
        elif row is None:
            rows = self._selected_rows()
            if len(rows) != 1:
                return
            row = rows[0]
        if not self.automated:
            step = {"title": "", "expected": ""} if new else self.steps[row]

            def save(values):
                updated = dict(step, **values)
                if not all(updated.values()):
                    raise ValueError("Enter a test step and its expected result.")
                self._apply_step(row, updated)

            fields = [("title", "Test step", step["title"], "multiline"),
                      ("expected", "Expected result", step["expected"], "multiline")]
            if field is None:
                _edit(self, "Test step", fields, save)
            else:
                selected_field = next(item for item in fields if item[0] == field)
                _edit(self, f"Edit {selected_field[1].lower()}", [selected_field], save)
            return
        step = {"action": "uds", "title": ""} if new else self.steps[row]
        if field == "expected":
            if step["action"] != "uds":
                return

            def save_response(values):
                self._apply_step(row, dict(step, expected=self._expected_payload(values["expected"])))

            _edit(self, "Edit expected response",
                  [("expected", "Expected UDS response", step["expected"], "")], save_response)
            return
        keep_expected = not new and step["action"] == "uds"
        dialog = QDialog(self)
        dialog.setWindowTitle("Automated step")
        dialog.resize(520, 240)
        form = QFormLayout(dialog)
        action = QComboBox()
        for identifier, label in STEP_ACTIONS.items():
            action.addItem(label, identifier)
        action.setCurrentIndex(action.findData(step["action"]))
        title = QLineEdit(step["title"])
        request = QLineEdit(step.get("request", ""))
        request.setPlaceholderText("22 F1 86")
        expected = QLineEdit(step.get("expected", ""))
        expected.setPlaceholderText("62 F1 86 01")
        expected.setToolTip("Enter complete UDS bytes, $XX for an unchecked byte, $name for a run-time byte, "
                            "or No response for a suppress-positive "
                            f"request. For 22 F1 51, use {F151_BUILD_RESPONSE} to check the selected software build. "
                            "For 22 F1 90, use 62 F1 90 followed by seventeen $XX tokens to check only response length "
                            "and headers. Use 62 F1 90 $capture_vin to save the VIN and 62 F1 90 $stored_vin to compare it.")
        duration = QSpinBox()
        duration.setRange(1, MAX_WAIT_MS)
        duration.setValue(step.get("duration_ms", 1000))
        form.addRow("Action", action)
        form.addRow("Step / instruction", title)
        form.addRow("UDS request (hex)", request)
        form.addRow("Expected UDS response", expected)
        form.addRow("Duration (ms)", duration)
        error = QLabel()
        error.setWordWrap(True)
        form.addRow(error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        form.addRow(buttons)

        def show_parameters():
            selected = action.currentData()
            form.setRowVisible(request, selected == "uds")
            form.setRowVisible(expected, selected == "uds" and not keep_expected)
            form.setRowVisible(duration, selected == "wait")

        def save_step():
            selected = action.currentData()
            updated = {"action": selected, "title": title.text().strip()}
            if selected == "uds":
                updated.update(request=" ".join(request.text().split()).upper(),
                               expected=step["expected"] if keep_expected else self._expected_payload(expected.text()))
            if selected == "wait":
                updated["duration_ms"] = duration.value()
            try:
                self._apply_step(row, updated)
            except ValueError as exc:
                error.setText(str(exc))
                return
            dialog.accept()

        action.currentIndexChanged.connect(show_parameters)
        buttons.accepted.connect(save_step)
        buttons.rejected.connect(dialog.reject)
        show_parameters()
        dialog.exec()


class EngineeringWorkspace:
    def __init__(self, window):
        self.window = window
        self._opening_simlink = False
        self._run_project_path = None
        self._run_watcher = QFileSystemWatcher(window)
        self._run_refresh = QTimer(window)
        self._run_refresh.setSingleShot(True)
        self._run_refresh.setInterval(75)
        self._run_refresh.timeout.connect(self._simlink_results_changed)
        self._run_watcher.directoryChanged.connect(lambda _: self._run_refresh.start())
        self._simlink_results = {}
        self.case_draft = None
        self.tests = QWidget()
        layout = QHBoxLayout(self.tests)
        self.test_pages = QStackedWidget()
        columns = (
            ("ID", ()), ("Name", ()), ("State", TEST_STATES),
            ("Automation", AUTOMATION_MODES),
            ("Priority", TEST_PRIORITIES), ("Category", TEST_CATEGORIES),
            ("Last result", tuple(TEST_RESULT_LABELS[verdict] for verdict in (None, *VERDICTS))),
            ("Last build", ()),
        )
        self.case_table = _table(tuple(label for label, _ in columns), check_column=0)
        header = self.case_table.horizontalHeader()
        self.case_table.verticalHeader().hide()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(CASE_RESULT_COLUMN, QHeaderView.ResizeMode.Fixed)
        result_header = self.case_table.horizontalHeaderItem(CASE_RESULT_COLUMN)
        result_header.setText("")
        result_header.setIcon(action_icon("clipboard-check"))
        result_header.setToolTip("Last result")
        result_header.setData(Qt.ItemDataRole.AccessibleTextRole, "Last result")
        header.setStyleSheet("""
            QHeaderView::section { padding-left: 8px; padding-right: 8px; }
            QHeaderView::section:first { padding-left: 30px; }
            QHeaderView::section:last { padding-right: 32px; }
        """)
        for column, width in enumerate((76, 0, 132, 134, 104, 132, 36, 150)):
            if width:
                self.case_table.setColumnWidth(column, width)
        self.case_table.cellDoubleClicked.connect(lambda *_: self.show_case_details())
        self.case_select_all = QCheckBox(header.viewport())
        self.case_select_all.setAccessibleName("Select all visible test cases")
        self.case_select_all.setToolTip("Check or uncheck all visible test cases")
        self.case_select_all.setFixedSize(24, 24)
        self.case_select_all.setStyleSheet("QCheckBox { margin: 0; padding: 0; spacing: 0; }")
        self.case_select_all.clicked.connect(self._set_all_visible_case_checks)
        self.case_table.itemChanged.connect(self._case_check_changed)
        self.case_filter_button = QToolButton(header.viewport())
        self.case_filter_button.setAccessibleName("Test case filters")
        self.case_filter_button.setIcon(action_icon("filter", family="carbon"))
        self.case_filter_button.setIconSize(QSize(16, 16))
        self.case_filter_button.setFixedSize(24, 24)
        self.case_filter_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.case_filter_button.setStyleSheet("""
            QToolButton { background: transparent; border: 0; margin: 0; padding: 0; }
            QToolButton:hover, QToolButton:focus { background: #3B4C54; }
        """)
        self.case_filter_menu = QMenu(self.case_filter_button)
        self.case_filter_button.clicked.connect(self._show_case_filters)
        header.sectionResized.connect(self._position_case_header_controls)
        header.geometriesChanged.connect(self._position_case_header_controls)
        self.case_table.horizontalScrollBar().valueChanged.connect(self._position_case_header_controls)
        self._position_case_header_controls()
        filter_panel = QWidget()
        filter_layout = QVBoxLayout(filter_panel)
        filters = QFormLayout()
        filters.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.case_filters = []
        for label, choices in columns:
            if choices:
                editor = QComboBox()
                editor.addItem("Any", "")
                for choice in choices:
                    editor.addItem(choice, choice)
                editor.currentIndexChanged.connect(self._apply_case_filters)
            else:
                editor = QLineEdit()
                editor.setClearButtonEnabled(True)
                editor.textChanged.connect(self._apply_case_filters)
            editor.setAccessibleName(f"Filter by {label}")
            self.case_filters.append(editor)
            filters.addRow(label, editor)
        filter_layout.addLayout(filters)
        footer = QHBoxLayout()
        self.case_filter_status = QLabel()
        footer.addWidget(self.case_filter_status, 1)
        clear_filters = QPushButton("Clear filters")
        clear_filters.clicked.connect(self._clear_case_filters)
        footer.addWidget(clear_filters)
        filter_layout.addLayout(footer)
        filter_action = QWidgetAction(self.case_filter_menu)
        filter_action.setDefaultWidget(filter_panel)
        self.case_filter_menu.addAction(filter_action)
        self.test_pages.addWidget(self.case_table)
        self._build_case_page()
        layout.addWidget(self.test_pages, 1)
        self.test_actions = QWidget()
        actions = QVBoxLayout(self.test_actions)
        self.bulk_edit_button = action_button("Bulk edit", "pencil", "Edit the checked cases in the current list.")
        self.bulk_edit_button.setEnabled(False)
        self.bulk_edit_button.clicked.connect(self.bulk_edit_cases)
        actions.addWidget(self.bulk_edit_button)
        for caption, icon, description, handler in (
            ("Add test case", "test-pipe", "Write a test specification and link it to requirements.", self.add_case),
            ("Delete test cases", "trash", "Delete checked cases, or the selected case if none are checked.", self.delete_cases),
            ("Open in Simlink", "file-export", "Load the selected case directly in Simlink Automated Tests.", self.open_in_simlink),
            ("Export test script", "file-export", "Save a portable copy of the selected case's automated steps.", self.export_test_script),
            ("Record run", "clipboard-check", "Log a verdict, build, and evidence from a completed or blocked test run.", self.record_run),
        ):
            button = action_button(caption, icon, description)
            button.clicked.connect(handler)
            actions.addWidget(button)
        actions.addStretch()
        layout.addWidget(self.test_actions)
        self.test_actions_toggle = window._panel_toggle(
            self.test_actions, "test actions", False, Qt.ArrowType.RightArrow)
        layout.addWidget(self.test_actions_toggle, 0, Qt.AlignmentFlag.AlignVCenter)

        self.database = QWidget()
        layout = QVBoxLayout(self.database)
        did_toolbar = QHBoxLayout()
        self.database_search = QLineEdit()
        self.database_search.setPlaceholderText("Search DIDs and definitions")
        self.database_search.setToolTip("Search by DID, name, service, or ECU.")
        self.database_search.setMaximumWidth(260)
        self.database_search.setClearButtonEnabled(True)
        self.database_search.textChanged.connect(self._search_database)
        did_toolbar.addWidget(self.database_search)
        for text, icon, description, handler in (
            ("Add DID", "database-plus", "Create a DID record with an owner, service, and name.", window.add_did),
            ("Remove DID", "trash", "Remove the DID and its requirements from every project that uses it.", window.remove_did),
            ("Add definition", "binary", "Describe the request and response bytes for a DID.",
             lambda: self.edit_definition(new=True)),
            ("Edit definition", "pencil", "Change the selected definition's fields, encodings, or ECU variants.", self.edit_definition),
            ("Publish catalog", "database-export", "Write the versioned catalog JSON for Simlink.", self.publish),
        ):
            button = action_button(text, icon, description)
            button.clicked.connect(handler)
            did_toolbar.addWidget(button)
        did_toolbar.addStretch()
        layout.addLayout(did_toolbar)

        split = QSplitter(Qt.Orientation.Vertical)
        details_scroll = QScrollArea()
        details_scroll.setWidgetResizable(True)
        details_scroll.setWidget(window.did_details)
        split.addWidget(details_scroll)

        definitions = QWidget()
        definition_layout = QVBoxLayout(definitions)
        definition_layout.setContentsMargins(0, 6, 0, 0)
        self.catalog_label = QLabel()
        definition_layout.addWidget(self.catalog_label)
        self.catalog_table = _table(("Definition", "Name", "Service", "DID", "ECU variants"))
        self.catalog_table.cellClicked.connect(self._select_definition_did)
        self.catalog_table.cellDoubleClicked.connect(lambda *_: self.edit_definition())
        definition_layout.addWidget(self.catalog_table)
        self.catalog_table.setToolTip("Double-click a wire definition to edit it.")
        split.addWidget(definitions)
        split.setSizes([390, 240])
        layout.addWidget(split)

    def _build_case_page(self):
        self.case_page = QWidget()
        self._rendered_case_id = None
        layout = QVBoxLayout(self.case_page)
        layout.setContentsMargins(0, 0, 0, 0)
        self.case_save_button = action_button("Save", "device-floppy", "Apply the case draft to the open project.")
        self.case_cancel_button = QPushButton("Cancel")
        self.case_cancel_button.setToolTip("Discard all pending edits to this test case.")
        self.case_save_button.setEnabled(False)
        self.case_cancel_button.setEnabled(False)
        self.case_save_button.clicked.connect(self._save_case_draft)
        self.case_cancel_button.clicked.connect(self._cancel_case_draft)
        heading = QHBoxLayout()
        self.case_back_button = QToolButton()
        self.case_back_button.setIcon(action_icon("arrow-left"))
        self.case_back_button.setIconSize(QSize(16, 16))
        self.case_back_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.case_back_button.setFixedSize(24, 24)
        self.case_back_button.setStyleSheet(f"""
            QToolButton {{
                background: transparent;
                border: 1px solid transparent;
                border-radius: 3px;
                margin: 0;
                padding: 0;
            }}
            QToolButton:hover {{ background: #3B4C54; }}
            QToolButton:focus {{ border-color: {ACCENT}; }}
        """)
        self.case_back_button.setAccessibleName("Back to test cases")
        self.case_back_button.setToolTip("Back to test cases")
        self.case_back_button.clicked.connect(self.show_case_list)
        self.case_simlink_button = action_button(
            "Open in Simlink", "file-export", "Load this case directly in Simlink Automated Tests."
        )
        self.case_simlink_button.clicked.connect(self.open_in_simlink)
        record_run = action_button("Record run", "clipboard-check", "Record a result and its evidence.")
        record_run.clicked.connect(self.record_run)
        self.case_id = _text_label()
        self.case_id.setWordWrap(False)
        self.case_id.setAccessibleName("Test case ID, read-only")
        separator = QLabel("|")
        self.case_title = self._editable_case_text("title", "Test case name")
        for label in (self.case_id, separator, self.case_title):
            label.setStyleSheet("font-size: 18px; font-weight: bold;")
        self.case_title.setMinimumWidth(1)
        heading.addWidget(self.case_back_button, 0, Qt.AlignmentFlag.AlignTop)
        heading.addWidget(self.case_id, 0, Qt.AlignmentFlag.AlignTop)
        heading.addWidget(separator, 0, Qt.AlignmentFlag.AlignTop)
        heading.addWidget(self.case_title, 0, Qt.AlignmentFlag.AlignTop)
        heading.addStretch(1)
        for button in (self.case_simlink_button, record_run, self.case_save_button, self.case_cancel_button):
            heading.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(heading)

        self.case_attribute_editors = {}
        context = QHBoxLayout()
        self.case_project_area = QComboBox()
        self.case_project_area.setAccessibleName("Project Area")
        self.case_project_area.addItem("TT02ULTRA")
        state = self._case_attribute_editor("state", "State", TEST_STATES)
        state.setIconSize(QSize(16, 16))
        for index in range(state.count()):
            icon, color = CASE_STATE_ICONS[state.itemData(index)]
            state.setItemIcon(index, action_icon(icon, color=color))
        for caption, editor in (("Project Area", self.case_project_area), ("State", state)):
            editor.setMinimumWidth(146)
            editor.setStyleSheet(
                "QComboBox { combobox-popup: 0; padding-left: 8px; padding-right: 24px; min-height: 0; }"
            )
            label = QLabel(caption)
            label.setBuddy(editor)
            context.addWidget(label)
            context.addWidget(editor)
        context.addStretch(1)
        layout.addLayout(context)

        self.case_description = self._editable_case_text("description", "Test description")
        self.case_description.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.case_description_scroll = CaseDescriptionScroll()
        self.case_description_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.case_description_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.case_description_scroll.setWidgetResizable(True)
        self.case_description_scroll.setWidget(self.case_description)
        description_box = _section(layout, "Test description", self.case_description_scroll)
        self.case_description.make_box_editable(description_box)

        self.case_sections = QTabWidget()
        self.case_sections.setAccessibleName("Test case sections")
        attribute_fields = QWidget()
        attributes = QFormLayout(attribute_fields)
        attributes.setContentsMargins(0, 0, 0, 0)
        attributes.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        for field, label, choices in CASE_ATTRIBUTE_FIELDS:
            attributes.addRow(label, self._case_attribute_editor(field, label, choices))
        self.case_variant_button = QPushButton()
        self.case_variant_button.setAccessibleName("Project Variant")
        self.case_variant_button.setToolTip("Choose applicable ECU variants or inherit them from linked requirements.")
        self.case_variant_button.setMaximumWidth(320)
        self.case_variant_button.clicked.connect(self._edit_case_variants)
        attributes.addRow("Project Variant", self.case_variant_button)
        _, self.case_attributes = self._add_case_section("Summary", attribute_fields, box_title="Attributes")

        requirement_panel = QWidget()
        requirement_layout = QVBoxLayout(requirement_panel)
        requirement_layout.setContentsMargins(0, 0, 0, 0)
        self.case_requirement_buttons = _buttons(requirement_layout, (
            ("Add requirement", "plus", "Link existing requirements to this case.", self._add_case_requirements),
            ("Remove checked", "trash", "Remove the checked requirement links.", self._remove_case_requirements),
        ))
        self.case_requirements = _table(("ID", "Requirement text", ""))
        self.case_requirements.verticalHeader().hide()
        self.case_requirements.setWordWrap(True)
        self.case_requirements.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.case_requirements.setItemDelegate(WrappedRequirementDelegate(self.case_requirements))
        self.case_requirements.setStyleSheet(f"QTableWidget::item {{ color: {ACCENT}; }}")
        self.case_requirements.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        self.case_requirements.verticalHeader().setDefaultSectionSize(25)
        header = self.case_requirements.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header.moveSection(2, 0)
        self.case_requirements.setColumnWidth(2, 30)
        header.sectionResized.connect(self._fit_case_requirement_rows)
        self.case_requirements.cellClicked.connect(self._open_case_requirement)
        self.case_requirements.cellActivated.connect(self._open_case_requirement)
        requirement_layout.addWidget(self.case_requirements)
        self._add_case_section("Linked requirements", requirement_panel)

        self.case_preconditions = self._editable_case_text("preconditions", "Preconditions")
        _, preconditions_box = self._add_case_section("Preconditions", self.case_preconditions)
        self.case_preconditions.make_box_editable(preconditions_box)
        self.case_postconditions = self._editable_case_text("postconditions", "Postconditions")
        _, postconditions_box = self._add_case_section("Postconditions", self.case_postconditions)
        self.case_postconditions.make_box_editable(postconditions_box)
        self.case_step_editor = TestStepsEditor([], on_change=self._change_case_steps)
        self.case_steps = self.case_step_editor.table
        self.add_other_step = QPushButton()
        self.add_other_step.clicked.connect(lambda: self.case_secondary_editor.edit_step(new=True))
        self.case_step_editor.layout().addWidget(self.add_other_step, 0, Qt.AlignmentFlag.AlignLeft)
        self.case_steps_tab, _ = self._add_case_section("Test steps", self.case_step_editor)
        self.case_secondary_editor = TestStepsEditor([], on_change=self._change_case_steps)
        self.case_secondary_steps = self.case_secondary_editor.table
        self.case_secondary_tab, self.case_secondary_box = self._add_case_section(
            "Written procedure", self.case_secondary_editor
        )
        review_panel = QWidget()
        review_layout = QVBoxLayout(review_panel)
        review_layout.setContentsMargins(0, 0, 0, 0)
        self.case_review_status = _text_label()
        review_layout.addWidget(self.case_review_status)
        decisions = QFormLayout()
        self.case_review_editors = {}
        for reviewer, label in FORMAL_REVIEWERS.items():
            editor = QComboBox()
            editor.setAccessibleName(f"{label} review")
            editor.addItem("Pending")
            editor.model().item(0).setEnabled(False)
            editor.addItems(REVIEW_DECISIONS)
            editor.activated.connect(lambda _index, role=reviewer: self._change_case_review(role))
            decisions.addRow(label, editor)
            self.case_review_editors[reviewer] = editor
        review_layout.addLayout(decisions)
        (self.case_review_comment_button,) = _buttons(review_layout, (
            ("Add comment", "plus", "Record the owner's requested modifications.", self._add_case_review_comment),
        ))
        self.case_review_comments = QVBoxLayout()
        review_layout.addLayout(self.case_review_comments)
        self.case_review_tab, _ = self._add_case_section("Formal review", review_panel)
        self.case_history = _text_label()
        self._add_case_section("Execution history", self.case_history)
        layout.addWidget(self.case_sections, 1)
        self.test_pages.addWidget(self.case_page)

    def _case_attribute_editor(self, field, label, choices):
        editor = QComboBox()
        editor.setAccessibleName(label)
        editor.setMaximumWidth(320)
        if field == "automation_classification":
            editor.setToolTip("Classify the case in SpecLink. This setting does not edit the test steps.")
        for index, choice in enumerate(choices):
            inherited = index == 0 and field in ("automation_classification", "security_safety_relevance")
            editor.addItem(choice, None if inherited else choice)
        editor.activated.connect(lambda _index: self._change_case_attribute(field))
        self.case_attribute_editors[field] = editor
        return editor

    def _editable_case_text(self, field, title):
        label = EditableCaseText(title)
        label.edit_requested.connect(lambda: self._edit_case_text(field, title))
        return label

    def _edit_case_text(self, field, title):
        case = self.case_draft or self.selected_case()
        if case is None or self._case_content_locked():
            return

        def save(values):
            value = values[field]
            if field == "title" and not value:
                raise ValueError("Enter a name for this test case.")
            if field == "preconditions" and not value:
                raise ValueError("Enter the preconditions for this case.")
            if value != case.get(field, ""):
                updated = dict(case)
                if value:
                    updated[field] = value
                else:
                    updated.pop(field, None)
                self._stage_case(updated)

        kind = "" if field == "title" else "multiline"
        _edit(self.window, f"Edit {title.lower()}", [(field, title, case.get(field, ""), kind)], save)

    def _add_case_section(self, title, widget, *, box_title=None):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        layout = QVBoxLayout(content)
        box = _section(layout, box_title or title, widget)
        layout.addStretch(1)
        scroll.setWidget(content)
        return self.case_sections.addTab(scroll, title), box

    def show_case_list(self):
        if not self.require_case_resolution():
            return
        self.test_pages.setCurrentWidget(self.case_table)
        if self.case_table.rowCount() == len(self.project.get("test_cases", [])):
            self._apply_case_filters()
        self.case_table.setFocus()

    def _position_case_header_controls(self):
        header = self.case_table.horizontalHeader()
        checkbox = self.case_select_all
        left = header.sectionViewportPosition(0) + 8
        checkbox.move(left, (header.viewport().height() - checkbox.height()) // 2)
        checkbox.setVisible(left >= 0 and left + checkbox.width() <= header.viewport().width())
        column = self.case_table.columnCount() - 1
        edge = header.sectionViewportPosition(column) + header.sectionSize(column)
        button = self.case_filter_button
        left = edge - button.width() - 5
        button.move(left, (header.viewport().height() - button.height()) // 2)
        button.setVisible(left >= 0 and edge <= header.viewport().width())

    def _visible_case_ids(self):
        return [self.case_table.item(row, 0) for row in range(self.case_table.rowCount())
                if not self.case_table.isRowHidden(row)]

    def _case_check_changed(self, item):
        if item.column() == 0 and item.data(Qt.ItemDataRole.CheckStateRole) is not None:
            self._sync_case_select_all()

    def _sync_case_select_all(self):
        items = self._visible_case_ids()
        checked = sum(item.checkState() == Qt.CheckState.Checked for item in items)
        state = Qt.CheckState.Unchecked
        if checked:
            state = Qt.CheckState.Checked if checked == len(items) else Qt.CheckState.PartiallyChecked
        self.case_select_all.setEnabled(bool(items))
        self.case_select_all.setCheckState(state)
        self.bulk_edit_button.setEnabled(bool(checked))

    def _set_all_visible_case_checks(self, checked):
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        with QSignalBlocker(self.case_table):
            for item in self._visible_case_ids():
                item.setCheckState(state)
        self._sync_case_select_all()

    def _show_case_filters(self):
        button = self.case_filter_button
        menu = self.case_filter_menu
        anchor = QPoint(button.width() - menu.sizeHint().width(), button.height())
        menu.popup(button.mapToGlobal(anchor))

    def _apply_case_filters(self):
        project = self.window.selected_project
        component = self.window.component_selector.currentText()
        variants = requirement_variant_index(self.project)
        communication_requirements = {row["id"] for row in self.project.get("communication", [])}
        text_filters = [
            (column, editor.text().strip().casefold())
            for column, editor in enumerate(self.case_filters)
            if isinstance(editor, QLineEdit) and editor.text().strip()
        ]
        exact_filters = [
            (column, Qt.ItemDataRole.AccessibleTextRole if column == CASE_RESULT_COLUMN
             else Qt.ItemDataRole.DisplayRole, editor.currentData())
            for column, editor in enumerate(self.case_filters)
            if isinstance(editor, QComboBox) and editor.currentData()
        ]
        previous = self.case_table.currentRow()
        visible = 0
        applicable = 0
        open_case_applicable = False
        for row, case in enumerate(self.project.get("test_cases", [])):
            applicable_case = (case_in_project(case, project, variants)
                               and case_component(case, communication_requirements) == component)
            if case["id"] == self._rendered_case_id:
                open_case_applicable = applicable_case
            matches = (applicable_case
                       and all(query in self.case_table.item(row, column).text().casefold()
                               for column, query in text_filters)
                       and all(value == self.case_table.item(row, column).data(role)
                               for column, role, value in exact_filters))
            self.case_table.setRowHidden(row, not matches)
            visible += int(matches)
            applicable += int(applicable_case)
        self.case_filter_status.setText(f"{visible} of {applicable} cases")
        self._sync_case_select_all()
        active = len(text_filters) + len(exact_filters)
        self.case_filter_button.setToolTip(f"Test case filters ({active} active)" if active else "Test case filters")
        self._restore_visible_row(self.case_table, previous)
        return open_case_applicable

    def _clear_case_filters(self):
        for editor in self.case_filters:
            with QSignalBlocker(editor):
                if isinstance(editor, QLineEdit):
                    editor.clear()
                else:
                    editor.setCurrentIndex(0)
        self._apply_case_filters()

    def _matching_dids(self):
        query = self.database_search.text().strip().casefold()
        for index, did in enumerate(self.project["dids"]):
            services = " ".join(f"0x{code}" for code in service_codes(did["service"]))
            searchable = f"0x{did['did']} {did['name']} {services} {did['ecu']} {did['project_variants']}"
            if did_in_project(did, self.window.selected_project) and query in searchable.casefold():
                yield index

    def _search_database(self):
        self.refresh()
        matches = tuple(self._matching_dids())
        if matches and self.window.active_index not in matches:
            self.window.select_database_did(matches[0])
        elif not matches:
            row = self.catalog_table.currentRow()
            if row >= 0 and not self.catalog_table.isRowHidden(row):
                self._select_definition_did(row, 0)
        self.sync_did_selection()

    def sync_did_selection(self):
        did = self.window.active_did
        if did is not None:
            for index in range(self.catalog_table.rowCount()):
                if self.catalog_table.isRowHidden(index):
                    continue
                if did_supports_service(did, self.catalog_table.item(index, 2).text(),
                                        self.catalog_table.item(index, 3).text()):
                    self.window.did_details.show()
                    self.catalog_table.selectRow(index)
                    return
        self.window.did_details.setVisible(self.window.active_index in self._matching_dids())
        self.catalog_table.clearSelection()
        self.catalog_table.setCurrentCell(-1, -1)

    def _select_definition_did(self, row, _column):
        service = self.catalog_table.item(row, 2).text()
        identifier = self.catalog_table.item(row, 3).text()
        for index, did in enumerate(self.project["dids"]):
            if did_in_project(did, self.window.selected_project) and did_supports_service(did, service, identifier):
                self.window.select_database_did(index)
                self.catalog_table.selectRow(row)
                break

    @property
    def project(self):
        return self.window.project

    @staticmethod
    def _restore_visible_row(table, previous):
        if 0 <= previous < table.rowCount() and not table.isRowHidden(previous):
            table.selectRow(previous)
            return
        first = next((index for index in range(table.rowCount()) if not table.isRowHidden(index)), -1)
        if first >= 0:
            table.selectRow(first)

    def refresh(self):
        self._watch_run_project()
        project = self.window.selected_project
        index = self.case_table.currentRow()
        detail_open = self.test_pages.currentWidget() is self.case_page
        checked_ids = {
            self.case_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
            for row in range(self.case_table.rowCount())
            if self.case_table.item(row, 0).checkState() == Qt.CheckState.Checked
        }
        self.case_table.setRowCount(0)
        for case in self.project.get("test_cases", []):
            # Keep the original indices so edits and run recording target the same case.
            _append(self.case_table, (case_display_id(case["id"]), case["title"], case.get("state", TEST_STATES[0]),
                                      automation_status(case), case.get("priority", TEST_PRIORITIES[0]),
                                      case.get("category", TEST_CATEGORIES[0]), "", ""))
            row = self.case_table.rowCount() - 1
            id_item = self.case_table.item(row, 0)
            id_item.setData(Qt.ItemDataRole.UserRole, case["id"])
            id_item.setCheckState(
                Qt.CheckState.Checked if case["id"] in checked_ids else Qt.CheckState.Unchecked
            )
            self._update_case_result(row, case)
        open_case_applicable = self._apply_case_filters()
        self._restore_visible_row(self.case_table, index)
        if detail_open:
            if open_case_applicable:
                self._render_case(self.case_draft or self.selected_case())
            else:
                self.show_case_list()
        index = self.catalog_table.currentRow()
        self.catalog_table.setRowCount(0)
        catalog = self.project.get("catalog", empty_catalog())
        self.catalog_label.setText(f"Wire definitions  |  {catalog['id']}  |  Revision {catalog['revision']}")
        query = self.database_search.text().strip().casefold()
        for definition in catalog["definitions"]:
            values = (definition["id"], definition["name"], definition["service"],
                      definition["did"], ", ".join(definition["variants"]))
            _append(self.catalog_table, values)
            searchable = " ".join((*values, f"0x{definition['did']}", f"0x{definition['service']}")).casefold()
            hidden = project not in {name.upper() for name in definition["variants"]} or query not in searchable
            self.catalog_table.setRowHidden(self.catalog_table.rowCount() - 1, hidden)
        self._restore_visible_row(self.catalog_table, index)

    def _watch_run_project(self):
        path = self.window.path.resolve() if self.window.path is not None else None
        if path == self._run_project_path:
            return
        if self._run_watcher.directories():
            self._run_watcher.removePaths(self._run_watcher.directories())
        self._run_project_path = path
        if path is not None and path.parent.is_dir():
            self._run_watcher.addPath(str(path.parent))
        try:
            self._simlink_results = self._read_simlink_results()
        except OSError as error:
            self._simlink_results = {}
            self.window.statusBar().showMessage(f"Could not read Simlink evidence. {error}")

    def _read_simlink_results(self):
        path = self._run_project_path
        if path is None:
            return {}
        directory = result_directory(path)
        if directory.is_dir() and str(directory) not in self._run_watcher.directories():
            self._run_watcher.addPath(str(directory))
        grouped = {}
        for evidence_path, evidence in read_results(path):
            script = evidence["script"]
            specification = script["case"]
            key = (script["project"], specification["id"])
            report = {"timestamp": evidence["finished_at"], "build": evidence["environment"],
                      "verdict": SIMLINK_VERDICTS[evidence["verdict"]], "actual": evidence["detail"],
                      "evidence": str(evidence_path), "catalog": script["catalog"],
                      "specification": specification, "project": script["project"]}
            grouped.setdefault(key, []).append((script_specification(script), report))
        return grouped

    def _simlink_results_changed(self):
        try:
            results = self._read_simlink_results()
        except OSError as error:
            self.window.statusBar().showMessage(f"Could not read Simlink evidence. {error}")
            return
        if results == self._simlink_results:
            return
        self._simlink_results = results
        for row, case in enumerate(self.project.get("test_cases", [])):
            self._update_case_result(row, case)
        if self.test_pages.currentWidget() is self.case_page:
            case = self.case_draft or self.selected_case()
            if case is not None:
                self._render_case_history(case)
        else:
            self._apply_case_filters()
        self.window.refresh_linked_test_results()
        self.window.communication.refresh_linked_test_results()
        self.window.diagnostic_services.refresh_linked_test_results()

    def _update_case_result(self, row, case):
        runs = self.project_runs(case, include_previous=True)
        last = runs[-1] if runs else None
        verdict = last["verdict"] if last else None
        result = self.case_table.item(row, CASE_RESULT_COLUMN)
        label = TEST_RESULT_LABELS[verdict]
        tooltip = label
        if last is not None and last["specification"]["revision"] != case["revision"]:
            tooltip = f"{label} on case r{last['specification']['revision']} (current r{case['revision']})"
        result.setIcon(test_result_icon(verdict))
        result.setToolTip(tooltip)
        result.setData(Qt.ItemDataRole.AccessibleTextRole, label)
        build = self.case_table.item(row, 7)
        build.setText(last["build"] if last else "")
        build.setToolTip(build.text())

    def project_runs(self, case, *, include_previous=False):
        project = self.window.selected_project
        runs = project_case_runs(case, project)
        results = self._simlink_results.get((project, case["id"]), ())
        if not results:
            return runs
        scripts = []
        snapshots = [(self.project, case)]
        if include_previous:
            saved_snapshots = [self.window.baseline, *self.project.get("history", [])]
            snapshots.extend((snapshot, previous) for snapshot in saved_snapshots
                             for previous in snapshot.get("test_cases", []) if previous["id"] == case["id"])
        for snapshot, specification in snapshots:
            try:
                scripts.append(build_test_script(snapshot, specification, project))
            except ValueError:
                continue
        automatic = [report for script, report in results if script in scripts]
        return sorted([*runs, *automatic], key=lambda run: run.get("timestamp", "")) if automatic else runs

    def linked_case_anchors(self, requirement_id, *, include_obsolete=False):
        anchors = []
        for case, report in linked_case_reports(self.project, self.window.selected_project, requirement_id,
                                                runs_for_case=self.project_runs, include_obsolete=include_obsolete):
            case_id = case["id"]
            verdict = report["verdict"] if report else None
            url = QUrl()
            url.setScheme("speclink-test")
            url.setPath("/" + case_id)
            state = " (Obsolete)" if case.get("state") == "Obsolete" else ""
            anchors.append(f'<a href="{escape(url.toString(), quote=True)}" style="color:{TEST_RESULT_COLORS[verdict]}" '
                           f'title="{TEST_RESULT_LABELS[verdict]}">'
                           f'{escape(case_display_id(case_id))}: {escape(case["title"])}{state}</a>')
        return anchors

    def _replace(self, key, value):
        candidate = dict(self.project, **{key: value})
        validate_engineering_data(candidate)
        if key == "catalog":
            validate_released_catalog_formats(self.project, candidate)
        self.project[key] = value
        self.window._set_dirty()
        self.refresh()
        self.window.load_details()
        if key == "test_cases":
            self.window.communication.refresh()
            self.window.diagnostic_services.refresh()

    def open_cases(self, identifiers):
        if self.case_draft is not None and self.case_draft["id"] not in identifiers:
            self.require_case_resolution()
            return
        self.window.database_button.setChecked(False)
        self.window.workspaces.setCurrentWidget(self.tests)
        project = self.window.selected_project
        variants = requirement_variant_index(self.project)
        communication_requirements = {row["id"] for row in self.project.get("communication", [])}
        for index, case in enumerate(self.project.get("test_cases", [])):
            if case["id"] in identifiers and case_in_project(case, project, variants):
                self.window.component_selector.setCurrentText(case_component(case, communication_requirements))
                if self.case_table.isRowHidden(index):
                    self._clear_case_filters()
                self.case_table.selectRow(index)
                self.case_table.scrollToItem(self.case_table.item(index, 0))
                self.show_case_details()
                break

    def selected_case(self):
        if self.test_pages.currentWidget() is self.case_page:
            return next((case for case in self.project.get("test_cases", [])
                         if case["id"] == self._rendered_case_id), None)
        return self._selected_list_case()

    def _selected_list_case(self):
        index = self.case_table.currentRow()
        cases = self.project.get("test_cases", [])
        return cases[index] if 0 <= index < len(cases) and not self.case_table.isRowHidden(index) else None

    def _case_content_locked(self):
        case = self.selected_case()
        return case is not None and case_content_locked(case)

    def show_case_details(self):
        case = self._selected_list_case()
        if case is not None:
            opening_case = (self.test_pages.currentWidget() is not self.case_page
                            or self._rendered_case_id != case["id"])
            self.test_pages.setCurrentWidget(self.case_page)
            self._render_case(self.case_draft or case)
            if opening_case:
                self.case_sections.setCurrentIndex(0)
                self.case_sections.tabBar().setFocus(Qt.FocusReason.OtherFocusReason)
                self.case_description_scroll.verticalScrollBar().setValue(0)
                for index in range(self.case_sections.count()):
                    self.case_sections.widget(index).verticalScrollBar().setValue(0)

    def _render_case(self, case):
        self._rendered_case_id = case["id"]
        locked = self._case_content_locked()
        self.case_id.setText(case_display_id(case["id"]))
        self.case_title.setText(case["title"])
        for label in (self.case_title, self.case_description, self.case_preconditions, self.case_postconditions):
            label.set_editable(not locked)
        self.case_attribute_editors["automation_classification"].setItemText(
            0, f"Auto-detect ({detected_automation_status(case)})"
        )
        category = case.get("category")
        inferred_relevance = category if category in SECURITY_SAFETY_RELEVANCE else "Not relevant"
        self.case_attribute_editors["security_safety_relevance"].setItemText(
            0, f"From category ({inferred_relevance})"
        )
        for field, editor in self.case_attribute_editors.items():
            editor.setEnabled(not locked or field == "state")
            value = case.get(field, editor.itemData(0))
            if field == "security_safety_relevance" and value == "Neither":
                value = "Not relevant"
            editor.setCurrentIndex(max(0, editor.findData(value)))
        state = self.case_attribute_editors["state"]
        saved = self.selected_case() or case
        allowed = case_state_choices(saved)
        for index in range(state.count()):
            available = state.itemData(index) in allowed
            state.model().item(index).setEnabled(available)
            state.view().setRowHidden(index, not available)
        state.setToolTip("Set State to In Work and save before editing." if locked else "")
        variants = self._case_variant_choices(case)
        description = "All ECUs" if len(variants) == len(PROJECTS) else ", ".join(variants)
        self.case_variant_button.setText(description if "project_variants" in case else f"Inherited: {description}")
        self.case_variant_button.setEnabled(not locked)
        for button in self.case_requirement_buttons:
            button.setEnabled(not locked)
        self.case_description.setText(case.get("description") or "No description recorded.")
        self.case_description_scroll.fit_description()
        self.case_preconditions.setText(case["preconditions"])
        self.case_postconditions.setText(case.get("postconditions") or "No postconditions recorded.")

        requirements = self._case_requirement_index()
        self._case_requirement_rows = [requirements[identifier] for identifier in case["requirements"]
                                       if identifier in requirements]
        self.case_requirements.setRowCount(0)
        for did, requirement in self._case_requirement_rows:
            summary = requirement["contents"]
            if not summary.strip():
                message = requirement.get("catalog_layout", "").rpartition(":")[2]
                format_label = {"request": "Request format", "positive": "Positive response format"}.get(message, "Byte format")
                summary = f"{did['name']} · {format_label}"
            _append(self.case_requirements, (requirement["id"], summary))
            row = self.case_requirements.rowCount() - 1
            for column in range(2):
                item = self.case_requirements.item(row, column)
                item.setForeground(QColor(ACCENT))
                item.setToolTip(f"<span>{escape(summary)}</span>")
            identifier = self.case_requirements.item(row, 0)
            font = identifier.font()
            font.setUnderline(True)
            identifier.setFont(font)
            checkbox = QTableWidgetItem()
            checkbox.setFlags(Qt.ItemFlag.NoItemFlags if locked
                              else Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
            checkbox.setCheckState(Qt.CheckState.Unchecked)
            checkbox.setToolTip(f"Select requirement {requirement['id']}")
            self.case_requirements.setItem(row, 2, checkbox)
        if not self._case_requirement_rows:
            _append(self.case_requirements, ("", "No linked requirements."))
        self._fit_case_requirement_rows()

        automated = case.get("automation_steps", [])
        written = _written_steps(case)
        main_automated = bool(automated and "procedure_steps" not in case)
        main_steps, other_steps = (automated, written) if main_automated else (written, automated)
        self.case_step_editor.load_steps(main_steps, automated=main_automated, allow_empty=bool(other_steps),
                                         read_only=locked)
        self.case_secondary_editor.load_steps(other_steps, automated=not main_automated, allow_empty=True,
                                              read_only=locked)
        self.case_sections.setTabVisible(self.case_secondary_tab, bool(automated and written))
        title = "Written procedure" if main_automated else "Automated steps"
        self.case_sections.setTabText(self.case_secondary_tab, title)
        self.case_secondary_box.setTitle(title)
        self.add_other_step.setText("Add written step" if main_automated else "Add automated step")
        self.add_other_step.setVisible(not other_steps)
        self.add_other_step.setEnabled(not locked)

        self._render_case_review(case)
        self._render_case_history(case)

    def _render_case_review(self, case):
        reviews = case.get("formal_reviews", [])
        latest = reviews[-1] if reviews else None
        saved = self.selected_case()
        reviewing = (saved is not None and saved.get("state") == READY_FOR_REVIEW
                     and case.get("state") == READY_FOR_REVIEW)
        decisions = latest["decisions"] if latest else {}
        for reviewer, editor in self.case_review_editors.items():
            editor.setCurrentText(decisions.get(reviewer, "Pending"))
            editor.setEnabled(reviewing)
        self.case_review_comment_button.setEnabled(reviewing)
        if reviewing and all_reviews_complete(decisions):
            status = "All three reviews are complete. Save these decisions, then the Owner can set State to Approved."
        elif reviewing and "Rejected" in decisions.values():
            status = "A reviewer rejected this revision. You can edit the case and update the review decision."
        elif reviewing:
            status = f"Reviewing revision {case['revision']}. Record a decision for each reviewer."
        elif case.get("state") == READY_FOR_REVIEW:
            status = "Save the case to begin formal review."
        elif latest is not None:
            status = f"Last formal review covered revision {latest['revision']}."
        else:
            status = "Formal review begins when the case is saved as Ready for review."
        self.case_review_status.setText(status)
        while self.case_review_comments.count():
            widget = self.case_review_comments.takeAt(0).widget()
            widget.setParent(None)
            widget.deleteLater()
        for review_index, review in reversed(list(enumerate(reviews))):
            for comment_index, comment in reversed(list(enumerate(review["comments"]))):
                row = QWidget()
                layout = QHBoxLayout(row)
                layout.setContentsMargins(0, 0, 0, 0)
                layout.addWidget(_text_label(QLabel(f"Owner · Revision {review['revision']}\n{comment}")), 1)
                delete = action_button("Delete", "trash", "Remove this comment when you save the case.")
                delete.setAccessibleName(f"Delete comment {comment_index + 1} from revision {review['revision']}")
                delete.clicked.connect(lambda _checked, r=review_index, c=comment_index: self._delete_case_review_comment(r, c))
                layout.addWidget(delete, 0, Qt.AlignmentFlag.AlignTop)
                self.case_review_comments.addWidget(row)
        if not self.case_review_comments.count():
            self.case_review_comments.addWidget(_text_label(QLabel("No review comments.")))

    def _delete_case_review_comment(self, review_index, comment_index):
        case = self.case_draft or self.selected_case()
        if case is None:
            return
        reviews = list(case["formal_reviews"])
        review = reviews[review_index]
        comments = review["comments"]
        reviews[review_index] = dict(review, comments=[*comments[:comment_index], *comments[comment_index + 1:]])
        self._stage_case(dict(case, formal_reviews=reviews))

    def _stage_review_update(self, **updates):
        saved = self.selected_case()
        case = self.case_draft or saved
        if saved is None or saved.get("state") != READY_FOR_REVIEW or case.get("state") != READY_FOR_REVIEW:
            return
        reviews = case["formal_reviews"]
        self._stage_case(dict(case, formal_reviews=[*reviews[:-1], dict(reviews[-1], **updates)]))

    def _change_case_review(self, reviewer):
        case = self.case_draft or self.selected_case()
        editor = self.case_review_editors[reviewer]
        if case is None or not editor.isEnabled() or editor.currentText() not in REVIEW_DECISIONS:
            return
        decisions = dict(case["formal_reviews"][-1]["decisions"])
        decisions[reviewer] = editor.currentText()
        self._stage_review_update(decisions=decisions)

    def _add_case_review_comment(self):
        case = self.case_draft or self.selected_case()
        if case is None or not self.case_review_comment_button.isEnabled():
            return

        def save(values):
            comment = values["comment"]
            if not comment:
                raise ValueError("Enter the requested changes.")
            self._stage_review_update(comments=[*case["formal_reviews"][-1]["comments"], comment])

        _edit(self.window, "Add review comment", [("comment", "Requested changes", "", "multiline")], save)

    def _render_case_history(self, case):
        lines = []
        runs = self.project_runs(case, include_previous=True)
        for run in reversed(runs):
            lines.extend([f"{run['timestamp']}  |  {run['verdict']}  |  Build {run['build']}",
                          f"Case r{run['specification']['revision']}  |  Catalog  {run['catalog']}",
                          f"Actual result: {run['actual']}", f"Evidence: {run['evidence']}",
                          f"Recorded expectation: {run['specification']['expected']}", ""])
        self.case_history.setText("\n".join(lines).strip() or "No runs recorded.")

    def _change_case_attribute(self, field):
        case = self.case_draft or self.selected_case()
        if case is None:
            return
        editor = self.case_attribute_editors[field]
        value = editor.currentData()
        saved = self.selected_case()
        if ((field == "state" and value not in case_state_choices(saved))
                or (field != "state" and self._case_content_locked())):
            self._render_case(case)
            return
        default = editor.itemData(0)
        if value == case.get(field, default):
            return
        updated = dict(case)
        if value == default:
            updated.pop(field, None)
        else:
            updated[field] = value
        self._stage_case(updated)

    def _case_variant_choices(self, case):
        applicable = case_projects(case, requirement_variant_index(self.project))
        return [project for project in PROJECTS if not applicable or project in applicable]

    def _edit_case_variants(self):
        case = self.case_draft or self.selected_case()
        if case is None or self._case_content_locked():
            return
        dialog = QDialog(self.window)
        dialog.setWindowTitle("Project Variant")
        layout = QVBoxLayout(dialog)
        inherit = QCheckBox("Inherit from linked requirements")
        inherit.setChecked("project_variants" not in case)
        layout.addWidget(inherit)
        fields = QGroupBox("Applicable ECUs")
        choices = QVBoxLayout(fields)
        applicable = self._case_variant_choices(case)
        checkboxes = []
        for project in PROJECTS:
            checkbox = QCheckBox(project)
            checkbox.setChecked(project in applicable)
            choices.addWidget(checkbox)
            checkboxes.append(checkbox)
        fields.setDisabled(inherit.isChecked())
        inherit.toggled.connect(fields.setDisabled)
        layout.addWidget(fields)
        error = QLabel()
        layout.addWidget(error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        layout.addWidget(buttons)

        def apply():
            updated = dict(case)
            if inherit.isChecked():
                updated.pop("project_variants", None)
            else:
                variants = [checkbox.text() for checkbox in checkboxes if checkbox.isChecked()]
                if not variants:
                    error.setText("Select at least one ECU or use inheritance.")
                    return
                if set(variants) != set(case.get("project_variants", ())):
                    updated["project_variants"] = variants
            self._stage_case(updated)
            dialog.accept()

        buttons.accepted.connect(apply)
        buttons.rejected.connect(dialog.reject)
        dialog.exec()

    def _fit_case_requirement_rows(self, *_):
        self.case_requirements.resizeRowsToContents()
        _fit_detail_table(self.case_requirements)

    def _open_case_requirement(self, index, column):
        if column == 2 or not 0 <= index < len(self._case_requirement_rows):
            return
        did, requirement = self._case_requirement_rows[index]
        dialog = QDialog(self.window)
        title = did["name"] if did is not None else requirement["title"]
        dialog.setWindowTitle(f"Requirement {requirement['id']} · {title}")
        dialog.resize(720, 410)
        layout = QVBoxLayout(dialog)
        content = QTextBrowser()
        content.setOpenLinks(False)
        fields = format_rows(self.project, requirement) if did is not None else []
        if fields:
            content.setHtml(self.window.format_preview(dict(requirement, format=fields)))
        else:
            content.setHtml(escape(requirement["contents"]).replace("\n", "<br>"))
        if requirement["acceptance"]:
            content.append("<h3>Acceptance criteria</h3>" + escape(requirement["acceptance"]).replace("\n", "<br>"))
        anchors = self.linked_case_anchors(requirement["id"], include_obsolete=requirement["state"] == "Obsolete")
        if anchors:
            content.append("<h3>Linked tests</h3>" + ", ".join(anchors))

            def open_linked_case(url):
                if url.scheme() == "speclink-test":
                    dialog.accept()
                    self.open_cases([url.path().removeprefix("/")])

            content.anchorClicked.connect(open_linked_case)
        layout.addWidget(content)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()

    def _case_requirement_index(self):
        requirements = {row["id"]: (did, row) for did in self.project["dids"] for row in did["requirements"]
                        if row["type"] == "Requirement"}
        requirements.update({row["id"]: (None, row) for group in TOPIC_ENTRY_GROUPS for row in self.project.get(group, [])
                             if row["type"] == "Requirement"})
        return requirements

    def _add_case_requirements(self):
        case = self.case_draft or self.selected_case()
        if case is None or self._case_content_locked():
            return
        dialog = QDialog(self.window)
        dialog.setWindowTitle("Add linked requirements")
        dialog.resize(780, 450)
        layout = QVBoxLayout(dialog)
        search = QLineEdit()
        search.setPlaceholderText("Search by ID, topic, or text")
        layout.addWidget(search)
        choices = QListWidget()
        for identifier, (did, row) in self._case_requirement_index().items():
            if identifier in case["requirements"]:
                continue
            topic = did["name"] if did is not None else row["title"]
            summary = " ".join(row["contents"].split()) or "Byte format"
            item = QListWidgetItem(f"{identifier}  |  {topic}  |  {summary}", choices)
            item.setData(Qt.ItemDataRole.UserRole, identifier)
            item.setToolTip(item.text())
            item.setCheckState(Qt.CheckState.Unchecked)
        layout.addWidget(choices)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        layout.addWidget(buttons)

        def filter_choices(text):
            query = text.strip().casefold()
            for index in range(choices.count()):
                item = choices.item(index)
                item.setHidden(query not in item.text().casefold())

        def save():
            chosen = [choices.item(i).data(Qt.ItemDataRole.UserRole) for i in range(choices.count())
                      if choices.item(i).checkState() == Qt.CheckState.Checked]
            self._stage_case(dict(case, requirements=[*case["requirements"], *chosen]))
            dialog.accept()

        search.textChanged.connect(filter_choices)
        buttons.accepted.connect(save)
        buttons.rejected.connect(dialog.reject)
        dialog.exec()

    def _remove_case_requirements(self):
        case = self.case_draft or self.selected_case()
        if case is None or self._case_content_locked():
            return
        checked = {requirement["id"] for index, (_, requirement) in enumerate(self._case_requirement_rows)
                   if self.case_requirements.item(index, 2).checkState() == Qt.CheckState.Checked}
        self._stage_case(dict(case, requirements=[link for link in case["requirements"] if link not in checked]))

    def _change_case_steps(self, automated, steps):
        case = self.case_draft or self.selected_case()
        if case is None:
            return
        written = _written_steps(case) if automated else steps
        automation = steps if automated else case.get("automation_steps", [])
        if not (written or automation):
            raise ValueError("Keep at least one written or automated test step.")
        updated = dict(case)
        if automation:
            updated["automation_steps"] = automation
        else:
            updated.pop("automation_steps", None)
        if not automated:
            if written:
                updated["procedure_steps"] = written
            else:
                updated.pop("procedure_steps", None)
        if not automated or not written:
            updated["steps"], updated["expected"] = _step_summaries(written or automation)
        self._stage_case(updated)
        tab = self.case_steps_tab
        if steps and self.case_step_editor.automated != automated:
            tab = self.case_secondary_tab
        self.case_sections.setCurrentIndex(tab)

    def _set_case_draft(self, draft):
        self.case_draft = draft
        pending = draft is not None
        self.case_save_button.setEnabled(pending)
        self.case_cancel_button.setEnabled(pending)
        self.window.project_selector.setEnabled(not pending)
        self.window.component_selector.setEnabled(not pending)

    def require_case_resolution(self):
        if self.case_draft is None:
            return True
        self.window.database_button.setChecked(False)
        self.window.workspaces.setCurrentWidget(self.tests)
        self.window.statusBar().showMessage("Save or cancel the pending test case changes first.")
        return False

    def _stage_case(self, updated):
        saved = self.selected_case()
        validate_case_edit(saved, updated)
        self._set_case_draft(None if updated == saved else updated)
        self._render_case(updated)

    def _cancel_case_draft(self):
        if self.case_draft is None:
            return
        identifier = self.case_draft["id"]
        self._set_case_draft(None)
        saved = self.selected_case()
        if saved is not None and saved["id"] == identifier:
            self._render_case(saved)
        else:
            self.show_case_list()
        self.window.statusBar().showMessage("Discarded pending test case changes.")

    def _save_case_draft(self):
        draft = self.case_draft
        if draft is None:
            return
        cases = self.project["test_cases"]
        index = next((i for i, case in enumerate(cases) if case["id"] == draft["id"]), None)
        if index is None or cases[index]["revision"] != draft["revision"]:
            self.window.show_error(ValueError("The saved test case changed. Cancel this draft before editing it again."))
            return
        saved = cases[index]
        try:
            updated = apply_case_edit(saved, draft, cases)
        except ValueError as error:
            self.window.show_error(error)
            return
        self._set_case_draft(None)
        try:
            self._replace("test_cases", [*cases[:index], updated, *cases[index + 1:]])
        except ValueError as error:
            self._set_case_draft(draft)
            self.window.show_error(error)
            return
        self.window.statusBar().showMessage(f"Applied changes to test case {case_display_id(updated['id'])}.")

    def bulk_edit_cases(self):
        if not self.require_case_resolution():
            return
        checked = {item.data(Qt.ItemDataRole.UserRole) for item in self._visible_case_ids()
                   if item.checkState() == Qt.CheckState.Checked}
        if not checked:
            return
        cases = self.project["test_cases"]
        selected = [case for case in cases if case["id"] in checked]
        states = {case.get("state", "New") for case in selected}
        state_choices = tuple(state for state in TEST_STATES
                              if states != {state} and all(state in case_state_choices(case) for case in selected))
        fields = [(field, label, LEAVE_UNCHANGED, (LEAVE_UNCHANGED, *choices))
                  for field, label, choices in (("state", "State", state_choices), *CASE_ATTRIBUTE_FIELDS)]

        variant_panel = QGroupBox("Project Variant")
        variant_layout = QVBoxLayout(variant_panel)
        inherit = "Inherit from linked requirements"
        set_variants = "Set applicable ECUs"
        variant_mode = QComboBox()
        variant_mode.setAccessibleName("Project Variant change")
        variant_mode.addItems((LEAVE_UNCHANGED, inherit, set_variants))
        variant_layout.addWidget(variant_mode)
        variant_choices = QWidget()
        variant_row = QHBoxLayout(variant_choices)
        variant_row.setContentsMargins(0, 0, 0, 0)
        variants = [QCheckBox(project) for project in PROJECTS]
        for checkbox in variants:
            variant_row.addWidget(checkbox)
        variant_row.addStretch()
        variant_choices.hide()
        variant_mode.currentTextChanged.connect(lambda value: variant_choices.setVisible(value == set_variants))
        variant_layout.addWidget(variant_choices)

        def save(values):
            changes = {field: value for field, value in values.items() if value != LEAVE_UNCHANGED}
            defaults = {field: choices[0] for field, _, choices in CASE_ATTRIBUTE_FIELDS}
            mode = variant_mode.currentText()
            applicable = [checkbox.text() for checkbox in variants if checkbox.isChecked()]
            if mode == set_variants and not applicable:
                raise ValueError("Select at least one ECU or use inheritance.")

            updated = {}
            for case in selected:
                proposed = dict(case)
                for field, value in changes.items():
                    default = defaults.get(field)
                    if value == case.get(field, default):
                        continue
                    if value == default:
                        proposed.pop(field, None)
                    else:
                        proposed[field] = value
                if mode == inherit:
                    proposed.pop("project_variants", None)
                elif mode == set_variants and set(applicable) != set(case.get("project_variants", ())):
                    proposed["project_variants"] = applicable
                if proposed != case:
                    updated[case["id"]] = apply_case_edit(case, proposed, cases)

            if updated:
                self._replace("test_cases", [updated.get(case["id"], case) for case in cases])
            count = len(updated)
            noun = "case" if count == 1 else "cases"
            self.window.statusBar().showMessage(f"Updated {count} test {noun}.")

        _edit(self.window, f"Bulk edit ({len(selected)} selected)", fields, save, extra=variant_panel)

    def delete_cases(self):
        if not self.require_case_resolution():
            return
        identifiers = {item.data(Qt.ItemDataRole.UserRole) for item in self._visible_case_ids()
                       if item.checkState() == Qt.CheckState.Checked}
        selected = self.selected_case()
        if not identifiers and selected is not None:
            identifiers.add(selected["id"])
        if not identifiers:
            return
        cases = self.project.get("test_cases", [])
        locked = {case["id"] for case in [*cases, *self.window.baseline.get("test_cases", [])]
                  if case_content_locked(case)}
        if identifiers & locked:
            QMessageBox.warning(self.window, "Delete test cases", "Save approved cases in In Work before deleting them.")
            return
        if not self.window.confirm_catalog_deletion("test cases", identifiers):
            return
        self._replace("test_cases", [case for case in cases if case["id"] not in identifiers])
        self.window.deleted_case_ids.update(identifiers)

    def add_case(self):
        if not self.require_case_resolution():
            return
        self.window.commit_table_editor()
        cases = self.project.get("test_cases", [])
        number = 1
        used = {item["id"] for snapshot in [*self.project["history"], self.project]
                for item in snapshot.get("test_cases", [])} | self.window.deleted_case_ids
        while f"TC-{number:03d}" in used:
            number += 1
        case = {"id": f"TC-{number:03d}", "revision": 1, "title": "", "requirements": [],
                "preconditions": "", "steps": "", "expected": "", "runs": []}
        fields = [("id", "Test ID", case_display_id(case["id"]), "readonly"),
                  ("title", "Name", case["title"], ""),
                  ("state", "State", TEST_STATES[0], "readonly"),
                  ("priority", "Priority", case.get("priority", TEST_PRIORITIES[0]), TEST_PRIORITIES),
                  ("category", "Category", case.get("category", TEST_CATEGORIES[0]), TEST_CATEGORIES),
                  ("description", "Test description", case.get("description", ""), "multiline"),
                  ("preconditions", "Preconditions", case["preconditions"], "multiline"),
                  ("postconditions", "Postconditions", case.get("postconditions", ""), "multiline")]
        written = TestStepsEditor([])
        automation = TestStepsEditor([], automated=True)
        step_tabs = QTabWidget()
        step_tabs.addTab(written, "Written steps")
        step_tabs.addTab(automation, "Automated steps")

        def save(values):
            values.pop("id", None)
            for key, default in (("description", ""), ("postconditions", ""), ("state", TEST_STATES[0]),
                                 ("priority", TEST_PRIORITIES[0]), ("category", TEST_CATEGORIES[0])):
                if values[key] == default:
                    del values[key]
            updated = dict(case, **values)
            updated["project_variants"] = [self.window.selected_project]
            if not (written.steps or automation.steps):
                raise ValueError("Add at least one written or automated test step.")
            updated["steps"], updated["expected"] = _step_summaries(written.steps or automation.steps)
            if written.steps:
                updated["procedure_steps"] = written.steps
            if automation.steps:
                updated["automation_steps"] = automation.steps
            self._replace("test_cases", [*cases, updated])
            self.open_cases([updated["id"]])

        _edit(self.window, "Add test case", fields, save, step_tabs, form_tab="Case details")

    def open_in_simlink(self):
        if self._opening_simlink or not self.require_case_resolution():
            return
        self.window.commit_table_editor()
        case = self.selected_case()
        if case is None:
            return
        try:
            script = build_executable_test_script(self.project, case, self.window.selected_project)
            project_path = self.window.path.resolve() if self.window.path is not None else None
            if project_path is None:
                raise ValueError("Save the SpecLink project before opening this case in Simlink.")
            if notify_simlink(script, project_path=project_path):
                self._simlink_opened(script)
                return
            directory = Path(__file__).resolve().parents[2] / "Simlink"
            entry_point = directory / "main.py"
            if not entry_point.is_file():
                raise RuntimeError("Simlink is missing from the workspace.")
            interpreter_dir = directory / ".venv" / ("Scripts" if sys.platform == "win32" else "bin")
            interpreter = interpreter_dir / ("pythonw.exe" if sys.platform == "win32" else "python")
            started, _ = QProcess.startDetached(str(interpreter) if interpreter.is_file() else sys.executable,
                                               [str(entry_point)], str(directory))
            if not started:
                raise RuntimeError("Simlink could not be started.")
        except (ValueError, RuntimeError) as error:
            self.window.show_error(error)
            return

        self._opening_simlink = True
        self.window.statusBar().showMessage("Starting Simlink…")
        deadline = time.monotonic() + 10

        def deliver():
            try:
                if notify_simlink(script, project_path=project_path):
                    self._opening_simlink = False
                    self._simlink_opened(script)
                    return
                if time.monotonic() < deadline:
                    QTimer.singleShot(250, self.window, deliver)
                    return
                raise RuntimeError("Simlink did not open. Check the Simlink installation and try again.")
            except RuntimeError as error:
                self._opening_simlink = False
                self.window.show_error(error)

        QTimer.singleShot(250, self.window, deliver)

    def _simlink_opened(self, script):
        case = script["case"]
        self.window.statusBar().showMessage(f"Opened {case_display_id(case['id'])} in Simlink.")

    def export_test_script(self):
        if not self.require_case_resolution():
            return
        self.window.commit_table_editor()
        case = self.selected_case()
        if case is None:
            return
        try:
            script = build_executable_test_script(self.project, case, self.window.selected_project)
        except ValueError as error:
            self.window.show_error(error)
            return
        filename = f"{case['id']}.simlink-test.json"
        name, _ = QFileDialog.getSaveFileName(self.window, "Export Simlink test script", filename,
                                              "Simlink test script (*.simlink-test.json)")
        if not name:
            return
        path = Path(name).resolve()
        if path in ((self.window.path or WORKING_PROJECT_PATH).resolve(), WORKING_PROJECT_PATH.resolve()):
            self.window.show_error(ValueError("Choose an export destination separate from the project JSON."))
            return
        try:
            atomic_write(path, json.dumps(script, indent=2, ensure_ascii=False) + "\n")
        except OSError as error:
            self.window.show_error(error)
            return
        self.window.statusBar().showMessage(f"Exported {case_display_id(case['id'])} to {path.name}.")

    def record_run(self):
        if not self.require_case_resolution():
            return
        case = self.selected_case()
        if case is None:
            return
        cases = copy.deepcopy(self.project["test_cases"])
        index = next(i for i, item in enumerate(cases) if item["id"] == case["id"])
        case = cases[index]
        fields = [("build", "ECU build / environment", "", ""),
                  ("catalog", "Catalog used (confirm revision)", catalog_label(self.project), ""),
                  ("verdict", "Verdict", "Blocked", "verdict"),
                  ("actual", "Actual result or blocker", "", "multiline"),
                  ("evidence", "Evidence reference or note", "", "multiline")]

        def save(values):
            run = dict(values, timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                       specification=case_snapshot(case), project=self.window.selected_project)
            updated = dict(case, runs=[*case["runs"], run])
            self._replace("test_cases", [*cases[:index], updated, *cases[index + 1:]])

        _edit(self.window, f"Record run for {case_display_id(case['id'])}", fields, save)

    def edit_definition(self, new=False):
        self.window.commit_table_editor()
        index = self.catalog_table.currentRow()
        if not new and (index < 0 or self.catalog_table.isRowHidden(index)):
            return
        catalog = copy.deepcopy(self.project.get("catalog", empty_catalog()))
        existing = catalog["definitions"][index] if not new else {
            "id": "", "name": "", "service": "22", "did": "", "variants": [self.window.selected_project],
            "request": [], "positive": [],
        }
        did = self.window.active_did
        if new and did is not None:
            service = next((code for code in service_codes(did["service"]) if code in SERVICES), None)
            if service is not None:
                existing.update(name=did["name"], service=service, did=did["did"])
        fields = [(key, label, existing[key], "readonly" if key == "id" and not new else "")
                  for key, label in (("id", "Definition ID"), ("name", "Name"), ("service", "Service (22 or 2E)"),
                                     ("did", "DID (hex)"))]
        fields.append(("variants", "ECU variants (comma-separated)", ", ".join(existing["variants"]), ""))
        tabs, tables = QTabWidget(), {}
        for message, label in (("request", "Request data"), ("positive", "Positive response data")):
            panel = QWidget()
            layout = QVBoxLayout(panel)
            layout.addWidget(QLabel("Data starts at UDS byte 3. The catalog supplies the SID and DID."))
            layout.addWidget(QLabel("Encodings: hex, uint_be, uint_le, ascii, enum. For enum, enter a JSON code-to-label map."))
            table = _table(("Field", "Bytes", "Encoding", "Enum values (JSON)"), editable=True)
            tables[message] = table
            for field in existing[message]:
                values = json.dumps(field["values"], ensure_ascii=False) if "values" in field else ""
                _append(table, (field["name"], field["length"], field["encoding"], values))
            layout.addWidget(table)
            _buttons(layout, (
                ("Add field", "plus", "Append a byte field to this message layout.", lambda t=table: _append(t, ("", 1, "hex", ""))),
                ("Remove field", "trash", "Delete the highlighted field from this message layout.",
                 lambda t=table: t.removeRow(t.currentRow())),
            ))
            tabs.addTab(panel, label)

        def save(values):
            values["service"] = values["service"].upper().removeprefix("0X")
            values["did"] = values["did"].upper().removeprefix("0X")
            values["variants"] = [variant.strip() for variant in values["variants"].split(",") if variant.strip()]
            for message, table in tables.items():
                offset = 3
                layout_fields = []
                for row in range(table.rowCount()):
                    name, length, encoding, enum = [table.item(row, column).text().strip() for column in range(4)]
                    try:
                        length = int(length)
                        field = dict(name=name, offset=offset, length=length, encoding=encoding)
                        if enum:
                            field["values"] = json.loads(enum)
                    except ValueError as exc:
                        raise ValueError(f"{message} field {row + 1}: use a whole byte length and valid enum JSON.") from exc
                    offset += length
                    layout_fields.append(field)
                values[message] = layout_fields
            if values == existing:
                return
            definitions = catalog["definitions"]
            updated = [*definitions, values] if new else [*definitions[:index], values, *definitions[index + 1:]]
            revision = catalog["revision"] + (1 if "catalog" in self.project else 0)
            self._replace("catalog", dict(catalog, definitions=updated, revision=revision))
            self._restore_visible_row(self.catalog_table, len(updated) - 1 if new else index)

        tabs.setToolTip("Encodings: hex, uint_be, uint_le, ascii, enum (hex code to label JSON object).")
        _edit(self.window, "Diagnostic definition", fields, save, tabs)

    def publish(self):
        self.window.commit_table_editor()
        catalog = self.project.get("catalog")
        if not catalog or not catalog["definitions"]:
            self.window.statusBar().showMessage("Add a diagnostic definition before publishing.")
            return
        if self.window.dirty and not self.window.save():
            return
        catalog = self.project["catalog"]
        name, _ = QFileDialog.getSaveFileName(self.window, "Publish diagnostic catalog",
                                              f"{catalog['id']}-r{catalog['revision']}.json", "Catalog JSON (*.json)")
        if not name:
            return
        path = Path(name).resolve()
        if path in ((self.window.path or WORKING_PROJECT_PATH).resolve(), WORKING_PROJECT_PATH.resolve()):
            QMessageBox.warning(self.window, "Publish catalog", "Choose a separate file for the published catalog.")
            return
        try:
            atomic_write(path, json.dumps(catalog, indent=2, ensure_ascii=False) + "\n")
        except OSError as exc:
            self.window.show_error(exc)
            return
        self.window.statusBar().showMessage(f"Published {path.name}. Load it from Simlink Diagnostics.")
