"""Portuguese text for the buttons and edit menus that Qt itself creates."""

from __future__ import annotations

from PySide6.QtCore import QTranslator
from PySide6.QtWidgets import QApplication

# PySide6 only ships Brazilian Portuguese ("Salvar"), so the few strings users
# see are kept here instead of loading a Qt catalogue.
_BUTTONS = {
    "OK": "OK",
    "Save": "Guardar",
    "Save All": "Guardar tudo",
    "Open": "Abrir",
    "&Yes": "&Sim",
    "Yes to &All": "Sim para &todos",
    "&No": "&Não",
    "N&o to All": "Nã&o para todos",
    "Abort": "Interromper",
    "Retry": "Tentar novamente",
    "Ignore": "Ignorar",
    "Close": "Fechar",
    "Cancel": "Cancelar",
    "Discard": "Rejeitar",
    "Help": "Ajuda",
    "Apply": "Aplicar",
    "Reset": "Repor",
    "Restore Defaults": "Repor predefinições",
}
_EDIT_MENU = {
    "&Undo": "&Anular",
    "&Redo": "&Refazer",
    "Cu&t": "Cor&tar",
    "&Copy": "&Copiar",
    "&Paste": "Co&lar",
    "Delete": "Eliminar",
    "Select All": "Selecionar tudo",
}
_TEXT = {
    "QPlatformTheme": _BUTTONS,
    "QLineEdit": _EDIT_MENU,
    "QWidgetTextControl": _EDIT_MENU,
}


class PortugueseStandardText(QTranslator):
    """Translate Qt's own standard buttons and text-editing menus."""

    def isEmpty(self) -> bool:  # type: ignore[override]
        return False

    def translate(  # type: ignore[override]
        self,
        context: str,
        source: str,
        disambiguation: str | None = None,
        n: int = -1,
    ) -> str | None:
        # None means "not translated" and keeps Qt's original text.
        return _TEXT.get(context, {}).get(source)


def install_portuguese_standard_text(app: QApplication) -> None:
    """Install the translator once per application."""
    if getattr(app, "_finance_standard_text", None) is None:
        translator = PortugueseStandardText(app)
        app.installTranslator(translator)
        app._finance_standard_text = translator


__all__ = ["PortugueseStandardText", "install_portuguese_standard_text"]
