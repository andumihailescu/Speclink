"""Desktop authoring UI with the SpecLink Material theme."""

import copy
from html import escape
from pathlib import Path
import sys
import tempfile

from PySide6.QtCore import QSettings, QSignalBlocker, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QColor, QDesktopServices, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemDelegate, QAbstractItemView, QApplication, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox,
    QPlainTextEdit, QSplitter, QStackedWidget, QTabBar, QTabWidget, QTableWidget, QTableWidgetItem, QToolButton,
    QVBoxLayout, QWidget,
)
from qt_material import apply_stylesheet

from .communication_gui import TopicRequirementsWorkspace
from .engineering import (PROJECTS, case_content_locked, case_projects, did_in_project, did_supports_service,
                          format_rows, linked_test_ids, requirement_projects, requirement_variant_index, service_codes)
from .engineering_gui import EngineeringWorkspace, LinkedTestCell
from .icons import ACCENT, APP_ICON, action_button, action_icon, style_technical_input, technical_data_font
from .model import (
    COLUMNS, DID_REQUIREMENT_CONTEXT, FORMAT_COLUMNS,
    SCHEMA_VERSION, STATES, TYPES, WORKING_PROJECT_PATH,
    atomic_write, blank_did, blank_requirement, change_requirement_state, csv_export, format_table, load_project,
    markdown_export, next_requirement_id, protected_requirement_ids, released_requirement_ids,
    requirement_state_choices, save_project,
    validate_project,
)
from .requirement_cells import (CHECK_COLUMN, STATE_COLUMN, CheckRangeTable, ChoiceEditor, RequirementsDelegate,
                                open_state_dropdown,
                                position_requirement_check_column, requirement_checkbox, update_requirement_check)
from .requirement_images import RequirementContentsPreview, RequirementImagesDialog
from .requirement_review_gui import RequirementReviewDialog


class RequirementsWindow(QMainWindow):
    def __init__(self, project_path=WORKING_PROJECT_PATH, *, settings=None):
        super().__init__()
        self.settings = settings
        self.setWindowIcon(QIcon(str(APP_ICON)))
        self.resize(1450, 850)
        self.setMinimumSize(1000, 650)
        try:
            self.path = Path(project_path)
            self.project = load_project(self.path)
            startup_message = f"Opened {self.path.name}."
        except (OSError, ValueError, RecursionError) as error:
            self.path = None
            self.project = {"schema_version": SCHEMA_VERSION, "title": "Diagnostic requirements", "dids": [], "history": []}
            startup_message = f"Could not open {project_path}. {error}"
        self.baseline = copy.deepcopy(self.project)
        self.deleted_requirement_ids = set()
        self.deleted_case_ids = set()
        self.dirty = False
        self.active_index = None
        self.checked_entry_ids = set()
        self.loading = False

        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        self.file_menu = self.menuBar().addMenu("&File")
        self.file_menu.setToolTipsVisible(True)
        for label, icon, description, handler, shortcut in (
            ("New file", "file-plus", "Start an empty file for DIDs, requirements, and tests.", self.new_project, "Ctrl+N"),
            ("Open", "folder-open", "Load a saved SpecLink JSON file.", self.open_project, "Ctrl+O"),
            ("Save", "device-floppy", "Write current changes for all projects to the open JSON file.", self.save, "Ctrl+S"),
            ("Save as", "file-pencil", "Write the current file to a different name or location.", lambda: self.save(True), "Ctrl+Shift+S"),
            ("Export Markdown", "file-export", "Export diagnostic and communication requirements as a Markdown document.",
             lambda: self.export("md"), None),
            ("Export CSV", "table-export", "Export requirement rows for all projects as a spreadsheet-ready CSV.",
             lambda: self.export("csv"), None),
        ):
            if label == "Export Markdown":
                self.file_menu.addSeparator()
            action = QAction(action_icon(icon), label, self)
            if shortcut:
                action.setShortcut(QKeySequence(shortcut))
            action.setToolTip(description)
            action.triggered.connect(lambda checked=False, fn=handler: fn())
            self.file_menu.addAction(action)
            if shortcut:
                self.addAction(action)
        self.refresh_button = action_button(
            "Refresh project", "renew", "Reload the open project from disk.", family="carbon")
        self.refresh_button.setFixedHeight(27)
        self.refresh_button.clicked.connect(self.refresh_project)
        self.project_controls = QWidget()
        project_row = QHBoxLayout(self.project_controls)
        project_row.setContentsMargins(0, 0, 0, 0)
        project_row.addWidget(QLabel("Project"))
        self.project_selector = QComboBox()
        for project in PROJECTS:
            self.project_selector.addItem("LMCU" if project == "LMCU100" else project, project)
        self.project_selector.currentTextChanged.connect(self._project_changed)
        project_row.addWidget(self.project_selector)
        project_row.addSpacing(12)
        project_row.addWidget(QLabel("Component"))
        self.component_selector = QComboBox()
        self.component_selector.addItems(("Diagnostic", "Communication"))
        selector_style = "QComboBox { padding-left: 8px; padding-right: 24px; height: 25px; min-height: 0; }"
        for selector in (self.project_selector, self.component_selector):
            selector.setFixedSize(120, 27)
            selector.setStyleSheet(selector_style)
        self.component_selector.setFixedWidth(160)
        project_row.addWidget(self.component_selector)
        project_row.addStretch()
        layout.addWidget(self.project_controls)

        self.main_views = QStackedWidget()
        self.workspaces = QTabWidget()
        self.main_views.addWidget(self.workspaces)
        layout.addWidget(self.main_views, 1)
        self.requirements_workspace = QWidget()
        workspace_layout = QVBoxLayout(self.requirements_workspace)
        workspace_layout.setContentsMargins(0, 0, 0, 0)
        workspace_layout.setSpacing(2)
        self.diagnostic_tabs = QTabBar()
        self.diagnostic_tabs.setExpanding(False)
        self.diagnostic_tabs.addTab("DIDs")
        self.diagnostic_tabs.addTab("SIDS")
        workspace_layout.addWidget(self.diagnostic_tabs, 0, Qt.AlignmentFlag.AlignLeft)
        workspace_body = QHBoxLayout()
        workspace_body.setSpacing(2)
        workspace_layout.addLayout(workspace_body, 1)
        self.requirements_splitter = QSplitter()
        self.requirements_navigators = QStackedWidget()
        self.catalog_toggle = self._panel_toggle(
            self.requirements_navigators, "requirements navigator", True, Qt.ArrowType.LeftArrow)
        workspace_body.addWidget(self.catalog_toggle, 0, Qt.AlignmentFlag.AlignVCenter)
        workspace_body.addWidget(self.requirements_splitter, 1)
        self.requirements_splitter.addWidget(self.requirements_navigators)
        self.workspaces.addTab(self.requirements_workspace, "Requirements")

        did_workspace = QWidget()
        rails = QHBoxLayout(did_workspace)
        rails.setContentsMargins(0, 0, 0, 0)
        rails.setSpacing(2)
        splitter = QSplitter()
        self.requirements_views = QStackedWidget()
        self.diagnostic_requirements = QStackedWidget()
        self.diagnostic_requirements.addWidget(did_workspace)
        self.requirements_views.addWidget(self.diagnostic_requirements)
        self.requirements_splitter.addWidget(self.requirements_views)
        self.requirements_splitter.setChildrenCollapsible(False)
        self.requirements_splitter.setStretchFactor(1, 1)
        self.did_navigator = QWidget()
        nav = QVBoxLayout(self.did_navigator)
        nav.setContentsMargins(0, 0, 12, 0)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search by DID, name, or requirement ID")
        self.search.textChanged.connect(self.refresh_catalog)
        nav.addWidget(self.search)
        self.catalog = QListWidget()
        self.catalog.currentItemChanged.connect(self._selected)
        nav.addWidget(self.catalog)
        self.catalog_count = QLabel()
        nav.addWidget(self.catalog_count)
        self.requirements_navigators.addWidget(self.did_navigator)

        details = QWidget()
        panel = QVBoxLayout(details)
        panel.setContentsMargins(4, 0, 0, 0)
        self.heading = QLabel()
        self.heading.setStyleSheet("font-size: 15px; font-weight: 600;")
        panel.addWidget(self.heading)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        panel.addWidget(self.summary)
        self.did_length = QLabel()
        panel.addWidget(self.did_length)
        self.fields = {}
        self.did_details = QWidget()
        form = QFormLayout(self.did_details)
        for key, label in (("ecu", "ECU / owner"), ("did", "DID (4 hex digits)"),
                           ("service", "Services (comma-separated hex)"), ("name", "Name"),
                           ("project_variants", "Project variants"),
                           ("data_length", "DID data bytes (excludes SID / DID / transport)")):
            field = QLineEdit()
            if key in ("did", "service", "data_length"):
                style_technical_input(field)
            field.textEdited.connect(lambda text, name=key: self._field_changed(name, text))
            field.editingFinished.connect(self._refresh_did_scope)
            form.addRow(label, field)
            self.fields[key] = field
        self.notes = QPlainTextEdit()
        self.notes.setMinimumHeight(95)
        self.notes.textChanged.connect(self._notes_changed)
        form.addRow("Scope, encoding and evidence notes", self.notes)
        self.fields["project_variants"].setPlaceholderText("Comma-separated, for example DCM120, SCM110")

        self.requirements_panel = QWidget()
        requirements_layout = QVBoxLayout(self.requirements_panel)
        self.table = CheckRangeTable(len(COLUMNS) + 1, CHECK_COLUMN)
        self.table.setHorizontalHeaderLabels([label for _, label in COLUMNS] + [""])
        self.table.setAlternatingRowColors(False)
        self.table.setWordWrap(True)
        self.table.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setMinimumSectionSize(18)
        self.table.verticalHeader().setDefaultSectionSize(54)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStyleSheet("QHeaderView::section { padding: 2px 5px; }")
        self.columns_menu = QMenu(header)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self.show_columns_menu)
        position_requirement_check_column(self.table)
        for column, width in enumerate((54, 116, 373, 178, 118, 143, 108)):
            self.table.setColumnWidth(column, width)
        self.table.setItemDelegate(RequirementsDelegate(self.table))
        self.table.setItemDelegateForColumn(1, ChoiceEditor(TYPES[:-1], self.table))
        self.table.setItemDelegateForColumn(STATE_COLUMN, ChoiceEditor(STATES, self.table))
        self.table.horizontalHeader().sectionResized.connect(self.resize_format_rows)
        self.table.itemChanged.connect(self._cell_changed)
        self.table.cellClicked.connect(lambda row, column: open_state_dropdown(self.table, row, column))
        self.table.cellDoubleClicked.connect(self._edit_embedded_cell)
        requirements_layout.addWidget(self.table)
        for direction, shortcut in ((-1, "Alt+Up"), (1, "Alt+Down")):
            action = QAction(self.table)
            action.setShortcut(QKeySequence(shortcut))
            action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            action.triggered.connect(lambda checked=False, step=direction: self.move_checked_entries(step))
            self.table.addAction(action)

        self.entry_actions = QWidget()
        actions = QVBoxLayout(self.entry_actions)
        actions.setContentsMargins(6, 0, 0, 0)
        actions.addWidget(QLabel("Entry actions"))
        for caption, icon, description, handler in (
            ("Add entry", "file-plus", "Insert an In Work requirement below the selected row, or append it if no row is selected.", self.add_row),
            ("Add section", "list-details", "Insert a Heading above the selected row.", self.add_section),
            ("Edit entry", "pencil", "Change the selected entry's contents, format table, or external test link.",
             self.edit_contents),
            ("Images", "file-plus", "View or edit image attachments for the selected entry.", self.edit_requirement_images),
            ("Formal review", "clipboard-check", "Record reviewer decisions and comments for the selected requirement.",
             self.review_requirement),
            ("Delete entries", "trash", "Delete checked rows, or the selected row if none are checked.", self.remove_row),
        ):
            button = action_button(caption, icon, description)
            button.clicked.connect(handler)
            actions.addWidget(button)
            if handler == self.review_requirement:
                self.review_entry_button = button
            if handler == self.edit_requirement_images:
                self.entry_images_button = button
        self.table.currentCellChanged.connect(self._update_review_entry_button)
        actions.addStretch()
        self.actions_toggle = self._panel_toggle(self.entry_actions, "entry actions", False, Qt.ArrowType.RightArrow)
        rails.addWidget(splitter, 1)
        rails.addWidget(self.actions_toggle, 0, Qt.AlignmentFlag.AlignVCenter)
        panel.addWidget(self.requirements_panel, 1)
        splitter.addWidget(details)
        splitter.addWidget(self.entry_actions)
        splitter.setSizes([950, 205])
        self.entry_actions.hide()
        self.engineering = EngineeringWorkspace(self)
        self.diagnostic_services = TopicRequirementsWorkspace(self, "diagnostic_services")
        self.requirements_navigators.addWidget(self.diagnostic_services.navigator)
        self.diagnostic_requirements.addWidget(self.diagnostic_services)
        self.communication = TopicRequirementsWorkspace(self, "communication")
        self.requirements_navigators.addWidget(self.communication.navigator)
        self.requirements_views.addWidget(self.communication)
        self.requirements_splitter.setSizes([285, 1155])
        self.diagnostic_tabs.currentChanged.connect(self.diagnostic_requirements.setCurrentIndex)
        self.diagnostic_requirements.currentChanged.connect(self.diagnostic_tabs.setCurrentIndex)
        self.diagnostic_requirements.currentChanged.connect(self._update_requirements_navigator)
        self.requirements_views.currentChanged.connect(self._update_requirements_navigator)
        self.component_selector.currentIndexChanged.connect(self._component_changed)
        self.workspaces.addTab(self.engineering.tests, "Tests")
        self.main_views.addWidget(self.engineering.database)
        self.database_button = action_button("Diagnostic Database", "database", "Open the diagnostic database.")
        self.database_button.setCheckable(True)
        self.database_button.setFixedHeight(27)
        self.database_button.toggled.connect(self.set_database_open)
        self.file_controls = QWidget(self.menuBar())
        file_controls_layout = QHBoxLayout(self.file_controls)
        file_controls_layout.setContentsMargins(0, 0, 0, 0)
        file_controls_layout.addWidget(self.refresh_button)
        file_controls_layout.addWidget(self.database_button)
        self.menuBar().setCornerWidget(self.file_controls, Qt.Corner.TopRightCorner)
        self.engineering.refresh()
        self.refresh_catalog()
        self.diagnostic_services.refresh()
        if self.settings is not None:
            navigator_state = self.settings.value("requirements/navigator-splitter")
            if navigator_state is not None:
                self.requirements_splitter.restoreState(navigator_state)
            for key, header, update_layout in self._column_layouts():
                state = self.settings.value(key)
                if state is not None:
                    with QSignalBlocker(header):
                        restored = header.restoreState(state)
                    if restored:
                        update_layout()
        self._set_dirty(False)
        self.statusBar().showMessage(startup_message)

    @property
    def active_did(self):
        return self.project["dids"][self.active_index] if self.active_index is not None else None

    def _set_dirty(self, dirty=True):
        self.dirty = dirty
        self.refresh_button.setEnabled(self.path is not None)
        name = self.path.name if self.path else "Unsaved project"
        self.setWindowTitle(f"{'* ' if dirty else ''}{name} — SpecLink")

    @property
    def selected_project(self):
        return self.project_selector.currentData()

    def _project_changed(self):
        self.commit_table_editor()
        with QSignalBlocker(self.search):
            self.search.clear()
        self.engineering.refresh()
        self.refresh_catalog()
        self.communication.refresh()
        self.diagnostic_services.refresh()

    def _component_changed(self, index):
        self.commit_table_editor()
        self.requirements_views.setCurrentIndex(index)
        self.engineering.refresh()
        if index == 1:
            self.communication.refresh()

    def _update_requirements_navigator(self):
        communication_open = self.requirements_views.currentWidget() is self.communication
        self.diagnostic_tabs.setVisible(not communication_open)
        if communication_open:
            self.requirements_navigators.setCurrentWidget(self.communication.navigator)
        elif self.diagnostic_requirements.currentWidget() is self.diagnostic_services:
            self.requirements_navigators.setCurrentWidget(self.diagnostic_services.navigator)
        else:
            self.requirements_navigators.setCurrentWidget(self.did_navigator)

    def _refresh_did_scope(self):
        self.engineering.refresh()
        self.refresh_catalog()

    def refresh_catalog(self):
        selected = self.active_index
        self.catalog.blockSignals(True)
        self.catalog.clear()
        query = self.search.text().strip().casefold()
        requirement_id = query.lstrip("0") if query.isdecimal() else None
        project = self.selected_project
        selected_item = None
        requirement_item = None
        requirement_row = None
        project_count = 0
        for index, did in enumerate(self.project["dids"]):
            if not did_in_project(did, project):
                continue
            project_count += 1
            label = f"0x{did['did']}  \u00b7  {did['name']}"
            matching_row = next(
                (row_index for row_index, row in enumerate(did["requirements"])
                 if row["type"] == "Requirement" and row["id"] == requirement_id
                 and project in requirement_projects(did, row)),
                None,
            ) if requirement_id else None
            if matching_row is None and query not in label.casefold():
                continue
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, index)
            self.catalog.addItem(item)
            if matching_row is not None:
                requirement_item = item
                requirement_row = matching_row
            if index == selected:
                selected_item = item
        self.catalog.blockSignals(False)
        self.catalog_count.setText(f"{self.catalog.count()} shown / {project_count} DIDs")
        if requirement_item is not None:
            self.catalog.setCurrentItem(requirement_item)
            self.table.setCurrentCell(requirement_row, 0)
            self.table.scrollToItem(self.table.item(requirement_row, 0))
        elif selected_item is not None:
            self.catalog.setCurrentItem(selected_item)
        elif self.catalog.count():
            self.catalog.setCurrentRow(0)
        else:
            self.active_index = None
            self.load_details()

    def set_database_open(self, opened):
        self.commit_table_editor()
        self.project_controls.setVisible(not opened)
        self.main_views.setCurrentWidget(self.engineering.database if opened else self.workspaces)
        self.database_button.setToolTip("Return to Requirements and Tests." if opened else "Open the diagnostic database.")

    def select_database_did(self, index):
        self.diagnostic_requirements.setCurrentIndex(0)
        if index == self.active_index:
            return
        with QSignalBlocker(self.search):
            self.search.clear()
        self.active_index = index
        self.refresh_catalog()

    def _selected(self, item, previous):
        self.active_index = item.data(Qt.ItemDataRole.UserRole) if item else None
        self.load_details()

    def load_details(self):
        self.loading = True
        did = self.active_did
        self.requirements_panel.setEnabled(did is not None)
        self.entry_actions.setEnabled(did is not None)
        self.did_details.setEnabled(did is not None)
        self.heading.setText(f"0x{did['did']} · {did['name']}" if did else "No DID selected")
        for key, widget in self.fields.items():
            widget.setText(did[key] if did else "")
        self.notes.setPlainText(did["notes"] if did else "")
        self.engineering.sync_did_selection()
        self.table.setRowCount(0)
        for index, row in enumerate(did["requirements"] if did else []):
            self.table.insertRow(index)
            if self.selected_project not in requirement_projects(did, row):
                self.table.setRowHidden(index, True)
                continue
            self.table.setItem(index, CHECK_COLUMN, requirement_checkbox(row["id"], self.checked_entry_ids))
            fields = format_rows(self.project, row)
            for column, (field, _) in enumerate(COLUMNS):
                has_preview = field == "contents" and bool(fields or row.get("images"))
                widget_cell = has_preview or field == "linked_test"
                hidden_metadata = row["type"] == "Heading" and field in ("project_variants", "state")
                item = QTableWidgetItem("" if widget_cell or hidden_metadata else row[field])
                if field == "id":
                    item.setFont(technical_data_font(self.table.font()))
                if not hidden_metadata:
                    item.setToolTip(row[field])
                if field == "state" and not hidden_metadata:
                    item.setData(Qt.ItemDataRole.UserRole, requirement_state_choices(row))
                if row["type"] == "Requirement" and field != "state" and row["state"] == "Released":
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    item.setToolTip(f"{row[field]}\nReturn the released requirement to In Work to edit it.")
                if row["type"] == "Heading":
                    # The teal tint distinguishes headings without striping ordinary rows.
                    item.setBackground(QColor("#3B4C54"))
                    if field == "contents":
                        font = item.font()
                        font.setBold(True)
                        item.setFont(font)
                    if field != "contents":
                        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(index, column, item)
                if has_preview:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    contents = (self.format_preview(dict(row, format=fields)) if fields
                                else escape(row["contents"]).replace("\n", "<br>"))
                    preview = RequirementContentsPreview(contents, row.get("images", []),
                                                         self.table.columnWidth(column) - 16,
                                                         byte_table=bool(fields))
                    self.table.setCellWidget(index, column, preview)
                elif field == "linked_test":
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                    links = self._linked_test_anchors(row)
                    if links:
                        link = LinkedTestCell(links)
                        link.anchorClicked.connect(
                            lambda url, target=row[field]: self.open_linked_test(target)
                            if url.toString() == "external" else self.engineering.open_cases([url.path().removeprefix("/")])
                        )
                        self.table.setCellWidget(index, column, link)
                elif field == "project_variants" and not hidden_metadata and not row[field].strip():
                    inherited = did["project_variants"].strip() or did["ecu"]
                    item.setData(Qt.ItemDataRole.UserRole, inherited)
                    item.setToolTip("Inherited from the DID. Edit this cell to set an explicit project list.")
        self.loading = False
        self.resize_format_rows()
        self.update_summary()
        self._update_review_entry_button()
        locked = self._has_released_did_requirements()
        for key in DID_REQUIREMENT_CONTEXT:
            self.fields[key].setReadOnly(locked)
            self.fields[key].setToolTip("Return the released requirements on this DID to In Work before editing."
                                        if locked else "")

    def _linked_test_anchors(self, row):
        if row["type"] != "Requirement":
            return []
        links = self.engineering.linked_case_anchors(row["id"], include_obsolete=row["state"] == "Obsolete")
        if row["linked_test"]:
            links.append(f'<a href="external" style="color:{ACCENT}">Open file / URL</a>')
        return links

    def refresh_linked_test_results(self):
        did = self.active_did
        if did is not None:
            for index, row in enumerate(did["requirements"]):
                cell = self.table.cellWidget(index, 4)
                if cell is not None:
                    cell.set_anchors(self._linked_test_anchors(row))

    @staticmethod
    def format_preview(row):
        contents = escape(row["contents"]).replace("\n", "<br>") + "<br>" if row["contents"].strip() else ""
        headings, rows = format_table(row["format"])
        headers = "".join(f"<th>{label}</th>" for label in headings)
        fields = []
        for field_row in rows:
            cells = "".join(f"<td>{escape(value)}</td>" for value in field_row)
            fields.append(f"<tr>{cells}</tr>")
        return f"{contents}<table border='1' cellpadding='3' cellspacing='0'><tr>{headers}</tr>{''.join(fields)}</table>"

    def resize_format_rows(self, *_):
        contents_column = 2
        links_column = 4
        preview_padding = 12
        width = self.table.columnWidth(contents_column)
        if not self.table.isColumnHidden(contents_column):
            previews = [widget for row in range(self.table.rowCount())
                        if isinstance(widget := self.table.cellWidget(row, contents_column), RequirementContentsPreview)]
            for preview in previews:
                preview.set_preview_width(width - 16)
            minimum = max((preview.minimum_table_width + preview_padding for preview in previews
                           if preview.minimum_table_width), default=0)
            if width < minimum:
                # Byte-layout tables need enough width to draw each of their fields.
                self.table.setColumnWidth(contents_column, minimum)
                return
        for index in range(self.table.rowCount()):
            if self.table.isRowHidden(index):
                continue
            if self.active_did["requirements"][index]["type"] == "Heading":
                self.table.setRowHeight(index, max(23, self.table.sizeHintForRow(index)))
                continue
            preview = self.table.cellWidget(index, contents_column)
            height = self.table.sizeHintForRow(index)
            if isinstance(preview, RequirementContentsPreview) and width and not self.table.isColumnHidden(contents_column):
                height = max(height, preview.heightForWidth(width - preview_padding) + 22)
            links = self.table.cellWidget(index, links_column)
            if links is not None and not self.table.isColumnHidden(links_column):
                height = max(height, links.height_for_cell(self.table, index, links_column))
            self.table.setRowHeight(index, max(50, height))

    @staticmethod
    def _panel_toggle(panel, name, visible, collapse_arrow):
        button = QToolButton()
        button.setCheckable(True)
        button.setChecked(visible)
        button.setFixedSize(16, 24)
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        button.setStyleSheet("""
            QToolButton { background: transparent; border: 0; padding: 0; }
            QToolButton:hover, QToolButton:focus { background: #3B4C54; }
        """)
        expand_arrow = Qt.ArrowType.RightArrow if collapse_arrow == Qt.ArrowType.LeftArrow else Qt.ArrowType.LeftArrow
        button.setAccessibleName(f"Toggle {name}")

        def show_panel(shown):
            panel.setVisible(shown)
            button.setArrowType(collapse_arrow if shown else expand_arrow)
            button.setToolTip(f"{'Hide' if shown else 'Show'} the {name.lower()} panel.")

        show_panel(visible)
        button.toggled.connect(show_panel)
        return button

    def show_columns_menu(self, position):
        self.update_columns_menu()
        header = self.table.horizontalHeader()
        self.columns_menu.popup(header.viewport().mapToGlobal(position))

    def update_columns_menu(self):
        self.columns_menu.clear()
        for index, (_, label) in enumerate(COLUMNS):
            action = self.columns_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(not self.table.isColumnHidden(index))
            if not self.table.isColumnHidden(index):
                action.setEnabled(any(
                    other != index and not self.table.isColumnHidden(other) for other in range(len(COLUMNS))
                ))
            action.toggled.connect(lambda visible, column=index: self.set_column_visible(column, visible))

    def set_column_visible(self, column, visible):
        self.commit_table_editor()
        if not visible and sum(not self.table.isColumnHidden(i) for i in range(len(COLUMNS))) == 1:
            self.statusBar().showMessage("Keep at least one column visible.")
            return
        self.table.setColumnHidden(column, not visible)
        self.resize_format_rows()

    def update_summary(self):
        did = self.active_did
        self.did_length.setVisible(did is not None)
        if did is None:
            self.summary.setText(f"Add a DID to {self.selected_project} or clear your search.")
            return
        rows = [row for row in did["requirements"] if self.selected_project in requirement_projects(did, row)]
        requirements = sum(row["type"] == "Requirement" for row in rows)
        information = sum(row["type"] == "Information" for row in rows)
        headings = len(rows) - requirements - information
        checked = sum(row["id"] in self.checked_entry_ids for row in rows)
        self.summary.setText(
            f"{requirements} requirements \u00b7 {information} information entries "
            f"\u00b7 {headings} headings \u00b7 {checked} selected"
        )
        length = did["data_length"]
        self.did_length.setText("DID length: TBD" if length == "TBD" else f"DID length: {length} bytes")

    def _has_released_did_requirements(self):
        return self.active_did is not None and any(
            row["type"] == "Requirement" and row["state"] == "Released"
            for row in self.active_did["requirements"])

    def _field_changed(self, key, text):
        if not self.loading and self.active_did is not None:
            if key in DID_REQUIREMENT_CONTEXT and self._has_released_did_requirements():
                self.fields[key].setText(self.active_did[key])
                return
            if key == "service":
                text = ", ".join(service_codes(text))
            elif key == "did":
                text = text.upper().removeprefix("0X")
            self.active_did[key] = text
            self._set_dirty()
            self.update_summary()
            # Preserve focus while typing; refresh navigation when leaving details or saving.
            self.heading.setText(f"0x{self.active_did['did']} · {self.active_did['name']}")

    def _notes_changed(self):
        if not self.loading and self.active_did is not None:
            self.active_did["notes"] = self.notes.toPlainText()
            self._set_dirty()

    def _cell_changed(self, item):
        if self.loading or self.active_did is None:
            return
        row = self.active_did["requirements"][item.row()]
        if item.column() == CHECK_COLUMN:
            update_requirement_check(item, self.checked_entry_ids)
            self.update_summary()
            return
        field = COLUMNS[item.column()][0]
        value = item.text()
        if value == row[field]:
            return
        index = item.row()
        did = self.active_did
        if field == "state":
            try:
                did["requirements"][index] = change_requirement_state(row, value)
            except ValueError as error:
                with QSignalBlocker(self.table):
                    item.setText(row[field])
                self.statusBar().showMessage(str(error))
                return
            self._set_dirty()
            QTimer.singleShot(0, lambda: self._reload_selected_requirement(did, index, STATE_COLUMN))
            return
        message = None
        if row["type"] == "Requirement" and row["state"] == "Released":
            message = "Return the released requirement to In Work before editing."
        elif field == "id" and row["id"] in (protected_requirement_ids(self.project)
                                             | protected_requirement_ids(self.baseline)):
            message = "Preserve the ID of an accepted or reviewed entry."
        elif field == "type" and value != "Requirement" and row.get("formal_reviews"):
            message = "Keep the Requirement type to preserve its formal review history."
        elif field == "type" and value == "Information" and (
                row["linked_test"].strip() or linked_test_ids(self.project, row["id"])):
            message = "Remove the test links before changing Type to Information."
        if message:
            with QSignalBlocker(self.table):
                item.setText(row[field])
            self.statusBar().showMessage(message)
            return
        if field == "id":
            self.checked_entry_ids.discard(row["id"])
        row[field] = value
        if field == "type" and value == "Requirement" and row["state"] == "Released":
            row["state"] = "In Work"
        if field in ("type", "id"):
            QTimer.singleShot(0, self.load_details)
            self._set_dirty()
            return
        with QSignalBlocker(self.table):
            item.setToolTip(value)
        self.resize_format_rows()
        self.update_summary()
        self._set_dirty()
        if field == "project_variants":
            QTimer.singleShot(0, self.refresh_catalog)

    def add_row(self):
        if self.active_did is None:
            return
        self.commit_table_editor()
        rows = self.active_did["requirements"]
        row = blank_requirement(next_requirement_id(self.project, self.deleted_requirement_ids))
        row["project_variants"] = self.selected_project
        selected = self.table.currentRow()
        index = selected + 1 if selected >= 0 and not self.table.isRowHidden(selected) else len(rows)
        rows.insert(index, row)
        self._set_dirty()
        self.load_details()
        self.table.setCurrentCell(index, next(i for i in range(len(COLUMNS)) if not self.table.isColumnHidden(i)))

    def add_section(self):
        self.commit_table_editor()
        if self.active_did is None:
            return
        title, accepted = QInputDialog.getText(self, "Add section", "Section title")
        if not accepted or not title.strip():
            return
        rows = self.active_did["requirements"]
        index = self.table.currentRow()
        if index < 0 or self.table.isRowHidden(index):
            index = len(rows)
        row = blank_requirement(next_requirement_id(self.project, self.deleted_requirement_ids), title.strip())
        row["type"] = "Heading"
        rows.insert(index, row)
        self._set_dirty()
        self.load_details()
        self.table.setCurrentCell(index, next(i for i in range(len(COLUMNS)) if not self.table.isColumnHidden(i)))

    def move_checked_entries(self, direction):
        self.commit_table_editor()
        did = self.active_did
        if did is None:
            return
        rows = did["requirements"]
        visible = [i for i, row in enumerate(rows) if self.selected_project in requirement_projects(did, row)]
        if direction > 0:
            visible.reverse()
        moved = False
        for destination, source in zip(visible, visible[1:]):
            if rows[source]["id"] in self.checked_entry_ids and rows[destination]["id"] not in self.checked_entry_ids:
                rows[destination], rows[source] = rows[source], rows[destination]
                moved = True
        if moved:
            vertical = self.table.verticalScrollBar()
            horizontal = self.table.horizontalScrollBar()
            position = vertical.value(), horizontal.value()
            self._set_dirty()
            self.load_details()
            self.table.doItemsLayout()
            vertical.setValue(position[0])
            horizontal.setValue(position[1])

    def remove_row(self):
        self.commit_table_editor()
        did = self.active_did
        if did is None:
            return
        rows = did["requirements"]
        identifiers = {row["id"] for row in rows
                       if row["id"] in self.checked_entry_ids
                       and self.selected_project in requirement_projects(did, row)}
        if not identifiers:
            index = self.table.currentRow()
            if index < 0 or self.table.isRowHidden(index):
                return
            identifiers.add(rows[index]["id"])
        dids = list(self.project["dids"])
        dids[self.active_index] = dict(did, requirements=[row for row in rows if row["id"] not in identifiers])
        self.delete_requirement_entries(identifiers, {"dids": dids})

    def confirm_catalog_deletion(self, label, identifiers, *, detail=""):
        shown = ", ".join(sorted(identifiers)[:8])
        if len(identifiers) > 8:
            shown += f", and {len(identifiers) - 8} more"
        prompt = (f"Delete {label.lower()} from all applicable ECUs?\n\n"
                  f"{shown}\n\n{detail}The deletion takes effect when you save the project.")
        return QMessageBox.question(
            self, f"Delete {label.lower()}", prompt,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

    def delete_requirement_entries(self, identifiers, updated_catalog):
        if not self.engineering.require_case_resolution():
            return
        released = released_requirement_ids(self.project) | released_requirement_ids(self.baseline)
        if identifiers & released:
            QMessageBox.warning(self, "Delete entries", "Save released entries in In Work before deleting them.")
            return

        cases = self.project.get("test_cases", [])
        linked_cases = [case for case in cases if identifiers.intersection(case["requirements"])]
        approved = {case["id"] for case in self.baseline.get("test_cases", []) if case_content_locked(case)}
        blockers = [case["id"] for case in linked_cases
                    if case.get("state") != "Obsolete" or case["id"] in approved]
        if blockers:
            QMessageBox.warning(self, "Delete entries",
                                f"Unlink the selected requirements from {', '.join(blockers)} before deleting them.")
            return

        candidate = {**self.project, **updated_catalog}
        detail = ""
        if linked_cases:
            variants = requirement_variant_index(self.project)
            revised_cases = {}
            for case in linked_cases:
                remaining = [identifier for identifier in case["requirements"] if identifier not in identifiers]
                revised = dict(case, requirements=remaining, revision=case["revision"] + 1)
                previous_projects = case_projects(case, variants)
                if previous_projects != case_projects(revised, variants):
                    revised["project_variants"] = sorted(previous_projects)
                revised_cases[case["id"]] = revised
            candidate["test_cases"] = [revised_cases.get(case["id"], case) for case in cases]
            detail = (f"Remove the links from obsolete cases {', '.join(revised_cases)}. "
                      "Their previous links remain in project history.\n\n")

        try:
            validate_project(candidate)
        except ValueError as error:
            self.show_error(error)
            return
        if not self.confirm_catalog_deletion("entries", identifiers, detail=detail):
            return
        self.project = candidate
        self.deleted_requirement_ids.update(identifiers)
        self.checked_entry_ids.difference_update(identifiers)
        self._set_dirty()
        self.engineering.refresh()
        self.load_details()
        self.communication.refresh()
        self.diagnostic_services.refresh()

    def _edit_embedded_cell(self, index, column):
        if column == len(COLUMNS):
            return
        field = COLUMNS[column][0]
        if field == "linked_test" or (field == "contents" and self.table.cellWidget(index, column)):
            self.edit_contents()

    def _reload_selected_requirement(self, did, index, column):
        if self.active_did is did:
            self.load_details()
            self.table.setCurrentCell(index, column)

    def _update_review_entry_button(self, *_):
        index = self.table.currentRow()
        did = self.active_did
        selected = did is not None and 0 <= index < len(did["requirements"]) and not self.table.isRowHidden(index)
        row = did["requirements"][index] if selected else None
        self.review_entry_button.setEnabled(row is not None and row["type"] == "Requirement")
        self.entry_images_button.setEnabled(row is not None and row["type"] != "Heading"
                                            and (row["state"] != "Released" or bool(row.get("images"))))

    def edit_requirement_images(self):
        self.commit_table_editor()
        did = self.active_did
        index = self.table.currentRow()
        if did is None or index < 0 or self.table.isRowHidden(index):
            return
        row = did["requirements"][index]
        if row["type"] == "Heading":
            return
        dialog = RequirementImagesDialog(self, row)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.images != row.get("images", []):
            if dialog.images:
                row["images"] = dialog.images
            else:
                row.pop("images", None)
            self._set_dirty()
            self._reload_selected_requirement(did, index, 2)

    def review_requirement(self):
        self.commit_table_editor()
        did = self.active_did
        index = self.table.currentRow()
        if did is None or index < 0 or self.table.isRowHidden(index):
            return
        row = did["requirements"][index]
        if row["type"] != "Requirement":
            return
        fields = format_rows(self.project, row)
        formatted_contents = self.format_preview(dict(row, format=fields)) if fields else ""
        dialog = RequirementReviewDialog(self, row, formatted_contents)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            did["requirements"][index] = dialog.updated_requirement()
            self._set_dirty()
            self._reload_selected_requirement(did, index, self.table.currentColumn())

    def edit_contents(self):
        self.commit_table_editor()
        index = self.table.currentRow()
        if self.active_did is None or index < 0:
            return
        row = self.active_did["requirements"][index]
        if row["type"] == "Requirement" and row["state"] == "Released":
            self.statusBar().showMessage("Return the released requirement to In Work before editing.")
            return
        if row["type"] == "Heading":
            title, accepted = QInputDialog.getText(self, "Edit section", "Section title", text=row["contents"])
            if accepted and title.strip() and title.strip() != row["contents"]:
                row["contents"] = title.strip()
                self._set_dirty()
                self.load_details()
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Edit entry {row['id']}")
        dialog.resize(790, 500)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        contents = QPlainTextEdit()
        contents.setPlainText(row["contents"])
        contents.setPlaceholderText("Optional when a request or response table defines the requirement")
        form.addRow("Contents", contents)
        linked_test = QLineEdit(row["linked_test"])
        linked_test.setPlaceholderText("HTTPS URL or relative path to a text test case")
        if row["type"] == "Requirement":
            form.addRow("External test link", linked_test)
        source = QComboBox()
        source.addItem("Local table", "")
        did = self.active_did
        for definition in self.project.get("catalog", {}).get("definitions", []):
            if not did_supports_service(did, definition["service"], definition["did"]):
                continue
            for message in ("request", "positive"):
                source.addItem(f"{definition['name']} / {message}", f"{definition['id']}:{message}")
        source.setCurrentIndex(max(0, source.findData(row.get("catalog_layout", ""))))
        form.addRow("Format definition", source)
        layout.addLayout(form)

        layout.addWidget(QLabel("Local format table"))
        table = QTableWidget(0, len(FORMAT_COLUMNS))
        table.setHorizontalHeaderLabels([label for _, label in FORMAT_COLUMNS])
        table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(table, 1)

        def add_format_row(values=None):
            index = table.rowCount()
            table.insertRow(index)
            for column, (key, _) in enumerate(FORMAT_COLUMNS):
                table.setItem(index, column, QTableWidgetItem(values[key] if values else ""))

        for field_row in format_rows(self.project, row):
            add_format_row(field_row)
        actions = QHBoxLayout()
        add = action_button("Add field", "plus", "Append a blank field to the local format table.")
        add.clicked.connect(lambda: add_format_row())
        actions.addWidget(add)
        remove = action_button("Remove selected field", "trash", "Delete the highlighted field from the local format table.")
        remove.clicked.connect(lambda: table.removeRow(table.currentRow()))
        actions.addWidget(remove)
        actions.addStretch()
        layout.addLayout(actions)

        def update_local_table():
            local = not source.currentData()
            for widget in (table, add, remove):
                widget.setEnabled(local)

        source.currentIndexChanged.connect(update_local_table)
        update_local_table()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setToolTip("Apply these edits to the selected entry.")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setToolTip("Close the editor and discard these edits.")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        updated = dict(row, contents=contents.toPlainText(), linked_test=linked_test.text().strip())
        reference = source.currentData()
        if reference:
            updated.update(catalog_layout=reference, format=[])
        else:
            updated.pop("catalog_layout", None)
            updated["format"] = [
                {key: table.item(field_index, column).text() for column, (key, _) in enumerate(FORMAT_COLUMNS)}
                for field_index in range(table.rowCount())
            ]
        if updated != row:
            self.active_did["requirements"][index] = updated
            self._set_dirty()
            selected_column = self.table.currentColumn()
            self.load_details()
            self.table.setCurrentCell(index, selected_column)

    def open_linked_test(self, target):
        url = QUrl(target)
        if url.scheme() in ("https", "http") and url.host():
            if not QDesktopServices.openUrl(url):
                self.statusBar().showMessage("Could not open the linked test URL.")
            return
        base = self.path.parent if self.path else WORKING_PROJECT_PATH.parent
        path = base / target
        try:
            if path.suffix.lower() not in (".md", ".txt", ".json", ".csv"):
                raise ValueError("Use a web URL or a Markdown, text, JSON or CSV test file.")
            with path.open(encoding="utf-8") as stream:
                contents = stream.read(2_000_001)
            if len(contents) > 2_000_000:
                raise ValueError("The linked test file is too large to preview.")
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "Linked test", str(error))
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(path.name)
        dialog.resize(850, 600)
        layout = QVBoxLayout(dialog)
        preview = QPlainTextEdit()
        preview.setReadOnly(True)
        preview.setPlainText(contents)
        layout.addWidget(preview)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.button(QDialogButtonBox.StandardButton.Close).setToolTip("Return from the test file preview.")
        close.rejected.connect(dialog.reject)
        layout.addWidget(close)
        dialog.exec()

    def add_did(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Add DID")
        form = QFormLayout(dialog)
        fields = {name: QLineEdit(value) for name, value in (("ECU", self.selected_project), ("DID", ""), ("Services", "22"), ("Name", ""))}
        for name, widget in fields.items():
            form.addRow(name, widget)
        error_label = QLabel()
        error_label.setWordWrap(True)
        form.addRow(error_label)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setToolTip("Create the DID with these details.")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setToolTip("Return to the database without creating a DID.")
        buttons.rejected.connect(dialog.reject)

        def accept():
            candidate = blank_did(fields["ECU"].text(), fields["DID"].text(), fields["Name"].text(), fields["Services"].text())
            proposed = copy.deepcopy(self.project)
            proposed["dids"].append(candidate)
            try:
                validate_project(proposed)
            except ValueError as error:
                error_label.setText(str(error))
                return
            self.project["dids"].append(candidate)
            self.active_index = len(self.project["dids"]) - 1
            self.search.clear()
            self.refresh_catalog()
            self._set_dirty()
            dialog.accept()

        buttons.accepted.connect(accept)
        form.addRow(buttons)
        dialog.exec()

    def remove_did(self):
        if self.active_did is None:
            return
        protected = protected_requirement_ids(self.project) | protected_requirement_ids(self.baseline)
        if any(row["id"] in protected for row in self.active_did["requirements"]):
            QMessageBox.warning(self, "Remove DID", "Preserve accepted or reviewed entries and their history.")
            return
        if QMessageBox.question(self, "Remove DID", "Remove this DID and all its rows from every project that uses it? Previous saved revisions remain in the file history.") != QMessageBox.StandardButton.Yes:
            return
        del self.project["dids"][self.active_index]
        self.active_index = None
        self._set_dirty()
        self.refresh_catalog()

    def confirm_unsaved(self):
        if not self.engineering.require_case_resolution():
            return False
        self.commit_table_editor()
        if not self.dirty:
            return True
        choice = QMessageBox.warning(self, "Unsaved changes", "Save changes before continuing?",
                                     QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel)
        return self.save() if choice == QMessageBox.StandardButton.Save else choice == QMessageBox.StandardButton.Discard

    def new_project(self):
        if not self.confirm_unsaved():
            return
        self.replace_project({"schema_version": SCHEMA_VERSION, "title": "Diagnostic requirements", "dids": [], "history": []}, None)
        self._set_dirty()

    def replace_project(self, project, path, *, preserve_view=False):
        did = self.active_did if preserve_view else None
        entry = self.table.item(self.table.currentRow(), 0) if did is not None else None
        entry_id = entry.text() if entry is not None else None
        self.checked_entry_ids.clear()
        self.deleted_requirement_ids.clear()
        self.deleted_case_ids.clear()
        self.project = project
        self.baseline = copy.deepcopy(project)
        self.path = Path(path) if path else None
        self.active_index = None
        if did is not None:
            identity = ("ecu", "did", "service")
            self.active_index = next((index for index, page in enumerate(project["dids"])
                                      if all(page[key] == did[key] for key in identity)), None)
        if not preserve_view:
            with QSignalBlocker(self.search):
                self.search.clear()
            self.engineering.case_table.setRowCount(0)
            self.engineering.show_case_list()
        self.engineering.refresh()
        self.refresh_catalog()
        if entry_id is not None and not self.search.text().strip().isdecimal() and self.active_did is not None:
            for index, row in enumerate(self.active_did["requirements"]):
                if row["id"] == entry_id and not self.table.isRowHidden(index):
                    self.table.setCurrentCell(index, 0)
                    self.table.scrollToItem(self.table.item(index, 0))
                    break
        self.communication.refresh()
        self.diagnostic_services.refresh()
        self._set_dirty(False)

    def open_project(self):
        if not self.confirm_unsaved():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open requirements project", "", "SpecLink JSON (*.json)")
        if not path:
            return
        try:
            project = load_project(path)
        except (OSError, ValueError, RecursionError) as error:
            self.show_error(error)
            return
        self.replace_project(project, path)

    def refresh_project(self):
        if self.path is None or not self.engineering.require_case_resolution():
            return
        self.commit_table_editor()
        if self.dirty:
            choice = QMessageBox.warning(
                self, "Unsaved changes", "Discard unsaved edits and reload the project from disk?",
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if choice != QMessageBox.StandardButton.Discard:
                return
        path = self.path
        try:
            project = load_project(path)
        except (OSError, ValueError, RecursionError) as error:
            self.show_error(error)
            return
        self.replace_project(project, path, preserve_view=True)
        self.statusBar().showMessage(f"Refreshed {path.name}.")

    def save(self, save_as=False):
        if not self.engineering.require_case_resolution():
            return False
        self.commit_table_editor()
        path = self.path
        if save_as or path is None:
            filename, _ = QFileDialog.getSaveFileName(self, "Save requirements project", str(path or "requirements.json"), "SpecLink JSON (*.json)")
            if not filename:
                return False
            path = Path(filename)
        try:
            saved = save_project(path, self.project, self.baseline,
                                 confirmed_requirement_deletions=self.deleted_requirement_ids)
        except (OSError, ValueError, RecursionError) as error:
            self.show_error(error)
            return False
        self.project = saved
        self.baseline = copy.deepcopy(saved)
        self.path = path
        self.deleted_requirement_ids.clear()
        self.deleted_case_ids.clear()
        self.engineering.refresh()
        self._set_dirty(False)
        self.refresh_catalog()
        self.communication.refresh()
        self.diagnostic_services.refresh()
        self.statusBar().showMessage(f"Saved {path}. Prior saved revisions: {len(saved['history'])}.")
        return True

    def export(self, kind):
        self.commit_table_editor()
        try:
            content = markdown_export(self.project) if kind == "md" else csv_export(self.project)
        except ValueError as error:
            self.show_error(error)
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export requirements", f"requirements.{kind}", f"{kind.upper()} (*.{kind})")
        if not path:
            return
        protected = (self.path or WORKING_PROJECT_PATH).resolve(), WORKING_PROJECT_PATH.resolve()
        if Path(path).resolve() in protected:
            self.show_error(ValueError("Choose an export destination separate from the project JSON."))
            return
        try:
            atomic_write(path, content)
        except OSError as error:
            self.show_error(error)
            return
        self.statusBar().showMessage(f"Exported requirements to {path}.")

    def show_error(self, error):
        QMessageBox.critical(self, "Project could not be saved or opened", str(error))

    def commit_table_editor(self):
        editor = QApplication.focusWidget()
        if isinstance(editor, (QLineEdit, QComboBox)) and editor.parent() is self.table.viewport():
            self.table.commitData(editor)
            self.table.closeEditor(editor, QAbstractItemDelegate.EndEditHint.NoHint)

    def _column_layouts(self):
        return (
            ("requirements/columns-v3", self.table.horizontalHeader(), self.resize_format_rows),
            ("diagnostic-services/columns-v1", self.diagnostic_services.entries.horizontalHeader(),
             self.diagnostic_services.resize_rows),
            ("test-cases/columns-v1", self.engineering.case_table.horizontalHeader(),
             self.engineering._position_case_header_controls),
        )

    def closeEvent(self, event):
        if self.confirm_unsaved():
            if self.settings is not None:
                self.settings.setValue("requirements/navigator-splitter", self.requirements_splitter.saveState())
                for key, header, _ in self._column_layouts():
                    self.settings.setValue(key, header.saveState())
                self.settings.sync()
            event.accept()
        else:
            event.ignore()


def apply_material_theme(app, icon_directory):
    theme = APP_ICON.with_suffix(".xml")
    # Qt Material treats the leading dot as an explicit resource path.
    apply_stylesheet(app, theme=str(theme), parent=f".{icon_directory}", extra={"density_scale": "-2"})
    app.setStyleSheet(app.styleSheet() + f"""
        QPushButton {{
            height: 20px;
            padding: 2px 6px;
        }}
        QPushButton[actionButton="true"] {{
            border-radius: 0;
            border: 1px solid #566267;
            padding: 2px 6px;
        }}
        QPushButton[actionButton="true"]:hover,
        QPushButton[actionButton="true"]:focus {{ border-color: {ACCENT}; }}
        QPushButton[actionButton="true"]:checked {{
            color: {ACCENT};
            background-color: #3B5057;
            border-color: {ACCENT};
        }}
        QPushButton[actionButton="true"]:disabled {{ border-color: #414A4E; }}
        QComboBox QAbstractItemView::item {{ padding-left: 0px; padding-right: 2px; }}
        QComboBox::item {{ border: 0px; padding: 0px; }}
    """)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("SpecLink")
    app.setWindowIcon(QIcon(str(APP_ICON)))
    with tempfile.TemporaryDirectory(prefix="speclink-material-") as icons:
        apply_material_theme(app, icons)
        settings = QSettings("TT02ULTRA", "SpecLink")
        window = RequirementsWindow(settings=settings)
        window.showMaximized()
        sys.exit(app.exec())
