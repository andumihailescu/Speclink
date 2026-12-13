"""Bundled desktop UI assets."""

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QLineF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QPushButton


ASSETS = Path(__file__).with_name("assets")
APP_ICON = ASSETS / "speclink.ico"
ACCENT = "#76ABAE"
BUTTON_SIZE = 16


TEST_RESULT_COLORS = {
    "Pass": "#75F18A",
    "Fail": "#FF616E",
    "Blocked": "#FF616E",
    "Inconclusive": "#CB9864",
    None: ACCENT,
}


@lru_cache(maxsize=None)
def test_result_icon(verdict):
    icon = QIcon()
    for scale in (1, 2):
        size = BUTTON_SIZE * scale
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        with QPainter(pixmap) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.scale(scale, scale)
            color = QColor("#89959D" if verdict is None else TEST_RESULT_COLORS[verdict])
            painter.setPen(QPen(color, 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawEllipse(QRectF(1.75, 1.75, 12.5, 12.5))
            if verdict == "Pass":
                painter.drawLine(QLineF(4.5, 8, 7, 10.5))
                painter.drawLine(QLineF(7, 10.5, 11.5, 5.75))
            elif verdict == "Fail":
                painter.drawLine(QLineF(5.5, 5.5, 10.5, 10.5))
                painter.drawLine(QLineF(5.5, 10.5, 10.5, 5.5))
            elif verdict == "Blocked":
                painter.drawLine(QLineF(4.75, 8, 11.25, 8))
            elif verdict == "Inconclusive":
                font = painter.font()
                font.setPixelSize(10)
                font.setBold(True)
                painter.setFont(font)
                painter.drawText(QRectF(2, 1.75, 12, 12), Qt.AlignmentFlag.AlignCenter, "?")
        pixmap.setDevicePixelRatio(scale)
        icon.addPixmap(pixmap)
    return icon


@lru_cache(maxsize=None)
def action_icon(name, *, family="tabler", color=ACCENT):
    renderer = QSvgRenderer(str(ASSETS / family / f"{name}.svg"))
    icon = QIcon()
    for scale in (1, 2):
        size = BUTTON_SIZE * scale
        for mode, tint in (
            (QIcon.Mode.Normal, color),
            (QIcon.Mode.Disabled, "#879297"),
            (QIcon.Mode.Selected, color),
        ):
            pixmap = QPixmap(size, size)
            pixmap.fill(Qt.GlobalColor.transparent)
            with QPainter(pixmap) as painter:
                renderer.render(painter)
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
                painter.fillRect(pixmap.rect(), QColor(tint))
            pixmap.setDevicePixelRatio(scale)
            icon.addPixmap(pixmap, mode)
    return icon


def action_button(label, name, description, *, family="tabler"):
    button = QPushButton(label)
    button.setProperty("actionButton", True)
    button.setIcon(action_icon(name, family=family))
    button.setIconSize(QSize(BUTTON_SIZE, BUTTON_SIZE))
    button.setToolTip(description)
    return button


@lru_cache(maxsize=1)
def _technical_font_family():
    font_id = QFontDatabase.addApplicationFont(str(ASSETS / "plex-mono" / "IBMPlexMono-Regular.ttf"))
    families = QFontDatabase.applicationFontFamilies(font_id)
    return families[0] if families else QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()


def technical_data_font(base_font):
    font = QFont(base_font)
    font.setFamily(_technical_font_family())
    return font


def style_technical_input(field):
    field.setStyleSheet(f'QLineEdit {{ font-family: "{_technical_font_family()}"; }}')
