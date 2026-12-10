"""Browse and edit topic-based requirements and information by project."""

from html import escape
import re

from PySide6.QtCore import QSignalBlocker, QTimer, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QSplitter, QTableWidgetItem, QVBoxLayout, QWidget)

from .engineering_gui import LEAVE_UNCHANGED, LinkedTestCell, _edit
from .engineering import READY_FOR_REVIEW, TOPIC_ENTRY_GROUPS
from .icons import action_button
from .model import (COLUMNS, COMMUNICATION_FIELDS, STATES, TYPES, change_requirement_state, communication_projects,
                    next_requirement_id, requirement_state_choices, validate_project)
from .requirement_cells import (CHECK_COLUMN, STATE_COLUMN, CheckRangeTable, ChoiceEditor, WrappedRequirementDelegate,
                                open_state_dropdown, position_requirement_check_column, requirement_checkbox,
                                update_requirement_check)
from .requirement_images import RequirementContentsPreview, RequirementImagesDialog
from .requirement_review_gui import RequirementReviewDialog


SERVICE_ID_PATTERN = re.compile(r"\(0x([0-9a-f]{1,2})\)", re.IGNORECASE)


class TopicRequirementsWorkspace(QWidget):
    def __init__(self, window, group):
        super().__init__(window)
        self.window = window
        self.group = group
        label = "SIDS" if group == "diagnostic_services" else TOPIC_ENTRY_GROUPS[group]
        rails = QHBoxLayout(self)
        rails.setContentsMargins(0, 0, 0, 0)
        rails.setSpacing(2)
        splitter = QSplitter()
        self.navigator = QWidget()
        navigation = QVBoxLayout(self.navigator)
        navigation.setContentsMargins(0, 0, 12, 0)
        self.search = QLineEdit()
        self.search.setPlaceholderText(f"Search {label}, IDs, or text")
        self.search.setClearButtonEnabled(True)
        navigation.addWidget(self.search)
        self.topics = QListWidget()
        self.topics.setAccessibleName(f"{label} topics")
        navigation.addWidget(self.topics)
        self.topic_count = QLabel()
        navigation.addWidget(self.topic_count)

        details = QWidget()
        layout = QVBoxLayout(details)
        layout.setContentsMargins(4, 0, 0, 0)
        self.heading = QLabel()
        self.heading.setStyleSheet("font-size: 15px; font-weight: 600;")
        layout.addWidget(self.heading)
        self.summary = QLabel()
        layout.addWidget(self.summary)

        self.entry_actions = QWidget()
        actions = QVBoxLayout(self.entry_actions)
        actions.setContentsMargins(6, 0, 0, 0)
        actions.addWidget(QLabel("Entry actions"))
        add = action_button("Add entry", "file-plus", "Create an entry for this project.")
        add.clicked.connect(lambda: self.edit())
        actions.addWidget(add)
        self.edit_button = action_button("Edit entry", "pencil", "Edit the selected entry.")
        self.edit_button.clicked.connect(self.edit_selected)
        actions.addWidget(self.edit_button)
        self.bulk_edit_button = action_button("Bulk edit", "pencil", "Edit the checked entries in the current list.")
        self.bulk_edit_button.clicked.connect(self.bulk_edit)
        actions.addWidget(self.bulk_edit_button)
        delete = action_button("Delete entries", "trash", "Delete checked entries, or the selected entry if none are checked.")
        delete.clicked.connect(self.delete_entries)
        actions.addWidget(delete)
        self.images_button = action_button("Images", "file-plus", "View or edit image attachments for the selected entry.")
        self.images_button.clicked.connect(self.edit_images)
        actions.addWidget(self.images_button)
        self.review_button = action_button(
            "Formal review", "clipboard-check", "Record reviewer decisions and comments for the selected requirement.")
        self.review_button.clicked.connect(self.review_selected)
        actions.addWidget(self.review_button)
        actions.addStretch()

        self.entries = CheckRangeTable(len(COLUMNS) + 1, CHECK_COLUMN)
        self.entries.setHorizontalHeaderLabels([label for _, label in COLUMNS] + [""])
        self.entries.setAlternatingRowColors(False)
        self.entries.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.entries.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.entries.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.entries.verticalHeader().hide()
        self.entries.verticalHeader().setDefaultSectionSize(50)
        self.entries.horizontalHeader().setStyleSheet("QHeaderView::section { padding: 4px; }")
        position_requirement_check_column(self.entries)
        for column, width in enumerate((54, 116, 373, 260, 118, 160, 108)):
            self.entries.setColumnWidth(column, width)
        self.entries.setWordWrap(True)
        self.entries.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.entries.setItemDelegate(WrappedRequirementDelegate(self.entries))
        self.entries.setItemDelegateForColumn(STATE_COLUMN, ChoiceEditor(STATES, self.entries))
        self.entries.setAccessibleName(f"{label} entries")
        self.entries.horizontalHeader().sectionResized.connect(self.resize_rows)
        self.entries.currentItemChanged.connect(self.update_edit_button)
        self.entries.cellClicked.connect(lambda row, column: open_state_dropdown(self.entries, row, column))
        self.entries.itemChanged.connect(self._entry_changed)
        self.entries.itemDoubleClicked.connect(self._edit_entry_cell)
        layout.addWidget(self.entries, 1)
        splitter.addWidget(details)
        splitter.addWidget(self.entry_actions)
        splitter.setSizes([950, 205])
        actions_toggle = window._panel_toggle(self.entry_actions, "entry actions", False, Qt.ArrowType.RightArrow)
        rails.addWidget(splitter, 1)
        rails.addWidget(actions_toggle, 0, Qt.AlignmentFlag.AlignVCenter)
        self.topics.currentItemChanged.connect(self.refresh)
        self.search.textChanged.connect(self.refresh)

    @property
    def selected_id(self):
        item = self.entries.item(self.entries.currentRow(), 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def selected_topic(self):
        item = self.topics.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else ""

    def topic_and_sid(self, section):
        if self.group == "diagnostic_services":
            service_id = SERVICE_ID_PATTERN.search(section)
            if service_id:
                return section[:service_id.end()], int(service_id.group(1), 16)
        return section, 0x100

    def refresh(self, *, preferred_id=None):
        rows = [row for row in self.window.project.get(self.group, [])
                if self.window.selected_project in communication_projects(row)]
        selected_topic = self.selected_topic()
        selected_id = preferred_id or self.selected_id
        query = self.search.text().strip().casefold()
        exact_id = query.lstrip("0") if query.isdecimal() else None
        matching_id = next((row for row in rows if row["id"] == exact_id), None)
        if matching_id is not None:
            rows = [matching_id]
            selected_id = matching_id["id"]
        else:
            rows = [row for row in rows if query in " ".join(row[field] for field in COMMUNICATION_FIELDS).casefold()]
        sections_by_topic = {}
        service_ids = {}
        for row in rows:
            section = row["section"]
            topic, service_id = self.topic_and_sid(section)
            service_ids[topic] = service_id
            sections_by_topic.setdefault(topic, {}).setdefault(section, []).append(row)
        topics = sorted(sections_by_topic, key=service_ids.__getitem__)
        with QSignalBlocker(self.topics):
            self.topics.clear()
            all_topics = QListWidgetItem("All topics", self.topics)
            all_topics.setData(Qt.ItemDataRole.UserRole, "")
            selection = all_topics
            for topic in topics:
                item = QListWidgetItem(topic, self.topics)
                item.setData(Qt.ItemDataRole.UserRole, topic)
                if topic == selected_topic:
                    selection = item
            if matching_id is not None and self.topics.count() > 1:
                selection = self.topics.item(1)
            self.topics.setCurrentItem(selection)
        self.topic_count.setText(f"{len(topics)} topics")
        selected_topic = self.selected_topic()
        self.heading.setText(selected_topic or "All topics")
        visible_topics = [selected_topic] if selected_topic else topics
        selected_index = None
        with QSignalBlocker(self.entries):
            self.entries.setRowCount(0)
            self.entries.clearSpans()
            for topic in visible_topics:
                self._append_heading(topic)
                sections = sections_by_topic[topic]
                for section in sorted(sections, key=lambda section: section != topic):
                    subtitle = section[len(topic):].strip()
                    if subtitle:
                        self._append_heading(subtitle[:1].upper() + subtitle[1:], subsection=True)
                    for row in sections[section]:
                        index = self._append_entry(row)
                        if selected_index is None or row["id"] == selected_id:
                            selected_index = index
            if selected_index is not None:
                self.entries.setCurrentCell(selected_index, 0)
        self.resize_rows()
        self.update_edit_button()
        self._update_checked_entries()

    def _append_heading(self, topic, *, subsection=False):
        index = self.entries.rowCount()
        self.entries.insertRow(index)
        heading = QTableWidgetItem(topic)
        heading.setFlags(Qt.ItemFlag.ItemIsEnabled)
        heading.setBackground(QColor("#2D3C43" if subsection else "#3B4C54"))
        font = self.entries.font()
        font.setBold(True)
        heading.setFont(font)
        self.entries.setItem(index, 0, heading)
        self.entries.setSpan(index, 0, 1, len(COLUMNS))

    def _append_entry(self, row):
        index = self.entries.rowCount()
        self.entries.insertRow(index)
        self.entries.setItem(index, CHECK_COLUMN, requirement_checkbox(row["id"], self.window.checked_entry_ids))
        for column, (field, _) in enumerate(COLUMNS):
            value = row.get(field, "")
            if field == "contents":
                value = f"{row['title']}\n{value}"
            images = row.get("images", []) if field == "contents" else []
            item = QTableWidgetItem("" if images else value)
            item.setToolTip(value)
            if field == "id":
                item.setData(Qt.ItemDataRole.UserRole, row["id"])
            if field == "state":
                item.setData(Qt.ItemDataRole.UserRole, requirement_state_choices(row))
            else:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.entries.setItem(index, column, item)
            if images:
                preview = RequirementContentsPreview(escape(value).replace("\n", "<br>"), images,
                                                     self.entries.columnWidth(column) - 16)
                self.entries.setCellWidget(index, column, preview)
            if field == "linked_test":
                anchors = self.window.engineering.linked_case_anchors(
                    row["id"], include_obsolete=row["state"] == "Obsolete")
                if anchors:
                    links = LinkedTestCell(anchors)
                    links.anchorClicked.connect(self.open_test_link)
                    self.entries.setCellWidget(index, column, links)
        return index

    def resize_rows(self, *_):
        column = 4
        contents_column = 2
        contents_width = self.entries.columnWidth(contents_column)
        for row in range(self.entries.rowCount()):
            height = self.entries.sizeHintForRow(row)
            if self.entries.columnSpan(row, 0) > 1:
                self.entries.setRowHeight(row, max(self.entries.fontMetrics().height() + 14, height))
                continue
            links = self.entries.cellWidget(row, column)
            if links is not None and not self.entries.isColumnHidden(column):
                height = max(height, links.height_for_cell(self.entries, row, column))
            preview = self.entries.cellWidget(row, contents_column)
            if preview is not None and not self.entries.isColumnHidden(contents_column):
                preview.set_preview_width(contents_width - 16)
                height = max(height, preview.heightForWidth(contents_width - 12) + 22)
            self.entries.setRowHeight(row, max(self.entries.verticalHeader().defaultSectionSize(), height))

    def refresh_linked_test_results(self):
        obsolete = {entry["id"] for entry in self.window.project.get(self.group, []) if entry["state"] == "Obsolete"}
        for row in range(self.entries.rowCount()):
            cell = self.entries.cellWidget(row, 4)
            if cell is not None:
                identifier = self.entries.item(row, 0).data(Qt.ItemDataRole.UserRole)
                cell.set_anchors(self.window.engineering.linked_case_anchors(
                    identifier, include_obsolete=identifier in obsolete))

    def _selected_record(self):
        return next((row for row in self.window.project.get(self.group, [])
                     if row["id"] == self.selected_id), None)

    def update_edit_button(self):
        row = self._selected_record()
        self.edit_button.setEnabled(row is not None)
        self.images_button.setEnabled(row is not None and (row["state"] != "Released" or bool(row.get("images"))))
        self.review_button.setEnabled(row is not None and row["type"] == "Requirement")

    def open_test_link(self, link):
        if link.scheme() == "speclink-test":
            self.window.engineering.open_cases([link.path().removeprefix("/")])

    def edit_selected(self):
        row = self._selected_record()
        if row is not None:
            self.edit(row)

    def _edit_entry_cell(self, item):
        if item.column() not in (CHECK_COLUMN, STATE_COLUMN):
            self.edit_selected()

    def _entry_checkboxes(self):
        return [item for index in range(self.entries.rowCount())
                if (item := self.entries.item(index, CHECK_COLUMN)) is not None]

    def _update_checked_entries(self):
        items = self._entry_checkboxes()
        count = sum(item.checkState() == Qt.CheckState.Checked for item in items)
        self.summary.setText(f"{len(items)} entries · {count} selected")
        self.bulk_edit_button.setEnabled(count > 0)

    def _entry_changed(self, item):
        if item.column() == CHECK_COLUMN:
            update_requirement_check(item, self.window.checked_entry_ids)
            self._update_checked_entries()
        elif item.column() == STATE_COLUMN:
            self._state_changed(item)

    def _state_changed(self, item):
        id_item = self.entries.item(item.row(), 0)
        identifier = id_item.data(Qt.ItemDataRole.UserRole) if id_item else None
        row = next((record for record in self.window.project.get(self.group, [])
                    if record["id"] == identifier), None)
        if row is None or item.text() == row["state"]:
            return
        try:
            updated = change_requirement_state(row, item.text())
            self._commit_entry(updated, row, refresh=False)
        except ValueError as error:
            with QSignalBlocker(self.entries):
                item.setText(row["state"])
            self.window.statusBar().showMessage(str(error))
            return
        with QSignalBlocker(self.entries):
            item.setToolTip(updated["state"])
            item.setData(Qt.ItemDataRole.UserRole, requirement_state_choices(updated))
        self.update_edit_button()
        if self.search.text().strip() or ("Obsolete" in (row["state"], updated["state"])):
            QTimer.singleShot(0, lambda: self.refresh(preferred_id=identifier))

    def _commit_entry(self, record, row, *, refresh=True):
        records = [record if entry is row else entry for entry in self.window.project.get(self.group, [])]
        if row is None:
            records.append(record)
        self._replace_entries(records)
        if refresh:
            self.refresh(preferred_id=record["id"])

    def _replace_entries(self, records):
        candidate = {**self.window.project, self.group: records}
        validate_project(candidate)
        self.window.project = candidate
        self.window._set_dirty()

    def delete_entries(self):
        identifiers = {item.data(Qt.ItemDataRole.UserRole) for item in self._entry_checkboxes()
                       if item.checkState() == Qt.CheckState.Checked}
        if not identifiers and self.selected_id is not None:
            identifiers.add(self.selected_id)
        if not identifiers:
            return
        rows = self.window.project.get(self.group, [])
        self.window.delete_requirement_entries(
            identifiers, {self.group: [row for row in rows if row["id"] not in identifiers]})

    def bulk_edit(self):
        checked = {item.data(Qt.ItemDataRole.UserRole) for item in self._entry_checkboxes()
                   if item.checkState() == Qt.CheckState.Checked}
        if not checked:
            return
        rows = self.window.project.get(self.group, [])
        selected = [row for row in rows if row["id"] in checked]
        current_states = {row["state"] for row in selected}
        states = ("In Work", READY_FOR_REVIEW, "Released", "Obsolete")
        choices = tuple(state for state in states if current_states != {state}
                        and all(state in requirement_state_choices(row) for row in selected))
        fields = [("state", "State", LEAVE_UNCHANGED, (LEAVE_UNCHANGED, *choices))]
        if current_states == {"In Work"}:
            fields.append(("project_variants", "Project variants (blank leaves unchanged)", "", "text"))

        def apply(values):
            desired_state = values["state"]
            variants = values.get("project_variants", "")
            updated = {}
            for row in selected:
                updated_row = row
                if variants and variants != row["project_variants"]:
                    updated_row = dict(row, project_variants=variants)
                if desired_state != LEAVE_UNCHANGED:
                    updated_row = change_requirement_state(updated_row, desired_state)
                if updated_row != row:
                    updated[row["id"]] = updated_row
            if updated:
                self._replace_entries([updated.get(row["id"], row) for row in rows])
                self.refresh()

        _edit(self, f"Bulk edit ({len(selected)} selected)", fields, apply)

    def review_selected(self):
        row = self._selected_record()
        if row is None or row["type"] != "Requirement":
            return
        dialog = RequirementReviewDialog(self, row)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._commit_entry(dialog.updated_requirement(), row)

    def edit_images(self):
        row = self._selected_record()
        if row is None:
            return
        dialog = RequirementImagesDialog(self, row)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.images != row.get("images", []):
            updated = dict(row)
            if dialog.images:
                updated["images"] = dialog.images
            else:
                updated.pop("images", None)
            self._commit_entry(updated, row)

    def edit(self, row=None):
        values = row or {"id": str(next_requirement_id(self.window.project, self.window.deleted_requirement_ids)),
                         "section": self.selected_topic() or (
                             "CAN interface" if self.group == "communication" else "UDS services"), "title": "",
                         "type": "Requirement", "project_variants": self.window.selected_project,
                         "state": "In Work", "contents": "", "acceptance": "", "source": "", "revision": "1"}
        fields = [("id", "ID", values["id"], "readonly"),
                  ("state", "State", values["state"], requirement_state_choices(values))]
        if values["type"] != "Requirement" or values["state"] != "Released":
            types = ("Requirement",) if values.get("formal_reviews") else TYPES[:2]
            fields += [(key, label, values[key], kind) for key, label, kind in (
                ("section", "Topic", "text"), ("title", "Title", "text"), ("type", "Type", types),
                ("project_variants", "Project variants", "text"), ("contents", "Contents", "multiline"),
                ("acceptance", "Acceptance criteria", "multiline"), ("source", "Sources (one per line)", "multiline"),
            )]

        def commit(edited):
            desired_state = edited["state"]
            previous_state = values["state"]
            if values["type"] != "Requirement" and edited.get("type") == "Requirement":
                previous_state = "In Work"
                if desired_state == "Released":
                    desired_state = "In Work"
            record = {**values, **edited, "state": previous_state}
            self._commit_entry(change_requirement_state(record, desired_state), row)

        _edit(self, "Edit entry" if row else "Add entry", fields, commit)
