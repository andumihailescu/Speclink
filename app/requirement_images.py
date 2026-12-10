"""Portable requirement image attachments and bounded previews."""

import base64
from html import escape
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QSize, Qt
from PySide6.QtGui import QImageReader, QPixmap
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QListWidget,
    QMessageBox, QVBoxLayout,
)

from .icons import action_button
from .model import REQUIREMENT_IMAGE_MAX_EDGE, requirement_image_data


def _image_dimensions(images):
    return [(image, *requirement_image_data(image)[1:]) for image in images]


def _image_html(images, width):
    parts = []
    for image, pixel_width, pixel_height in images:
        scale = min(1.0, max(1, width) / pixel_width, 240 / pixel_height)
        name = escape(image["name"])
        parts.append(f'<p><img src="data:image/png;base64,{image["png"]}" '
                     f'width="{max(1, round(pixel_width * scale))}" height="{max(1, round(pixel_height * scale))}" '
                     f'alt="{name}"><br>{name}</p>')
    return "".join(parts)


def requirement_image_html(images, width):
    return _image_html(_image_dimensions(images), width)


class RequirementContentsPreview(QLabel):
    def __init__(self, contents, images, width, *, byte_table=False):
        super().__init__()
        self.contents = contents
        self.images = _image_dimensions(images)
        self.preview_width = None
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setWordWrap(True)
        self.setStyleSheet("QLabel { padding: 0; margin: 0; }")
        self.setMargin(5)
        self.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.minimum_table_width = 0
        if byte_table:
            self.setText(contents)
            self.minimum_table_width = self.minimumSizeHint().width()
        self.set_preview_width(width)

    def set_preview_width(self, width):
        width = min(max(1, width), 520)
        if self.preview_width != width:
            self.preview_width = width
            self.setText(self.contents + _image_html(self.images, width))


def _load_attachment(path):
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    size = reader.size()
    if not size.isValid():
        raise ValueError(f"{Path(path).name}: {reader.errorString()}")
    if max(size.width(), size.height()) > REQUIREMENT_IMAGE_MAX_EDGE:
        reader.setScaledSize(size.scaled(QSize(REQUIREMENT_IMAGE_MAX_EDGE, REQUIREMENT_IMAGE_MAX_EDGE),
                                        Qt.AspectRatioMode.KeepAspectRatio))
    image = reader.read()
    if image.isNull():
        raise ValueError(f"{Path(path).name}: {reader.errorString()}")
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise ValueError(f"Could not encode {Path(path).name} as PNG.")
    attachment = {"name": Path(path).name, "png": base64.b64encode(bytes(buffer.data())).decode("ascii")}
    requirement_image_data(attachment)
    return attachment


class RequirementImagesDialog(QDialog):
    def __init__(self, parent, row):
        super().__init__(parent)
        self.setWindowTitle(f"Images for entry {row['id']}")
        self.resize(710, 425)
        self.images = list(row.get("images", []))
        editable = row["state"] != "Released"
        layout = QVBoxLayout(self)
        body = QHBoxLayout()
        self.images_list = QListWidget()
        self.images_list.setAccessibleName("Attached images")
        self.images_list.setMaximumWidth(195)
        body.addWidget(self.images_list)
        self.preview = QLabel("No image selected")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body.addWidget(self.preview, 1)
        layout.addLayout(body, 1)
        self.images_list.currentRowChanged.connect(self._show_image)
        if editable:
            tools = QHBoxLayout()
            add = action_button("Add images", "plus", "Attach images to this entry.")
            add.clicked.connect(self._add_images)
            self.remove = action_button("Remove image", "trash", "Remove the selected attachment.")
            self.remove.clicked.connect(self._remove_image)
            tools.addWidget(add)
            tools.addWidget(self.remove)
            tools.addStretch()
            layout.addLayout(tools)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        else:
            self.remove = None
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._refresh_images(0)

    def _refresh_images(self, selection):
        self.images_list.clear()
        self.images_list.addItems([image["name"] for image in self.images])
        self.images_list.setCurrentRow(min(selection, len(self.images) - 1))
        self._show_image(self.images_list.currentRow())

    def _show_image(self, index):
        selected = 0 <= index < len(self.images)
        if self.remove is not None:
            self.remove.setEnabled(selected)
        if not selected:
            self.preview.setText("No image selected")
            return
        png, _, _ = requirement_image_data(self.images[index])
        pixmap = QPixmap()
        if not pixmap.loadFromData(png, "PNG"):
            self.preview.setText("Image could not be displayed")
            return
        if pixmap.width() > 480 or pixmap.height() > 330:
            pixmap = pixmap.scaled(480, 330, Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
        self.preview.setPixmap(pixmap)

    def _add_images(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Add requirement images", "", "Images (*.png *.jpg *.jpeg *.bmp *.webp)")
        if not paths:
            return
        try:
            attachments = [_load_attachment(path) for path in paths]
        except ValueError as error:
            QMessageBox.warning(self, "Image could not be added", str(error))
            return
        first = len(self.images)
        self.images.extend(attachments)
        self._refresh_images(first)

    def _remove_image(self):
        index = self.images_list.currentRow()
        if index >= 0:
            del self.images[index]
            self._refresh_images(index)
