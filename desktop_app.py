#!/usr/bin/env python3
"""Native desktop client for the Brotherhood Socket.IO chat server."""
import base64
import mimetypes
import os
import sys
import threading
from urllib.parse import urlparse

import socketio
from PySide6.QtCore import QObject, Qt, Signal, QTimer
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

MAX_IMAGE_SIZE = 5 * 1024 * 1024
MAX_VIDEO_SIZE = 100 * 1024 * 1024
DEFAULT_SERVER_URL = ""
class ClientSignals(QObject):
    connected = Signal()
    disconnected = Signal()
    connection_error = Signal(str)
    message = Signal(object)
    room_joined = Signal(object)
    room_error = Signal(str)


class ChatClient:
    ###Khởi tạo Socket.IO client và đăng ký các sự kiện.
    def __init__(self, signals):
        self.signals = signals
        self.socket = socketio.Client(
            reconnection=True,
            reconnection_attempts=0,
            logger=False,
            engineio_logger=False,
        )
        self.socket.on("connect", lambda: self.signals.connected.emit())
        self.socket.on("disconnect", lambda: self.signals.disconnected.emit())
        self.socket.on("message", lambda data: self.signals.message.emit(data))
        self.socket.on("room_joined", lambda data: self.signals.room_joined.emit(data))
        self.socket.on(
            "room_error",
            lambda data: self.signals.room_error.emit(data.get("message", "Lỗi phòng chat.")),
        )

    ###Kết nối server trên luồng riêng để không chặn giao diện.
    def connect(self, server_url, name):
        threading.Thread(
            target=self._connect,
            args=(server_url, name),
            name="chat-server-connection",
            daemon=True,
        ).start()

    ###Gửi tên người dùng khi bắt đầu phiên Socket.IO
    def _connect(self, server_url, name):
        try:
            self.socket.connect(
                server_url,
                auth={"name": name},
                wait_timeout=15,
            )
        except Exception as error:
            self.signals.connection_error.emit(str(error))

    ###Gửi sự kiện khi kết nối còn hoạt động.
    def emit(self, event, data, callback=None):
        if self.socket.connected:
            self.socket.emit(event, data, callback=callback)

    ###Ngắt kết nối Socket.IO hiện tại.
    def disconnect(self):
        if self.socket.connected:
            self.socket.disconnect()


class ChatMessage(QWidget):
    def __init__(
        self,
        text,
        own=False,
        system=False,
        media_bytes=None,
        media_name=None,
        media_type=None,
    ):
        ###Tạo một dòng tin nhắn hoặc tệp media trong giao diện.
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 3, 0, 3)

        message_content = QWidget()
        message_content.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        message_content.setMaximumWidth(720)
        content = QVBoxLayout(message_content)
        content.setContentsMargins(0, 0, 0, 0)
        content.setSpacing(6)

        text_row = QHBoxLayout()
        text_row.setContentsMargins(0, 0, 0, 0)
        if system:
            display_text = f"[SYSTEM] {text}"
        else:
            display_text = text
            if not own:
                marker = QLabel(">")
                marker.setObjectName("peerMessageMarker")
                text_row.addWidget(marker, alignment=Qt.AlignmentFlag.AlignTop)

        label = QLabel(display_text)
        label.setObjectName("messageText")
        label.setProperty("kind", "system" if system else "own" if own else "other")
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        if system:
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        text_row.addWidget(label, 1)
        content.addLayout(text_row)

        if media_bytes:
            media_status = QLabel()
            media_status.setTextFormat(Qt.TextFormat.PlainText)
            media_status.hide()

            def download_media():
                path, _ = QFileDialog.getSaveFileName(
                    self,
                    "Lưu tệp",
                    media_name or ("image" if media_type == "image" else "video"),
                )
                if not path:
                    return
                try:
                    with open(path, "wb") as media_file:
                        media_file.write(media_bytes)
                    media_status.hide()
                except OSError as error:
                    media_status.setText(f"Không lưu được tệp: {error}")
                    media_status.show()

            actions = QHBoxLayout()
            actions.setContentsMargins(0, 0, 0, 0)

            download_button = QPushButton("⬇  Tải về")
            download_button.clicked.connect(download_media)
            actions.addWidget(download_button)
            actions.addStretch(1)
            content.addLayout(actions)
            content.addWidget(media_status)

        if system:
            row.addStretch(1)
            row.addWidget(message_content)
            row.addStretch(1)
        elif own:
            row.addStretch(1)
            row.addWidget(message_content)
        else:
            row.addWidget(message_content)
            row.addStretch(1)


class ChatWindow(QMainWindow):
    ###Khởi tạo cửa sổ và kết nối các tín hiệu giao diện.
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Brotherhood Chat")
        self.resize(980, 720)
        self.setMinimumSize(760, 560)

        self.signals = ClientSignals()
        self.client = ChatClient(self.signals)
        self.name = ""
        self.room = ""
        self.connected = False
        self.connecting = False
        self.signals.connected.connect(self._on_connected)
        self.signals.disconnected.connect(self._on_disconnected)
        self.signals.connection_error.connect(self._on_connection_error)
        self.signals.message.connect(self._on_message)
        self.signals.room_joined.connect(self._on_room_joined)
        self.signals.room_error.connect(self._show_room_error)

        self.pages = QStackedWidget()
        self.setCentralWidget(self.pages)
        self._build_connection_page()
        self._build_room_page()
        self._build_chat_page()
        self.pages.setCurrentWidget(self.connection_page)

    ###Xây dựng trang nhập server và tên người dùng.
    def _build_connection_page(self):
        self.connection_page = QWidget()
        outer = QVBoxLayout(self.connection_page)
        outer.setContentsMargins(36, 36, 36, 36)
        outer.addStretch(1)

        panel = QFrame()
        panel.setObjectName("setupPanel")
        panel.setMaximumWidth(520)
        form = QVBoxLayout(panel)
        form.setContentsMargins(32, 30, 32, 30)
        form.setSpacing(14)

        title = QLabel("Brotherhood")
        title.setObjectName("appTitle")
        form.addWidget(title)

        form.addWidget(self._field_label("Địa chỉ server"))
        self.server_input = QLineEdit(DEFAULT_SERVER_URL)
        self.server_input.setPlaceholderText("https://chat.example.com")
        form.addWidget(self.server_input)

        form.addWidget(self._field_label("Tên của bạn"))
        self.name_input = QLineEdit()
        self.name_input.setMaxLength(40)
        self.name_input.setPlaceholderText("Tên hiển thị")
        self.name_input.returnPressed.connect(self._connect_to_server)
        form.addWidget(self.name_input)

        self.connection_error_label = self._error_label()
        form.addWidget(self.connection_error_label)
        self.connection_button = QPushButton("Tiếp tục")
        self.connection_button.setObjectName("primaryButton")
        self.connection_button.clicked.connect(self._connect_to_server)
        form.addWidget(self.connection_button)

        outer.addWidget(panel, alignment=Qt.AlignmentFlag.AlignHCenter)
        outer.addStretch(1)
        self.pages.addWidget(self.connection_page)

    ###Xây dựng trang tạo hoặc tham gia phòng.
    def _build_room_page(self):
        self.room_page = QWidget()
        outer = QVBoxLayout(self.room_page)
        outer.setContentsMargins(36, 36, 36, 36)
        outer.addStretch(1)

        panel = QFrame()
        panel.setObjectName("setupPanel")
        panel.setMaximumWidth(560)
        form = QVBoxLayout(panel)
        form.setContentsMargins(32, 30, 32, 30)
        form.setSpacing(14)

        self.room_heading = QLabel("Chọn phòng chat")
        self.room_heading.setObjectName("appTitle")
        form.addWidget(self.room_heading)
        form.addWidget(self._field_label("Tên phòng"))

        self.room_input = QLineEdit()
        self.room_input.setMaxLength(60)
        self.room_input.setPlaceholderText("Nhập tên phòng")
        form.addWidget(self.room_input)
        form.addWidget(self._field_label("Mật khẩu phòng"))

        self.password_input = QLineEdit()
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.password_input.setPlaceholderText("Mật khẩu")
        self.password_input.returnPressed.connect(self._join_room)
        form.addWidget(self.password_input)

        self.room_error_label = self._error_label()
        form.addWidget(self.room_error_label)

        actions = QHBoxLayout()
        create_button = QPushButton("Tạo phòng")
        create_button.setObjectName("primaryButton")
        create_button.clicked.connect(self._create_room)
        join_button = QPushButton("Tham gia")
        join_button.clicked.connect(self._join_room)
        actions.addWidget(create_button)
        actions.addWidget(join_button)
        form.addLayout(actions)

        change_button = QPushButton("Đổi server / tài khoản")
        change_button.setObjectName("textButton")
        change_button.clicked.connect(self._return_to_connection)
        form.addWidget(change_button)

        outer.addWidget(panel, alignment=Qt.AlignmentFlag.AlignHCenter)
        outer.addStretch(1)
        self.pages.addWidget(self.room_page)

    ###Xây dựng giao diện phòng chat và thanh gửi tệp.
    def _build_chat_page(self):
        self.chat_page = QWidget()
        layout = QVBoxLayout(self.chat_page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QFrame()
        header.setObjectName("chatHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(20, 12, 20, 12)

        title_box = QVBoxLayout()
        self.chat_room_label = QLabel()
        self.chat_room_label.setObjectName("roomTitle")
        title_box.addWidget(self.chat_room_label)
        header_layout.addLayout(title_box)
        header_layout.addStretch(1)

        self.connection_status = QLabel("Đang kết nối")
        self.connection_status.setObjectName("statusLabel")
        header_layout.addWidget(self.connection_status)
        leave_button = QPushButton("Rời phòng")
        leave_button.clicked.connect(self._leave_room)
        header_layout.addWidget(leave_button)
        layout.addWidget(header)

        self.messages_area = QScrollArea()
        self.messages_area.setWidgetResizable(True)
        self.messages_area.setObjectName("messagesArea")
        self.messages_widget = QWidget()
        self.messages_layout = QVBoxLayout(self.messages_widget)
        self.messages_layout.setContentsMargins(18, 16, 18, 16)
        self.messages_layout.setSpacing(2)
        self.messages_layout.addStretch(1)
        self.messages_area.setWidget(self.messages_widget)
        layout.addWidget(self.messages_area, 1)

        composer = QFrame()
        composer.setObjectName("composer")
        composer_layout = QHBoxLayout(composer)
        composer_layout.setContentsMargins(16, 12, 16, 12)
        composer_layout.setSpacing(8)

        image_button = QPushButton("📎")
        image_button.setFixedSize(44, 42)
        image_button.setToolTip("Đính kèm ảnh hoặc video")
        image_button.setAccessibleName("Đính kèm ảnh hoặc video")
        image_button.clicked.connect(self._send_media)
        composer_layout.addWidget(image_button)
        self.message_input = QLineEdit()
        self.message_input.setPlaceholderText("Nhập tin nhắn...")
        self.message_input.returnPressed.connect(self._send_message)
        composer_layout.addWidget(self.message_input, 1)
        send_button = QPushButton("Gửi")
        send_button.setObjectName("primaryButton")
        send_button.clicked.connect(self._send_message)
        composer_layout.addWidget(send_button)
        layout.addWidget(composer)
        self.pages.addWidget(self.chat_page)

    @staticmethod
    ###Tạo nhãn cho trường nhập liệu.
    def _field_label(text):
        label = QLabel(text)
        label.setObjectName("fieldLabel")
        return label

    @staticmethod
    ###Tạo nhãn thông báo lỗi có thể ẩn.
    def _error_label():
        label = QLabel()
        label.setObjectName("errorLabel")
        label.setWordWrap(True)
        label.hide()
        return label

    @staticmethod
    ###Chuẩn hóa URL server và kiểm tra định dạng.
    def _normalized_server_url(value):
        value = value.strip()
        if not value:
            raise ValueError("Vui lòng nhập địa chỉ server.")
        if "://" not in value:
            value = f"http://{value}"
        parsed = urlparse(value)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("Địa chỉ server phải bắt đầu bằng http:// hoặc https://.")
        return value.rstrip("/")

    ###Xác thực dữ liệu rồi bắt đầu kết nối server.
    def _connect_to_server(self):
        if self.connecting or self.connected:
            return
        name = self.name_input.text().strip()
        if not name:
            self._show_connection_error("Vui lòng nhập tên của bạn.")
            return
        try:
            server_url = self._normalized_server_url(self.server_input.text())
        except ValueError as error:
            self._show_connection_error(str(error))
            return

        self.name = name
        self.connecting = True
        self.connection_button.setEnabled(False)
        self.connection_button.setText("Đang kết nối...")
        self._show_connection_error("")
        self.client.connect(server_url, name)

    ###Cập nhật giao diện khi Socket.IO kết nối thành công.
    def _on_connected(self):
        self.connected = True
        self.connecting = False
        self.connection_button.setEnabled(True)
        self.connection_button.setText("Tiếp tục")
        self.room_error_label.hide()
        self.pages.setCurrentWidget(self.room_page)

    ###Cập nhật trạng thái khi mất kết nối.
    def _on_disconnected(self):
        self.connected = False
        self.connecting = False
        self.connection_status.setText("Mất kết nối")

    ###Hiển thị lỗi kết nối và cho phép thử lại.
    def _on_connection_error(self, message):
        self.connecting = False
        self.connection_button.setEnabled(True)
        self.connection_button.setText("Tiếp tục")
        self._show_connection_error(
            f"Không kết nối được server. Kiểm tra địa chỉ và trạng thái server. {message}"
        )

    ###Hiển thị hoặc ẩn thông báo lỗi kết nối.
    def _show_connection_error(self, message):
        self.connection_error_label.setText(message)
        self.connection_error_label.setVisible(bool(message))

    ###Hiển thị lỗi liên quan đến phòng chat.
    def _show_room_error(self, message):
        self.room_error_label.setText(message)
        self.room_error_label.show()

    ###Gửi yêu cầu tạo hoặc tham gia phòng.
    def _submit_room(self, event):
        if not self.connected:
            self._show_room_error("Kết nối server đã bị ngắt. Hãy kết nối lại.")
            return
        room_name = self.room_input.text().strip()
        password = self.password_input.text()
        if not room_name or not password:
            self._show_room_error("Vui lòng nhập tên phòng và mật khẩu.")
            return

        self.room_error_label.hide()
        self.client.emit(
            event,
            {"name": self.name, "room": room_name, "password": password},
        )

    ###Gửi yêu cầu tạo phòng mới.
    def _create_room(self):
        self._submit_room("create_room")

    ###Gửi yêu cầu tham gia phòng hiện có.
    def _join_room(self):
        self._submit_room("join_room")

    ###Chuyển sang giao diện chat sau khi vào phòng.
    def _on_room_joined(self, data):
        self.room = data.get("room", "")
        self.password_input.clear()
        self.chat_room_label.setText(self.room)
        self.connection_status.setText("Đã kết nối")
        self._clear_messages()
        self.pages.setCurrentWidget(self.chat_page)
        self.message_input.setFocus()

    ###Xóa các tin nhắn cũ trước khi vào phòng mới.
    def _clear_messages(self):
        while self.messages_layout.count() > 1:
            item = self.messages_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    ###Giải mã media và thêm tin nhắn vào giao diện.
    def _on_message(self, data):
        text = str(data.get("data", data))
        system = any(
            phrase in text
            for phrase in ("Xin chào", "đã tham gia phòng", "đã thoát phòng", "Đã kết nối")
        )
        own = text.startswith(f"{self.name}:") or text.startswith(f"{self.name} đã gửi")
        media_type = data.get("type")
        media_bytes = None
        media_name = data.get("fileName")
        if media_type in ("image", "video"):
            try:
                data_key = "imageData" if media_type == "image" else "videoData"
                media_data = data[data_key]
                encoded = media_data.split(",", 1)[1]
                media_bytes = base64.b64decode(encoded, validate=True)
            except (IndexError, KeyError, OSError, ValueError):
                media_bytes = None
        message = ChatMessage(
            text,
            own=own,
            system=system,
            media_bytes=media_bytes,
            media_name=media_name,
            media_type=media_type,
        )
        self.messages_layout.insertWidget(self.messages_layout.count() - 1, message)
        QTimer.singleShot(
            0,
            lambda: self.messages_area.verticalScrollBar().setValue(
                self.messages_area.verticalScrollBar().maximum()
            ),
        )

    ###Gửi tin nhắn văn bản khi đang kết nối.
    def _send_message(self):
        text = self.message_input.text().strip()
        if text and self.connected:
            self.client.emit("message", {"message": text})
            self.message_input.clear()

    ###Chọn, đọc và gửi ảnh hoặc video.
    def _send_media(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Chọn ảnh hoặc video",
            "",
            "Media files (*.png *.jpg *.jpeg *.gif *.bmp *.webp *.mp4 *.mov *.avi *.mkv *.webm *.m4v *.wmv *.flv *.3gp)",
        )
        if not path:
            return
        try:
            mime_type = mimetypes.guess_type(path)[0]
            if not mime_type or not mime_type.startswith(("image/", "video/")):
                self._on_message({"data": "Định dạng tệp không được hỗ trợ."})
                return
            media_type = "video" if mime_type.startswith("video/") else "image"
            max_size = MAX_VIDEO_SIZE if media_type == "video" else MAX_IMAGE_SIZE
            with open(path, "rb") as image_file:
                image_bytes = image_file.read(max_size + 1)
            if len(image_bytes) > max_size:
                size_limit = "100 MB" if media_type == "video" else "5 MB"
                self._on_message({"data": f"Tệp quá lớn, giới hạn là {size_limit}."})
                return
            image_data = base64.b64encode(image_bytes).decode("ascii")
            self.client.emit(
                media_type,
                {
                    "imageData" if media_type == "image" else "videoData":
                        f"data:{mime_type};base64,{image_data}",
                    "fileName": os.path.basename(path),
                    "fileType": mime_type,
                },
            )
        except OSError as error:
            self._on_message({"data": f"Không đọc được tệp: {error}"})

    ###Rời phòng nhưng giữ kết nối với server.
    def _leave_room(self):
        self.client.emit("message", {"message": "{quit}"})
        self.room = ""
        self.pages.setCurrentWidget(self.room_page)

    ###Thông báo server rồi ngắt kết nối để đổi tài khoản.
    def _return_to_connection(self):
        self.client.emit(
            "change_account",
            {},
            callback=lambda _ack: self.client.disconnect(),
        )
        self.connected = False
        self.connecting = False
        self.pages.setCurrentWidget(self.connection_page)

    ###Ngắt kết nối trước khi đóng ứng dụng.
    def closeEvent(self, event: QCloseEvent):
        self.client.disconnect()
        event.accept()


###Áp dụng giao diện tối cho toàn bộ ứng dụng.
def apply_theme(app):
    app.setStyle("Fusion")
    app.setStyleSheet(
        """
        QWidget {
            background: #000000;
            color: #eeeeee;
            font-family: "Segoe UI", sans-serif;
            font-size: 14px;
        }
        QFrame#setupPanel { background: transparent; border: 0; }
        QLabel#appTitle { color: #00ff00; font-size: 22px; font-weight: 700; }
        QLabel#roomTitle { color: #00ff00; font-size: 18px; font-weight: 700; }
        QLabel#mutedText { color: #a7a7a7; font-size: 12px; }
        QLabel#fieldLabel { color: #dddddd; font-size: 12px; font-weight: 500; }
        QLabel#errorLabel { color: #ff8278; font-size: 12px; }
        QLabel#statusLabel { color: #00ff00; font-size: 12px; }
        QLineEdit {
            background: #050505; border: 1px solid #454545; padding: 9px 11px;
            selection-background-color: #008000;
        }
        QLineEdit:focus { border: 1px solid #00e600; }
        QPushButton {
            background: #003800; border: 1px solid #00d900; padding: 9px 14px;
        }
        QPushButton:hover { background: #005000; }
        QPushButton:disabled { color: #777777; }
        QPushButton#primaryButton { background: #003800; border: 1px solid #00d900; color: #ffffff; font-weight: 700; }
        QPushButton#primaryButton:hover { background: #005000; }
        QPushButton#textButton { background: transparent; border: 0; color: #aaaaaa; }
        QFrame#chatHeader, QFrame#composer { background: #080808; border: 0; }
        QFrame#composer { border-top: 1px solid #292929; }
        QScrollArea#messagesArea { border: 0; background: #000000; }
        QScrollArea#messagesArea > QWidget > QWidget { background: #000000; }
        QLabel#messageText { background: transparent; border: 0; }
        QLabel#messageText[kind="system"] { color: #b060ff; }
        QLabel#messageText[kind="own"], QLabel#messageText[kind="other"] { color: #eeeeee; }
        QLabel#peerMessageMarker { color: #00ff00; font-weight: 700; }
        QScrollBar:vertical { background: #050505; width: 10px; }
        QScrollBar::handle:vertical { background: #404040; min-height: 24px; }
        """
    )


###Khởi chạy cửa sổ ứng dụng desktop.
def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Brotherhood Chat")
    apply_theme(app)
    window = ChatWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()