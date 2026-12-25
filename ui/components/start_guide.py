"""Three first steps, each one a button; it leaves once they are done."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from ui.components.cards import GlassCard

STEPS = (
    ("balance", "Diz quanto tens", "O saldo de hoje da tua conta.", "Indicar saldo"),
    (
        "movements",
        "Traz os teus movimentos",
        "Importa o extrato do banco ou regista à mão.",
        "Importar extrato",
    ),
    ("budget", "Define um limite", "Quanto queres gastar por mês.", "Criar orçamento"),
)


class StartGuideCard(GlassCard):
    step_requested = Signal(str)
    dismissed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("👋 Começa por aqui", parent, strong=True)
        self.setProperty("pageCardKey", "dashboard_start_guide")
        self.set_compact_header(top_margin=12, bottom_margin=14, spacing=8)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(10)
        self.grid.setColumnStretch(1, 1)
        self.v.addLayout(self.grid)
        self.marks: dict[str, QLabel] = {}
        self.actions: dict[str, QWidget] = {}
        self.buttons: dict[str, QPushButton] = {}
        for row, (key, title, text, action) in enumerate(STEPS):
            mark = QLabel(str(row + 1))
            mark.setObjectName("StartStep")
            mark.setAlignment(Qt.AlignCenter)
            mark.setFixedSize(30, 30)
            words = QLabel(f"<b>{title}</b><br>{text}")
            words.setTextFormat(Qt.RichText)
            words.setWordWrap(True)
            button = QPushButton(action)
            button.setObjectName("Secondary")
            button.setCursor(Qt.PointingHandCursor)
            button.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
            button.clicked.connect(
                lambda _checked=False, k=key: self.step_requested.emit(k)
            )
            host = QWidget()
            line = QHBoxLayout(host)
            line.setContentsMargins(0, 0, 0, 0)
            if key == "movements":
                manual = QPushButton("Registar à mão")
                manual.setObjectName("Secondary")
                manual.setCursor(Qt.PointingHandCursor)
                manual.clicked.connect(lambda: self.step_requested.emit("manual"))
                line.addWidget(manual)
            line.addWidget(button)
            self.grid.addWidget(mark, row, 0, Qt.AlignTop)
            self.grid.addWidget(words, row, 1)
            self.grid.addWidget(host, row, 2, Qt.AlignRight | Qt.AlignVCenter)
            self.marks[key] = mark
            self.actions[key] = host
            self.buttons[key] = button
        self.hide_btn = QPushButton("Não preciso do guia")
        self.hide_btn.setObjectName("DecisionAction")
        self.hide_btn.setCursor(Qt.PointingHandCursor)
        self.hide_btn.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.hide_btn.clicked.connect(self.dismissed)
        self.v.addWidget(self.hide_btn, 0, Qt.AlignRight)

    def set_done(self, done: dict[str, bool]) -> bool:
        """Mark the finished steps; return whether something is left to do."""
        next_step = next((key for key, *_rest in STEPS if not done.get(key)), "")
        for row, (key, title, *_rest) in enumerate(STEPS):
            finished = bool(done.get(key))
            mark = self.marks[key]
            mark.setText("✓" if finished else str(row + 1))
            mark.setProperty("state", "done" if finished else "todo")
            mark.setAccessibleName(f"{title}: {'feito' if finished else 'por fazer'}")
            self.actions[key].setVisible(not finished)
            button = self.buttons[key]
            button.setObjectName("Primary" if key == next_step else "Secondary")
            for widget in (mark, button):
                widget.style().unpolish(widget)
                widget.style().polish(widget)
        return bool(next_step)


__all__ = ["StartGuideCard"]
