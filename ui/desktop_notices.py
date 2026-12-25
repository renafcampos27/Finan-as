"""Windows notifications for what is about to be paid or received.

They need the app to be open, even if minimised: nothing is installed to run
in the background.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication, QStyle, QSystemTrayIcon

from utils.app_logging import log_exception
from utils.helpers import eur

CHECK_EVERY_MS = 30 * 60 * 1000
SETTING_ENABLED = "desktop_notices_enabled"
SETTING_LAST_DAY = "desktop_notices_last_day"


def notice_text(items: list[dict[str, Any]], *, privacy: bool) -> tuple[str, str]:
    """The title and the lines of the notification."""
    if privacy:
        count = len(items)
        return "Finanças", (
            "Tens 1 data marcada até amanhã."
            if count == 1
            else f"Tens {count} datas marcadas até amanhã."
        )
    lines = []
    for item in items[:3]:
        when = "Hoje" if int(item["days"]) == 0 else "Amanhã"
        verb = "recebes" if item.get("income") else "sai"
        lines.append(f"{when} {verb} {item['name']}: {eur(item['amount'], False)}")
    if len(items) > 3:
        lines.append(f"e mais {len(items) - 3}")
    return "A pagar e receber", "\n".join(lines)


class DesktopNotices(QObject):
    def __init__(self, app: Any) -> None:
        super().__init__(app)
        self.app = app
        self.tray: QSystemTrayIcon | None = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check)
        self.timer.start(CHECK_EVERY_MS)

    def enabled(self) -> bool:
        return str(self.app.repo.setting(SETTING_ENABLED, "1") or "1") == "1"

    def set_enabled(self, enabled: bool) -> None:
        self.app.repo.set_setting(SETTING_ENABLED, "1" if enabled else "0")
        if not enabled:
            self._hide_tray()

    def check(self, today: date | None = None) -> bool:
        """Notify at most once a day, and only when the app is not in front."""
        if getattr(self.app, "_closing", False):
            return False
        today = today or date.today()
        try:
            if not self.enabled() or self.app.isActiveWindow():
                return False
            if self.app.repo.setting(SETTING_LAST_DAY, "") == today.isoformat():
                return False
            items = self.app.payments_service.due_soon(today, within_days=1)
            if not items or not self._show(items):
                return False
            self.app.repo.set_setting(SETTING_LAST_DAY, today.isoformat())
            return True
        except Exception as exc:
            log_exception("Failed to show a desktop notice", exc)
            return False

    def _show(self, items: list[dict[str, Any]]) -> bool:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return False
        if self.tray is None:
            icon = self.app.windowIcon()
            if icon.isNull():
                icon = QApplication.style().standardIcon(QStyle.SP_MessageBoxInformation)
            self.tray = QSystemTrayIcon(icon, self)
            self.tray.setToolTip("Finanças Pessoais")
            self.tray.messageClicked.connect(self._open)
            self.tray.activated.connect(lambda _reason: self._open())
        self.tray.show()
        title, text = notice_text(items, privacy=bool(self.app.theme.privacy))
        self.tray.showMessage(title, text, QSystemTrayIcon.Information, 10_000)
        return True

    def _open(self) -> None:
        self.app.setWindowState(self.app.windowState() & ~Qt.WindowMinimized)
        self.app.raise_()
        self.app.activateWindow()
        self.app.goto("pagamentos")

    def _hide_tray(self) -> None:
        if self.tray is not None:
            self.tray.hide()

    def stop(self) -> None:
        self.timer.stop()
        self._hide_tray()


__all__ = ["DesktopNotices", "notice_text"]
