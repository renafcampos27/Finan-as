import pytest
from PySide6.QtCore import QDate
from PySide6.QtWidgets import QApplication, QWidget

from database.engine import FinanceDB
from database.repo import Repo
from services.change_journal import ChangeJournalService
from ui.dialogs import HoldingDialog


@pytest.fixture
def repo(tmp_path, empty_profile):
    repo = Repo(FinanceDB(tmp_path / "valuation.sqlite3"))
    yield repo
    repo.db.conn.close()


def test_valuation_follows_the_value_across_edits_and_undo(repo):
    legacy = repo.add_holding("Legacy", "ETF", "Manual", 90, 75)
    position = repo.add_holding(
        "Example", "ETF", "Broker", 100, 75,
        valuation_source="statement", valuation_date="2024-11-30",
    )
    stable_id = repo.holding_by_id(position)["stable_id"]
    expected = {stable_id: ("statement", "2024-11-30")}
    assert repo.holding_by_id(legacy)["stable_id"] not in repo.holding_valuations()
    assert repo.holding_valuations() == expected

    repo.update_holding(position, "Renamed", "ETF", "Broker", 100, 75, fees=5)
    assert repo.holding_valuations() == expected

    journal = ChangeJournalService(repo)
    journal.delete_holding(position, label="Eliminar investimento")
    assert repo.holding_valuations() == {}
    assert journal.undo_latest() is not None
    assert repo.holding_valuations() == expected

    # An older writer which changes the amount cannot inherit the old evidence.
    repo.db.conn.execute("UPDATE holdings SET value=101 WHERE id=?", (position,))
    repo.db.conn.commit()
    assert repo.holding_valuations() == {}

    repo.update_holding(
        position, "Renamed", "ETF", "Broker", 105, 75,
        valuation_source="manual", valuation_date="2024-12-01",
    )
    assert repo.holding_valuations() == {stable_id: ("manual", "2024-12-01")}
    repo.update_holding(position, "Renamed", "ETF", "Broker", 106, 75)
    assert repo.holding_valuations() == {}


def test_valuation_and_holding_edits_roll_back_together(repo, monkeypatch):
    position = repo.add_holding("Example", "ETF", "Broker", 100, 75)

    def reject_snapshot(**_kwargs):
        raise RuntimeError("Simulated snapshot failure")

    monkeypatch.setattr(repo, "_capture_planning_state", reject_snapshot)
    with pytest.raises(RuntimeError, match="Simulated snapshot failure"):
        repo.update_holding(
            position, "Example", "ETF", "Broker", 105, 75,
            valuation_source="statement", valuation_date="2024-12-01",
        )
    assert repo.holding_by_id(position)["value"] == 100
    assert repo.holding_valuations() == {}


def test_holding_editor_does_not_carry_old_evidence_to_a_new_value(repo):
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.repo = repo
    position = repo.add_holding(
        "Example", "ETF", "Broker", 100, 75,
        valuation_source="statement", valuation_date="2024-11-30",
    )
    dialog = HoldingDialog(parent, repo.holding_by_id(position))
    try:
        assert dialog.get_data()["valuation_source"] == "statement"
        assert dialog.get_data()["valuation_date"] == "2024-11-30"
        dialog.value.setValue(110)
        assert dialog.get_data()["valuation_source"] == "manual"
        assert dialog.get_data()["valuation_date"] == ""

        dialog.valuation_source.setCurrentIndex(dialog.valuation_source.findData("statement"))
        dialog.valuation_date.setDate(QDate(2024, 12, 1))
        dialog.accept()
        assert dialog.get_data()["valuation_source"] == "statement"
        assert dialog.get_data()["valuation_date"] == "2024-12-01"
    finally:
        dialog.close()
        parent.close()
        app.processEvents()
