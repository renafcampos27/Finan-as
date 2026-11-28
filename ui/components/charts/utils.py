import colorsys
import hashlib
import math
from datetime import date
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QFileDialog, QMenu, QMessageBox, QToolButton, QWidget

from ui.core.theme import Theme, apply_menu_theme, theme_for_widget
from utils.config import parse_date
from utils.helpers import safe_float


def compact_value_items(
    items: Any,
    visible_limit: int | None,
    other_label: str = "Outros",
) -> list[tuple[str, float]]:
    """Keep the largest values visible and preserve every remainder in one row."""
    clean: list[tuple[str, float]] = []
    for label, raw_value in items or []:
        try:
            value = float(raw_value or 0)
        except (TypeError, ValueError):
            continue
        if value > 0:
            clean.append((str(label or "Sem categoria"), value))
    ordered = sorted(clean, key=lambda item: item[1], reverse=True)
    if visible_limit is None:
        return ordered
    limit = max(1, int(visible_limit))
    if len(ordered) <= limit:
        return ordered
    visible = ordered[:limit]
    remainder = ordered[limit:]
    visible.append(
        (
            f"{other_label} ({len(remainder)})",
            sum(value for _label, value in remainder),
        )
    )
    return visible


_CATEGORY_COLOURS = {
    "alimentacao": "#0072B2",
    "supermercado": "#009E73",
    "restaurantes": "#E69F00",
    "casa e contas": "#6F42C1",
    "transporte": "#56B4E9",
    "saude": "#D55E00",
    "educacao": "#CC79A7",
    "lazer": "#F97316",
    "subscricoes": "#0F766E",
    "desporto": "#84CC16",
    "animais": "#8B5CF6",
    "higiene": "#06B6D4",
    "compras grandes": "#DC2626",
    "investimentos": "#2563EB",
    "rendimentos": "#16803A",
    "reembolsos": "#14B8A6",
    "diversos": "#64748B",
    "outros": "#64748B",
}


def _category_key(label: Any) -> str:
    import unicodedata

    text = unicodedata.normalize("NFKD", str(label or "Sem categoria"))
    return "".join(char for char in text if not unicodedata.combining(char)).casefold()


def category_color(label: Any) -> str:
    """Return one stable category colour shared by every custom chart."""
    key = _category_key(label)
    known = _CATEGORY_COLOURS.get(key)
    if known:
        return known
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    hue = int.from_bytes(digest[:2], "big") / 65535.0
    saturation = 0.62 + (digest[2] / 255.0) * 0.16
    lightness = 0.42 + (digest[3] / 255.0) * 0.12
    red, green, blue = colorsys.hls_to_rgb(hue, lightness, saturation)
    return QColor(round(red * 255), round(green * 255), round(blue * 255)).name()


def _widget_theme(
    widget, theme_provider: Optional[Callable[[], Theme]] = None
) -> Theme:
    provider = theme_provider or getattr(widget, "theme_provider", None)
    if callable(provider):
        try:
            theme = provider()
            if isinstance(theme, Theme):
                return theme
        except (AttributeError, RuntimeError, TypeError):
            pass
    return theme_for_widget(widget)


def enable_export(widget, theme_provider: Optional[Callable[[], Theme]] = None):
    """Attach the standard export/reset menu and its visible action button."""
    if bool(widget.property("chartExportEnabled")):
        return getattr(widget, "_chart_action_button", None)
    widget.setProperty("chartExportEnabled", True)
    widget.setContextMenuPolicy(Qt.CustomContextMenu)

    def on_context(pos):
        menu = QMenu(widget)
        theme = _widget_theme(widget, theme_provider)
        apply_menu_theme(menu, theme)
        detail_action = None
        if hasattr(widget, "open_selected_detail"):
            detail_action = menu.addAction("Ver detalhes do ponto selecionado")
            has_detail = getattr(widget, "has_detail_data", None)
            if callable(has_detail):
                detail_action.setEnabled(bool(has_detail()))
            menu.addSeparator()
        focus_action = None
        if hasattr(widget, "open_focus_view"):
            focus_action = menu.addAction("Abrir em modo de foco")
            menu.addSeparator()
        reset_action = None
        if hasattr(widget, "reset_zoom"):
            reset_action = menu.addAction("Repor zoom")
            if not bool(getattr(widget, "supports_zoom", False)):
                reset_action.setEnabled(False)
            menu.addSeparator()
        export_action = menu.addAction("Guardar gráfico como PNG…")
        action = menu.exec(widget.mapToGlobal(pos))
        if detail_action is not None and action == detail_action:
            widget.open_selected_detail()
        elif focus_action is not None and action == focus_action:
            widget.open_focus_view()
        elif reset_action is not None and action == reset_action:
            widget.reset_zoom()
        elif action == export_action:
            suggested_name = type(widget).__name__.replace("Chart", "").lower()
            path, _ = QFileDialog.getSaveFileName(
                widget,
                "Exportar gráfico",
                str(Path.home() / f"{suggested_name or 'grafico'}.png"),
                "Imagens (*.png)",
            )
            if path:
                if not path.lower().endswith(".png"):
                    path += ".png"
                if widget.grab().save(path, "PNG"):
                    QMessageBox.information(
                        widget, "Exportado", f"Gráfico guardado em:\n{path}"
                    )
                else:
                    QMessageBox.warning(
                        widget,
                        "Exportar gráfico",
                        "Não foi possível guardar a imagem.",
                    )

    widget.customContextMenuRequested.connect(on_context)
    button = QToolButton(widget)
    button.setObjectName("ChartActionButton")
    button.setText("⋯")
    button.setFixedSize(30, 28)
    button.setCursor(Qt.PointingHandCursor)
    button.setAccessibleName("Ações do gráfico")
    button.setToolTip("Ver detalhes, abrir em foco, exportar ou repor zoom")
    button.clicked.connect(lambda: on_context(QPoint(max(0, widget.width() - 34), 30)))
    button.show()
    widget._chart_action_button = button
    return button


def _safe_chart_date(value: Any) -> date:
    return parse_date(str(value)[:10])


def _chart_bg(theme: Theme) -> QColor:
    if theme.dark:
        return QColor(15, 23, 42, 178)
    return QColor(255, 255, 255, 132)


def _chart_text(theme: Theme) -> QColor:
    return QColor(theme.text)


def _chart_muted(theme: Theme) -> QColor:
    return QColor(theme.muted)


def _chart_grid(theme: Theme) -> QColor:
    if theme.dark:
        return QColor(203, 213, 225, 42)
    return QColor(71, 85, 105, 44)


def _chart_accent(theme: Theme) -> QColor:
    return QColor(getattr(theme, "primary_color", "#0A84FF"))


def _chart_secondary(theme: Theme) -> QColor:
    return QColor(getattr(theme, "secondary_color", "#30D158"))


def _chart_positive(theme: Theme) -> QColor:
    return QColor(getattr(theme, "positive", "#30D158" if theme.dark else "#16803A"))


def _chart_negative(theme: Theme) -> QColor:
    return QColor(getattr(theme, "negative", "#FF6961" if theme.dark else "#C0261B"))


def _chart_tooltip_bg(theme: Theme) -> QColor:
    if theme.dark:
        return QColor(17, 24, 39, 244)
    return QColor(255, 255, 255, 248)


def chart_font(pixel_size: int = 11, *, bold: bool = False) -> QFont:
    """Create a DPI-stable QFont using pixelSize to prevent Windows 125%/150% clipping."""
    font = QFont("Segoe UI")
    font.setPixelSize(max(8, int(pixel_size)))
    font.setWeight(QFont.DemiBold if bold else QFont.Normal)
    return font


def relative_luminance(color: QColor) -> float:
    """Compute WCAG 2.2 relative luminance L = 0.2126*R + 0.7152*G + 0.0722*B in [0, 1]."""

    def _channel(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r = _channel(color.redF())
    g = _channel(color.greenF())
    b = _channel(color.blueF())
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def adaptive_text_color(
    bg_color: QColor,
    *,
    dark_text: str = "#0F172A",
    light_text: str = "#F8FAFC",
) -> QColor:
    """Return high-contrast text color based on background relative luminance."""
    return QColor(dark_text if relative_luminance(bg_color) > 0.42 else light_text)


def format_compact_eur(
    val: float,
    privacy: bool = False,
    *,
    show_sign: bool = False,
    signed: bool = False,
    decimals: int = 1,
) -> str:
    """Format monetary values in compact European notation (€, k€, M€) with privacy support."""
    if privacy:
        return "••• €"
    num = safe_float(val)
    if not math.isfinite(num):
        num = 0.0
    if abs(num) < 1e-9:
        num = 0.0
    use_sign = show_sign or signed
    sign = "+" if (use_sign and num > 0) else ("-" if num < 0 else "")
    abs_val = abs(num)
    prec = max(0, int(decimals))

    if abs_val >= 1_000_000.0:
        scaled = abs_val / 1_000_000.0
        formatted = f"{scaled:.{prec}f}"
        if "." in formatted:
            formatted = formatted.rstrip("0").rstrip(".")
        return f"{sign}{formatted.replace('.', ',')} M€"

    if abs_val >= 1_000.0:
        scaled = abs_val / 1_000.0
        eff_prec = 0 if abs_val >= 100_000.0 else prec
        formatted = f"{scaled:.{eff_prec}f}"
        if "." in formatted:
            formatted = formatted.rstrip("0").rstrip(".")
        return f"{sign}{formatted.replace('.', ',')} k€"

    if abs_val < 100.0 and abs_val != round(abs_val) and prec > 0:
        formatted = f"{abs_val:.{min(2, prec)}f}".replace(".", ",")
        return f"{sign}{formatted} €"

    return f"{sign}{int(round(abs_val))} €"


def draw_chart_surface(
    painter: QPainter,
    rect: QRectF | QRect,
    theme: Optional[Theme] = None,
    *,
    radius: float = 12.0,
) -> None:
    """Paint a rounded glass chart surface instead of an opaque 90-degree fillRect."""
    if theme is None:
        dev = painter.device()
        theme = _widget_theme(dev) if isinstance(dev, QWidget) else Theme()
    r = QRectF(rect).adjusted(1.0, 1.0, -1.0, -1.0)
    if r.width() <= 2.0 or r.height() <= 2.0:
        return
    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    is_dark = bool(getattr(theme, "dark", False))
    bg = QColor(15, 23, 42, 118) if is_dark else QColor(248, 250, 252, 168)
    border = QColor(255, 255, 255, 18) if is_dark else QColor(15, 23, 42, 16)
    painter.setPen(QPen(border, 1.0))
    painter.setBrush(bg)
    painter.drawRoundedRect(r, float(radius), float(radius))
    painter.restore()


def build_smooth_bezier_path(
    points: Sequence[QPointF],
    *,
    tension: float = 0.35,
    clamp_monotone: bool = True,
) -> QPainterPath:
    """Build a Fritsch-Carlson monotone cubic Bezier QPainterPath with zero overshoot."""
    path = QPainterPath()
    pts = [
        QPointF(float(p.x()), float(p.y()))
        for p in points
        if math.isfinite(p.x()) and math.isfinite(p.y())
    ]
    n = len(pts)
    if n == 0:
        return path
    path.moveTo(pts[0])
    if n == 1:
        return path
    if n == 2:
        path.lineTo(pts[1])
        return path

    # Step 1: Secant slopes delta_i = dy_i / dx_i
    dx: list[float] = []
    dy: list[float] = []
    delta: list[float] = []
    for i in range(n - 1):
        h = pts[i + 1].x() - pts[i].x()
        v = pts[i + 1].y() - pts[i].y()
        dx.append(h)
        dy.append(v)
        delta.append(v / h if abs(h) > 1e-6 else 0.0)

    # Step 2: Provisional nodal tangents m_i
    m = [0.0] * n
    m[0] = delta[0]
    m[-1] = delta[-1]
    for i in range(1, n - 1):
        if delta[i - 1] * delta[i] <= 0.0:
            m[i] = 0.0
        else:
            h0 = abs(dx[i - 1])
            h1 = abs(dx[i])
            if h0 + h1 > 1e-6:
                w1 = 2.0 * h1 + h0
                w2 = h1 + 2.0 * h0
                m[i] = (w1 + w2) / (w1 / delta[i - 1] + w2 / delta[i])
            else:
                m[i] = 0.5 * (delta[i - 1] + delta[i])

    # Step 3: Fritsch-Carlson monotonicity constraint (alpha^2 + beta^2 <= 9)
    if clamp_monotone:
        for i in range(n - 1):
            if abs(delta[i]) <= 1e-9:
                m[i] = 0.0
                m[i + 1] = 0.0
            else:
                alpha = m[i] / delta[i]
                beta = m[i + 1] / delta[i]
                if alpha < 0.0:
                    m[i] = 0.0
                    alpha = 0.0
                if beta < 0.0:
                    m[i + 1] = 0.0
                    beta = 0.0
                hypot = math.hypot(alpha, beta)
                if hypot > 3.0:
                    tau = 3.0 / hypot
                    m[i] = tau * alpha * delta[i]
                    m[i + 1] = tau * beta * delta[i]

    # Step 4: Convert Hermite tangents into cubic Bezier control points
    gamma = max(0.10, min(0.48, float(tension)))
    for i in range(n - 1):
        p0 = pts[i]
        p1 = pts[i + 1]
        h = dx[i]
        if abs(h) <= 1e-6:
            path.lineTo(p1)
            continue
        c1x = p0.x() + h * gamma
        c2x = p1.x() - h * gamma
        c1y = p0.y() + m[i] * h * gamma
        c2y = p1.y() - m[i + 1] * h * gamma
        if clamp_monotone:
            low_y = min(p0.y(), p1.y())
            high_y = max(p0.y(), p1.y())
            c1y = max(low_y, min(high_y, c1y))
            c2y = max(low_y, min(high_y, c2y))
        path.cubicTo(QPointF(c1x, c1y), QPointF(c2x, c2y), p1)
    return path


def draw_area_gradient(
    painter: QPainter,
    curve_path: QPainterPath,
    first_pt: QPointF | Sequence[QPointF],
    last_pt: Optional[QPointF] = None,
    baseline_y: float = 0.0,
    color: QColor | None = None,
    *,
    top_alpha: int = 76,
    mid_alpha: int = 24,
    bottom_alpha: int = 0,
) -> None:
    """Fill the region under curve_path down to baseline_y with a 3-stop vertical gradient.

    Supports both signatures:
      - draw_area_gradient(painter, curve_path, first_pt, last_pt, baseline_y, color)
      - draw_area_gradient(painter, curve_path, points_list, baseline_y, color)
    """
    resolved_color = QColor(color) if color is not None else QColor("#0A84FF")
    if isinstance(first_pt, Sequence) and not isinstance(first_pt, QPointF):
        pts = list(first_pt)
        if len(pts) < 2:
            return
        p_start = QPointF(pts[0])
        p_end = QPointF(pts[-1])
        if isinstance(last_pt, (int, float)):
            if isinstance(baseline_y, QColor):
                resolved_color = QColor(baseline_y)
            baseline_y = float(last_pt)
    else:
        if last_pt is None:
            return
        p_start = QPointF(first_pt)
        p_end = QPointF(last_pt)

    if curve_path.isEmpty():
        return

    fill_path = QPainterPath(curve_path)
    fill_path.lineTo(QPointF(p_end.x(), float(baseline_y)))
    fill_path.lineTo(QPointF(p_start.x(), float(baseline_y)))
    fill_path.closeSubpath()

    bounds = curve_path.boundingRect()
    top_y = min(bounds.top(), p_start.y(), p_end.y())
    bot_y = max(float(baseline_y), top_y + 1.0)

    grad = QLinearGradient(0.0, top_y, 0.0, bot_y)
    c_top = QColor(resolved_color)
    c_top.setAlpha(max(0, min(255, int(top_alpha))))
    c_mid = QColor(resolved_color)
    c_mid.setAlpha(max(0, min(255, int(mid_alpha))))
    c_bot = QColor(resolved_color)
    c_bot.setAlpha(max(0, min(255, int(bottom_alpha))))

    grad.setColorAt(0.0, c_top)
    grad.setColorAt(0.58, c_mid)
    grad.setColorAt(1.0, c_bot)

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QBrush(grad))
    painter.drawPath(fill_path)
    painter.restore()


def draw_crosshair_and_halo(
    painter: QPainter,
    pt: QPointF,
    plot_rect: QRectF | QRect | float,
    color: QColor | float,
    *,
    theme: Optional[Theme] = None,
    draw_vertical: bool = True,
    draw_horizontal: bool = False,
) -> None:
    """Draw a dashed crosshair inside plot_rect and a 3-layer glowing halo on pt."""
    if isinstance(plot_rect, (int, float)) and isinstance(color, (int, float)):
        top_y = float(plot_rect)
        bottom_y = float(color)
        rect = QRectF(pt.x() - 1000.0, top_y, 2000.0, max(1.0, bottom_y - top_y))
        actual_color = QColor("#0A84FF")
    else:
        rect = QRectF(plot_rect)
        actual_color = QColor(color)

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)

    line_col = QColor(actual_color)
    line_col.setAlpha(135)
    cross_pen = QPen(line_col, 1.1, Qt.DashLine)
    cross_pen.setDashPattern([4.0, 4.0])
    painter.setPen(cross_pen)

    if draw_vertical and rect.height() > 0:
        painter.drawLine(QPointF(pt.x(), rect.top()), QPointF(pt.x(), rect.bottom()))
    if draw_horizontal and rect.width() > 0:
        painter.drawLine(QPointF(rect.left(), pt.y()), QPointF(rect.right(), pt.y()))

    outer_halo = QColor(actual_color)
    outer_halo.setAlpha(38)
    painter.setPen(Qt.NoPen)
    painter.setBrush(outer_halo)
    painter.drawEllipse(pt, 11.0, 11.0)

    inner_halo = QColor(actual_color)
    inner_halo.setAlpha(78)
    painter.setBrush(inner_halo)
    painter.drawEllipse(pt, 6.8, 6.8)

    core_bg = _chart_tooltip_bg(theme) if theme is not None else QColor(17, 24, 39, 245)
    painter.setPen(QPen(actual_color, 2.4))
    painter.setBrush(core_bg)
    painter.drawEllipse(pt, 4.5, 4.5)
    painter.restore()


def draw_chart_tooltip(
    painter: QPainter,
    anchor: QPointF,
    title: str,
    lines: Sequence[tuple[str, str, QColor | None] | str],
    bounds: QRectF | QRect,
    *,
    theme: Optional[Theme] = None,
    accent_color: QColor | None = None,
) -> QRectF:
    """Draw a viewport-clamped Liquid Glass tooltip supporting string and (label, value, color) rows."""
    if theme is None:
        dev = painter.device()
        theme = _widget_theme(dev) if isinstance(dev, QWidget) else Theme()

    painter.save()
    painter.setRenderHint(QPainter.Antialiasing, True)
    viewport = QRectF(bounds)
    margin = 8.0

    title_font = chart_font(12, bold=True)
    label_font = chart_font(11, bold=False)
    value_font = chart_font(11, bold=True)
    title_fm = QFontMetrics(title_font)
    label_fm = QFontMetrics(label_font)
    value_fm = QFontMetrics(value_font)

    header_extra = 16.0 if accent_color is not None else 0.0
    max_row_w = float(title_fm.horizontalAdvance(str(title)) + header_extra)

    normalised_rows: list[tuple[str, str, QColor | None]] = []
    for item in lines:
        if isinstance(item, tuple):
            lbl = str(item[0] or "")
            val = str(item[1] or "") if len(item) > 1 else ""
            col = item[2] if len(item) > 2 else None
            normalised_rows.append((lbl, val, col))
            dot_w = 14.0 if col is not None else 0.0
            row_w = (
                dot_w
                + label_fm.horizontalAdvance(lbl)
                + 18.0
                + value_fm.horizontalAdvance(val)
            )
            max_row_w = max(max_row_w, row_w)
        else:
            text = str(item or "")
            normalised_rows.append((text, "", None))
            max_row_w = max(max_row_w, float(label_fm.horizontalAdvance(text)))

    avail_w = max(48.0, viewport.width() - margin * 2.0)
    avail_h = max(32.0, viewport.height() - margin * 2.0)
    row_h = 19.0
    header_h = 28.0 if title else 10.0
    width = min(avail_w, max(min(168.0, avail_w), max_row_w + 28.0))
    height = min(avail_h, header_h + len(normalised_rows) * row_h + 8.0)

    tx = anchor.x() + 14.0
    if tx + width > viewport.right() - margin:
        tx = anchor.x() - width - 14.0
    tx = max(viewport.left() + margin, min(tx, viewport.right() - width - margin))

    ty = anchor.y() - height - 12.0
    if ty < viewport.top() + margin:
        ty = anchor.y() + 14.0
    ty = max(viewport.top() + margin, min(ty, viewport.bottom() - height - margin))

    rect = QRectF(tx, ty, width, height)

    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(2, 8, 23, 76 if getattr(theme, "dark", False) else 34))
    painter.drawRoundedRect(rect.translated(0.0, 3.0), 11.0, 11.0)

    border_col = QColor(accent_color) if accent_color is not None else _chart_grid(theme)
    if accent_color is not None:
        border_col.setAlpha(175)
    painter.setPen(QPen(border_col, 1.2))
    painter.setBrush(_chart_tooltip_bg(theme))
    painter.drawRoundedRect(rect, 11.0, 11.0)

    cursor_y = ty + 7.0
    if title:
        title_x = tx + 12.0
        if accent_color is not None:
            painter.setPen(Qt.NoPen)
            painter.setBrush(accent_color)
            painter.drawEllipse(QRectF(title_x, cursor_y + 6.0, 8.0, 8.0))
            title_x += 14.0
        painter.setFont(title_font)
        painter.setPen(_chart_text(theme))
        max_title_px = max(20, int(tx + width - title_x - 10.0))
        elided_title = title_fm.elidedText(str(title), Qt.ElideRight, max_title_px)
        painter.drawText(
            QRectF(title_x, cursor_y, max_title_px, 20.0),
            Qt.AlignLeft | Qt.AlignVCenter,
            elided_title,
        )
        cursor_y += 22.0

    for lbl, val, row_col in normalised_rows:
        if cursor_y + row_h > ty + height - 2.0:
            break
        row_x = tx + 12.0
        if row_col is not None:
            painter.setPen(Qt.NoPen)
            painter.setBrush(row_col)
            painter.drawEllipse(QRectF(row_x, cursor_y + 5.5, 7.0, 7.0))
            row_x += 12.0

        if val:
            painter.setFont(value_font)
            painter.setPen(_chart_text(theme))
            val_w = min(width * 0.55, float(value_fm.horizontalAdvance(val) + 6.0))
            val_rect = QRectF(tx + width - 12.0 - val_w, cursor_y, val_w, row_h)
            painter.drawText(
                val_rect,
                Qt.AlignRight | Qt.AlignVCenter,
                value_fm.elidedText(val, Qt.ElideRight, int(val_w)),
            )

            painter.setFont(label_font)
            painter.setPen(_chart_muted(theme))
            lbl_w = max(20.0, val_rect.left() - row_x - 6.0)
            painter.drawText(
                QRectF(row_x, cursor_y, lbl_w, row_h),
                Qt.AlignLeft | Qt.AlignVCenter,
                label_fm.elidedText(lbl, Qt.ElideRight, int(lbl_w)),
            )
        else:
            painter.setFont(label_font)
            painter.setPen(_chart_muted(theme))
            lbl_w = max(20.0, tx + width - row_x - 12.0)
            painter.drawText(
                QRectF(row_x, cursor_y, lbl_w, row_h),
                Qt.AlignLeft | Qt.AlignVCenter,
                label_fm.elidedText(lbl, Qt.ElideRight, int(lbl_w)),
            )
        cursor_y += row_h

    painter.restore()
    return rect
