"""A conversation: what was asked on the right, the answer on the left."""

from __future__ import annotations

import re

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ui.core.scroll import EdgePropagatingScrollArea
from utils.output_security import mask_euro_amounts

MAX_BUBBLES = 40


def safe_markdown(text: str) -> str:
    """Keep the formatting of an answer without its HTML, pictures or links."""
    text = text.replace("&", "&amp;").replace("<", "&lt;")
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    return re.sub(r"!\[|^\s*\[[^\]]+\]:.*$", "", text, flags=re.MULTILINE)


class ChatBubble(QFrame):
    def __init__(self, text: str, role: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ChatBubble")
        self.setProperty("role", role)
        self.role = role
        self.text = text
        self.privacy = False
        self.label = QLabel()
        self.label.setObjectName("ChatText")
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.MarkdownText if role == "answer" else Qt.PlainText)
        self.label.setTextInteractionFlags(
            Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.addWidget(self.label)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        self.render_text()

    def set_text(self, text: str, role: str = "") -> None:
        if role and role != self.role:
            self.role = role
            self.setProperty("role", role)
            self.label.setTextFormat(
                Qt.MarkdownText if role == "answer" else Qt.PlainText
            )
            for widget in (self, self.label):
                widget.style().unpolish(widget)
                widget.style().polish(widget)
        self.text = text
        self.render_text()

    def render_text(self) -> None:
        text = mask_euro_amounts(self.text) if self.privacy else self.text
        self.label.setText(safe_markdown(text) if self.role == "answer" else text)
        who = "Tu" if self.role == "question" else "Assistente"
        self.label.setAccessibleName(f"{who}: {text}")


class ChatView(EdgePropagatingScrollArea):
    """Bubbles from the oldest to the newest, always showing the last one."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ChatView")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMinimumHeight(300)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        host = QWidget()
        host.setObjectName("ChatHost")
        self.column = QVBoxLayout(host)
        self.column.setContentsMargins(2, 6, 8, 6)
        self.column.setSpacing(10)
        self.column.addStretch(1)
        self.setWidget(host)
        self.bubbles: list[ChatBubble] = []
        self._pending: ChatBubble | None = None
        self._privacy = False
        self.verticalScrollBar().rangeChanged.connect(
            lambda _low, high: self.verticalScrollBar().setValue(high)
        )

    def add(self, text: str, role: str) -> ChatBubble:
        bubble = ChatBubble(text, role)
        bubble.privacy = self._privacy
        bubble.render_text()
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        if role == "question":
            line.addStretch(1)
            line.addWidget(bubble, 3)
        else:
            line.addWidget(bubble, 9)
            line.addStretch(1)
        self.column.insertWidget(self.column.count() - 1, row)
        self.bubbles.append(bubble)
        while len(self.bubbles) > MAX_BUBBLES:
            old = self.bubbles.pop(0).parentWidget()
            old.hide()
            old.deleteLater()
        return bubble

    def ask(self, question: str, waiting: str) -> None:
        self.add(question, "question")
        self._pending = self.add(waiting, "note")

    def waiting(self, text: str) -> None:
        if self._pending is not None:
            self._pending.set_text(text)

    def settle(self, text: str, role: str = "answer") -> None:
        """The answer takes the place of the "waiting" bubble."""
        if self._pending is None:
            self.add(text, role)
        else:
            self._pending.set_text(text, role)
            self._pending = None

    def set_privacy(self, privacy: bool) -> None:
        if privacy == self._privacy:
            return
        self._privacy = privacy
        for bubble in self.bubbles:
            bubble.privacy = privacy
            bubble.render_text()


class ChatInput(QTextEdit):
    """Enter sends; Shift+Enter starts a new line."""

    submitted = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptRichText(False)
        self.setTabChangesFocus(True)
        self.setLineWrapMode(QTextEdit.WidgetWidth)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.textChanged.connect(self._grow)
        QTimer.singleShot(0, self, self._grow)

    def _grow(self) -> None:
        wanted = round(self.document().size().height()) + 18
        self.setFixedHeight(max(44, min(130, wanted)))

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self._grow()

    def event(self, event) -> bool:  # type: ignore[override]
        if (
            event.type() == QEvent.KeyPress
            and event.key() in (Qt.Key_Return, Qt.Key_Enter)
            and not event.modifiers() & Qt.ShiftModifier
        ):
            self.submitted.emit()
            return True
        return super().event(event)


__all__ = ["ChatBubble", "ChatInput", "ChatView", "safe_markdown"]
