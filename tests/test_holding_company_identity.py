import pytest
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from database.engine import FinanceDB
from database.repo import Repo
from services.change_journal import ChangeJournalService
from ui.dialogs import HoldingDialog


@pytest.fixture
def repo(tmp_path, empty_profile):
    repo = Repo(FinanceDB(tmp_path / "company-holdings.sqlite3"))
    yield repo
    repo.db.conn.close()


def test_company_identity_follows_the_stable_holding_id_and_undo(repo):
    position = repo.add_holding(
        "Example", "Ações", "Broker A", 100, 75,
        company_ticker=" msft ", company_exchange="xnas",
        valuation_source="statement", valuation_date="2024-12-01",
    )
    second = repo.add_holding(
        "Same display name", "Ação", "Broker B", 50, 25,
        company_ticker="9988", company_exchange="HKEX",
    )
    legacy = repo.add_holding("Example", "Ações", "Legacy", 90, 75)
    stable_id = repo.holding_by_id(position)["stable_id"]
    second_id = repo.holding_by_id(second)["stable_id"]
    expected = {stable_id: ("MSFT", "NASDAQ"), second_id: ("9988", "HKEX")}
    assert repo.holding_by_id(legacy)["stable_id"] not in expected
    assert repo.holding_company_identities() == expected

    repo.update_holding(position, "Renamed", "Ações", "Broker A", 100, 75, fees=5)
    assert repo.holding_company_identities() == expected
    assert repo.holding_valuations()[stable_id] == ("statement", "2024-12-01")

    journal = ChangeJournalService(repo)
    journal.delete_holding(position, label="Eliminar investimento")
    assert repo.holding_company_identities() == {second_id: ("9988", "HKEX")}
    assert journal.undo_latest() is not None
    assert repo.holding_company_identities() == expected

    repo.update_holding(position, "Renamed", "ETF", "Broker A", 100, 75)
    repo.update_holding(position, "Renamed", "Ações", "Broker A", 100, 75)
    assert repo.holding_company_identities() == {second_id: ("9988", "HKEX")}


def test_company_identity_rejects_bad_types_and_rolls_back_with_holding(repo, monkeypatch):
    with pytest.raises(ValueError, match="Ações"):
        repo.add_holding("Fund", "ETF", "Broker", 100, 75, company_ticker="MSFT", company_exchange="XNAS")
    with pytest.raises(ValueError, match="ticker e a bolsa"):
        repo.add_holding("Incomplete", "Ações", "Broker", 100, 75, company_ticker="MSFT")

    position = repo.add_holding(
        "Original", "Ações", "Broker", 100, 75, company_ticker="BRK.B", company_exchange="XNYS"
    )
    stable_id = repo.holding_by_id(position)["stable_id"]

    def reject_snapshot(**_kwargs):
        raise RuntimeError("Simulated snapshot failure")

    monkeypatch.setattr(repo, "_capture_planning_state", reject_snapshot)
    with pytest.raises(RuntimeError, match="Simulated snapshot failure"):
        repo.update_holding(
            position, "Edited", "Ações", "Broker", 105, 75,
            company_ticker="MSFT", company_exchange="NASDAQ",
        )
    assert repo.holding_by_id(position)["name"] == "Original"
    assert repo.holding_company_identities() == {stable_id: ("BRK.B", "NYSE")}


def test_holding_editor_company_fields_apply_only_to_stocks(repo, monkeypatch):
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.repo = repo
    position = repo.add_holding(
        "Example", "Ações", "Broker", 100, 75, company_ticker="MSFT", company_exchange="NASDAQ"
    )
    dialog = HoldingDialog(parent, repo.holding_by_id(position))
    try:
        assert dialog.company_ticker.isVisibleTo(dialog)
        assert dialog.get_data()["company_ticker"] == "MSFT"
        dialog.company_exchange.clear()
        errors = []
        monkeypatch.setattr(QMessageBox, "warning", lambda *_args: errors.append(_args[-1]))
        dialog.accept()
        assert len(errors) == 1
        assert "ticker e a bolsa" in errors[0]

        dialog.asset_class.setCurrentText("ETF")
        assert not dialog.company_ticker.isVisibleTo(dialog)
        assert dialog.get_data()["company_ticker"] == ""
        dialog.asset_class.setCurrentText("Ações")
        assert dialog.company_ticker.isVisibleTo(dialog)
        dialog.company_exchange.setText("xnas")
        assert dialog.get_data()["company_exchange"] == "NASDAQ"
    finally:
        dialog.close()
        parent.close()
        app.processEvents()
