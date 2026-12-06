"""Browse and edit communication information and requirements by project."""

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QLabel, QLineEdit,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .engineering_gui import LinkedTestCell, _edit
from .icons import action_button
from .model import COLUMNS, STATES, TYPES, communication_projects, next_requirement_id, validate_project
from .requirement_cells import WrappedRequirementDelegate


class CommunicationWorkspace(QWidget):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        layout = QVBoxLayout(self)
        toolbar = QHBoxLayout()
        self.section = QComboBox()
        self.section.setAccessibleName("Communication topic")
        toolbar.addWidget(QLabel("Topic"))
        toolbar.addWidget(self.section)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search communication entries, CAN IDs, or services")
        self.search.setClearButtonEnabled(True)
        toolbar.addWidget(self.search, 1)
        add = action_button("Add entry", "file-plus", "Create a communication entry for this project.")
        add.clicked.connect(lambda: self.edit())
        toolbar.addWidget(add)
        self.edit_button = action_button("Edit entry", "pencil", "Edit the selected communication entry.")
        self.edit_button.clicked.connect(self.edit_selected)
        toolbar.addWidget(self.edit_button)
        layout.addLayout(toolbar)

        self.entries = QTableWidget(0, len(COLUMNS))
        self.entries.setHorizontalHeaderLabels([label for _, label in COLUMNS])
        self.entries.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.entries.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.entries.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.entries.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.entries.verticalHeader().hide()
        self.entries.verticalHeader().setDefaultSectionSize(72)
        self.entries.horizontalHeader().setStyleSheet("QHeaderView::section { padding: 4px; }")
        for column, width in enumerate((54, 116, 373, 260, 118, 160, 108)):
            self.entries.setColumnWidth(column, width)
        self.entries.setWordWrap(True)
        self.entries.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.entries.setItemDelegate(WrappedRequirementDelegate(self.entries))
        self.entries.setAccessibleName("Communication entries")
        self.entries.horizontalHeader().sectionResized.connect(self.resize_rows)
        self.entries.currentItemChanged.connect(self.update_edit_button)
        self.entries.itemDoubleClicked.connect(self.edit_selected)
        layout.addWidget(self.entries, 1)
        self.section.currentIndexChanged.connect(self.refresh)
        self.search.textChanged.connect(self.refresh)

    @property
    def selected_id(self):
        item = self.entries.item(self.entries.currentRow(), 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def refresh(self, *, preferred_id=None):
        rows = [row for row in self.window.project.get("communication", [])
                if self.window.selected_project in communication_projects(row)]
        selected_section = self.section.currentData()
        selected_id = preferred_id or self.selected_id
        with QSignalBlocker(self.section):
            self.section.clear()
            self.section.addItem("All topics", "")
            for section in dict.fromkeys(row["section"] for row in rows):
                self.section.addItem(section, section)
            self.section.setCurrentIndex(max(0, self.section.findData(selected_section)))

        section = self.section.currentData()
        query = self.search.text().strip().casefold()
        groups = {}
        for row in rows:
            if (not section or row["section"] == section) and query in " ".join(row.values()).casefold():
                groups.setdefault(row["section"], []).append(row)

        selected_index = None
        with QSignalBlocker(self.entries):
            self.entries.setRowCount(0)
            self.entries.clearSpans()
            for topic, records in groups.items():
                self._append_heading(topic)
                for row in records:
                    index = self._append_entry(row)
                    if selected_index is None or row["id"] == selected_id:
                        selected_index = index
            if selected_index is not None:
                self.entries.setCurrentCell(selected_index, 0)
        self.resize_rows()
        self.update_edit_button()

    def _append_heading(self, topic):
        index = self.entries.rowCount()
        self.entries.insertRow(index)
        heading = QTableWidgetItem(topic)
        heading.setFlags(Qt.ItemFlag.ItemIsEnabled)
        heading.setBackground(QColor("#3B4C54"))
        font = self.entries.font()
        font.setBold(True)
        heading.setFont(font)
        self.entries.setItem(index, 0, heading)
        self.entries.setSpan(index, 0, 1, self.entries.columnCount())

    def _append_entry(self, row):
        index = self.entries.rowCount()
        self.entries.insertRow(index)
        for column, (field, _) in enumerate(COLUMNS):
            value = row.get(field, "")
            if field == "contents":
                value = f"{row['title']}\n{value}"
            item = QTableWidgetItem(value)
            item.setToolTip(value)
            if field == "id":
                item.setData(Qt.ItemDataRole.UserRole, row["id"])
            self.entries.setItem(index, column, item)
            if field == "linked_test":
                anchors = self.window.engineering.linked_case_anchors(row["id"])
                if anchors:
                    links = LinkedTestCell(anchors)
                    links.anchorClicked.connect(self.open_test_link)
                    self.entries.setCellWidget(index, column, links)
        return index

    def resize_rows(self, *_):
        column = 4
        for row in range(self.entries.rowCount()):
            height = self.entries.sizeHintForRow(row)
            if self.entries.columnSpan(row, 0) > 1:
                self.entries.setRowHeight(row, max(self.entries.fontMetrics().height() + 14, height))
                continue
            links = self.entries.cellWidget(row, column)
            if links is not None and not self.entries.isColumnHidden(column):
                height = max(height, links.height_for_cell(self.entries, row, column))
            self.entries.setRowHeight(row, max(self.entries.verticalHeader().defaultSectionSize(), height))

    def refresh_linked_test_results(self):
        for row in range(self.entries.rowCount()):
            cell = self.entries.cellWidget(row, 4)
            if cell is not None:
                identifier = self.entries.item(row, 0).data(Qt.ItemDataRole.UserRole)
                cell.set_anchors(self.window.engineering.linked_case_anchors(identifier))

    def _selected_record(self):
        return next((row for row in self.window.project.get("communication", [])
                     if row["id"] == self.selected_id), None)

    def update_edit_button(self):
        self.edit_button.setEnabled(self.selected_id is not None)

    def open_test_link(self, link):
        if link.scheme() == "speclink-test":
            self.window.engineering.open_cases([link.path().removeprefix("/")])

    def edit_selected(self):
        row = self._selected_record()
        if row is not None:
            self.edit(row)

    def edit(self, row=None):
        values = row or {"id": str(next_requirement_id(self.window.project)),
                         "section": self.section.currentData() or "CAN interface", "title": "",
                         "type": "Requirement", "project_variants": self.window.selected_project,
                         "state": "In Work", "contents": "", "acceptance": "", "source": "", "revision": "1"}
        fields = [(key, label, values[key], kind) for key, label, kind in (
            ("id", "ID", "readonly"), ("section", "Topic", "text"), ("title", "Title", "text"),
            ("type", "Type", TYPES[:2]), ("project_variants", "Project variants", "text"),
            ("state", "State", STATES), ("contents", "Contents", "multiline"),
            ("acceptance", "Acceptance criteria", "multiline"), ("source", "Sources (one per line)", "multiline"),
        )]

        def commit(edited):
            record = {**values, **edited}
            records = [record if entry is row else entry
                       for entry in self.window.project.get("communication", [])]
            if row is None:
                records.append(record)
            candidate = {**self.window.project, "communication": records}
            validate_project(candidate)
            self.window.project = candidate
            self.window._set_dirty()
            self.refresh(preferred_id=record["id"])

        _edit(self, "Edit communication entry" if row else "Add communication entry", fields, commit)
