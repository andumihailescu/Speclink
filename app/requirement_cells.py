"""Wrap requirement text at the same width when measuring and painting cells."""

from math import ceil

from PySide6.QtCore import Qt
from PySide6.QtGui import QAbstractTextDocumentLayout, QColor, QPalette, QTextDocument, QTextOption
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem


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
