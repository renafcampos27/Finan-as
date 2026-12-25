"""Names stay on the device, hidden values stay hidden and undo undoes it all."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from database.engine import FinanceDB
from database.repo import Repo
from services.ai import AIService
from services.backup import BackupService
from services.change_journal import ChangeJournalService
from utils.output_security import mask_euro_amounts, private_change_label

ACCOUNT = "Conta principal"


class _Secrets:
    def __init__(self, value: str = "") -> None:
        self.value = value

    def read(self) -> str:
        return self.value

    def write(self, value: str) -> None:
        self.value = value

    def delete(self) -> None:
        self.value = ""


@pytest.fixture
def repo(tmp_path: Path):
    database = FinanceDB(tmp_path / "privacidade.sqlite3")
    yield Repo(database)
    database.conn.close()


# --- What is sent to the AI -----------------------------------------------


@pytest.mark.parametrize(
    ("text", "hidden"),
    [
        ("MB WAY RUI MARTINS", "MARTINS"),
        ("TRANSF. IMEDIATA RUI MARTINS", "MARTINS"),
        ("TRF CRED SEPA+ DE MARIA SILVA", "SILVA"),
        ("TRF. IMEDIATA P/ ANA COSTA", "COSTA"),
        ("Transferência para Ana Costa", "Costa"),
        ("TRF P/ Dr. António Sousa", "Sousa"),
        ("Renda Sr. Martins", "Martins"),
        ("Prenda João Pedro Silva", "Silva"),
        ("NIF 123.456.789", "123"),
        ("PT50.0002.0123.12345678901.54", "0002"),
    ],
)
def test_people_and_numbers_are_hidden_from_the_ai(text, hidden):
    assert hidden not in AIService.sanitize_text(text)


@pytest.mark.parametrize(
    "text",
    [
        "MB WAY CONTINENTE", "COMPRA PINGO DOCE LISBOA", "DEB DIR VODAFONE",
        "Transferência Interna", "Transferência para Conta Poupança",
        "CP 12 bilhetes comboio Lisboa Porto", "Farmácia Sousa",
        "Porque gastei mais em restaurantes em novembro?",
    ],
)
def test_useful_descriptions_are_kept_for_the_ai(text):
    assert AIService.sanitize_text(text) == text


# --- Privacy mode ---------------------------------------------------------


def test_amounts_inside_sentences_are_hidden():
    text = mask_euro_amounts("Subscrições: 76,96 € (2,8%) de 1 234,50 € e 7,0 k€")
    assert not any(value in text for value in ("76", "234", "7,0"))
    assert "2,8%" in text


def test_change_labels_do_not_show_the_movement_in_privacy_mode():
    assert private_change_label("Edição · Farmácia", True) == "Edição · dados ocultos"
    assert private_change_label("Edição · Farmácia", False) == "Edição · Farmácia"


def test_charts_do_not_read_hidden_amounts_aloud():
    from types import SimpleNamespace

    from PySide6.QtWidgets import QApplication

    from ui.components.charts.base import StableChart
    from ui.core.theme import Theme

    QApplication.instance() or QApplication([])
    state = SimpleNamespace(theme=Theme(privacy=True))
    chart = StableChart(lambda: state.theme)
    chart.setAccessibleDescription("Previsto 120 €, real 95,50 €")
    assert "120" not in chart.accessibleDescription()
    state.theme = Theme(privacy=False)
    chart.setAccessibleDescription("Previsto 120 €")
    assert "120 €" in chart.accessibleDescription()
    chart.close()


# --- Undo -----------------------------------------------------------------


def _rules(repo: Repo) -> dict[str, tuple[str, str]]:
    return {
        row["keyword"]: (row["category"], row["split_json"])
        for row in repo.category_rules()
    }


def _recategorise(repo, journal, movement: int, keyword: str, category: str) -> None:
    def change() -> None:
        repo.update_transaction_fields(movement, {"category": category}, commit=False)
        repo.add_category_rule(keyword, category, [], commit=False)

    journal.run_with_snapshot(
        [movement], change, label="Edição · teste", action_type="edit",
        rule_keywords=[keyword],
    )


def test_undo_removes_the_rule_learned_with_the_category(repo):
    journal = ChangeJournalService(repo)
    movement = repo.add_transaction("2026-12-01", "Loja", -10, "Diversos", ACCOUNT)
    before = _rules(repo)
    _recategorise(repo, journal, movement, "loja", "Lazer")
    assert _rules(repo)["loja"][0] == "Lazer"
    assert journal.undo_latest()["status"] == "undone"
    assert _rules(repo) == before


def test_undo_brings_back_the_rule_that_was_replaced(repo):
    journal = ChangeJournalService(repo)
    repo.add_category_rule("loja", "Diversos", [("Diversos", 70), ("Lazer", 30)])
    before = _rules(repo)["loja"]
    movement = repo.add_transaction("2026-12-01", "Loja", -10, "Diversos", ACCOUNT)
    _recategorise(repo, journal, movement, "loja", "Lazer")
    journal.undo_latest()
    assert _rules(repo)["loja"] == before


@pytest.mark.parametrize("kind", ["edit", "delete"])
def test_undo_after_merging_accounts_does_not_count_money_twice(repo, kind):
    journal = ChangeJournalService(repo)
    movement = repo.add_transaction("2026-12-01", "Loja", -30, "Diversos", "Antiga")
    repo.add_transaction("2026-12-02", "Outra", -10, "Diversos", "Nova")
    if kind == "edit":
        journal.run_with_snapshot(
            [movement],
            lambda: repo.update_transaction_fields(
                movement, {"description": "Editada"}, commit=False
            ),
            label="Edição · Loja", action_type="inline_edit",
        )
    else:
        journal.delete_transactions([movement], label="Eliminar")
    accounts = {row["name"]: row["stable_id"] for row in repo.financial_accounts()}
    repo.merge_financial_identities("account", accounts["Antiga"], accounts["Nova"])

    assert journal.undo_latest()["status"] == "undone"

    rows = repo.q("SELECT DISTINCT account,account_id FROM transactions")
    assert [tuple(row) for row in rows] == [("Nova", accounts["Nova"])]


# --- Backups --------------------------------------------------------------


KEYS = ("backup_encryption_enabled", "secondary_backup_enabled", "backup_on_close")


def _backup_service(tmp_path: Path, name: str) -> BackupService:
    folder = tmp_path / name
    folder.mkdir(exist_ok=True)
    return BackupService(
        Repo(FinanceDB(folder / "financas.sqlite3")),
        secret_store=_Secrets("palavra-passe-1"),
        password_history_store=_Secrets(),
    )


def test_restoring_an_old_backup_keeps_the_protections_in_use(tmp_path):
    service = _backup_service(tmp_path, "perfil")
    service.save_preferences(1440, 15, False, False, False, "")
    old = service.create_manual_backup()
    second = tmp_path / "segunda"
    service.save_preferences(1440, 30, True, True, True, str(second))

    service.restore_backup(old)

    assert set(service.restored_protections) == {
        "cifragem", "segunda cópia", "backup ao fechar",
    }
    after = _backup_service(tmp_path, "perfil").preferences()
    assert all(after[key] for key in KEYS)
    assert after["backup_keep"] == 30
    assert Path(after["secondary_backup_directory"]) == second


def test_restoring_does_not_turn_on_what_was_off(tmp_path):
    service = _backup_service(tmp_path, "perfil")
    service.save_preferences(1440, 15, False, False, False, "")
    old = service.create_manual_backup()
    service.restore_backup(old)
    assert service.restored_protections == ()
    after = _backup_service(tmp_path, "perfil").preferences()
    assert not any(after[key] for key in KEYS)


def test_two_computers_can_share_the_second_folder(tmp_path):
    shared = tmp_path / "partilhada"
    services = [_backup_service(tmp_path, name) for name in ("pc1", "pc2")]
    names: list[set[str]] = []
    for service in services:
        service.save_preferences(1440, 2, False, False, True, str(shared))
        made = set()
        for _ in range(3):
            made.add(service.create_auto_backup().name)
            time.sleep(1.05)  # The names use the time in seconds.
        names.append(made)
    left = {path.name for path in shared.iterdir()}
    assert [len(left & made) for made in names] == [2, 2]
