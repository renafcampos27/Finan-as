import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QSizePolicy

from ui.components.charts.base import StableChart
from ui.components.charts.utils import compact_value_items
from ui.core.theme import Theme
from utils.helpers import eur, safe_float

RED = "#FF3B30"
GREEN = "#34C759"


class RadarChart(StableChart):
    def __init__(self, theme_provider=lambda: Theme(), parent=None):
        super().__init__(theme_provider, parent)
        self.zoom_factor = 1.0
        self.pan_offset = 0.0
        self.setMinimumSize(300, 420)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.data: dict[str, float] = {}
        self.comparison_data: dict[str, float] = {}
        self.comparison_label = ""
        self.category_limit: int | None = 8
        self.hover_index: int | None = None
        self._hit_regions: list[tuple[int, QPointF, QRectF, str, float, float]] = []

    def set_data(self, data):
        if isinstance(data, list):
            self.data = {r[0]: r[1] for r in data}
        else:
            self.data = data
        self.hover_index = None
        self._hit_regions.clear()
        self.invalidate_cache()

    def mouseMoveEvent(self, event):  # type: ignore[override]
        pos = event.position()
        hovered: int | None = None
        best_dist = 28.0
        for idx, vertex_pt, label_rect, _lbl, _val, _cmp in self._hit_regions:
            dist = math.hypot(pos.x() - vertex_pt.x(), pos.y() - vertex_pt.y())
            if dist <= best_dist:
                best_dist = dist
                hovered = idx
            elif hovered is None and label_rect.contains(pos):
                hovered = idx
        if hovered != self.hover_index:
            self.hover_index = hovered
            self.setCursor(
                Qt.PointingHandCursor if hovered is not None else Qt.ArrowCursor
            )
            if hovered is not None and 0 <= hovered < len(self._hit_regions):
                self.category_hovered.emit(self._hit_regions[hovered][3])
            else:
                self.category_hovered.emit("")
            self.invalidate_cache()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):  # type: ignore[override]
        if self.hover_index is not None:
            self.hover_index = None
            self.setCursor(Qt.ArrowCursor)
            self.category_hovered.emit("")
            self.invalidate_cache()
        super().leaveEvent(event)

    def set_comparison_data(self, data, label: str = "") -> None:
        if isinstance(data, list):
            self.comparison_data = {
                str(row[0]): abs(safe_float(row[1])) for row in data if len(row) >= 2
            }
        else:
            self.comparison_data = {
                str(key): abs(safe_float(value))
                for key, value in dict(data or {}).items()
            }
        self.comparison_label = str(label or "período de referência")
        self.invalidate_cache()

    def _comparison_value(
        self,
        label: str,
        visible_labels: set[str],
    ) -> float:
        if str(label).casefold().startswith("outros"):
            return sum(
                value
                for name, value in self.comparison_data.items()
                if name not in visible_labels
            )
        return max(0.0, safe_float(self.comparison_data.get(str(label))))

    def set_category_limit(self, limit: int | None) -> None:
        normalized = None if limit is None else max(3, int(limit))
        if normalized != self.category_limit:
            self.category_limit = normalized
            self.invalidate_cache()

    def render_chart(self, painter: QPainter):
        if not self.data:
            self.draw_empty(painter, "Sem categorias neste período")
            return

        theme = self.theme_provider()
        from ui.components.charts.utils import draw_chart_surface

        draw_chart_surface(painter, self.rect(), theme=theme, radius=12.0)
        sorted_items = compact_value_items(
            ((label, safe_float(value)) for label, value in self.data.items()),
            visible_limit=self.category_limit,
        )
        if len(sorted_items) < 3:
            self.draw_empty(painter, "São necessárias pelo menos 3 categorias")
            return

        visible_labels = {
            str(label)
            for label, _value in sorted_items
            if not str(label).casefold().startswith("outros")
        }
        comparison_values = [
            self._comparison_value(label, visible_labels)
            for label, _value in sorted_items
        ]
        max_val = max(
            [safe_float(value) for _label, value in sorted_items]
            + comparison_values
            + [1.0]
        )
        if max_val == 0:
            max_val = 1

        cx, cy = self.width() / 2, self.height() / 2
        # Shift the chart upwards visually to compensate for label spacing
        cy -= 50

        # Auto-scaling radius with enough padding for labels
        radius = min(cx, cy) * 0.60 * self.anim_progress
        num_points = len(sorted_items)

        # 1. DRAW SCALES (CRISP VISIBLE WEB FOR LIGHT THEME)
        painter.setFont(QFont("Segoe UI", 7, QFont.Bold))
        for step in range(1, 6):
            ring = step / 5.0
            r = radius * ring

            poly = QPainterPath()
            for i in range(num_points):
                angle = i * (2 * math.pi / num_points) - math.pi / 2
                x = cx + r * math.cos(angle)
                y = cy + r * math.sin(angle)
                if i == 0:
                    poly.moveTo(x, y)
                else:
                    poly.lineTo(x, y)
            poly.closeSubpath()

            # Soft rings that work in both themes
            painter.setPen(
                QPen(
                    QColor(148, 163, 184, 54 if theme.dark else 42),
                    1,
                )
            )
            painter.setBrush(QColor(148, 163, 184, 8))
            painter.drawPath(poly)

        # 2. DRAW AXES
        painter.setPen(QPen(QColor(148, 163, 184, 42), 1))
        for i in range(num_points):
            angle = i * (2 * math.pi / num_points) - math.pi / 2
            x = cx + radius * math.cos(angle)
            y = cy + radius * math.sin(angle)
            painter.drawLine(int(cx), int(cy), int(x), int(y))

        # Previous period: a restrained dashed polygon on the same axes/scale.
        if any(value > 0 for value in comparison_values):
            reference_poly = QPainterPath()
            for index, value in enumerate(comparison_values):
                angle = index * (2 * math.pi / num_points) - math.pi / 2
                reference_radius = radius * value / max_val
                point = QPointF(
                    cx + reference_radius * math.cos(angle),
                    cy + reference_radius * math.sin(angle),
                )
                if index == 0:
                    reference_poly.moveTo(point)
                else:
                    reference_poly.lineTo(point)
            reference_poly.closeSubpath()
            reference_fill = QColor(148, 163, 184, 24)
            reference_pen = QColor(100, 116, 139, 190)
            painter.setBrush(reference_fill)
            painter.setPen(QPen(reference_pen, 2, Qt.DashLine))
            painter.drawPath(reference_poly)

        # 3. DRAW DATA POLYGON (Standard linear radar mapping)
        data_poly = QPainterPath()
        points = []
        for i, (label, val) in enumerate(sorted_items):
            angle = i * (2 * math.pi / num_points) - math.pi / 2
            r = radius * (val / max_val) if max_val else 0
            x = cx + r * math.cos(angle)
            y = cy + r * math.sin(angle)
            points.append((x, y, label, val, angle, r))
            if i == 0:
                data_poly.moveTo(x, y)
            else:
                data_poly.lineTo(x, y)
        data_poly.closeSubpath()
        from ui.components.charts.utils import (
    draw_chart_surface,
            _chart_accent,
            _chart_secondary,
            draw_chart_tooltip,
            draw_crosshair_and_halo,
        )
        from utils.helpers import percent

        accent = _chart_accent(theme)
        secondary = _chart_secondary(theme)
        grad = QLinearGradient(0, 0, self.width(), self.height())
        c0 = QColor(accent)
        c0.setAlpha(90)
        c1 = QColor(secondary)
        c1.setAlpha(90)
        grad.setColorAt(0, c0)
        grad.setColorAt(1, c1)

        pen_col = QColor(accent)
        pen_col.setAlpha(225)
        painter.setPen(QPen(pen_col, 2.2))
        painter.setBrush(QBrush(grad))
        painter.drawPath(data_poly)

        self._hit_regions.clear()
        total_val = sum(v for _, v in sorted_items) or 1.0

        # 4. RICH EXTERNAL LABELS WITH HIERARCHY
        for idx, (x, y, label, val, angle, r) in enumerate(points):
            hovered = idx == self.hover_index
            focused = hovered or self.category_is_highlighted(label)
            dimmed = bool(self.highlighted_category) and not focused
            point_color = QColor(accent)
            if dimmed:
                point_color.setAlpha(64)
            painter.setPen(QPen(point_color, 4 if focused else 2))
            painter.setBrush(QColor(255, 255, 255, 90 if dimmed else 255))
            painter.drawEllipse(
                QPointF(x, y), 6.5 if focused else 4.0, 6.5 if focused else 4.0
            )

            # Labels at the fixed axes perimeter so they don't jump around
            lx = cx + (radius + 25) * math.cos(angle)
            ly = cy + (radius + 25) * math.sin(angle)

            align = Qt.AlignCenter
            rect_x = lx - 100

            if math.cos(angle) > 0.1:
                align = Qt.AlignLeft | Qt.AlignVCenter
                lx += 5
                rect_x = lx
            elif math.cos(angle) < -0.1:
                align = Qt.AlignRight | Qt.AlignVCenter
                lx -= 5
                rect_x = lx - 200

            if math.sin(angle) > 0.1:
                ly += 12
            elif math.sin(angle) < -0.1:
                ly -= 12

            rect_label = QRectF(rect_x, ly - 20, 200, 20)
            rect_val = QRectF(rect_x, ly, 200, 20)
            hit_box = rect_label.united(rect_val)
            cmp_val = comparison_values[idx] if idx < len(comparison_values) else 0.0
            self._hit_regions.append(
                (idx, QPointF(x, y), hit_box, str(label), float(val), float(cmp_val))
            )

            # Category Name - Muted and Normal weight
            painter.setFont(
                QFont("Segoe UI", 9, QFont.Bold if focused else QFont.Normal)
            )
            label_color = QColor(accent if focused else theme.muted)
            if dimmed:
                label_color.setAlpha(82)
            painter.setPen(label_color)
            painter.drawText(rect_label, align, str(label))

            # Category Value - Bold and Highlight Color
            painter.setFont(QFont("Segoe UI", 11, QFont.Bold))
            value_color = QColor(accent)
            if dimmed:
                value_color.setAlpha(82)
            painter.setPen(value_color)
            painter.drawText(rect_val, align, eur(val, theme.privacy))

        if self.hover_index is not None and 0 <= self.hover_index < len(
            self._hit_regions
        ):
            _idx, v_pt, _hbox, h_lbl, h_val, h_cmp = self._hit_regions[self.hover_index]
            draw_crosshair_and_halo(
                painter, v_pt, self.rect(), accent, theme=theme, draw_vertical=False
            )
            rows_tt: list[tuple[str, str, QColor | None] | str] = [
                ("Atual", eur(h_val, theme.privacy), accent),
                ("Quota", percent(h_val / total_val * 100.0, theme.privacy), None),
            ]
            if h_cmp > 0:
                rows_tt.append(
                    (
                        self.comparison_label or "Referência",
                        eur(h_cmp, theme.privacy),
                        QColor(148, 163, 184),
                    )
                )
            draw_chart_tooltip(
                painter,
                v_pt,
                h_lbl,
                rows_tt,
                self.rect(),
                theme=theme,
                accent_color=accent,
            )
