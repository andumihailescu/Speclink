"""Wrap requirement text at the same width when measuring and painting cells."""

from math import ceil

from PySide6.QtCore import QPersistentModelIndex, Qt
from PySide6.QtGui import QAbstractTextDocumentLayout, QColor, QPalette, QTextDocument, QTextOption
from PySide6.QtWidgets import (QAbstractItemDelegate, QApplication, QComboBox, QHeaderView, QStyle,
                               QStyledItemDelegate, QStyleOptionViewItem, QTableWidget, QTableWidgetItem)

from .model import COLUMNS


STATE_COLUMN = next(index for index, (field, _) in enumerate(COLUMNS) if field == "state")
CHECK_COLUMN = len(COLUMNS)
VARIANTS_COLUMN = next(index for index, (field, _) in enumerate(COLUMNS) if field == "project_variants")


class CheckRangeTable(QTableWidget):
    def __init__(self, columns, check_column):
        super().__init__(0, columns)
        self._check_column = check_column
        self._check_anchor = QPersistentModelIndex()

    def mouseReleaseEvent(self, event):
        index = QPersistentModelIndex(self.indexAt(event.position().toPoint()))
        before = index.data(Qt.ItemDataRole.CheckStateRole)
        super().mouseReleaseEvent(event)
        if (event.button() != Qt.MouseButton.LeftButton or index.column() != self._check_column
                or before is None or before == index.data(Qt.ItemDataRole.CheckStateRole)):
            return

        anchor = self._check_anchor
        if (not event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                or not anchor.isValid() or self.isRowHidden(anchor.row())):
            self._check_anchor = index
            return

        state = self.item(anchor.row(), self._check_column).checkState()
        start, end = sorted((anchor.row(), index.row()))
        for row in range(start, end + 1):
            item = self.item(row, self._check_column)
            if item is not None and not self.isRowHidden(row) and item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                item.setCheckState(state)


def position_requirement_check_column(table):
    header = table.horizontalHeader()
    header.moveSection(header.visualIndex(CHECK_COLUMN), 0)
    header.setSectionResizeMode(CHECK_COLUMN, QHeaderView.ResizeMode.Fixed)
    table.setColumnWidth(CHECK_COLUMN, 34)


def requirement_checkbox(identifier, checked_ids):
    item = QTableWidgetItem()
    item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable)
    item.setToolTip(f"Select entry {identifier}")
    item.setData(Qt.ItemDataRole.UserRole, identifier)
    item.setCheckState(Qt.CheckState.Checked if identifier in checked_ids else Qt.CheckState.Unchecked)
    return item


def update_requirement_check(item, checked_ids):
    identifier = item.data(Qt.ItemDataRole.UserRole)
    if item.checkState() == Qt.CheckState.Checked:
        checked_ids.add(identifier)
    else:
        checked_ids.discard(identifier)


class WrappedRequirementDelegate(QStyledItemDelegate):
    @staticmethod
    def _text_rect(option):
        area = option.widget.style().subElementRect(QStyle.SubElement.SE_ItemViewItemText, option, option.widget)
        return area.adjusted(4, 3, -4, -3)

    @staticmethod
    def _document(option, width):
        document = QTextDocument()
        document.setDefaultFont(option.font)
        document.setDocumentMargin(0)
        layout = document.defaultTextOption()
        layout.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setAlignment(option.displayAlignment & Qt.AlignmentFlag.AlignHorizontal_Mask)
        document.setDefaultTextOption(layout)
        document.setPlainText(option.text)
        document.setTextWidth(max(1, width))
        return document

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        cell = QStyleOptionViewItem(option)
        self.initStyleOption(cell, index)
        if cell.widget is not None and cell.text and cell.rect.width() > 0:
            area = self._text_rect(cell)
            document = self._document(cell, area.width())
            size.setHeight(max(size.height(), ceil(document.size().height()) + 6))
        return size

    def paint(self, painter, option, index):
        cell = QStyleOptionViewItem(option)
        self.initStyleOption(cell, index)
        selected = bool(cell.state & QStyle.StateFlag.State_Selected)
        background = index.data(Qt.ItemDataRole.BackgroundRole)
        tinted = background is not None and not selected
        if not cell.text:
            if tinted:
                painter.fillRect(cell.rect, background)
            else:
                super().paint(painter, option, index)
            return

        area = self._text_rect(cell)
        document = self._document(cell, area.width())
        color = cell.palette.color(QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text)
        painter.save()
        if tinted:
            # The Material style overrides the item brush on heading rows.
            painter.fillRect(cell.rect, background)
            color = QColor("#F4F6F7")
        else:
            cell.text = ""
            cell.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, cell, painter, cell.widget)

        context = QAbstractTextDocumentLayout.PaintContext()
        context.palette.setColor(QPalette.ColorRole.Text, color)
        painter.setClipRect(cell.rect, Qt.ClipOperation.IntersectClip)
        painter.translate(area.x(), area.y() + max(0, (area.height() - document.size().height()) / 2))
        document.documentLayout().draw(painter, context)
        painter.restore()


class RequirementsDelegate(WrappedRequirementDelegate):
    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if index.column() == VARIANTS_COLUMN:
            inherited_variants = index.data(Qt.ItemDataRole.UserRole)
            if inherited_variants and not option.text.strip():
                option.text = inherited_variants
                option.font.setItalic(True)


class ChoiceEditor(RequirementsDelegate):
    def __init__(self, choices, parent):
        super().__init__(parent)
        self.choices = choices

    def createEditor(self, parent, option, index):
        editor = QComboBox(parent)
        choices = index.data(Qt.ItemDataRole.UserRole) or self.choices
        editor.addItems(choices)

        def accept():
            self.commitData.emit(editor)
            self.closeEditor.emit(editor, QAbstractItemDelegate.EndEditHint.NoHint)

        editor.activated.connect(accept)
        return editor

    def setEditorData(self, editor, index):
        editor.setCurrentText(index.data(Qt.ItemDataRole.EditRole))

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentText(), Qt.ItemDataRole.EditRole)


def open_state_dropdown(table, row, column):
    if column != STATE_COLUMN:
        return
    item = table.item(row, column)
    if item is not None and item.flags() & Qt.ItemFlag.ItemIsEditable:
        table.editItem(item)
        editor = QApplication.focusWidget()
        if isinstance(editor, QComboBox) and editor.parent() is table.viewport():
            editor.showPopup()
