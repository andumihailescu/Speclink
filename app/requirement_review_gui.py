"""Formal review of Diagnostic and Communication requirements."""

import copy
from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QScrollArea,
    QTabWidget, QTextBrowser, QVBoxLayout, QWidget,
)

from .engineering import FORMAL_REVIEWERS, READY_FOR_REVIEW, REVIEW_DECISIONS, all_reviews_complete
from .engineering_gui import _edit
from .icons import action_button
from .model import apply_requirement_review
from .requirement_images import requirement_image_html


class RequirementReviewDialog(QDialog):
    def __init__(self, owner, row, formatted_contents=""):
        super().__init__(owner)
        self.setWindowTitle(f"Formal review · Requirement {row['id']}")
        self.resize(690, 480)
        self.row = row
        self.reviews = copy.deepcopy(row.get("formal_reviews", []))
        self.reviewing = row["state"] == READY_FOR_REVIEW
        dialog_layout = QVBoxLayout(self)
        tabs = QTabWidget()
        dialog_layout.addWidget(tabs, 1)
        panel = QWidget()
        layout = QVBoxLayout(panel)
        tabs.addTab(panel, "Formal review")
        preview = QTextBrowser()
        preview.setOpenLinks(False)
        title = f"<h3>{escape(row['title'])}</h3>" if "title" in row else ""
        contents = formatted_contents or escape(row["contents"]).replace("\n", "<br>")
        preview.setHtml(title + contents + requirement_image_html(row.get("images", []), 540))
        for field, label in (("acceptance", "Acceptance criteria"), ("source", "Sources")):
            if row.get(field):
                preview.append(f"<h3>{label}</h3>" + escape(row[field]).replace("\n", "<br>"))
        tabs.addTab(preview, "Requirement")
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.round_selector = QComboBox()
        self.round_selector.setAccessibleName("Review round")
        for review in reversed(self.reviews):
            self.round_selector.addItem(f"Revision {review['revision']}")
        self.round_selector.setEnabled(bool(self.reviews))
        form = QFormLayout()
        form.addRow("Review round", self.round_selector)
        self.editors = {}
        for reviewer, label in FORMAL_REVIEWERS.items():
            editor = QComboBox()
            editor.setAccessibleName(f"{label} review")
            editor.addItem("Pending")
            editor.model().item(0).setEnabled(False)
            editor.addItems(REVIEW_DECISIONS)
            editor.activated.connect(lambda _index, role=reviewer: self._update_decision(role))
            form.addRow(label, editor)
            self.editors[reviewer] = editor
        layout.addLayout(form)

        self.add_comment = action_button("Add comment", "plus", "Record the owner's requested changes.")
        self.add_comment.clicked.connect(self._add_comment)
        layout.addWidget(self.add_comment, 0, Qt.AlignmentFlag.AlignLeft)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        comments = QWidget()
        self.comments = QVBoxLayout(comments)
        self.comments.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(comments)
        layout.addWidget(scroll, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.save_button = buttons.button(QDialogButtonBox.StandardButton.Save)
        dialog_layout.addWidget(buttons)
        self.round_selector.currentIndexChanged.connect(self._render)
        self._render()

    def _selected_round(self):
        index = self.round_selector.currentIndex()
        return self.reviews[-1 - index] if index >= 0 else None

    def _render(self):
        review = self._selected_round()
        active = self.reviewing and self.round_selector.currentIndex() == 0
        decisions = review["decisions"] if review else {}
        for reviewer, editor in self.editors.items():
            editor.setCurrentText(decisions.get(reviewer, "Pending"))
            editor.setEnabled(active)
        self.add_comment.setEnabled(active)
        self.save_button.setEnabled(self.reviews != self.row.get("formal_reviews", []))

        if active and all_reviews_complete(decisions):
            status = "All three reviews are complete. Save these decisions, then the Owner can set State to Released."
        elif active and "Rejected" in decisions.values():
            status = "A reviewer rejected this revision. Update the requirement and record the next decision."
        elif active:
            status = "Record a decision for each reviewer."
        elif review:
            status = f"Viewing review decisions for revision {review['revision']}."
        else:
            status = "Set the requirement State to Ready for review to begin formal review."
        self.status.setText(status)

        while self.comments.count():
            widget = self.comments.takeAt(0).widget()
            widget.setParent(None)
            widget.deleteLater()
        for index, comment in reversed(list(enumerate(review["comments"] if review else []))):
            entry = QWidget()
            line = QHBoxLayout(entry)
            line.setContentsMargins(0, 0, 0, 0)
            text = QLabel(f"Owner · Revision {review['revision']}\n{comment}")
            text.setTextFormat(Qt.TextFormat.PlainText)
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            text.setWordWrap(True)
            line.addWidget(text, 1)
            delete = action_button("Delete", "trash", "Remove this comment when you save the review.")
            delete.setAccessibleName(f"Delete comment {index + 1} from revision {review['revision']}")
            delete.clicked.connect(lambda _checked, comment_index=index: self._delete_comment(comment_index))
            line.addWidget(delete, 0, Qt.AlignmentFlag.AlignTop)
            self.comments.addWidget(entry)
        if not self.comments.count():
            self.comments.addWidget(QLabel("No review comments."))

    def _update_decision(self, reviewer):
        editor = self.editors[reviewer]
        decision = editor.currentText()
        if editor.isEnabled() and decision in REVIEW_DECISIONS:
            self._selected_round()["decisions"][reviewer] = decision
            self._render()

    def _add_comment(self):
        def save(values):
            comment = values["comment"]
            if not comment:
                raise ValueError("Enter the requested changes.")
            self._selected_round()["comments"].append(comment)
            self._render()

        _edit(self, "Add review comment", [("comment", "Requested changes", "", "multiline")], save)

    def _delete_comment(self, index):
        del self._selected_round()["comments"][index]
        self._render()

    def updated_requirement(self):
        return apply_requirement_review(self.row, self.reviews)
