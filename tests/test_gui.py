import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPoint, QSettings, Qt, QUrl
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QGroupBox, QInputDialog, QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QStyle, QStyleOptionButton, QStyleOptionViewItem, QTableWidget, QTextBrowser

from app.engineering import READY_FOR_REVIEW
from app.engineering_gui import TestStepsEditor
from app.gui import RequirementsWindow
from app.icons import ACCENT, TEST_RESULT_COLORS
from app.model import WORKING_PROJECT_PATH, blank_did, blank_requirement, load_project
from app.requirement_images import RequirementImagesDialog
from app.requirement_review_gui import RequirementReviewDialog
from project_fixture import diagnostic_workspace
from test_automation import validate_script


class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])
        cls.qt.setQuitOnLastWindowClosed(False)

    def setUp(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test_project.json"
            path.write_text(json.dumps(diagnostic_workspace()), encoding="utf-8")
            self.window = RequirementsWindow(path)
        self.window.path = None
        self.window.show()
        self.window.activateWindow()
        self.qt.processEvents()

    def tearDown(self):
        self.window.dirty = False
        self.window.close()
        self.window.deleteLater()
        self.qt.processEvents()

    def row_index(self, identifier):
        return next(index for index, row in enumerate(self.window.active_did["requirements"])
                    if row["id"] == identifier)

    def click_checkbox(self, table, row, column, modifiers=Qt.KeyboardModifier.NoModifier):
        item = table.item(row, column)
        table.scrollToItem(item)
        self.qt.processEvents()
        option = QStyleOptionViewItem()
        option.initFrom(table)
        option.rect = table.visualItemRect(item)
        option.features = QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
        indicator = table.style().subElementRect(QStyle.SubElement.SE_ItemViewItemCheckIndicator, option, table)
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, modifiers, pos=indicator.center())

    def edit_statement(self, text):
        table = self.window.table
        index = self.row_index("1")
        table.setCurrentCell(index, 2)
        table.editItem(table.item(index, 2))
        self.qt.processEvents()
        editor = QApplication.focusWidget()
        self.assertIsInstance(editor, QLineEdit)
        editor.setText(text)
        return editor

    def test_seed_tables_and_search_with_no_results(self):
        self.assertEqual([self.window.workspaces.tabText(i) for i in range(self.window.workspaces.count())],
                         ["Requirements", "Tests"])
        self.assertEqual(self.window.table.rowCount(), 14)
        for identifier, expected in (("2", "0x22"), ("3", "Positive response SID")):
            preview = self.window.table.cellWidget(self.row_index(identifier), 2)
            self.assertIsInstance(preview, QLabel)
            self.assertIn("<table", preview.text())
            self.assertIn(expected, preview.text())
        self.window.search.setText("does not exist")
        self.assertFalse(self.window.requirements_panel.isEnabled())
        self.window.search.setText("Software version")
        self.assertTrue(self.window.requirements_panel.isEnabled())

    def test_diagnostic_catalog_search_selects_exact_requirement_in_project(self):
        project = diagnostic_workspace()
        vin = blank_did("DCM120", "F190", "Vehicle identification number")
        vin["requirements"].append(dict(blank_requirement(57), project_variants="SCM110"))
        project["dids"][0]["requirements"].append(blank_requirement(570))
        project["dids"].append(vin)
        window = self.window
        window.replace_project(project, None)

        window.search.setText("57")
        self.assertEqual(window.catalog.count(), 0)
        window.project_selector.setCurrentText("SCM110")
        window.search.setText(" 057 ")
        self.assertEqual(window.catalog.count(), 1)
        self.assertEqual(window.active_did["did"], "F190")
        self.assertEqual(window.table.currentItem().text(), "57")

        window.search.setText("570")
        self.assertEqual(window.catalog.count(), 1)
        self.assertEqual(window.active_did["did"], "F151")
        self.assertEqual(window.table.currentItem().text(), "570")
        window.search.setText("0xF151")
        self.assertEqual(window.catalog.count(), 1)
        self.assertEqual(window.active_did["did"], "F151")

    def test_refresh_project_loads_disk_changes_and_keeps_requirement_in_view(self):
        project = diagnostic_workspace()
        window = self.window
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.json"
            path.write_text(json.dumps(project), encoding="utf-8")
            window.replace_project(load_project(path), path)
            window.project_selector.setCurrentText("SCM110")
            window.search.setText("Software version")
            window.table.setCurrentCell(self.row_index("1"), 0)
            entry = next(row for row in project["dids"][0]["requirements"] if row["id"] == "1")
            entry["contents"] = "Updated on disk."
            project["dids"].insert(0, blank_did("SCM110", "F190", "Vehicle identification number"))
            path.write_text(json.dumps(project), encoding="utf-8")

            QTest.mouseClick(window.refresh_button, Qt.MouseButton.LeftButton)

            self.assertEqual(window.selected_project, "SCM110")
            self.assertEqual(window.active_did["did"], "F151")
            self.assertEqual(window.search.text(), "Software version")
            self.assertEqual(window.table.currentItem().text(), "1")
            self.assertEqual(window.table.item(self.row_index("1"), 2).text(), "Updated on disk.")
            self.assertEqual(window.baseline, project)
            self.assertFalse(window.dirty)

    def test_refresh_project_protects_unsaved_edits_and_handles_invalid_json(self):
        project = diagnostic_workspace()
        window = self.window
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.json"
            path.write_text(json.dumps(project), encoding="utf-8")
            window.replace_project(load_project(path), path)
            row = self.row_index("1")
            window.table.item(row, 2).setText("Unsaved edit.")
            self.assertTrue(window.dirty)

            with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Cancel):
                window.refresh_button.click()
            self.assertEqual(window.active_did["requirements"][row]["contents"], "Unsaved edit.")

            path.write_text("{", encoding="utf-8")
            with patch.object(QMessageBox, "warning", return_value=QMessageBox.StandardButton.Discard):
                with patch.object(window, "show_error") as show_error:
                    window.refresh_button.click()
                show_error.assert_called_once()
                self.assertEqual(window.active_did["requirements"][row]["contents"], "Unsaved edit.")
                self.assertTrue(window.dirty)

                project["dids"][0]["requirements"][row]["contents"] = "External edit."
                path.write_text(json.dumps(project), encoding="utf-8")
                window.refresh_button.click()
            self.assertEqual(window.active_did["requirements"][row]["contents"], "External edit.")
            self.assertEqual(load_project(path), project)
            self.assertFalse(window.dirty)
            window.replace_project(project, None)
            self.assertFalse(window.refresh_button.isEnabled())

    def test_communication_component_filters_and_edits_the_selected_project(self):
        window = self.window
        window.replace_project(load_project(WORKING_PROJECT_PATH), None)
        window.component_selector.setCurrentText("Communication")
        view = window.communication
        self.assertIs(window.requirements_views.currentWidget(), view)
        topic = "ESP-NOW acknowledgements and retries"
        self.assertFalse(view.topics.findItems(topic, Qt.MatchFlag.MatchExactly))
        window.project_selector.setCurrentText("RXU01")
        view.topics.setCurrentItem(view.topics.findItems(topic, Qt.MatchFlag.MatchExactly)[0])
        view.search.setText("ACK correlation")
        self.assertEqual(view.entries.rowCount(), 2)
        self.assertEqual(view.entries.item(0, 0).text(), topic)
        self.assertEqual([view.entries.horizontalHeaderItem(i).text() for i in range(view.entries.columnCount())],
                         [window.table.horizontalHeaderItem(i).text() for i in range(view.entries.columnCount())])
        self.assertIn("ACK Requested", view.entries.item(view.entries.currentRow(), 2).text())
        self.assertTrue(view.entries.item(view.entries.currentRow(), 3).text())
        self.assertFalse(any(browser.accessibleName() == "Communication entry details"
                             for browser in view.findChildren(QTextBrowser)))

        def edit(_owner, _title, fields, on_save):
            values = {key: value for key, _label, value, _kind in fields}
            values["contents"] += " Review note."
            on_save(values)

        with patch("app.communication_gui._edit", side_effect=edit):
            view.edit_selected()
        self.assertTrue(window.dirty)
        self.assertIn("Review note", view.entries.item(view.entries.currentRow(), 2).text())
        window.component_selector.setCurrentText("Diagnostic")
        self.assertEqual(window.catalog.count(), 3)

    def test_requirements_can_attach_and_resize_images(self):
        project = diagnostic_workspace()
        project["dids"][0]["requirements"] = [blank_requirement(1, "Observe the DID reply.")]
        project["test_cases"].clear()
        topic_entry = dict(id="30", section="DiagnosticSessionControl (0x10)", title="Session example",
                           type="Requirement", project_variants="DCM120", state="In Work", revision="1",
                           contents="Observe the session reply.", acceptance="Compare the reply.", source="")
        project.update(diagnostic_services=[topic_entry],
                       communication=[dict(topic_entry, id="31", section="CAN interface")])
        window = self.window
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.json"
            source = Path(directory) / "sample.png"
            original = QImage(3200, 800, QImage.Format.Format_RGB32)
            original.fill(Qt.GlobalColor.red)
            self.assertTrue(original.save(str(source)))
            window.replace_project(project, path)

            def attach(dialog):
                self.assertIsInstance(dialog, RequirementImagesDialog)
                with patch.object(QFileDialog, "getOpenFileNames", return_value=([str(source)], "")):
                    dialog._add_images()
                self.assertEqual(dialog.images_list.count(), 1)
                self.assertEqual(dialog.preview.pixmap().size().width(), 480)
                dialog.accept()
                return dialog.result()

            did_row = self.row_index("1")
            window.table.setCurrentCell(did_row, 0)
            with patch.object(QDialog, "exec", new=attach):
                window.entry_images_button.click()
                window.diagnostic_services.refresh(preferred_id="30")
                window.diagnostic_services.images_button.click()
                window.communication.refresh(preferred_id="31")
                window.communication.images_button.click()
            for table, index in ((window.table, did_row),
                                 (window.diagnostic_services.entries, window.diagnostic_services.entries.currentRow()),
                                 (window.communication.entries, window.communication.entries.currentRow())):
                preview = table.cellWidget(index, 2)
                self.assertIsNotNone(preview)
                self.assertIn("data:image/png;base64,", preview.text())
                old_width = table.columnWidth(2)
                self.assertGreater(old_width, 200)
                table.setColumnWidth(2, 200)
                self.qt.processEvents()
                self.assertTrue('width="184" height="46"' in preview.text())
                self.assertGreaterEqual(table.rowHeight(index), 69)
            did_preview = window.table.cellWidget(did_row, 2).grab().toImage()
            self.assertTrue(any(did_preview.pixelColor(20, y) == QColor(Qt.GlobalColor.red)
                                for y in range(did_preview.height())))
            self.assertTrue(window.save())
            loaded = load_project(path)
            self.assertEqual(loaded["dids"][0]["requirements"][did_row]["images"],
                             loaded["diagnostic_services"][0]["images"])
            self.assertEqual(loaded["communication"][0]["images"][0]["name"], source.name)

    def test_requirements_use_the_same_inline_state_and_review_flow(self):
        window = self.window
        project = copy.deepcopy(window.project)
        project["communication"] = [
            {"id": "30", "section": "CAN", "title": "Synthetic timing", "type": "Requirement",
             "project_variants": "DCM120", "state": "In Work", "contents": "Report the timing.",
             "acceptance": "Capture timestamp.", "source": "Fixture", "revision": "1"}
        ]
        project["diagnostic_services"] = [dict(project["communication"][0], id="31",
                                               section="DiagnosticSessionControl (0x10)")]
        window.replace_project(project, None)

        def finish(dialog, button):
            dialog.findChild(QDialogButtonBox).button(button).click()
            return dialog.result()

        def formal_review(owner_decision, add_comment=False, save=True):
            def edit(dialog):
                if dialog.windowTitle() == "Add review comment":
                    dialog.findChild(QPlainTextEdit).setPlainText("Check the measured value.")
                    return finish(dialog, QDialogButtonBox.StandardButton.Ok)
                self.assertIsInstance(dialog, RequirementReviewDialog)
                for role, editor in dialog.editors.items():
                    editor.setCurrentText(owner_decision if role == "owner" else "Reviewed")
                    editor.activated.emit(editor.currentIndex())
                if add_comment:
                    dialog.add_comment.click()
                button = QDialogButtonBox.StandardButton.Save if save else QDialogButtonBox.StandardButton.Cancel
                return finish(dialog, button)
            return edit

        def inline_state(table, index, state):
            item = table.item(index, 6)
            table.scrollToItem(item)
            self.qt.processEvents()
            QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=table.visualItemRect(item).center())
            self.qt.processEvents()
            combo = next(editor for editor in table.viewport().findChildren(QComboBox) if editor.isVisible())
            self.assertTrue(combo.view().isVisible())
            self.assertEqual(combo.findText("Released") >= 0, state in ("In Work", "Released"))
            option = combo.view().model().index(combo.findText(state), 0)
            combo.view().scrollTo(option)
            QTest.mouseClick(combo.view().viewport(), Qt.MouseButton.LeftButton,
                             pos=combo.view().visualRect(option).center())
            self.qt.processEvents()

        window.table.setCurrentCell(self.row_index("10"), 2)
        self.assertFalse(window.review_entry_button.isEnabled())
        for component, workspace, review_button in (
                ("Diagnostic", None, window.review_entry_button),
                ("Diagnostic", window.diagnostic_services, window.diagnostic_services.review_button),
                ("Communication", window.communication, window.communication.review_button)):
            with self.subTest(view=workspace.group if workspace else "DIDs"):
                window.component_selector.setCurrentText(component)
                if workspace is window.diagnostic_services:
                    window.diagnostic_requirements.setCurrentWidget(workspace)

                def change_state(state):
                    if workspace is None:
                        inline_state(window.table, self.row_index("1"), state)
                    else:
                        inline_state(workspace.entries, workspace.entries.currentRow(), state)

                def row():
                    if workspace is None:
                        return window.active_did["requirements"][self.row_index("1")]
                    return workspace._selected_record()

                change_state(READY_FOR_REVIEW)
                self.assertTrue(review_button.isEnabled())
                revision = row()["revision"]
                with patch.object(QDialog, "exec", new=formal_review("Rejected", True, False)):
                    review_button.click()
                self.assertEqual(row()["formal_reviews"][0]["comments"], [])
                with patch.object(QDialog, "exec", new=formal_review("Rejected", True)):
                    review_button.click()
                self.assertEqual(row()["state"], READY_FOR_REVIEW)
                self.assertEqual(row()["formal_reviews"][0]["comments"], ["Check the measured value."])
                with patch.object(QDialog, "exec", new=formal_review("Reviewed")):
                    review_button.click()
                self.assertEqual(row()["state"], READY_FOR_REVIEW)
                change_state("Released")
                self.assertEqual(row()["state"], "Released")
                self.assertEqual(row()["revision"], revision)
                if workspace is None:
                    flags = window.table.item(self.row_index("1"), 2).flags()
                    self.assertFalse(flags & Qt.ItemFlag.ItemIsEditable)
                    self.assertTrue(window.fields["data_length"].isReadOnly())
                change_state("In Work")
                change_state(READY_FOR_REVIEW)
                self.assertEqual(row()["formal_reviews"][0]["comments"], ["Check the measured value."])
                self.assertEqual(row()["formal_reviews"][1]["decisions"], {})

                def delete_previous_comment(dialog):
                    dialog.round_selector.setCurrentIndex(1)
                    self.assertFalse(dialog.editors["owner"].isEnabled())
                    self.assertEqual(dialog.editors["owner"].currentText(), "Reviewed")
                    next(button for button in dialog.findChildren(QPushButton) if button.text() == "Delete").click()
                    return finish(dialog, QDialogButtonBox.StandardButton.Save)

                with patch.object(QDialog, "exec", new=delete_previous_comment):
                    review_button.click()
                self.assertEqual(row()["formal_reviews"][0]["comments"], [])
                self.assertEqual(row()["formal_reviews"][0]["decisions"]["owner"], "Reviewed")

        with tempfile.TemporaryDirectory() as directory:
            window.path = Path(directory) / "project.json"
            self.assertTrue(window.save())
            reloaded = load_project(window.path)
            for requirement in (reloaded["dids"][0]["requirements"][self.row_index("1")],
                                reloaded["diagnostic_services"][0], reloaded["communication"][0]):
                self.assertEqual(requirement["state"], READY_FOR_REVIEW)
                self.assertEqual(len(requirement["formal_reviews"]), 2)

    def test_database_edits_the_selected_did_and_syncs_requirements(self):
        window = self.window
        database = window.engineering
        project = copy.deepcopy(window.project)
        project["dids"].append(blank_did("DCM120", "F186", "Diagnostic session"))
        window.replace_project(project, None)
        self.assertTrue(window.project_controls.isVisible())
        window.database_button.click()
        self.assertIs(window.main_views.currentWidget(), database.database)
        self.assertTrue(window.project_controls.isHidden())
        toolbar = database.database.layout().itemAt(0).layout()
        self.assertIs(toolbar.itemAt(0).widget(), database.database_search)
        self.assertEqual([toolbar.itemAt(i).widget().text() for i in range(1, 6)],
                         ["Add DID", "Remove DID", "Add definition", "Edit definition", "Publish catalog"])
        self.assertTrue(database.database.isAncestorOf(window.fields["name"]))
        self.assertFalse(window.requirements_panel.isAncestorOf(window.fields["name"]))
        self.assertEqual(window.fields["did"].text(), "F151")
        self.assertEqual(database.catalog_table.currentRow(), 0)

        database.database_search.setText("F186")
        self.assertEqual(window.active_did["did"], "F186")
        self.assertEqual(database.catalog_table.currentRow(), -1)
        field = window.fields["name"]
        field.setFocus()
        field.selectAll()
        QTest.keyClicks(field, "Active session")
        QTest.keyClick(field, Qt.Key.Key_Tab)
        self.assertEqual(window.project["dids"][1]["name"], "Active session")
        self.assertEqual(window.fields["name"].text(), "Active session")
        self.assertIn("Active session", window.catalog.currentItem().text())

        database.database_search.clear()
        database.catalog_table.cellClicked.emit(0, 3)
        self.assertEqual(window.active_did["did"], "F151")
        self.assertEqual(window.fields["name"].text(), "Software version")
        window.database_button.click()
        self.assertTrue(window.project_controls.isVisible())

    def test_test_actions_start_collapsed_and_toggle_from_right_edge(self):
        window = self.window
        workspace = window.engineering
        window.workspaces.setCurrentWidget(workspace.tests)
        self.assertTrue(workspace.test_actions.isHidden())
        workspace.test_actions_toggle.click()
        self.assertTrue(workspace.test_actions.isVisible())
        workspace.test_actions_toggle.click()
        self.assertTrue(workspace.test_actions.isHidden())

    def test_project_switch_scopes_shared_requirements_and_keeps_edits(self):
        selector = self.window.project_selector
        self.assertEqual([selector.itemText(i) for i in range(selector.count())],
                         ["DCM120", "SCM110", "LMCU", "RXU01", "TXU01"])
        table = self.window.table
        tests = self.window.engineering.case_table
        database = self.window.engineering.catalog_table
        self.assertFalse(table.alternatingRowColors())

        def visible_rows(widget):
            return [row for row in range(widget.rowCount()) if not widget.isRowHidden(row)]

        self.assertEqual(len(visible_rows(table)), 14)
        self.assertEqual(len(visible_rows(tests)), 4)
        self.assertEqual(len(visible_rows(database)), 1)
        self.window.search.setText("Software version")
        selector.setCurrentText("SCM110")
        self.assertFalse(self.window.dirty)
        self.assertEqual(self.window.catalog.count(), 1)
        self.assertEqual([table.item(i, 0).text() for i in visible_rows(table)],
                         ["10", "1", "2", "3", "11", "4", "5", "12", "6", "13", "7", "14", "8", "9"])
        self.assertIn("9 requirements", self.window.summary.text())
        self.assertEqual(visible_rows(tests), [])
        self.assertEqual(visible_rows(database), [])
        self.assertIsNone(table.cellWidget(self.row_index("1"), 4))

        table.item(self.row_index("7"), 3).setText("Shared edit from the SCM110 view.")
        self.window.add_row()
        added = self.window.active_did["requirements"][-1]
        self.assertEqual(added["project_variants"], "SCM110")
        for project in ("LMCU", "RXU01", "TXU01"):
            selector.setCurrentText(project)
            self.assertEqual(self.window.catalog.count(), 0)
            self.assertFalse(self.window.requirements_panel.isEnabled())

        selector.setCurrentText("DCM120")
        self.assertIn("Shared edit", table.item(self.row_index("7"), 3).text())
        self.assertNotIn(table.rowCount() - 1, visible_rows(table))
        self.assertEqual(len(visible_rows(table)), 14)
        self.assertTrue(self.window.dirty)

    def test_shared_cases_use_one_row_identity_and_scope_run_evidence(self):
        from PySide6.QtCore import QUrl
        from app.engineering import case_snapshot
        from app.model import WORKING_PROJECT_PATH
        window = RequirementsWindow(WORKING_PROJECT_PATH)
        try:
            window.replace_project(window.project, None)
            workspace = window.engineering
            table = workspace.case_table
            case = window.project["test_cases"][0]
            snapshot = case_snapshot(case)
            snapshot["project_variants"] = ["DCM120"]
            case["runs"].extend([
                {"verdict": "Pass", "build": "legacy DCM build", "specification": snapshot},
                {"verdict": "Fail", "build": "SCM build", "project": "SCM110", "specification": snapshot},
            ])
            for project, verdict in (("DCM120", "Passed"), ("SCM110", "Failed"), ("LMCU", "Not executed"),
                                     ("RXU01", "Not executed"), ("TXU01", "Not executed")):
                with self.subTest(project=project):
                    window.project_selector.setCurrentText(project)
                    workspace.refresh()
                    self.assertEqual(table.rowCount(), len(window.project["test_cases"]))
                    visible = [row for row in range(table.rowCount()) if not table.isRowHidden(row)]
                    visible_ids = [table.item(row, 0).text() for row in visible]
                    expected_ids = [case["id"].removeprefix("TC-") for case in window.project["test_cases"]
                                    if case["title"].startswith("SWRT_SENS_DIAG_")
                                    and window.selected_project in case["project_variants"]]
                    self.assertCountEqual(visible_ids, expected_ids)
                    if expected_ids:
                        self.assertIn("018", visible_ids)
                        self.assertEqual(table.item(visible[0], 0).text(), "001")
                        self.assertEqual(table.item(visible[0], 6).toolTip(), verdict)
            window.project_selector.setCurrentText("RXU01")
            communication = window.communication
            communication.search.setText("Diagnostic addressing and transport")
            links = communication.entries.cellWidget(communication.entries.currentRow(), 4)
            self.assertIn("015: SWRT_SENS_COMM_IsoTpRecovery_PositiveResponse", links.toPlainText())
            links.anchorClicked.emit(QUrl("speclink-test:/TC-015"))
            self.assertEqual(workspace.selected_case()["id"], "TC-015")
            self.assertEqual(window.component_selector.currentText(), "Communication")
            self.assertEqual([workspace.case_requirements.item(row, 0).text() for row in range(2)],
                             ["92", "96"])
        finally:
            window.close()

    def test_requirement_links_and_case_icons_show_result_for_selected_ecu(self):
        from app.engineering import case_snapshot

        window = self.window
        window.replace_project(load_project(WORKING_PROJECT_PATH), None)
        workspace = window.engineering
        case = next(case for case in window.project["test_cases"] if case["id"] == "TC-015")
        for requirement_table in (window.table, window.communication.entries):
            headings = [requirement_table.horizontalHeaderItem(i).text()
                        for i in range(requirement_table.columnCount())]
            self.assertNotIn("Last result", headings)
        heading = self.row_index("10")
        for column in range(window.table.columnCount() - 1):
            self.assertEqual(window.table.item(heading, column).background().color().name(), "#3b4c54")
        window.component_selector.setCurrentText("Communication")
        workspace.open_cases(["TC-015"])

        def result_icon():
            return workspace.case_table.item(workspace.case_table.currentRow(), 6)

        def requirement_link(requirement_id):
            table = window.communication.entries
            row = next(row for row in range(table.rowCount()) if table.item(row, 0).text() == requirement_id)
            return table.cellWidget(row, 4).toHtml()

        case["runs"].append({"project": "RXU01", "verdict": "Pass", "build": "RXU report",
                             "timestamp": "2026-12-05", "actual": "Passed", "evidence": "RXU evidence",
                             "catalog": "None", "specification": case_snapshot(case)})
        workspace.refresh()
        window.communication.refresh()
        self.assertIn(f"color:{TEST_RESULT_COLORS[None].lower()}", requirement_link("92"))
        self.assertEqual(result_icon().text(), "")
        self.assertFalse(result_icon().icon().isNull())
        self.assertEqual(result_icon().toolTip(), "Not executed")
        self.assertEqual(workspace.case_table.columnWidth(6), 36)

        def record(dialog):
            dialog.findChild(QLineEdit).setText("DCM report")
            dialog.findChild(QComboBox).setCurrentText("Inconclusive")
            for box, value in zip(dialog.findChildren(QPlainTextEdit), ("Capture incomplete", "DCM evidence")):
                box.setPlainText(value)
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
            return dialog.result()

        with patch.object(QDialog, "exec", record):
            workspace.record_run()
        for requirement_id in ("92", "96"):
            self.assertIn(f"color:{TEST_RESULT_COLORS['Inconclusive'].lower()}", requirement_link(requirement_id))
        self.assertEqual(result_icon().toolTip(), "Inconclusive")

        window.project_selector.setCurrentText("RXU01")
        self.assertIn(f"color:{TEST_RESULT_COLORS['Pass'].lower()}", requirement_link("92"))
        self.assertEqual(result_icon().toolTip(), "Passed")

    def test_completed_simlink_run_updates_open_project_without_editing_it(self):
        from app.engineering import build_executable_test_script
        from app.model import save_project
        from test_automation.results import save_result

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "project.json"
        project = diagnostic_workspace()
        case = project["test_cases"][0]
        case["state"] = "Approved"
        case["project_variants"].append("SCM110")
        case["automation_steps"] = [{"action": "operator", "title": "Confirm virtual fixture"}]
        path.write_text(json.dumps(project), encoding="utf-8")
        original = path.read_bytes()

        window = self.window
        window.replace_project(load_project(path), path)
        workspace = window.engineering
        workspace.open_cases([case["id"]])
        table = workspace.case_table
        self.assertEqual(table.item(0, 6).toolTip(), "Not executed")
        started = "2026-12-06T09:00:00+00:00"
        finished = "2026-12-06T09:00:01+00:00"
        evidence = {
            "format": "simlink-test-evidence", "schema_version": 1,
            "script": build_executable_test_script(window.project, workspace.selected_case(), "DCM120"),
            "environment": "Virtual GUI fixture", "parameters": {}, "verdict": "Passed",
            "detail": "All test steps passed.", "started_at": started, "finished_at": finished,
            "connection": {"interface": "virtual", "channel": "fixture", "bitrate": 500000},
            "steps": [{"number": 1, "title": "Confirm virtual fixture", "action": "operator",
                       "status": "Passed", "started_at": started, "finished_at": finished,
                       "request": None, "expected": None, "actual": None,
                       "detail": "Operator confirmed completion."}],
        }
        save_result(path, evidence)
        for _ in range(100):
            if table.item(0, 6).toolTip() == "Passed":
                break
            QTest.qWait(20)
        self.assertEqual(table.item(0, 6).toolTip(), "Passed")
        self.assertIn("Virtual GUI fixture", workspace.case_history.text())
        requirement_link = window.table.cellWidget(self.row_index("1"), 4)
        self.assertIn(f"color:{TEST_RESULT_COLORS['Pass'].lower()}", requirement_link.toHtml())
        self.assertFalse(window.dirty)
        self.assertEqual(path.read_bytes(), original)

        window.project_selector.setCurrentText("SCM110")
        self.assertEqual(table.item(0, 6).toolTip(), "Not executed")
        window.project_selector.setCurrentText("DCM120")
        self.assertEqual(table.item(0, 6).toolTip(), "Passed")

        workspace.show_case_list()
        table.item(0, 0).setCheckState(Qt.CheckState.Checked)

        def move_to_in_work(dialog):
            state = next(editor for editor in dialog.findChildren(QComboBox) if editor.findText("In Work") >= 0)
            state.setCurrentText("In Work")
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
            return dialog.result()

        with patch.object(QDialog, "exec", move_to_in_work):
            workspace.bulk_edit_button.click()
        self.assertEqual(table.item(0, 2).text(), "In Work")
        self.assertEqual(table.item(0, 6).toolTip(), "Passed on case r1 (current r2)")
        self.assertEqual(table.item(0, 7).text(), "Virtual GUI fixture")
        self.assertEqual(path.read_bytes(), original)
        workspace.open_cases([case["id"]])
        self.assertIn("Case r1", workspace.case_history.text())
        self.assertTrue(window.save())
        window.replace_project(load_project(path), path)
        self.assertEqual(table.item(0, 6).toolTip(), "Passed on case r1 (current r2)")

        revised = copy.deepcopy(window.project)
        revised_case = revised["test_cases"][0]
        revised_case["revision"] = 3
        revised_case["expected"] = "Check the revised acceptance criterion."
        save_project(path, revised, window.project)
        window.replace_project(load_project(path), path)
        workspace.open_cases([case["id"]])
        self.assertEqual(table.item(0, 6).toolTip(), "Passed on case r1 (current r3)")
        self.assertIn("Case r1", workspace.case_history.text())
        self.assertIn("Virtual GUI fixture", workspace.case_history.text())
        requirement_link = window.table.cellWidget(self.row_index("1"), 4)
        self.assertIn(f"color:{TEST_RESULT_COLORS[None].lower()}", requirement_link.toHtml())

    def test_switching_component_keeps_tests_open_and_filters_by_case_component(self):
        window = self.window
        window.replace_project(load_project(WORKING_PROJECT_PATH), None)
        workspace = window.engineering
        table = workspace.case_table
        window.project_selector.setCurrentText("DCM120")
        window.workspaces.setCurrentWidget(workspace.tests)

        def visible_ids():
            return {table.item(row, 0).text() for row in range(table.rowCount()) if not table.isRowHidden(row)}

        self.assertIn("018", visible_ids())
        self.assertNotIn("015", visible_ids())
        workspace.show_case_details()
        window.component_selector.setCurrentText("Communication")
        self.assertIs(window.workspaces.currentWidget(), workspace.tests)
        self.assertIs(workspace.test_pages.currentWidget(), table)
        self.assertEqual(visible_ids(), {"015", "019", "021", "022", "023", "027", "038"})
        window.project_selector.setCurrentText("SCM110")
        self.assertEqual(visible_ids(), {"028", "029"})
        window.project_selector.setCurrentText("LMCU")
        self.assertEqual(visible_ids(), {"028", "030"})
        window.project_selector.setCurrentText("SCM110")
        window.component_selector.setCurrentText("Diagnostic")
        self.assertIs(window.workspaces.currentWidget(), workspace.tests)
        self.assertIn("018", visible_ids())
        self.assertNotIn("015", visible_ids())

    def test_communication_requirements_link_back_to_iso_tp_case(self):
        from PySide6.QtCore import QUrl

        window = self.window
        window.replace_project(load_project(WORKING_PROJECT_PATH), None)
        workspace = window.engineering
        view = window.communication
        link = "speclink-test:/TC-015"
        column = next(column for column in range(view.entries.columnCount())
                      if view.entries.horizontalHeaderItem(column).text() == "Linked test")

        for project in ("DCM120", "RXU01"):
            window.project_selector.setCurrentText(project)
            window.component_selector.setCurrentText("Communication")
            for requirement_id in ("92", "96"):
                with self.subTest(project=project, requirement=requirement_id):
                    window.workspaces.setCurrentWidget(window.requirements_workspace)
                    view.refresh(preferred_id=requirement_id)
                    self.assertEqual(view.selected_id, requirement_id)
                    cell = view.entries.cellWidget(view.entries.currentRow(), column)
                    self.assertIsInstance(cell, QTextBrowser)
                    self.assertIn(f'href="{link}"', cell.toHtml())
                    self.assertIn("015: SWRT_SENS_COMM_IsoTpRecovery_PositiveResponse", cell.toPlainText())
                    cell.anchorClicked.emit(QUrl(link))
                    self.assertEqual(workspace.selected_case()["id"], "TC-015")
                    self.assertIs(workspace.test_pages.currentWidget(), workspace.case_page)

                    def check_preview(dialog):
                        self.assertTrue(dialog.windowTitle().startswith(f"Requirement {requirement_id} "))
                        preview = dialog.findChild(QTextBrowser)
                        self.assertIn(f'href="{link}"', preview.toHtml())
                        preview.anchorClicked.emit(QUrl(link))
                        return dialog.result()

                    with patch.object(QDialog, "exec", check_preview):
                        row = 0 if requirement_id == "92" else 1
                        workspace.case_requirements.cellClicked.emit(row, 0)
                    self.assertEqual(workspace.selected_case()["id"], "TC-015")

    def test_diagnostic_service_topics_follow_filters_and_preserve_selection(self):
        window = RequirementsWindow(WORKING_PROJECT_PATH)
        self.addCleanup(window.deleteLater)
        self.addCleanup(window.close)
        window.component_selector.setCurrentText("Diagnostic")
        view = window.diagnostic_services
        window.diagnostic_requirements.setCurrentWidget(view)
        self.assertEqual(window.diagnostic_tabs.tabText(window.diagnostic_tabs.currentIndex()), "SIDS")
        self.assertFalse(window.communication.topics.findItems("TesterPresent (0x3E)", Qt.MatchFlag.MatchExactly))
        services = ["DiagnosticSessionControl (0x10)", "ECU Hard Reset (0x11)", "ReadDataByIdentifier (0x22)",
                    "WriteDataByIdentifier (0x2E)", "TesterPresent (0x3E)"]
        self.assertEqual([view.topics.item(i).text() for i in range(view.topics.count())], ["All topics", *services])
        table = view.entries
        headings = [(i, table.item(i, 0).text()) for i in range(table.rowCount()) if table.columnSpan(i, 0) > 1]
        self.assertEqual([heading for _, heading in headings],
                         [services[0], "Negative responses", services[1], services[2], "Negative responses",
                          services[3], "Negative responses", services[4], "Negative responses"])
        self.assertEqual(table.item(headings[0][0] + 1, 0).text(), "154")
        self.assertEqual(table.item(headings[-1][0] + 1, 0).text(), "122")
        view.refresh(preferred_id="122")
        row = table.currentRow()
        self.assertEqual(view.selected_id, "122")
        self.assertEqual(table.item(row - 1, 0).text(), "Negative responses")
        self.assertEqual(table.columnSpan(row - 1, 0), table.columnCount() - 1)
        self.assertEqual(table.item(row - 1, 0).flags(), Qt.ItemFlag.ItemIsEnabled)

        view.topics.setCurrentItem(view.topics.findItems("TesterPresent (0x3E)", Qt.MatchFlag.MatchExactly)[0])
        self.assertEqual(view.heading.text(), "TesterPresent (0x3E)")
        self.assertEqual([table.item(i, 0).text() for i in range(1, table.rowCount())
                          if table.columnSpan(i, 0) == 1], ["119", "120", "121", "124", "122", "123"])
        self.assertEqual(view.selected_id, "122")
        view.search.setText("unsupported subfunction")
        self.assertEqual(table.rowCount(), 3)
        self.assertEqual(table.item(0, 0).text(), "TesterPresent (0x3E)")
        self.assertEqual(view.selected_id, "123")
        self.assertIn("018:", table.cellWidget(table.currentRow(), 4).toPlainText())
        view.search.setText("no such entry")
        self.assertEqual(table.rowCount(), 0)
        self.assertIsNone(view.selected_id)
        self.assertFalse(view.edit_button.isEnabled())
        view.search.setText("0154")
        self.assertEqual(view.selected_id, "154")
        self.assertEqual(view.heading.text(), "DiagnosticSessionControl (0x10)")
        self.assertIn("039:", table.cellWidget(table.currentRow(), 4).toPlainText())

    def test_long_case_links_wrap_inside_both_requirements_tables(self):
        window = self.window
        tables = (window.table, window.communication.entries)
        link_column = 4
        original_widths = [table.columnWidth(link_column) for table in tables]
        window.replace_project(load_project(WORKING_PROJECT_PATH), None)
        for component, table in zip(("Diagnostic", "Communication"), tables):
            with self.subTest(component=component):
                window.component_selector.setCurrentText(component)
                self.qt.processEvents()
                cell_row = next(row for row in range(table.rowCount())
                                if not table.isRowHidden(row) and table.cellWidget(row, link_column) is not None)
                cell = table.cellWidget(cell_row, link_column)
                self.assertRegex(cell.toPlainText(), r"^[0-9]{3}: SWRT_SENS_")
                cell_height = cell.document().size().height()
                self.assertGreater(cell.document().firstBlock().layout().lineCount(), 1)
                self.assertGreaterEqual(table.rowHeight(cell_row), cell_height)
        self.assertEqual([table.columnWidth(link_column) for table in tables], original_widths)

    def test_requirements_expand_inline_when_columns_narrow(self):
        window = self.window
        project = load_project(WORKING_PROJECT_PATH)
        statement = "Start of the requirement.\n" + "unbroken_protocol_identifier_" * 16 + "\nEnd."
        communication = next(row for row in project["communication"] if row["id"] == "92")
        communication["contents"] = statement
        window.replace_project(project, None)

        diagnostic = window.table
        index = next(row for row in range(diagnostic.rowCount())
                     if diagnostic.item(row, 2) is not None
                     and diagnostic.item(row, 1).text() == "Requirement"
                     and diagnostic.cellWidget(row, 2) is None)
        diagnostic.item(index, 6).setText("In Work")
        self.qt.processEvents()
        diagnostic.item(index, 2).setText(statement)
        view = window.communication
        window.component_selector.setCurrentText("Communication")
        view.refresh(preferred_id="92")
        case_workspace = window.engineering
        case_workspace.open_cases(["TC-015"])
        linked = case_workspace.case_requirements
        self.qt.processEvents()
        self.assertEqual(linked.item(0, 1).text(), statement)

        for table, row, column in (
                (diagnostic, index, 2), (view.entries, view.entries.currentRow(), 2), (linked, 0, 1)):
            with self.subTest(table=table):
                header = table.horizontalHeader()
                header.setSectionResizeMode(column, header.ResizeMode.Interactive)
                table.setColumnWidth(column, 600)
                wide_height = table.rowHeight(row)
                table.setColumnWidth(column, 100)
                self.assertEqual(table.textElideMode(), Qt.TextElideMode.ElideNone)
                self.assertTrue(table.item(row, column).text().endswith(statement))
                self.assertGreater(table.rowHeight(row), wide_height + 4 * table.fontMetrics().height())
                self.assertGreaterEqual(table.rowHeight(row), table.sizeHintForRow(row))

        window.workspaces.setCurrentWidget(window.requirements_workspace)
        window.component_selector.setCurrentText("Diagnostic")
        self.qt.processEvents()
        for row in range(diagnostic.rowCount()):
            preview = diagnostic.cellWidget(row, 2)
            if preview is not None:
                self.assertGreaterEqual(preview.width(), preview.minimumSizeHint().width())

    def test_explicit_variants_reuse_one_saved_requirement(self):
        window = self.window
        window.table.item(self.row_index("4"), 5).setText("DCM120, TXU01")
        self.qt.processEvents()

        window.project_selector.setCurrentText("TXU01")
        self.assertEqual(window.catalog.count(), 1)
        visible_ids = [
            window.table.item(index, 0).text() for index in range(window.table.rowCount())
            if not window.table.isRowHidden(index)
        ]
        self.assertEqual(visible_ids, ["4"])
        window.table.item(self.row_index("4"), 3).setText("Shared acceptance criterion.")

        with tempfile.TemporaryDirectory() as directory:
            window.path = Path(directory) / "shared.json"
            self.assertTrue(window.save())
            saved = load_project(window.path)
            rows = [row for did in saved["dids"] for row in did["requirements"] if row["id"] == "4"]
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["project_variants"], "DCM120, TXU01")
            self.assertEqual(rows[0]["acceptance"], "Shared acceptance criterion.")
            window.replace_project(saved, window.path)
            for project in ("DCM120", "TXU01"):
                window.project_selector.setCurrentText(project)
                self.assertEqual(window.table.item(self.row_index("4"), 0).text(), "4")
                self.assertEqual(window.table.item(self.row_index("4"), 3).text(), rows[0]["acceptance"])

    def test_add_section_creates_compact_heading_before_selection(self):
        table = self.window.table
        index = self.row_index("4")
        table.setCurrentCell(index, 2)
        with patch.object(QInputDialog, "getText", return_value=("Timing", True)):
            self.window.add_section()
        heading = table.item(index, 2)
        self.assertEqual(heading.text(), "Timing")
        self.assertTrue(heading.font().bold())
        self.assertEqual(table.item(index, 1).text(), "Heading")
        self.assertFalse(table.item(index, 1).flags() & Qt.ItemFlag.ItemIsEditable)
        for column in (5, 6):
            cell = table.item(index, column)
            self.assertEqual(cell.text(), "")
            self.assertFalse(cell.flags() & Qt.ItemFlag.ItemIsEditable)
        self.assertLess(table.rowHeight(index), table.rowHeight(index + 1))
        self.assertEqual(table.item(index + 1, 0).text(), "4")
        self.assertEqual(table.item(index + 1, 6).text(), "In Work")
        self.assertTrue(table.item(index + 1, 6).flags() & Qt.ItemFlag.ItemIsEditable)
        self.assertIsNone(table.cellWidget(index, 4))
        with tempfile.TemporaryDirectory() as directory:
            self.window.path = Path(directory) / "headings.json"
            self.assertTrue(self.window.save())
            saved = load_project(self.window.path)
            self.assertEqual(saved["dids"][0]["requirements"][index]["type"], "Heading")

    def test_ctrl_s_commits_active_cell_and_reopens_exact_text(self):
        with tempfile.TemporaryDirectory() as directory:
            self.window.path = Path(directory) / "project.json"
            editor = self.edit_statement("The ECU SHALL preserve this currently edited statement.")
            expected = editor.text()
            QTest.keyClick(editor, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
            self.qt.processEvents()
            saved = load_project(self.window.path)
            self.assertEqual(saved["dids"][0]["requirements"][self.row_index("1")]["contents"], expected)
            self.assertFalse(self.window.dirty)
            self.assertEqual(len(saved["history"]), 1)

    def test_export_commits_active_cell_and_keeps_dirty_state(self):
        self.edit_statement("The ECU SHALL export the latest unsaved statement.")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "requirements.md"
            with patch("app.gui.QFileDialog.getSaveFileName", return_value=(str(path), "")):
                self.window.export("md")
            self.assertIn("latest unsaved statement", path.read_text(encoding="utf-8"))
            self.assertTrue(self.window.dirty)

    def test_cancel_close_preserves_unsaved_edit(self):
        self.edit_statement("The ECU SHALL retain unsaved edits after cancel.")
        with patch("app.gui.QMessageBox.warning", return_value=QMessageBox.StandardButton.Cancel):
            self.assertFalse(self.window.close())
        self.assertTrue(self.window.dirty)
        self.assertIn("after cancel", self.window.active_did["requirements"][self.row_index("1")]["contents"])

    def test_failed_save_keeps_dirty_data_and_current_path(self):
        self.window.add_row()
        self.window.path = Path("existing.json")
        with patch("app.gui.save_project", side_effect=OSError("Disk unavailable")), patch.object(self.window, "show_error") as error:
            self.assertFalse(self.window.save())
        self.assertTrue(self.window.dirty)
        self.assertEqual(self.window.path, Path("existing.json"))
        self.assertEqual(len(self.window.active_did["requirements"]), 15)
        error.assert_called_once()

    def test_new_project_and_unique_requirement_ids(self):
        self.window.add_row()
        first_id = self.window.active_did["requirements"][-1]["id"]
        self.window.add_row()
        self.assertNotEqual(self.window.active_did["requirements"][-1]["id"], first_id)
        with patch("app.gui.QMessageBox.warning", return_value=QMessageBox.StandardButton.Discard):
            self.window.new_project()
        self.assertEqual(self.window.project["dids"], [])
        self.assertFalse(self.window.requirements_panel.isEnabled())
        self.assertTrue(self.window.dirty)

    def test_checkboxes_select_multiple_requirements_without_editing_document(self):
        table = self.window.table
        checkbox_column = table.columnCount() - 1
        self.assertEqual(table.horizontalHeader().visualIndex(checkbox_column), 0)
        for identifier in ("10", "1"):
            table.item(self.row_index(identifier), checkbox_column).setCheckState(Qt.CheckState.Checked)
        self.assertIn("2 selected", self.window.summary.text())
        self.assertFalse(self.window.dirty)
        self.window.load_details()
        for identifier in ("10", "1"):
            self.assertEqual(table.item(self.row_index(identifier), checkbox_column).checkState(),
                             Qt.CheckState.Checked)

    def test_shift_click_ranges_check_only_visible_entries(self):
        window = self.window
        project = copy.deepcopy(window.project)
        for group, section in (("diagnostic_services", "DiagnosticSessionControl (0x10)"),
                               ("communication", "CAN interface")):
            first = 30 if group == "diagnostic_services" else 40
            project[group] = [
                {"id": str(first + index), "section": section, "title": f"Entry {index}", "type": "Requirement",
                 "project_variants": "DCM120", "state": "In Work", "contents": "Example contents.",
                 "acceptance": "Example check.", "source": "Fixture", "revision": "1"}
                for index in range(3)
            ]
        window.replace_project(project, None)
        did_table = window.table
        did_column = did_table.columnCount() - 1
        did_rows = [self.row_index(identifier) for identifier in ("1", "2", "3")]
        did_table.setRowHidden(did_rows[1], True)
        engineering = window.engineering

        def verify_range(table, column, rows, expected_rows):
            first, _, last = rows
            self.click_checkbox(table, first, column)
            self.click_checkbox(table, last, column, Qt.KeyboardModifier.ShiftModifier)
            self.assertEqual(
                [row for row in rows if table.item(row, column).checkState() == Qt.CheckState.Checked],
                expected_rows)
            self.click_checkbox(table, last, column)
            self.click_checkbox(table, first, column, Qt.KeyboardModifier.ShiftModifier)
            self.assertTrue(all(table.item(row, column).checkState() == Qt.CheckState.Unchecked for row in rows))

        verify_range(did_table, did_column, did_rows, [did_rows[0], did_rows[-1]])
        window.diagnostic_requirements.setCurrentWidget(window.diagnostic_services)
        sid_table = window.diagnostic_services.entries
        verify_range(sid_table, sid_table.columnCount() - 1, [1, 2, 3], [1, 2, 3])
        window.component_selector.setCurrentText("Communication")
        comm_table = window.communication.entries
        verify_range(comm_table, comm_table.columnCount() - 1, [1, 2, 3], [1, 2, 3])
        window.component_selector.setCurrentText("Diagnostic")
        window.workspaces.setCurrentWidget(engineering.tests)
        window.project["test_cases"][1]["state"] = "In Work"
        engineering.refresh()
        engineering.case_filters[2].setCurrentText("New")
        self.assertTrue(engineering.case_table.isRowHidden(1))
        verify_range(engineering.case_table, 0, [0, 1, 2], [0, 2])
        self.assertFalse(window.dirty)

    def test_sids_and_communication_bulk_edit_checked_visible_entries(self):
        window = self.window
        project = copy.deepcopy(window.project)
        for group, section, first_id in (("diagnostic_services", "DiagnosticSessionControl (0x10)", 30),
                                         ("communication", "CAN interface", 40)):
            project[group] = [
                {"id": str(first_id + offset), "section": section, "title": f"Entry {offset}", "type": "Requirement",
                 "project_variants": "DCM120", "state": "In Work", "contents": "Example contents.",
                 "acceptance": "Example check.", "source": "Fixture", "revision": "1"}
                for offset in range(3)
            ]
        window.replace_project(project, None)

        def bulk_edit(view, state=None, variants=None, invalid=False):
            def edit(dialog):
                state_input = dialog.findChild(QComboBox)
                self.assertEqual(state_input.currentText(), "Leave unchanged")
                self.assertEqual(state_input.findText("Released"), -1)
                if state:
                    state_input.setCurrentText(state)
                if variants:
                    dialog.findChild(QLineEdit).setText(variants)
                buttons = dialog.findChild(QDialogButtonBox)
                buttons.button(QDialogButtonBox.StandardButton.Ok).click()
                if invalid:
                    self.assertNotEqual(dialog.result(), QDialog.DialogCode.Accepted)
                    buttons.button(QDialogButtonBox.StandardButton.Cancel).click()
                return dialog.result()

            with patch.object(QDialog, "exec", new=edit):
                view.bulk_edit_button.click()

        for component, view in (("Diagnostic", window.diagnostic_services), ("Communication", window.communication)):
            with self.subTest(view=view.group):
                window.component_selector.setCurrentText(component)
                if view is window.diagnostic_services:
                    window.diagnostic_requirements.setCurrentWidget(view)
                table = view.entries
                column = table.columnCount() - 1
                self.assertEqual(table.horizontalHeader().visualIndex(column), 0)
                self.assertIsNone(table.item(0, column))
                self.assertFalse(view.bulk_edit_button.isEnabled())
                window._set_dirty(False)
                for index in (1, 2):
                    item = table.item(index, column)
                    table.scrollToItem(item)
                    self.qt.processEvents()
                    option = QStyleOptionViewItem()
                    option.initFrom(table)
                    option.rect = table.visualItemRect(item)
                    option.features |= QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
                    indicator = table.style().subElementRect(QStyle.SubElement.SE_ItemViewItemCheckIndicator, option, table)
                    QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=indicator.center())
                    self.assertEqual(item.checkState(), Qt.CheckState.Checked)
                self.assertIn("2 selected", view.summary.text())
                self.assertFalse(window.dirty)
                self.assertTrue(view.bulk_edit_button.isEnabled())
                before = copy.deepcopy(window.project[view.group])
                bulk_edit(view, READY_FOR_REVIEW, "UNKNOWN", invalid=True)
                self.assertEqual(window.project[view.group], before)
                self.assertFalse(window.dirty)
                bulk_edit(view, READY_FOR_REVIEW, "DCM120, SCM110")
                first, second, third = window.project[view.group]
                for entry in (first, second):
                    self.assertEqual(entry["state"], READY_FOR_REVIEW)
                    self.assertEqual(entry["project_variants"], "DCM120, SCM110")
                    self.assertEqual(entry["formal_reviews"][-1]["decisions"], {})
                self.assertEqual(third, before[2])
                view.search.setText("Entry 0")
                self.assertIn("1 selected", view.summary.text())
                bulk_edit(view, "In Work")
                first, second, third = window.project[view.group]
                self.assertEqual(first["state"], "In Work")
                self.assertEqual(second["state"], READY_FOR_REVIEW)
                self.assertEqual(third, before[2])
                view.search.clear()
                self.assertIn("2 selected", view.summary.text())

        with tempfile.TemporaryDirectory() as directory:
            window.path = Path(directory) / "bulk-requirements.json"
            self.assertTrue(window.save())
            reloaded = load_project(window.path)
            self.assertEqual(reloaded["diagnostic_services"], window.project["diagnostic_services"])
            self.assertEqual(reloaded["communication"], window.project["communication"])
            window.replace_project(reloaded, window.path)
            self.assertFalse(window.diagnostic_services.bulk_edit_button.isEnabled())
            self.assertFalse(window.communication.bulk_edit_button.isEnabled())

    def test_remove_checked_headings_preserves_active_requirement(self):
        window = self.window
        table = window.table
        table.setCurrentCell(self.row_index("1"), 2)
        for identifier in ("10", "11"):
            table.item(self.row_index(identifier), table.columnCount() - 1).setCheckState(Qt.CheckState.Checked)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            window.remove_row()
        remaining = {row["id"] for row in window.active_did["requirements"]}
        self.assertNotIn("10", remaining)
        self.assertNotIn("11", remaining)
        self.assertIn("1", remaining)
        self.assertTrue(window.dirty)

    def test_delete_checked_topic_entries_and_keep_saved_history(self):
        project = diagnostic_workspace()
        for group, first in (("diagnostic_services", 30), ("communication", 40)):
            project[group] = [
                dict(id=str(first + index), section="Topic", title=f"Entry {index}",
                     type="Requirement", project_variants="DCM120",
                     state="Obsolete" if index == 0 else "In Work",
                     revision="1", contents="Observe the reply.", acceptance="Compare the reply.", source="")
                for index in range(3)
            ]
        window = self.window
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.json"
            window.replace_project(project, path)
            for view, first in ((window.diagnostic_services, 30), (window.communication, 40)):
                view.refresh(preferred_id=str(first + 2))
                for item in view._entry_checkboxes()[:2]:
                    item.setCheckState(Qt.CheckState.Checked)
                with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                    view.delete_entries()
                self.assertEqual([row["id"] for row in window.project[view.group]], [str(first + 2)])
            self.assertTrue(window.save())
            loaded = load_project(path)
            for group in ("diagnostic_services", "communication"):
                self.assertEqual(loaded["history"][-1][group], project[group])

    def test_obsolete_requirement_shows_case_link_and_can_be_deleted(self):
        project = diagnostic_workspace()
        project["diagnostic_services"] = [
            {"id": "152", "section": "ECU Hard Reset (0x11)", "title": "Reset response transmission",
             "type": "Requirement", "project_variants": "DCM120", "state": "Obsolete", "revision": "1",
             "contents": "Cancel the reset after a failed transmission.", "acceptance": "Observe the reset hook.",
             "source": ""}
        ]
        obsolete_case = project["test_cases"][2]
        obsolete_case.update(state="Obsolete", requirements=["152"])
        baseline = copy.deepcopy(project)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.json"
            window = self.window
            window.replace_project(project, path)
            view = window.diagnostic_services
            window.diagnostic_requirements.setCurrentWidget(view)
            view.refresh(preferred_id="152")
            cell = view.entries.cellWidget(view.entries.currentRow(), 4)
            self.assertIn("Fixture case 3 (Obsolete)", cell.toPlainText())
            cell.anchorClicked.emit(QUrl("speclink-test:/TC-003"))
            self.assertEqual(window.engineering.selected_case()["id"], "TC-003")
            window.workspaces.setCurrentWidget(window.requirements_workspace)

            active_case = window.project["test_cases"][3]
            active_case["requirements"].append("152")
            with patch.object(QMessageBox, "warning") as warn, patch.object(QMessageBox, "question") as ask:
                view.delete_entries()
            self.assertIn("TC-004", warn.call_args.args[2])
            ask.assert_not_called()
            active_case["requirements"].remove("152")

            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as ask:
                view.delete_entries()
            self.assertIn("TC-003", ask.call_args.args[2])
            self.assertEqual(obsolete_case["requirements"], ["152"])
            self.assertEqual(view.selected_id, "152")
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                view.delete_entries()
            self.assertTrue(window.save())
            saved = load_project(path)
            self.assertEqual(saved["diagnostic_services"], [])
            remaining_case = saved["test_cases"][2]
            self.assertEqual(remaining_case, dict(obsolete_case, requirements=[], revision=2))
            self.assertEqual(saved["history"][-1]["test_cases"], baseline["test_cases"])
            self.assertEqual(saved["history"][-1]["diagnostic_services"], baseline["diagnostic_services"])

    def test_delete_cases_and_requirement_preserves_links_and_reserved_ids(self):
        project = diagnostic_workspace()
        project["test_cases"][3]["state"] = "Approved"
        row = next(row for row in project["dids"][0]["requirements"] if row["id"] == "8")
        row["state"] = "Obsolete"
        baseline = copy.deepcopy(project)
        window = self.window
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.json"
            window.replace_project(project, path)
            engineering = window.engineering
            engineering.case_table.selectRow(0)
            engineering.case_table.item(2, 0).setCheckState(Qt.CheckState.Checked)
            engineering.case_table.item(3, 0).setCheckState(Qt.CheckState.Checked)
            with patch.object(QMessageBox, "warning") as warn, patch.object(QMessageBox, "question") as ask:
                engineering.delete_cases()
                warn.assert_called_once()
                ask.assert_not_called()
            self.assertEqual(len(window.project["test_cases"]), 4)
            engineering.case_table.item(3, 0).setCheckState(Qt.CheckState.Unchecked)
            engineering.case_table.item(1, 0).setCheckState(Qt.CheckState.Checked)
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
                engineering.delete_cases()
            self.assertEqual(len(window.project["test_cases"]), 4)
            with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
                engineering.delete_cases()
                window.table.setCurrentCell(self.row_index("8"), 0)
                window.remove_row()
            self.assertEqual([case["id"] for case in window.project["test_cases"]], ["TC-001", "TC-004"])
            self.assertNotIn("8", {row["id"] for row in window.active_did["requirements"]})
            self.assertTrue(window.save())
            loaded = load_project(path)
            self.assertEqual(loaded["history"][-1]["test_cases"], baseline["test_cases"])
            self.assertEqual(loaded["history"][-1]["dids"], baseline["dids"])
            with patch("app.engineering_gui._edit") as edit:
                engineering.add_case()
            self.assertEqual(edit.call_args.args[2][0][2], "005")

    def test_reorder_checked_rows_preserves_ids_and_saves_order(self):
        window = self.window
        table = window.table
        checkbox_column = table.columnCount() - 1
        did = window.active_did
        did["requirements"][1]["project_variants"] = "SCM110"
        window.load_details()
        original = [row["id"] for row in did["requirements"]]
        self.assertEqual(original[:6], ["10", "1", "2", "3", "11", "4"])
        table.setFocus()
        QTest.keyClick(table, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
        self.assertFalse(window.dirty)
        for identifier in ("10", "2", "11"):
            table.item(self.row_index(identifier), checkbox_column).setCheckState(Qt.CheckState.Checked)
        self.qt.processEvents()
        scrollbar = table.verticalScrollBar()
        position = scrollbar.maximum() // 2 or scrollbar.maximum()
        self.assertGreater(position, 0)
        scrollbar.setValue(position)
        QTest.keyClick(table, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
        self.qt.processEvents()
        self.assertEqual(scrollbar.value(), position)
        expected = ["3", "1", "10", "2", "4", "11", *original[6:]]
        self.assertEqual([row["id"] for row in did["requirements"]], expected)
        self.assertTrue(table.isRowHidden(1))
        self.assertTrue(window.dirty)
        for identifier in ("10", "2", "11"):
            self.assertEqual(table.item(self.row_index(identifier), checkbox_column).checkState(),
                             Qt.CheckState.Checked)
        QTest.keyClick(table, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
        self.qt.processEvents()
        self.assertEqual(scrollbar.value(), position)
        self.assertEqual([row["id"] for row in did["requirements"]], original)
        QTest.keyClick(table, Qt.Key.Key_Down, Qt.KeyboardModifier.AltModifier)
        with tempfile.TemporaryDirectory() as directory:
            window.path = Path(directory) / "reordered.json"
            self.assertTrue(window.save())
            reopened = load_project(window.path)
        self.assertEqual([row["id"] for row in reopened["dids"][0]["requirements"]], expected)
        self.assertEqual(reopened["test_cases"], window.project["test_cases"])

    def test_both_vin_definitions_open_the_same_requirement_page(self):
        from app.model import WORKING_PROJECT_PATH
        window = RequirementsWindow(WORKING_PROJECT_PATH)
        try:
            database = window.engineering
            self.assertEqual(window.catalog.count(), 3)
            for definition_id in ("f190-read", "f190-write"):
                table = database.catalog_table
                row = next(i for i in range(table.rowCount()) if table.item(i, 0).text() == definition_id)
                table.cellClicked.emit(row, 0)
                self.assertEqual(window.active_did["did"], "F190")
                self.assertEqual(window.did_length.text(), "DID length: 17 bytes")
                self.assertEqual(table.currentRow(), row)
            headings = [row["contents"] for row in window.active_did["requirements"] if row["type"] == "Heading"]
            operation_headings = [heading for heading in headings
                                  if heading.startswith(("Read requirements", "Write requirements", "Negative response"))]
            self.assertEqual(operation_headings, ["Read requirements (SID 0x22)", "Negative response codes (NRCs)",
                                                  "Write requirements (SID 0x2E)",
                                                  "Negative response codes (NRCs)"])
            self.assertEqual(headings.count("Security access"), 2)
        finally:
            window.close()

    def test_columns_menu_shows_and_hides_defined_columns(self):
        self.window.update_columns_menu()
        labels = [action.text() for action in self.window.columns_menu.actions()]
        self.assertEqual(labels, ["ID", "Type", "Contents", "Acceptance criteria", "Linked test",
                                  "Project variants", "State"])
        self.window.columns_menu.actions()[3].trigger()
        self.assertTrue(self.window.table.isColumnHidden(3))
        self.window.columns_menu.actions()[3].trigger()
        self.assertFalse(self.window.table.isColumnHidden(3))
        self.window.table.setColumnWidth(2, 500)
        self.assertEqual(self.window.table.columnWidth(2), 500)

    def test_requirement_navigator_and_columns_survive_reopening(self):
        project = diagnostic_workspace()
        project["diagnostic_services"] = [
            {"id": "30", "section": "DiagnosticSessionControl (0x10)", "title": "Session example",
             "type": "Requirement", "project_variants": "DCM120", "state": "In Work",
             "revision": "1", "contents": "Observe the reply.", "acceptance": "Compare the reply.", "source": ""}
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "project.json"
            path.write_text(json.dumps(project), encoding="utf-8")
            settings_path = str(Path(directory) / "layout.ini")
            window = RequirementsWindow(path, settings=QSettings(settings_path, QSettings.Format.IniFormat))
            window.showMaximized()
            self.qt.processEvents()
            tabs = window.diagnostic_tabs
            tabs_bottom_left = tabs.mapToGlobal(tabs.rect().bottomLeft())
            search_top_left = window.search.mapToGlobal(window.search.rect().topLeft())
            self.assertLessEqual(tabs_bottom_left.x(), search_top_left.x())
            self.assertLess(tabs_bottom_left.y(), search_top_left.y())
            splitter = window.requirements_splitter
            original_width = splitter.sizes()[0]
            handle = splitter.handle(1)
            center = handle.rect().center()
            QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=center)
            QTest.mouseMove(handle, center + QPoint(100, 0))
            QTest.mouseRelease(handle, Qt.MouseButton.LeftButton)
            did_width = splitter.sizes()[0]
            self.assertGreater(did_width, original_width)
            window.table.setColumnWidth(2, 640)
            window.set_column_visible(4, False)
            QTest.mouseClick(tabs, Qt.MouseButton.LeftButton, pos=tabs.tabRect(1).center())
            self.qt.processEvents()
            self.assertTrue(window.diagnostic_services.topics.isVisible())
            self.assertEqual(splitter.sizes()[0], did_width)
            window.diagnostic_services.entries.setColumnWidth(2, 285)
            window.diagnostic_services.entries.setColumnWidth(3, 310)
            QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=center)
            QTest.mouseMove(handle, center - QPoint(75, 0))
            QTest.mouseRelease(handle, Qt.MouseButton.LeftButton)
            final_width = splitter.sizes()[0]
            self.assertLess(final_width, did_width)
            window.component_selector.setCurrentText("Communication")
            self.qt.processEvents()
            self.assertFalse(tabs.isVisible())
            self.assertTrue(window.communication.topics.isVisible())
            self.assertEqual(splitter.sizes()[0], final_width)
            window.catalog_toggle.setChecked(False)
            self.assertTrue(window.close())
            window.deleteLater()

            reopened = RequirementsWindow(path, settings=QSettings(settings_path, QSettings.Format.IniFormat))
            try:
                reopened.showMaximized()
                self.qt.processEvents()
                self.assertTrue(reopened.catalog.isVisible())
                self.assertEqual(reopened.requirements_splitter.sizes()[0], final_width)
                self.assertEqual(reopened.table.columnWidth(2), 640)
                self.assertTrue(reopened.table.isColumnHidden(4))
                reopened.diagnostic_requirements.setCurrentWidget(reopened.diagnostic_services)
                self.qt.processEvents()
                self.assertTrue(reopened.diagnostic_services.topics.isVisible())
                self.assertEqual(reopened.requirements_splitter.sizes()[0], final_width)
                self.assertEqual(reopened.diagnostic_services.entries.columnWidth(2), 285)
                self.assertEqual(reopened.diagnostic_services.entries.columnWidth(3), 310)
                reopened.component_selector.setCurrentText("Communication")
                self.qt.processEvents()
                self.assertTrue(reopened.communication.topics.isVisible())
                self.assertEqual(reopened.requirements_splitter.sizes()[0], final_width)
                reopened.project_selector.setCurrentText("SCM110")
                self.qt.processEvents()
                self.assertEqual(reopened.requirements_splitter.sizes()[0], final_width)
            finally:
                reopened.close()
                reopened.deleteLater()

    def test_edit_contents_updates_embedded_table_and_clickable_test(self):
        index = self.row_index("2")
        self.window.table.setCurrentCell(index, 2)

        def edit(dialog):
            dialog.findChild(QPlainTextEdit).setPlainText("Updated request format.")
            dialog.findChild(QComboBox).setCurrentIndex(0)
            dialog.findChild(QTableWidget).item(0, 3).setText("22 example")
            dialog.findChild(QLineEdit).setText("https://example.test/cases/2")
            return QDialog.DialogCode.Accepted

        with patch.object(QDialog, "exec", edit):
            self.window.edit_contents()
        row = self.window.active_did["requirements"][index]
        self.assertEqual(row["format"][0]["value"], "22 example")
        self.assertIn("Updated request format.", self.window.table.cellWidget(index, 2).text())
        link = self.window.table.cellWidget(index, 4)
        self.assertIn("href", link.toHtml())
        with patch("app.gui.QDesktopServices.openUrl", return_value=True) as open_url:
            link.anchorClicked.emit(QUrl("external"))
            self.assertEqual(open_url.call_args.args[0].toString(), "https://example.test/cases/2")
        self.assertTrue(self.window.dirty)

        def choose_information(index):
            table = self.window.table
            item = table.item(index, 1)
            table.setCurrentItem(item)
            table.editItem(item)
            self.qt.processEvents()
            editor = QApplication.focusWidget()
            self.assertIsInstance(editor, QComboBox)
            editor.setCurrentText("Information")
            editor.activated.emit(editor.currentIndex())

        choose_information(index)
        self.assertEqual(row["type"], "Requirement")
        self.window.project["test_cases"] = []
        choose_information(self.row_index("1"))
        self.assertEqual(self.window.active_did["requirements"][self.row_index("1")]["type"], "Information")

    def test_linked_case_records_run_and_publishes_catalog(self):
        engineering = self.window.engineering
        link = self.window.table.cellWidget(self.row_index("5"), 4)
        self.assertIn("002: " + self.window.project["test_cases"][1]["title"], link.toPlainText())
        link.anchorClicked.emit(QUrl("speclink-test:/TC-002"))
        self.assertIs(self.window.workspaces.currentWidget(), engineering.tests)
        self.assertEqual(engineering.case_table.currentRow(), 1)
        self.assertIn("No runs recorded.", engineering.case_history.text())

        def record(dialog):
            dialog.findChild(QLineEdit).setText("Synthetic fixture")
            actual, evidence = dialog.findChildren(QPlainTextEdit)
            actual.setPlainText("62 F1 51 00 01 00 2A 1A")
            evidence.setPlainText("Virtual capture")
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
            return dialog.result()

        with patch.object(QDialog, "exec", record):
            engineering.record_run()
        run = self.window.project["test_cases"][1]["runs"][0]
        self.assertEqual(run["specification"]["id"], "TC-002")
        self.assertEqual(run["catalog"], "tt02-diagnostics r1")
        self.assertEqual(run["project"], "DCM120")
        self.assertIn("Virtual capture", engineering.case_history.text())
        self.assertEqual(engineering.case_table.item(1, 6).toolTip(), "Blocked")
        self.assertEqual(engineering.case_table.item(1, 7).text(), "Synthetic fixture")
        blocked_link = self.window.table.cellWidget(self.row_index("5"), 4)
        self.assertIn(f"color:{TEST_RESULT_COLORS['Blocked'].lower()}", blocked_link.toHtml())

        with tempfile.TemporaryDirectory() as directory:
            self.window.path = Path(directory) / "project.json"
            exported = Path(directory) / "catalog.json"
            with patch("app.engineering_gui.QFileDialog.getSaveFileName",
                       return_value=(str(exported), "")):
                engineering.publish()
            self.assertEqual(json.loads(exported.read_text(encoding="utf-8")),
                             self.window.project["catalog"])
            self.assertEqual(load_project(self.window.path)["test_cases"][1]["runs"][0], run)

    def test_case_editor_exports_ordered_steps_and_preserves_run_snapshot(self):
        from app.engineering import case_snapshot

        engineering = self.window.engineering
        engineering.open_cases(["TC-002"])
        updates = iter([
            ("uds", "Read active session", ("22 f1 86", "62 f1 86 03")),
            ("wait", "Let the session expire", 5200),
            ("operator", "Confirm starting session", None),
        ])

        def edit_dialog(dialog):
            ok = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
            action, title, data = next(updates)
            combo = dialog.findChild(QComboBox)
            combo.setCurrentIndex(combo.findData(action))
            fields = dialog.findChildren(QLineEdit)
            fields[0].setText(title)
            if action == "uds":
                fields[1].setText(data[0])
                fields[2].setText(data[1])
            if action == "wait":
                dialog.findChild(QSpinBox).setValue(data)
            ok.click()
            return dialog.result()

        with patch.object(QDialog, "exec", edit_dialog):
            engineering.add_other_step.click()
            editor = engineering.case_step_editor
            add = next(button for button in editor.findChildren(QPushButton) if button.text() == "Add step")
            add.click()
            add.click()
            editor.up_button.click()
            editor.up_button.click()
        self.assertEqual(engineering.case_draft["revision"], 1)
        self.assertNotIn("automation_steps", engineering.selected_case())
        engineering.case_save_button.click()
        case = engineering.selected_case()
        self.assertEqual(case["revision"], 2)
        self.assertEqual([step["action"] for step in case["automation_steps"]], ["operator", "uds", "wait"])
        self.assertEqual(engineering.case_steps.item(1, 1).text(),
                         "Send a physically addressed UDS request:\n\n$22 $F1 $86")
        self.assertEqual(engineering.case_steps.item(1, 2).text(), "Expect positive response:\n\n$62 $F1 $86 $03")
        self.assertEqual(engineering.case_table.item(1, 3).text(), "Semi-automated")

        with patch("app.engineering_gui.notify_simlink") as notify, \
                patch("app.engineering_gui.QFileDialog.getSaveFileName") as choose_path, \
                patch.object(self.window, "show_error") as show_error:
            engineering.open_in_simlink()
            engineering.export_test_script()
        notify.assert_not_called()
        choose_path.assert_not_called()
        self.assertEqual(show_error.call_count, 2)
        self.assertIn("approve the test case", str(show_error.call_args.args[0]))

        state = engineering.case_attribute_editors["state"]
        for value in ("In Work", "Ready for review"):
            state.setCurrentText(value)
            state.activated.emit(state.currentIndex())
            engineering.case_save_button.click()
        for editor in engineering.case_review_editors.values():
            editor.setCurrentText("Reviewed")
            editor.activated.emit(editor.currentIndex())
        engineering.case_save_button.click()
        self.assertEqual(engineering.selected_case()["state"], "Ready for review")
        with patch("app.engineering_gui.notify_simlink") as notify, patch.object(self.window, "show_error"):
            engineering.open_in_simlink()
        notify.assert_not_called()
        state.setCurrentText("Approved")
        state.activated.emit(state.currentIndex())
        engineering.case_save_button.click()
        case = engineering.selected_case()
        project_directory = tempfile.TemporaryDirectory()
        self.addCleanup(project_directory.cleanup)
        self.window.path = Path(project_directory.name) / "project.json"
        self.assertTrue(self.window.save())

        with patch("app.engineering_gui.notify_simlink", side_effect=[False, True]) as notify, \
                patch("app.engineering_gui.QProcess.startDetached", return_value=(True, 1234)) as launch, \
                patch("app.engineering_gui.QFileDialog.getSaveFileName") as choose_path:
            open_button = next(button for button in engineering.test_actions.findChildren(QPushButton)
                               if button.text() == "Open in Simlink")
            open_button.click()
            QTest.qWait(350)
        launch.assert_called_once()
        choose_path.assert_not_called()
        self.assertEqual(notify.call_count, 2)
        self.assertEqual(notify.call_args_list[0], notify.call_args_list[1])
        handed_off = notify.call_args.args[0]
        self.assertIn("Opened 002 in Simlink", self.window.statusBar().currentMessage())

        with tempfile.TemporaryDirectory() as directory:
            exported = Path(directory) / "test.simlink-test.json"
            with patch("app.engineering_gui.QFileDialog.getSaveFileName", return_value=(str(exported), "")):
                engineering.export_test_script()
            payload = validate_script(json.loads(exported.read_text(encoding="utf-8")))
            self.assertEqual(payload, handed_off)
            self.assertEqual(payload["state"], "Approved")
            self.assertEqual(payload["case"]["id"], "TC-002")
            self.assertEqual(payload["case"]["revision"], case["revision"])
            self.assertEqual(payload["case"]["requirements"], ["5", "6"])
            self.assertEqual(payload["case"]["automation_steps"], case["automation_steps"])

            def record(dialog):
                dialog.findChild(QLineEdit).setText("Virtual fixture")
                actual, evidence = dialog.findChildren(QPlainTextEdit)
                actual.setPlainText("Operator checkpoint pending")
                evidence.setPlainText("Fixture note")
                dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
                return dialog.result()

            with patch.object(QDialog, "exec", record):
                engineering.record_run()
            self.assertTrue(self.window.save())
            updated = load_project(self.window.path)["test_cases"][1]
            self.assertEqual(updated["automation_steps"], payload["case"]["automation_steps"])
            self.assertEqual(updated["runs"][0]["specification"], case_snapshot(case))

    def test_legacy_manual_case_cannot_export_an_empty_script(self):
        self.window.engineering.open_cases(["TC-002"])
        with patch("app.engineering_gui.QFileDialog.getSaveFileName") as choose_path, \
                patch.object(self.window, "show_error") as show_error:
            self.window.engineering.export_test_script()
        choose_path.assert_not_called()
        self.assertIn("add automated steps", str(show_error.call_args.args[0]))

    def test_case_list_opens_details_and_requirements_preserve_test_context(self):
        engineering = self.window.engineering
        self.window.workspaces.setCurrentWidget(engineering.tests)
        self.qt.processEvents()
        table = engineering.case_table
        self.assertIs(engineering.test_pages.currentWidget(), table)
        self.assertEqual([table.horizontalHeaderItem(column).text() or table.horizontalHeaderItem(column).toolTip()
                          for column in range(table.columnCount())],
                         ["ID", "Name", "State", "Automation", "Priority", "Category", "Last result", "Last build"])
        pos = table.visualItemRect(table.item(1, 1)).center()
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        self.assertIs(engineering.test_pages.currentWidget(), table)
        self.assertEqual(table.currentRow(), 1)
        for row in (0, 1):
            item = table.item(row, 0)
            self.assertEqual(item.checkState(), Qt.CheckState.Unchecked)
            option = QStyleOptionViewItem()
            option.initFrom(table)
            option.rect = table.visualItemRect(item)
            option.features = QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
            indicator = table.style().subElementRect(QStyle.SubElement.SE_ItemViewItemCheckIndicator, option, table)
            QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=indicator.center())
            self.assertEqual(item.checkState(), Qt.CheckState.Checked)
            self.assertIs(engineering.test_pages.currentWidget(), table)
        engineering.refresh()
        for row in (0, 1):
            self.assertEqual(table.item(row, 0).checkState(), Qt.CheckState.Checked)
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        QTest.mouseDClick(table.viewport(), Qt.MouseButton.LeftButton, pos=pos)
        self.assertIs(engineering.test_pages.currentWidget(), engineering.case_page)
        self.assertEqual(engineering.case_id.text(), "002")
        self.assertEqual(engineering.case_title.text(), "Fixture case 2")
        self.assertEqual(engineering.case_steps.item(0, 2).text(), "Compare the recorded response.")
        self.assertEqual(engineering.case_requirements.item(0, 1).text(), "Respond in Extended Session.")
        engineering.case_sections.setCurrentIndex(1)

        def preview(dialog):
            self.assertIn("Requirement 5", dialog.windowTitle())
            self.assertIn("Respond in Extended Session.", dialog.findChild(QTextBrowser).toPlainText())
            self.assertIs(self.window.workspaces.currentWidget(), engineering.tests)
            self.assertIs(engineering.test_pages.currentWidget(), engineering.case_page)
            return QDialog.DialogCode.Rejected

        with patch.object(QDialog, "exec", preview):
            engineering.case_requirements.cellClicked.emit(0, 1)
        self.qt.processEvents()
        back = engineering.case_back_button
        self.assertEqual(back.text(), "")
        self.assertFalse(back.icon().isNull())
        self.assertLess(back.x(), engineering.case_id.x())
        self.assertLess(engineering.case_title.x(), engineering.case_simlink_button.x())
        record_run = next(button for button in engineering.case_page.findChildren(QPushButton)
                          if button.text() == "Record run")
        self.assertEqual(record_run.y(), engineering.case_simlink_button.y())
        self.assertLessEqual(record_run.x() - engineering.case_simlink_button.geometry().right(), 16)
        self.assertFalse(any(button.text() == "Edit test case" for panel in (engineering.case_page, engineering.test_actions)
                             for button in panel.findChildren(QPushButton)))
        back.click()
        self.assertIs(engineering.test_pages.currentWidget(), table)
        self.assertEqual(table.currentRow(), 1)

    def test_test_case_sections_keep_description_visible_and_preserve_section_on_refresh(self):
        window = self.window
        project = load_project(WORKING_PROJECT_PATH)
        project["test_cases"][0]["state"] = "New"
        window.replace_project(project, None)
        engineering = window.engineering
        window.project["test_cases"][0]["description"] = "Read the version identifier in Default Session."
        engineering.open_cases(["TC-001"])
        self.qt.processEvents()
        sections = engineering.case_sections

        def tab_names():
            return [sections.tabText(index) for index in range(sections.count()) if sections.isTabVisible(index)]

        self.assertEqual(tab_names(), ["Summary", "Linked requirements", "Preconditions", "Postconditions",
                                       "Test steps", "Automated steps", "Formal review", "Execution history"])
        self.assertEqual(sections.currentIndex(), 0)
        self.assertTrue(engineering.case_attributes.isVisible())
        area = engineering.case_project_area
        state = engineering.case_attribute_editors["state"]
        self.assertEqual([area.itemText(index) for index in range(area.count())], ["TT02ULTRA"])
        state_icons = [state.itemIcon(index) for index in range(state.count())]
        self.assertTrue(all(not icon.isNull() for icon in state_icons))
        self.assertEqual(len({icon.cacheKey() for icon in state_icons}), state.count())
        self.assertLess(area.x(), state.x())
        self.assertLess(engineering.case_title.y(), state.y())
        self.assertLess(state.y(), engineering.case_description.mapTo(engineering.case_page, QPoint()).y())
        for index in range(sections.count()):
            bar = sections.tabBar()
            QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(index).center())
            self.qt.processEvents()
            self.assertEqual(sections.currentIndex(), index)
            self.assertTrue(engineering.case_description.isVisible())
            self.assertTrue(state.isVisible())
            self.assertTrue(area.isVisible())
            self.assertEqual(engineering.case_attributes.isVisible(), index == 0)
            box = sections.currentWidget().findChild(QGroupBox)
            self.assertTrue(box.isVisible())
            self.assertEqual(box.title(), "Attributes" if index == 0 else sections.tabText(index))
            if index == 1:
                self.assertEqual(box.height(), box.sizeHint().height())
            self.assertEqual(engineering.case_description.text(), "Read the version identifier in Default Session.")
        short_height = engineering.case_description_scroll.height()
        window.project["test_cases"][0]["description"] = "\n".join(f"Description line {i}" for i in range(50))
        engineering.refresh()
        self.qt.processEvents()
        self.assertEqual(sections.tabText(sections.currentIndex()), "Execution history")
        self.assertGreater(engineering.case_description_scroll.height(), short_height)
        self.assertGreater(engineering.case_description_scroll.verticalScrollBar().maximum(), 0)
        area.showPopup()
        self.qt.processEvents()
        self.assertTrue(area.view().viewport().rect().contains(area.view().visualRect(area.model().index(0, 0))))
        area.hidePopup()
        state.showPopup()
        self.qt.processEvents()
        option = state.view().visualRect(state.model().index(state.findText("In Work"), 0))
        self.assertTrue(state.view().viewport().rect().contains(option))
        QTest.mouseClick(state.view().viewport(), Qt.MouseButton.LeftButton, pos=option.center())
        self.assertEqual(engineering.case_draft["state"], "In Work")
        self.assertEqual(sections.tabText(sections.currentIndex()), "Execution history")
        engineering.case_cancel_button.click()

        engineering.open_cases(["TC-054"])
        self.assertEqual(sections.currentIndex(), 0)
        self.assertIn("Automated steps", tab_names())
        self.assertTrue(engineering.case_description.isVisible())

    def test_summary_attribute_dropdowns_save_and_update_the_list(self):
        from app.engineering import build_test_script

        window = self.window
        project = load_project(WORKING_PROJECT_PATH)
        project["test_cases"][0]["state"] = "New"
        window.replace_project(project, None)
        engineering = window.engineering
        engineering.open_cases(["TC-001"])
        sections = engineering.case_sections
        self.qt.processEvents()
        original = engineering.selected_case()
        editors = engineering.case_attribute_editors
        self.assertEqual(editors["automation_classification"].currentText(), "Auto-detect (Automated)")

        self.assertEqual(editors["security_safety_relevance"].currentText(), "From category (Not relevant)")
        self.assertGreaterEqual(editors["security_safety_relevance"].findText("Not relevant"), 0)
        self.assertEqual(editors["security_safety_relevance"].findText("Neither"), -1)
        edits = {"state": "In Work", "automation_classification": "Manual",
                 "priority": "High", "category": "Safety", "security_safety_relevance": "Security"}
        for field, value in edits.items():
            editor = editors[field]
            self.assertTrue(editor.isVisible())
            editor.setCurrentIndex(editor.findData(value))
            editor.activated.emit(editor.currentIndex())

        self.assertEqual(engineering.selected_case(), original)
        self.assertTrue(engineering.case_save_button.isEnabled())
        self.assertTrue(engineering.case_cancel_button.isEnabled())
        engineering.case_save_button.click()
        updated = engineering.selected_case()
        self.assertEqual({field: updated[field] for field in edits}, edits)
        self.assertEqual(updated["revision"], original["revision"] + 1)
        self.assertEqual(sections.tabText(sections.currentIndex()), "Summary")
        self.assertEqual([engineering.case_table.item(0, column).text() for column in range(2, 6)],
                         ["In Work", "Manual", "High", "Safety"])
        script = build_test_script(window.project, updated, window.selected_project)["case"]
        self.assertEqual(script["automation_steps"], original["automation_steps"])
        self.assertNotIn("automation_classification", script)
        self.assertNotIn("security_safety_relevance", script)

        with tempfile.TemporaryDirectory() as directory:
            window.path = Path(directory) / "project.json"
            self.assertTrue(window.save())
            saved = load_project(window.path)["test_cases"][0]
            self.assertEqual({field: saved[field] for field in edits}, edits)

        automation = editors["automation_classification"]
        automation.setCurrentIndex(0)
        automation.activated.emit(0)
        engineering.case_save_button.click()
        self.assertNotIn("automation_classification", engineering.selected_case())
        self.assertEqual(engineering.case_table.item(0, 3).text(), "Automated")

    def test_checkboxes_select_steps_in_both_procedures_and_remove_a_group(self):
        window = self.window
        window.replace_project(load_project(WORKING_PROJECT_PATH), None)
        engineering = window.engineering
        case = window.project["test_cases"][0]
        case["state"] = "In Work"
        case["automation_steps"].append({"action": "wait", "title": "Wait", "duration_ms": 100})
        engineering.open_cases(["TC-001"])

        def check_step(editor, row):
            table = editor.table
            column = table.columnCount() - 1
            self.assertEqual(table.horizontalHeader().visualIndex(column), 0)
            item = table.item(row, column)
            self.assertEqual(item.checkState(), Qt.CheckState.Unchecked)
            option = QStyleOptionViewItem()
            option.initFrom(table)
            option.rect = table.visualItemRect(item)
            option.features = QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
            indicator = table.style().subElementRect(QStyle.SubElement.SE_ItemViewItemCheckIndicator, option, table)
            QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=indicator.center())
            self.assertEqual(item.checkState(), Qt.CheckState.Checked)

        sections = engineering.case_sections
        sections.setCurrentIndex(engineering.case_steps_tab)
        self.qt.processEvents()
        written = engineering.case_step_editor
        check_step(written, 0)
        self.assertFalse(any(button.text() == "Edit step" for button in written.findChildren(QPushButton)))
        sections.setCurrentIndex(engineering.case_secondary_tab)
        self.qt.processEvents()
        automated = engineering.case_secondary_editor
        check_step(automated, 0)
        check_step(automated, 2)
        self.assertTrue(automated.up_button.isEnabled())
        automated.up_button.click()
        self.assertEqual(engineering.case_draft["automation_steps"],
                         [case["automation_steps"][i] for i in (0, 2, 1)])
        self.assertFalse(automated.up_button.isEnabled())
        automated.remove_button.click()
        self.assertEqual(engineering.case_draft["automation_steps"], [case["automation_steps"][1]])
        self.assertEqual(len(engineering.selected_case()["automation_steps"]), 3)
        engineering.case_save_button.click()
        self.assertEqual(engineering.selected_case()["automation_steps"], [case["automation_steps"][1]])

    def test_move_checked_written_steps_as_a_group_and_keep_them_checked(self):
        engineering = self.window.engineering
        case = self.window.project["test_cases"][0]
        case["procedure_steps"] = [{"title": name, "expected": "Complete"} for name in "ABCDE"]
        engineering.open_cases(["TC-001"])
        engineering.case_sections.setCurrentIndex(engineering.case_steps_tab)
        editor = engineering.case_step_editor
        table = editor.table
        checks = table.columnCount() - 1
        for row in (1, 2):
            table.item(row, checks).setCheckState(Qt.CheckState.Checked)

        def verify(order, checked):
            self.assertEqual("".join(step["title"] for step in editor.steps), order)
            self.assertEqual([row for row in range(table.rowCount())
                              if table.item(row, checks).checkState() == Qt.CheckState.Checked], checked)

        editor.up_button.click()
        verify("BCADE", [0, 1])
        self.assertFalse(editor.up_button.isEnabled())
        editor.down_button.click()
        verify("ABCDE", [1, 2])
        editor.down_button.click()
        verify("ADBCE", [2, 3])
        editor.down_button.click()
        verify("ADEBC", [3, 4])
        self.assertFalse(editor.down_button.isEnabled())
        self.assertEqual(engineering.selected_case()["procedure_steps"], case["procedure_steps"])
        engineering.case_save_button.click()
        self.assertEqual("".join(step["title"] for step in engineering.selected_case()["procedure_steps"]), "ADEBC")

    def test_project_variant_picker_stages_explicit_and_inherited_ecu_scope(self):
        window = self.window
        engineering = window.engineering
        engineering.open_cases(["TC-002"])
        self.assertEqual(engineering.case_variant_button.text(), "DCM120")

        def choose_variants(dialog):
            boxes = {box.text(): box for box in dialog.findChildren(QCheckBox)}
            boxes["RXU01"].setChecked(True)
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
            return dialog.result()

        with patch.object(QDialog, "exec", choose_variants):
            engineering.case_variant_button.click()
        self.assertEqual(engineering.case_variant_button.text(), "DCM120, RXU01")
        self.assertEqual(engineering.selected_case()["project_variants"], ["DCM120"])
        engineering.case_save_button.click()
        self.assertEqual(engineering.selected_case()["project_variants"], ["DCM120", "RXU01"])
        window.project_selector.setCurrentText("RXU01")
        self.assertFalse(engineering.case_table.isRowHidden(1))
        window.project_selector.setCurrentText("DCM120")
        engineering.open_cases(["TC-002"])

        def use_inheritance(dialog):
            inherit = next(box for box in dialog.findChildren(QCheckBox) if box.text().startswith("Inherit"))
            inherit.setChecked(True)
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
            return dialog.result()

        with patch.object(QDialog, "exec", use_inheritance):
            engineering.case_variant_button.click()
        self.assertTrue(engineering.case_variant_button.text().startswith("Inherited: "))
        self.assertEqual(engineering.selected_case()["project_variants"], ["DCM120", "RXU01"])
        engineering.case_save_button.click()
        self.assertNotIn("project_variants", engineering.selected_case())
        window.project_selector.setCurrentText("RXU01")
        self.assertTrue(engineering.case_table.isRowHidden(1))

    def test_requirements_can_be_linked_and_unlinked_from_case_section(self):
        engineering = self.window.engineering
        engineering.open_cases(["TC-002"])
        engineering.case_sections.setCurrentIndex(1)
        original = engineering.selected_case()

        def choose_requirements(dialog):
            choices = dialog.findChild(QListWidget)
            items = {choices.item(i).data(Qt.ItemDataRole.UserRole): choices.item(i)
                     for i in range(choices.count())}
            self.assertNotIn("5", items)
            for identifier in ("7", "8"):
                items[identifier].setCheckState(Qt.CheckState.Checked)
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
            return dialog.result()

        with patch.object(QDialog, "exec", choose_requirements):
            engineering.case_sections.currentWidget().findChildren(QPushButton)[0].click()
        self.assertEqual(engineering.case_draft["requirements"], [*original["requirements"], "7", "8"])
        self.assertEqual(engineering.selected_case(), original)

        table = engineering.case_requirements
        for row in (0, 3):
            table.item(row, 2).setCheckState(Qt.CheckState.Checked)
        with patch.object(QDialog, "exec") as preview:
            table.cellClicked.emit(0, 2)
        preview.assert_not_called()
        engineering.case_sections.currentWidget().findChildren(QPushButton)[1].click()
        self.assertEqual(engineering.case_draft["requirements"], ["6", "7"])
        self.assertEqual(engineering.selected_case(), original)
        engineering.case_save_button.click()
        self.assertEqual(engineering.selected_case()["requirements"], ["6", "7"])
        self.assertEqual(engineering.selected_case()["revision"], original["revision"] + 1)
        self.assertIn("8", {row["id"] for row in self.window.active_did["requirements"]})

    def test_cancel_case_draft_restores_attributes_links_and_steps(self):
        window = self.window
        engineering = window.engineering
        engineering.open_cases(["TC-001"])
        original = copy.deepcopy(engineering.selected_case())
        priority = engineering.case_attribute_editors["priority"]
        priority.setCurrentText("High")
        priority.activated.emit(priority.currentIndex())
        engineering.case_sections.setCurrentIndex(1)
        engineering.case_requirements.item(0, 2).setCheckState(Qt.CheckState.Checked)
        engineering.case_sections.currentWidget().findChildren(QPushButton)[1].click()
        engineering.case_sections.setCurrentIndex(engineering.case_steps_tab)

        def append_step(dialog):
            step, expected = dialog.findChildren(QPlainTextEdit)
            step.setPlainText("Record the response.")
            expected.setPlainText("Capture saved.")
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
            return dialog.result()

        editor = engineering.case_step_editor
        add = next(button for button in editor.findChildren(QPushButton) if button.text() == "Add step")
        with patch.object(QDialog, "exec", append_step):
            add.click()
        self.assertEqual(engineering.case_draft["priority"], "High")
        self.assertEqual(engineering.case_draft["requirements"], original["requirements"][1:])
        self.assertEqual(len(engineering.case_draft["procedure_steps"]), 2)
        self.assertEqual(engineering.selected_case(), original)
        self.assertFalse(window.dirty)
        self.assertFalse(window.save())
        engineering.show_case_list()
        self.assertIs(engineering.test_pages.currentWidget(), engineering.case_page)
        engineering.case_cancel_button.click()
        self.assertIsNone(engineering.case_draft)
        self.assertEqual(engineering.selected_case(), original)
        self.assertEqual(priority.currentText(), "Unassigned")
        self.assertEqual(engineering.case_requirements.item(0, 0).text(), original["requirements"][0])
        self.assertEqual(editor.table.rowCount(), 1)
        self.assertFalse(engineering.case_save_button.isEnabled())
        self.assertFalse(window.dirty)

    def test_clicking_case_text_boxes_stages_edits_until_save(self):
        engineering = self.window.engineering
        engineering.open_cases(["TC-001"])
        self.qt.processEvents()
        original = engineering.selected_case()
        edits = {
            "description": "Test subject: Software version\nPurpose: Verify the read response.",
            "preconditions": "Start in Default Session.",
            "postconditions": "Record the received response.",
        }
        opened = []

        def edit(dialog):
            opened.append(key)
            field = dialog.findChild(QPlainTextEdit)
            self.assertEqual(field.toPlainText(), original.get(key, ""))
            dialog.show()
            self.qt.processEvents()
            self.assertLessEqual(dialog.height(), 220)
            initial_height = field.height()
            self.assertGreater(initial_height, dialog.height() // 2)
            dialog.resize(dialog.width(), dialog.height() + 80)
            self.qt.processEvents()
            self.assertGreaterEqual(field.height(), initial_height + 70)
            field.setPlainText(edits[key])
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
            return dialog.result()

        sections = engineering.case_sections
        for key, index, label in (
            ("description", 0, engineering.case_description),
            ("preconditions", 2, engineering.case_preconditions),
            ("postconditions", 3, engineering.case_postconditions),
        ):
            sections.setCurrentIndex(index)
            self.qt.processEvents()
            target = label if index == 0 else sections.currentWidget().findChild(QGroupBox)
            with patch.object(QDialog, "exec", edit):
                QTest.mouseClick(target, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
            self.assertEqual(label.text(), edits[key])
        self.assertEqual(opened, list(edits))
        self.assertEqual(engineering.selected_case(), original)
        engineering.case_save_button.click()
        saved = engineering.selected_case()
        self.assertEqual({field: saved[field] for field in edits}, edits)
        self.assertEqual(saved["revision"], original["revision"] + 1)

    def test_description_fits_visible_text_and_case_name_click_leaves_id_read_only(self):
        window = self.window
        project = load_project(WORKING_PROJECT_PATH)
        project["test_cases"][0]["state"] = "In Work"
        window.replace_project(project, None)
        engineering = window.engineering
        engineering.open_cases(["TC-001"])
        self.qt.processEvents()
        scroll = engineering.case_description_scroll
        visible_text_height = engineering.case_description.heightForWidth(scroll.viewport().width())
        self.assertLessEqual(scroll.height(), max(28, visible_text_height + 4))

        with patch.object(QDialog, "exec") as dialog:
            QTest.mouseClick(engineering.case_id, Qt.MouseButton.LeftButton)
        dialog.assert_not_called()
        original = engineering.selected_case()

        def rename(dialog):
            editor = dialog.findChild(QLineEdit)
            self.assertEqual(editor.text(), original["title"])
            editor.setText(original["title"].replace("UnsupportedSession", "RejectDefaultSession"))
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
            return dialog.result()

        with patch.object(QDialog, "exec", rename):
            QTest.mouseClick(engineering.case_title, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
        self.assertIn("RejectDefaultSession", engineering.case_title.text())
        self.assertEqual(engineering.case_id.text(), "001")
        self.assertEqual(engineering.selected_case(), original)
        engineering.case_save_button.click()
        self.assertEqual(engineering.selected_case()["id"], "TC-001")
        self.assertEqual(engineering.selected_case()["title"], engineering.case_title.text())

    def test_case_filters_combine_and_keep_linked_case_navigation(self):
        from app.engineering import case_snapshot

        engineering = self.window.engineering
        table = engineering.case_table
        case = self.window.project["test_cases"][1]
        case.update(state="Approved", priority="High", category="Functional")
        case["runs"].append({"project": "DCM120", "verdict": "Pass", "build": "Bench build 42",
                             "timestamp": "2026-12-05", "actual": "", "evidence": "", "catalog": "",
                             "specification": case_snapshot(case)})
        engineering.refresh()
        id_filter, name, state, automation, priority, category, result, build = engineering.case_filters
        self.window.workspaces.setCurrentWidget(engineering.tests)
        self.qt.processEvents()
        self.assertFalse(id_filter.isVisible())
        button = engineering.case_filter_button
        header = table.horizontalHeader()
        last = table.columnCount() - 1
        self.assertTrue(button.isVisible())
        self.assertEqual((button.width(), button.height()), (24, 24))
        self.assertIs(button.parentWidget(), header.viewport())
        self.assertGreater(button.x(), header.sectionViewportPosition(last))
        self.assertLess(button.geometry().right(), header.sectionViewportPosition(last) + header.sectionSize(last))
        self.assertFalse(button.icon().isNull())
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        self.assertTrue(engineering.case_filter_menu.isVisible())
        self.assertTrue(id_filter.isVisible())
        QTest.mouseClick(id_filter, Qt.MouseButton.LeftButton)
        QTest.keyClicks(id_filter, "002")
        name.setText(case["title"].lower())
        state.setCurrentText("Approved")
        automation.setCurrentText(table.item(1, 3).text())
        priority.setCurrentText("High")
        category.setCurrentText("Functional")
        result.setCurrentText("Passed")
        build.setText("BUILD 42")

        def visible():
            return [table.item(row, 0).text() for row in range(table.rowCount()) if not table.isRowHidden(row)]

        self.assertEqual(visible(), ["002"])
        self.assertEqual(button.toolTip(), "Test case filters (8 active)")
        self.assertEqual(engineering.selected_case()["id"], "TC-002")
        engineering.case_filter_menu.close()
        self.assertFalse(id_filter.isVisible())
        self.assertEqual(visible(), ["002"])
        build.setText("other build")
        self.assertEqual(visible(), [])
        self.assertIsNone(engineering.selected_case())
        self.assertTrue(any("TC-002" in anchor for anchor in engineering.linked_case_anchors(case["requirements"][0])))
        engineering.open_cases(["TC-002"])
        self.assertEqual(engineering.selected_case()["id"], "TC-002")
        self.assertEqual(build.text(), "")
        self.assertEqual(len(visible()), 4)

    def test_case_detail_remains_open_when_saved_state_exits_filter(self):
        engineering = self.window.engineering
        cases = self.window.project["test_cases"]
        cases[0]["state"] = cases[1]["state"] = "In Work"
        engineering.refresh()
        self.window.workspaces.setCurrentWidget(engineering.tests)
        state_filter = engineering.case_filters[2]
        state_filter.setCurrentText("In Work")
        engineering.open_cases(["TC-001"])
        state = engineering.case_attribute_editors["state"]
        index = state.findText(READY_FOR_REVIEW)
        state.setCurrentIndex(index)
        state.activated.emit(index)
        engineering.case_save_button.click()
        self.assertIs(engineering.test_pages.currentWidget(), engineering.case_page)
        self.assertEqual(engineering.case_id.text(), "001")
        self.assertEqual(engineering.selected_case()["state"], READY_FOR_REVIEW)
        self.assertEqual(state_filter.currentText(), "In Work")
        self.assertTrue(engineering.case_table.isRowHidden(0))

        priority = engineering.case_attribute_editors["priority"]
        index = priority.findText("High")
        priority.setCurrentIndex(index)
        priority.activated.emit(index)
        engineering.case_save_button.click()
        self.assertEqual(engineering.selected_case()["priority"], "High")
        self.assertEqual(self.window.project["test_cases"][1]["id"], "TC-002")
        self.assertNotEqual(self.window.project["test_cases"][1].get("priority"), "High")
        engineering.show_case_list()
        self.assertIs(engineering.test_pages.currentWidget(), engineering.case_table)
        self.assertEqual(engineering.selected_case()["id"], "TC-002")
        self.assertEqual(state_filter.currentText(), "In Work")

    def test_test_header_controls_render_with_theme_padding_and_check_visible_cases(self):
        engineering = self.window.engineering
        table = engineering.case_table
        header_checkbox = engineering.case_select_all
        self.window.setStyleSheet("QToolButton { padding: 18px; }")
        self.window.workspaces.setCurrentWidget(engineering.tests)
        self.qt.processEvents()
        icon = engineering.case_filter_button.grab().toImage()
        self.assertTrue(any(icon.pixelColor(x, y).name() == ACCENT.lower()
                            for x in range(icon.width()) for y in range(icon.height())))
        self.assertTrue(header_checkbox.isVisible())
        option = QStyleOptionButton()
        option.initFrom(header_checkbox)
        indicator = header_checkbox.style().subElementRect(
            QStyle.SubElement.SE_CheckBoxIndicator, option, header_checkbox)

        def click_header():
            QTest.mouseClick(header_checkbox, Qt.MouseButton.LeftButton, pos=indicator.center())

        ids = [table.item(row, 0) for row in range(table.rowCount()) if not table.isRowHidden(row)]
        self.assertGreater(len(ids), 1)
        click_header()
        self.assertTrue(all(item.checkState() == Qt.CheckState.Checked for item in ids))
        ids[0].setCheckState(Qt.CheckState.Unchecked)
        self.assertEqual(header_checkbox.checkState(), Qt.CheckState.PartiallyChecked)
        click_header()
        self.assertEqual(header_checkbox.checkState(), Qt.CheckState.Checked)
        click_header()
        self.assertTrue(all(item.checkState() == Qt.CheckState.Unchecked for item in ids))
        engineering.case_filters[0].setText(ids[0].text())
        click_header()
        self.assertEqual(ids[0].checkState(), Qt.CheckState.Checked)
        self.assertTrue(all(item.checkState() == Qt.CheckState.Unchecked for item in ids[1:]))

    def test_bulk_edit_checked_cases_respects_filters_and_formal_review(self):
        window = self.window
        engineering = window.engineering
        table = engineering.case_table
        window.workspaces.setCurrentWidget(engineering.tests)
        engineering.test_actions_toggle.click()
        self.assertFalse(engineering.bulk_edit_button.isEnabled())
        for row in (0, 1):
            table.item(row, 0).setCheckState(Qt.CheckState.Checked)
        self.assertTrue(engineering.bulk_edit_button.isEnabled())
        original = copy.deepcopy(window.project["test_cases"])

        def bulk_edit(choices, *, selected, ecus=(), rejected=False):
            def edit(dialog):
                self.assertEqual(dialog.windowTitle(), f"Bulk edit ({selected} selected)")
                editors = dialog.findChildren(QComboBox)
                self.assertTrue(all(editor.currentText() == "Leave unchanged" for editor in editors))
                self.assertTrue(all(editor.findText("Approved") == -1 for editor in editors))
                checkboxes = dialog.findChildren(QCheckBox)
                if ecus:
                    dialog.show()
                    self.qt.processEvents()
                    compact_height = dialog.height()
                    self.assertLess(compact_height, 420)
                    self.assertTrue(all(not checkbox.isVisible() for checkbox in checkboxes))
                for option, value in choices:
                    editor = next(editor for editor in editors if editor.findText(option) >= 0)
                    editor.setCurrentText(value)
                if ecus:
                    QTest.qWait(20)
                    self.assertTrue(all(checkbox.isVisible() for checkbox in checkboxes))
                    self.assertGreater(dialog.height(), compact_height)
                    variant_mode = next(editor for editor in editors if editor.accessibleName() == "Project Variant change")
                    variant_mode.setCurrentText("Inherit from linked requirements")
                    QTest.qWait(20)
                    self.assertEqual(dialog.height(), compact_height)
                    variant_mode.setCurrentText("Set applicable ECUs")
                for checkbox in checkboxes:
                    if checkbox.text() in ecus:
                        self.assertTrue(checkbox.isEnabled())
                        checkbox.setChecked(True)
                buttons = dialog.findChild(QDialogButtonBox)
                buttons.button(QDialogButtonBox.StandardButton.Ok).click()
                if rejected:
                    self.assertTrue(any("save before editing" in label.text()
                                        for label in dialog.findChildren(QLabel)))
                    buttons.button(QDialogButtonBox.StandardButton.Cancel).click()
                else:
                    self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
                return dialog.result()

            with patch.object(QDialog, "exec", edit):
                engineering.bulk_edit_button.click()

        identifier_filter = engineering.case_filters[0]
        identifier_filter.setText("001")
        bulk_edit((("Unassigned", "High"),), selected=1)
        self.assertEqual(window.project["test_cases"][0]["priority"], "High")
        self.assertEqual(window.project["test_cases"][1], original[1])
        identifier_filter.clear()

        bulk_edit((("In Work", "In Work"), ("Auto-detect", "Manual"),
                   ("Unclassified", "Security"), ("From category", "Safety"),
                   ("Set applicable ECUs", "Set applicable ECUs")),
                  selected=2, ecus=("DCM120", "SCM110"))
        first, second = window.project["test_cases"][:2]
        self.assertEqual(first["revision"], original[0]["revision"] + 2)
        self.assertEqual(second["revision"], original[1]["revision"] + 1)
        for case in (first, second):
            self.assertEqual(case["state"], "In Work")
            self.assertEqual(case["automation_classification"], "Manual")
            self.assertEqual(case["category"], "Security")
            self.assertEqual(case["security_safety_relevance"], "Safety")
            self.assertEqual(case["project_variants"], ["DCM120", "SCM110"])
        self.assertEqual(window.project["test_cases"][2:], original[2:])

        bulk_edit((("Ready for review", "Ready for review"),), selected=2)
        submitted = copy.deepcopy(window.project["test_cases"])
        for case in submitted[:2]:
            self.assertEqual(case["state"], "Ready for review")
            self.assertEqual(case["formal_reviews"], [{"revision": case["revision"], "decisions": {}, "comments": []}])

        bulk_edit((("Unassigned", "Low"),), selected=2)
        for updated, prior in zip(window.project["test_cases"][:2], submitted[:2]):
            self.assertEqual(updated, dict(prior, priority="Low"))

        identifier_filter.setText("001")
        bulk_edit((("In Work", "In Work"),), selected=1)
        identifier_filter.clear()
        approved = window.project["test_cases"][1]
        approved["state"] = "Approved"
        approved["formal_reviews"][-1]["decisions"] = dict.fromkeys(engineering.case_review_editors, "Reviewed")
        engineering.refresh()
        before_rejected_edit = copy.deepcopy(window.project["test_cases"])
        bulk_edit((("In Work", "In Work"), ("Unassigned", "High")), selected=2, rejected=True)
        self.assertEqual(window.project["test_cases"], before_rejected_edit)
        bulk_edit((("In Work", "In Work"),), selected=2)
        bulk_edit((("Auto-detect", "Auto-detect"),
                   ("Inherit from linked requirements", "Inherit from linked requirements")), selected=2)
        for case in window.project["test_cases"][:2]:
            self.assertEqual(case["state"], "In Work")
            self.assertNotIn("automation_classification", case)
            self.assertNotIn("project_variants", case)
            self.assertEqual(len(case["formal_reviews"]), 1)
        bulk_edit((("New", "New"),), selected=2)
        self.assertEqual([case["state"] for case in window.project["test_cases"][:2]], ["New", "New"])
        bulk_edit((("Obsolete", "Obsolete"),), selected=2)
        self.assertEqual([case["state"] for case in window.project["test_cases"][:2]], ["Obsolete", "Obsolete"])
        with tempfile.TemporaryDirectory() as directory:
            window.path = Path(directory) / "bulk-test-cases.json"
            self.assertTrue(window.save())
            self.assertEqual(load_project(window.path)["test_cases"], window.project["test_cases"])

    def test_case_metadata_and_written_steps_survive_save(self):
        engineering = self.window.engineering
        engineering.open_cases(["TC-001"])

        def edit(dialog):
            ok = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
            if dialog.windowTitle() == "Edit test description":
                dialog.findChild(QPlainTextEdit).setPlainText("Verify the startup diagnostic response.")
            elif dialog.windowTitle() == "Edit postconditions":
                dialog.findChild(QPlainTextEdit).setPlainText("The bench remains in Default Session.")
            elif dialog.windowTitle() == "Edit test step":
                dialog.findChild(QPlainTextEdit).setPlainText("Record the active session.")
            elif dialog.windowTitle() == "Edit expected result":
                dialog.findChild(QPlainTextEdit).setPlainText("Session is Default.")
            else:
                step, expected = dialog.findChildren(QPlainTextEdit)
                step.setPlainText("Read the diagnostic session.")
                expected.setPlainText("Session identifier is available.")
            ok.click()
            return dialog.result()

        with patch.object(QDialog, "exec", edit):
            engineering.case_description.edit_requested.emit()
            engineering.case_postconditions.edit_requested.emit()
            for name, value in (("state", "In Work"), ("priority", "High"), ("category", "Safety")):
                editor = engineering.case_attribute_editors[name]
                editor.setCurrentText(value)
                editor.activated.emit(editor.currentIndex())
            engineering.case_sections.setCurrentIndex(engineering.case_steps_tab)
            editor = engineering.case_step_editor
            add = next(button for button in editor.findChildren(QPushButton) if button.text() == "Add step")
            add.click()
            add.click()
            editor.remove_button.click()
            self.qt.processEvents()
            position = editor.table.visualItemRect(editor.table.item(1, 1)).center()
            QTest.mouseClick(editor.table.viewport(), Qt.MouseButton.LeftButton, pos=position)
            self.assertEqual(editor.table.item(1, 2).text(), "Session identifier is available.")
            position = editor.table.visualItemRect(editor.table.item(1, 2)).center()
            QTest.mouseClick(editor.table.viewport(), Qt.MouseButton.LeftButton, pos=position)
            self.assertEqual(editor.table.item(1, 1).text(), "Record the active session.")
        engineering.case_save_button.click()
        self.assertEqual(engineering.case_table.item(0, 2).text(), "In Work")
        self.assertEqual(engineering.case_steps.item(1, 0).text(), "2")
        self.assertEqual(engineering.case_steps.item(1, 2).text(), "Session is Default.")
        self.assertIn("Default Session", engineering.case_postconditions.text())
        with tempfile.TemporaryDirectory() as directory:
            self.window.path = Path(directory) / "test-project.json"
            self.assertTrue(self.window.save())
            saved = load_project(self.window.path)["test_cases"][0]
        self.assertEqual((saved["state"], saved["priority"], saved["category"]), ("In Work", "High", "Safety"))
        self.assertEqual(saved["description"], "Verify the startup diagnostic response.")
        self.assertEqual(saved["procedure_steps"][1], {"title": "Record the active session.",
                                                       "expected": "Session is Default."})

    def test_automated_request_and_response_cells_edit_independently(self):
        window = self.window
        project = load_project(WORKING_PROJECT_PATH)
        project["test_cases"][0]["state"] = "In Work"
        window.replace_project(project, None)
        engineering = window.engineering
        engineering.open_cases(["TC-001"])
        engineering.case_sections.setCurrentIndex(engineering.case_secondary_tab)
        self.qt.processEvents()
        table = engineering.case_secondary_steps
        original = engineering.selected_case()["automation_steps"][1]

        def edit(dialog):
            fields = dialog.findChildren(QLineEdit)
            if dialog.windowTitle() == "Automated step":
                self.assertEqual(fields[1].text(), original["request"])
                self.assertTrue(fields[2].isHidden())
                fields[1].setText("22 F1 51 00")
            else:
                self.assertEqual(dialog.windowTitle(), "Edit expected response")
                self.assertEqual(len(fields), 1)
                self.assertEqual(fields[0].text(), original["expected"])
                fields[0].setText("7F 22 13")
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
            return dialog.result()

        with patch.object(QDialog, "exec", edit):
            QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton,
                             pos=table.visualItemRect(table.item(1, 1)).center())
            self.assertEqual(engineering.case_draft["automation_steps"][1]["expected"], original["expected"])
            QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton,
                             pos=table.visualItemRect(table.item(1, 2)).center())

        self.assertEqual(engineering.selected_case()["automation_steps"][1], original)
        self.assertEqual(engineering.case_draft["automation_steps"][1],
                         dict(original, request="22 F1 51 00", expected="7F 22 13"))
        engineering.case_save_button.click()
        self.assertEqual(engineering.selected_case()["automation_steps"][1]["expected"], "7F 22 13")

    def test_approved_case_stays_read_only_until_in_work_is_saved(self):
        engineering = self.window.engineering
        self.window.project["test_cases"][0]["state"] = "Approved"
        engineering.refresh()
        engineering.open_cases(["TC-001"])
        state = engineering.case_attribute_editors["state"]

        def set_state(value):
            state.setCurrentText(value)
            state.activated.emit(state.currentIndex())

        approved = engineering.selected_case()
        self.assertEqual(approved["state"], "Approved")
        self.assertFalse(engineering.case_title.editable)
        self.assertFalse(engineering.case_variant_button.isEnabled())
        self.assertFalse(engineering.case_attribute_editors["priority"].isEnabled())
        self.assertTrue(all(not button.isEnabled() for button in engineering.case_requirement_buttons))
        self.assertFalse(state.model().item(state.findText("Obsolete")).isEnabled())
        self.assertTrue(state.view().isRowHidden(state.findText("Obsolete")))
        set_state("Obsolete")
        self.assertIsNone(engineering.case_draft)
        self.assertEqual(state.currentText(), "Approved")
        with self.assertRaisesRegex(ValueError, "In Work"):
            engineering._stage_case(dict(approved, title="Forbidden edit"))

        engineering.case_sections.setCurrentIndex(engineering.case_steps_tab)
        self.qt.processEvents()
        editor = engineering.case_step_editor
        self.assertFalse(editor.add_button.isEnabled())
        self.assertFalse(editor.remove_button.isEnabled())
        position = editor.table.visualItemRect(editor.table.item(0, 1)).center()
        with patch.object(QDialog, "exec") as dialog:
            QTest.mouseClick(editor.table.viewport(), Qt.MouseButton.LeftButton, pos=position)
            engineering.case_title.edit_requested.emit()
        dialog.assert_not_called()

        engineering.case_sections.setCurrentIndex(0)
        set_state("In Work")
        self.assertEqual(engineering.case_draft["state"], "In Work")
        self.assertFalse(engineering.case_title.editable)
        self.assertFalse(editor.add_button.isEnabled())
        engineering.case_save_button.click()
        self.assertEqual(engineering.selected_case()["state"], "In Work")
        self.assertEqual(engineering.selected_case()["revision"], approved["revision"] + 1)
        self.assertTrue(engineering.case_title.editable)
        self.assertTrue(editor.add_button.isEnabled())
        available = {state.itemText(index) for index in range(state.count()) if not state.view().isRowHidden(index)}
        self.assertEqual(available, {"New", "In Work", "Ready for review", "Obsolete"})
        set_state("New")
        engineering.case_save_button.click()
        self.assertEqual(engineering.selected_case().get("state", "New"), "New")
        set_state("Obsolete")
        engineering.case_save_button.click()
        self.assertEqual(engineering.selected_case()["state"], "Obsolete")

    def test_formal_review_requires_three_decisions_on_the_same_revision(self):
        window = self.window
        engineering = window.engineering
        engineering.open_cases(["TC-001"])
        state = engineering.case_attribute_editors["state"]
        reviews = engineering.case_review_editors

        def choose(editor, value):
            editor.setCurrentText(value)
            editor.activated.emit(editor.currentIndex())

        def change_state(value):
            choose(state, value)
            engineering.case_save_button.click()

        for skipped in ("Ready for review", "Approved"):
            choose(state, skipped)
            self.assertIsNone(engineering.case_draft)
            self.assertEqual(state.currentText(), "New")

        change_state("In Work")
        choose(state, "Ready for review")
        self.assertFalse(any(editor.isEnabled() for editor in reviews.values()))
        engineering.case_save_button.click()
        engineering.case_sections.setCurrentIndex(engineering.case_review_tab)
        submitted_revision = engineering.selected_case()["revision"]
        self.assertEqual(state.currentText(), "Ready for review")
        self.assertTrue(engineering.case_title.editable)
        self.assertTrue(engineering.case_step_editor.add_button.isEnabled())
        self.assertTrue(all(editor.isEnabled() for editor in reviews.values()))

        choose(reviews["embedded_engineer"], "Reviewed")
        choose(reviews["test_engineer"], "Reviewed")
        choose(reviews["owner"], "Rejected")

        comments = iter(("Clarify the expected response.\nInclude the byte count.", "Keep the session setup explicit."))

        def add_comment(dialog):
            dialog.findChild(QPlainTextEdit).setPlainText(next(comments))
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
            return dialog.result()

        with patch.object(QDialog, "exec", add_comment):
            engineering.case_review_comment_button.click()
            engineering.case_review_comment_button.click()

        def displayed_comments():
            container = engineering.case_review_comments.parentWidget()
            return "\n".join(label.text() for label in container.findChildren(QLabel))

        def delete_first_comment():
            container = engineering.case_review_comments.parentWidget()
            button = next(button for button in container.findChildren(QPushButton)
                          if button.accessibleName() == f"Delete comment 1 from revision {submitted_revision}")
            button.click()

        engineering.case_save_button.click()
        self.assertEqual(state.currentText(), "Ready for review")
        self.assertEqual(engineering.selected_case()["revision"], submitted_revision)
        self.assertIn("Include the byte count.", displayed_comments())
        with tempfile.TemporaryDirectory() as directory:
            window.path = Path(directory) / "review.json"
            self.assertTrue(window.save())
            path = window.path
            window.replace_project(load_project(path), path)
            engineering.open_cases(["TC-001"])
            self.assertEqual(reviews["owner"].currentText(), "Rejected")

            def edit_description(dialog):
                dialog.findChild(QPlainTextEdit).setPlainText("Clarify the response and byte count.")
                dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
                return dialog.result()

            reviewed = copy.deepcopy(engineering.selected_case()["formal_reviews"])
            with patch.object(QDialog, "exec", edit_description):
                engineering.case_description.edit_requested.emit()
            choose(engineering.case_attribute_editors["priority"], "High")
            engineering.case_save_button.click()
            edited = engineering.selected_case()
            self.assertEqual(edited["description"], "Clarify the response and byte count.")
            self.assertEqual(edited["priority"], "High")
            self.assertEqual(edited["state"], "Ready for review")
            self.assertEqual(edited["revision"], submitted_revision)
            self.assertEqual(edited["formal_reviews"], reviewed)

            change_state("In Work")
            self.assertTrue(engineering.case_title.editable)
            change_state("Ready for review")
            self.assertTrue(all(editor.currentText() == "Pending" for editor in reviews.values()))
            self.assertIn("Include the byte count.", displayed_comments())
            delete_first_comment()
            self.assertNotIn("Include the byte count.", displayed_comments())
            engineering.case_cancel_button.click()
            self.assertIn("Include the byte count.", displayed_comments())
            revised = engineering.selected_case()["revision"]
            self.assertGreater(revised, submitted_revision)
            choose(reviews["embedded_engineer"], "Reviewed")
            choose(reviews["test_engineer"], "Reviewed")
            engineering.case_save_button.click()
            self.assertEqual(state.currentText(), "Ready for review")
            choose(reviews["owner"], "Reviewed")
            engineering.case_save_button.click()
            self.assertEqual(state.currentText(), "Ready for review")
            self.assertTrue(window.save())
            self.assertEqual(load_project(path)["test_cases"][0]["state"], "Ready for review")
            change_state("Approved")
            self.assertEqual(state.currentText(), "Approved")
            self.assertEqual(engineering.selected_case()["revision"], revised)
            self.assertFalse(any(editor.isEnabled() for editor in reviews.values()))
            self.assertTrue(window.save())
            delete_first_comment()
            self.assertNotIn("Include the byte count.", displayed_comments())
            self.assertIn("Keep the session setup explicit.", displayed_comments())
            engineering.case_save_button.click()
            self.assertTrue(window.save())
            saved = load_project(path)["test_cases"][0]

        self.assertEqual(saved["state"], "Approved")
        self.assertEqual(saved["revision"], revised)
        first, final = saved["formal_reviews"]
        self.assertEqual(first["comments"], ["Keep the session setup explicit."])
        self.assertEqual(first["decisions"]["owner"], "Rejected")
        self.assertEqual(final["decisions"], dict.fromkeys(reviews, "Reviewed"))

    def test_add_case_still_accepts_an_initial_written_step(self):
        engineering = self.window.engineering

        def create(dialog):
            if dialog.windowTitle() == "Add test case":
                fields = dialog.findChildren(QLineEdit)
                self.assertTrue(fields[0].isReadOnly())
                fields[1].setText("New fixture case")
                dialog.findChildren(QPlainTextEdit)[1].setPlainText("Bench ready.")
                editors = dialog.findChildren(TestStepsEditor)
                written = next(editor for editor in editors if not editor.automated)
                written.edit_step(new=True)
            else:
                step, expected = dialog.findChildren(QPlainTextEdit)
                step.setPlainText("Read the fixture.")
                expected.setPlainText("Reading is available.")
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
            return dialog.result()

        with patch.object(QDialog, "exec", create):
            engineering.add_case()
        case = engineering.selected_case()
        self.assertEqual(case["title"], "New fixture case")
        self.assertEqual(case["procedure_steps"], [{"title": "Read the fixture.", "expected": "Reading is available."}])

    def test_invalid_open_retains_current_document(self):
        baseline = copy.deepcopy(self.window.project)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "invalid.json"
            path.write_text('{"schema_version": 300}', encoding="utf-8")
            with patch("app.gui.QFileDialog.getOpenFileName", return_value=(str(path), "")), patch.object(self.window, "show_error"):
                self.window.open_project()
        self.assertEqual(self.window.project, baseline)


if __name__ == "__main__":
    unittest.main()
