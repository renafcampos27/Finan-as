"""Windows notifications for what is about to be paid or received.

They need the app to be open, even if minimised: nothing is installed to run
in the background. A spending limit about to be reached is also announced
inside the app, right after the movement that brought it there.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication, QStyle, QSystemTrayIcon

from utils.app_logging import log_exception
from utils.helpers import eur, safe_float

CHECK_EVERY_MS = 30 * 60 * 1000
SETTING_ENABLED = "desktop_notices_enabled"
SETTING_LAST_DAY = "desktop_notices_last_day"
SETTING_LIMITS = "desktop_notices_limits"
NEAR_LIMIT = 90.0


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


def limits_reached(
    budgets: dict[str, float], spent: dict[str, float]
) -> list[tuple[str, int, float]]:
    """Categories near or over their limit: name, step (90 or 100) and percentage."""
    found = []
    for name, limit in budgets.items():
        if limit <= 0:
            continue
        used = max(0.0, spent.get(name, 0.0)) / limit * 100
        if used >= NEAR_LIMIT:
            found.append((name, 100 if used >= 100 else 90, used))
    return sorted(found, key=lambda item: -item[2])


def limits_text(reached: list[tuple[str, int, float]], *, privacy: bool) -> str:
    if privacy:
        return "Há limites do orçamento a rever."
    lines = [
        f"{name}: passaste o limite do mês"
        if used > 100
        else f"{name}: chegaste ao limite do mês"
        if step == 100
        else f"{name}: já usaste {used:.0f}% do limite"
        for name, step, used in reached[:3]
    ]
    if len(reached) > 3:
        lines.append(f"e mais {len(reached) - 3}")
    return "\n".join(lines)


class DesktopNotices(QObject):
    def __init__(self, app: Any) -> None:
        super().__init__(app)
        self.app = app
        self.tray: QSystemTrayIcon | None = None
        self._page = "pagamentos"
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check)
        self.timer.timeout.connect(self.check_limits)
        self.timer.start(CHECK_EVERY_MS)
        # Several changes in a row end in a single look at the limits.
        self.limits_timer = QTimer(self)
        self.limits_timer.setSingleShot(True)
        self.limits_timer.setInterval(1500)
        self.limits_timer.timeout.connect(self.check_limits)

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

    def look_at_limits_soon(self) -> None:
        """Called after every change; only the last one of a series counts."""
        self.limits_timer.start()

    def check_limits(self, today: date | None = None) -> bool:
        """Say it once for each category and step, each month."""
        if getattr(self.app, "_closing", False):
            return False
        today = today or date.today()
        month = today.strftime("%Y-%m")
        try:
            if not self.enabled():
                return False
            repo = self.app.repo
            start, end, _ = repo.month_period(today.year, today.month)
            spent: dict[str, float] = {}
            for row in repo.category_spend_with_splits(
                start, min(end, today.isoformat()), end_exclusive=False
            ):
                name = str(row["category"] or "")
                spent[name] = spent.get(name, 0.0) + abs(safe_float(row["total"]))
            reached = limits_reached(
                {name: safe_float(v) for name, v in repo.category_budgets(month=month).items()},
                spent,
            )
            told = self._limits_told(month)
            new = [item for item in reached if told.get(item[0], 0) < item[1]]
            if not new:
                return False
            text = limits_text(new, privacy=bool(self.app.theme.privacy))
            if self.app.isActiveWindow():
                self.app.show_toast(
                    text, "🎯", 8000, title="Limites do mês", tone="warning"
                )
            elif not self._notify("Limites do mês", text, "orcamentos"):
                return False
            told.update({name: step for name, step, _used in new})
            repo.set_setting(
                SETTING_LIMITS, json.dumps({"month": month, "told": told}, ensure_ascii=False)
            )
            return True
        except Exception as exc:
            log_exception("Failed to check the spending limits", exc)
            return False

    def _limits_told(self, month: str) -> dict[str, int]:
        try:
            saved = json.loads(self.app.repo.setting(SETTING_LIMITS, "{}") or "{}")
            if saved.get("month") == month:
                return {str(name): int(step) for name, step in saved["told"].items()}
        except (AttributeError, KeyError, TypeError, ValueError):
            pass
        return {}

    def _show(self, items: list[dict[str, Any]]) -> bool:
        title, text = notice_text(items, privacy=bool(self.app.theme.privacy))
        return self._notify(title, text, "pagamentos")

    def _notify(self, title: str, text: str, page: str) -> bool:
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
        self._page = page
        self.tray.show()
        self.tray.showMessage(title, text, QSystemTrayIcon.Information, 10_000)
        return True

    def _open(self) -> None:
        self.app.setWindowState(self.app.windowState() & ~Qt.WindowMinimized)
        self.app.raise_()
        self.app.activateWindow()
        self.app.goto(self._page)

    def _hide_tray(self) -> None:
        if self.tray is not None:
            self.tray.hide()

    def stop(self) -> None:
        self.timer.stop()
        self.limits_timer.stop()
        self._hide_tray()


__all__ = ["DesktopNotices", "limits_reached", "limits_text", "notice_text"]
