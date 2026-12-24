"""Bank statements keep their meaning and selling an asset is not income."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from database.engine import FinanceDB
from database.repo import Repo
from services.change_journal import ChangeJournalService
from services.financial_intelligence import FinancialIntelligenceService
from services.imports import _DEFAULT_CATEGORY_TERMS, ImportService

CGD = (
    "Consultar saldos e movimentos à ordem\nConta ;0123 - EUR\n\n"
    "Data mov. ;Data valor ;Descrição ;Débito ;Crédito ;Saldo contabilístico ;"
    "Saldo disponível ;Categoria ;\n"
    "13-11-2026;13-11-2026;COMPRA CONTINENTE;45,20;;1.954,80;1.954,80;Compras ;\n"
    "25-11-2026;25-11-2026;VENCIMENTO;;1.500,00;3.454,80;3.454,80;Outros ;\n"
    " ; ; ; ;Saldo contabilístico;3.454,80 EUR; ; ;\n"
)
SANTANDER = (
    "Listagem de Movimentos\nConta:;0001\n\n"
    "Data Operação;Data valor;Descrição;Montante( EUR );Saldo Contabilístico( EUR )\n"
    "20-11-2026;21-11-2026;MB WAY João;-7,5;92,5\n"
    "22-11-2026;22-11-2026;Água;-20,10;72,4\n"
)
REVOLUT = (
    "Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,Balance\n"
    "CARD_PAYMENT,Current,2026-11-02 10:00:00,2026-11-03 10:00:00,Lidl,-12.30,0.00,EUR,COMPLETED,87.70\n"
    "ATM,Current,2026-11-04 10:00:00,2026-11-04 10:00:00,Cash,-100.00,2.00,EUR,COMPLETED,10\n"
    "CARD_PAYMENT,Current,2026-11-05 10:00:00,,Hotel,-80.00,0.00,EUR,REVERTED,\n"
    "CARD_PAYMENT,Current,2026-11-05 11:00:00,,Loja,-30.00,0.00,EUR,PENDING,\n"
    "CARD_PAYMENT,Current,2026-11-06 10:00:00,2026-11-06 11:00:00,Amazon US,-20.00,0.00,USD,COMPLETED,5\n"
)
REVOLUT_PT = (
    "Tipo,Produto,Data de início,Data de Conclusão,Descrição,Montante,Comissão,Moeda,Estado,Saldo\n"
    "Pagamento,Atual,2026-11-02 10:00:00,2026-11-03 10:00:00,Lidl,-12.30,0.50,EUR,CONCLUÍDA,87.70\n"
    "Pagamento,Atual,2026-11-05 10:00:00,,Hotel,-80.00,0.00,EUR,REVERTIDO,\n"
)


@pytest.fixture
def repo(tmp_path: Path):
    database = FinanceDB(tmp_path / "extratos.sqlite3")
    yield Repo(database)
    database.conn.close()


def _read(repo: Repo, tmp_path: Path, text: str, encoding: str = "utf-8"):
    path = tmp_path / "extrato.csv"
    path.write_bytes(text.encode(encoding))
    service = ImportService(repo)
    data = service.read_file(path)
    return service, data, service.suggested_mapping(data.headers)


def _import(service, data, mapping, *, accept: bool = True, **options):
    batch = service.review_batch(data.rows, mapping, source_sha256=data.source_sha256)
    batch = batch.choose_all("accept" if accept else "reject")
    return service.import_reviewed_batch(batch, **options)


def _saved(repo: Repo) -> list[tuple]:
    return [
        tuple(row)
        for row in repo.q(
            "SELECT date,description,amount,category,account FROM transactions ORDER BY id"
        )
    ]


# --- Statements -----------------------------------------------------------


def test_cgd_file_with_closing_separator_is_read_and_balance_is_not_an_account(repo, tmp_path):
    service, data, mapping = _read(repo, tmp_path, CGD, "cp1252")
    assert "" not in data.headers
    assert mapping["account"] == ""
    assert (mapping["amount_debit"], mapping["amount_credit"]) == ("Débito", "Crédito")
    assert len(data.rows) == 2  # the closing balance line is not a movement

    result = _import(service, data, mapping)

    assert (result.created, result.skipped) == (2, 0)
    assert _saved(repo) == [
        ("2026-11-13", "COMPRA CONTINENTE", -45.2, "Supermercado", "Conta principal"),
        ("2026-11-25", "VENCIMENTO", 1500.0, "Diversos", "Conta principal"),
    ]


def test_unnamed_last_column_with_data_is_still_refused(repo, tmp_path):
    text = "Data;Descrição;Valor;\n20/11/2026;Loja;-5,00;extra\n"
    with pytest.raises(ValueError, match="cabeçalhos vazios"):
        _read(repo, tmp_path, text)


def test_santander_balance_is_not_an_account_and_known_bill_is_not_lost(repo, tmp_path):
    service, data, mapping = _read(repo, tmp_path, SANTANDER, "cp1252")
    assert mapping["account"] == ""
    assert mapping["date"] == "Data Operação"
    assert mapping["amount"] == "Montante( EUR )"

    assert _import(service, data, mapping).created == 2
    assert _saved(repo) == [
        ("2026-11-20", "MB WAY João", -7.5, "Diversos", "Conta principal"),
        ("2026-11-22", "Água", -20.1, "Casa e contas", "Conta principal"),
    ]


def test_revolut_uses_description_fee_state_and_currency(repo, tmp_path):
    service, data, mapping = _read(repo, tmp_path, REVOLUT)
    assert mapping["desc"] == "Description"
    assert mapping["merchant"] == ""
    assert any("2 operação(ões)" in warning for warning in data.warnings)
    assert any("comissão" in warning for warning in data.warnings)

    preview = service.preview(data.rows, mapping)
    assert preview.invalid == 1
    assert "USD" in preview.rows[2].reason

    assert _import(service, data, mapping).created == 2
    assert [row[1:3] for row in _saved(repo)] == [("Lidl", -12.3), ("Cash", -102.0)]


def test_portuguese_revolut_file_is_read_the_same_way(repo, tmp_path):
    service, data, mapping = _read(repo, tmp_path, REVOLUT_PT)
    assert mapping["desc"] == "Descrição"
    assert mapping["merchant"] == ""
    _import(service, data, mapping)
    assert [row[1:3] for row in _saved(repo)] == [("Lidl", -12.8)]


def test_foreign_currency_column_does_not_block_an_amount_in_euros(repo, tmp_path):
    text = "Data;Descrição;Montante (EUR);Moeda\n20/11/2026;Loja;-5,00;USD\n"
    service, data, mapping = _read(repo, tmp_path, text)
    assert service.preview(data.rows, mapping).invalid == 0


def test_payee_file_does_not_take_the_other_person_for_the_account(repo, tmp_path):
    text = (
        '"Date","Payee","Account number","Transaction type","Payment reference","Amount (EUR)"\n'
        '"2026-11-02","Spotify","PT50000","MasterCard Payment","","-6.99"\n'
    )
    _service, _data, mapping = _read(repo, tmp_path, text)
    assert (mapping["desc"], mapping["account"]) == ("Payee", "")


def test_real_account_column_is_still_mapped():
    for header in ("Conta", "IBAN", "Account"):
        assert ImportService.suggested_mapping(["Data", "Valor", header])["account"] == header


# --- Categories -----------------------------------------------------------


def test_no_suggestion_ever_costs_the_movement(repo):
    service = ImportService(repo)
    rows = [
        {"Data": "20/11/2026", "Descrição": keyword, "Valor": amount}
        for keyword, _category in _DEFAULT_CATEGORY_TERMS
        for amount in ("-10,00", "10,00")
    ]
    mapping = service.suggested_mapping(list(rows[0]))
    batch = service.review_batch(rows, mapping).choose_all("accept")
    assert [row.effective for row in batch.rows if not row.effective.is_valid] == []
    assert service.preview(rows, mapping).invalid == 0


def test_category_of_an_older_profile_is_kept(repo):
    repo.category_identity("Habitação", create=True)
    assert ImportService(repo).suggest_category("EDP Comercial") == "Habitação"


def test_unknown_category_in_the_file_is_explained(repo, tmp_path):
    service, data, mapping = _read(repo, tmp_path, CGD, "cp1252")
    batch = service.review_batch(data.rows, mapping)
    assert "«Compras»" in batch.rows[0].original.category_note
    assert "«Compras»" in service.preview(data.rows, mapping).rows[0].reason


# --- Repeated files -------------------------------------------------------


COFFEES = "Data;Descrição;Valor\n" + "24/11/2026;CAFE CENTRAL;-0,70\n" * 3


def test_repeating_a_file_can_import_only_what_is_new(repo, tmp_path):
    service, data, mapping = _read(repo, tmp_path, COFFEES)
    assert service.preview(data.rows, mapping).existing == 0
    assert _import(service, data, mapping, skip_existing=True).created == 3

    assert service.preview(data.rows, mapping).existing == 3
    assert _import(service, data, mapping, skip_existing=True).created == 0

    # A longer statement adds just the fourth coffee and the new purchase.
    longer = COFFEES + "24/11/2026;CAFE CENTRAL;-0,70\n25/11/2026;Livro;-9,00\n"
    service, data, mapping = _read(repo, tmp_path, longer)
    result = _import(service, data, mapping, skip_existing=True)
    assert (result.created, result.skipped_duplicates) == (2, 3)


def test_everything_can_still_be_imported_again_on_purpose(repo, tmp_path):
    service, data, mapping = _read(repo, tmp_path, COFFEES)
    _import(service, data, mapping)
    assert _import(service, data, mapping).created == 3


@pytest.fixture
def page(monkeypatch, repo):
    from types import SimpleNamespace

    from PySide6.QtWidgets import QApplication, QMessageBox

    from ui.pages.tools import SmartImportPage

    QApplication.instance() or QApplication([])
    messages: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "information", staticmethod(lambda *args, **_kw: messages.append(args[2]))
    )
    service = ImportService(repo)
    app = SimpleNamespace(
        repo=repo, import_service=service, analytics_service=None,
        payments_service=None, theme=SimpleNamespace(privacy=False),
        notify_data_changed=lambda *_args: None,
    )
    widget = SmartImportPage(app)
    widget.messages = messages
    yield widget
    widget.close()
    widget.deleteLater()


@pytest.mark.parametrize(("answer", "expected"), [("new", 3), ("all", 6), ("cancel", 3)])
def test_page_asks_before_repeating_movements(page, repo, tmp_path, monkeypatch, answer, expected):
    path = tmp_path / "cafes.csv"
    path.write_text(COFFEES, encoding="utf-8")
    asked: list[tuple[int, int]] = []

    def ask(existing, total):
        asked.append((existing, total))
        return answer

    monkeypatch.setattr(page, "_ask_about_existing", ask)
    assert page.load_statement_file(path)
    page.import_rows()
    assert asked == []  # nothing repeated yet, so no question

    assert page.load_statement_file(path)
    page.import_rows()
    assert asked == [(3, 3)]
    assert repo.movement_count() == expected


def test_page_says_which_rows_were_left_out(page, tmp_path):
    path = tmp_path / "revolut.csv"
    path.write_text(REVOLUT, encoding="utf-8")
    assert page.load_statement_file(path)
    page._review_batch = page._review_batch.choose_all("accept")
    page.populate_preview()
    page.import_rows()
    assert "1 linha(s) ficaram de fora" in page.messages[-1]
    assert "USD" in page.messages[-1]


def test_page_ignores_a_mapping_saved_with_the_old_mistakes(page, repo, tmp_path):
    page.import_service.save_mapping(
        {"account": "Saldo Contabilístico( EUR )", "desc": "Descrição", "date": "Data valor"}
    )
    path = tmp_path / "santander.csv"
    path.write_bytes(SANTANDER.encode("cp1252"))
    assert page.load_statement_file(path)
    mapping = page.import_mapping()
    assert mapping["account"] == ""
    assert mapping["date"] == "Data valor"  # a valid choice of the user still wins


# --- Sales and balances ---------------------------------------------------


def _holding(repo: Repo, name: str = "ETF") -> int:
    return repo.add_holding(name, "ETF", "Corretora", 1400, 1000, acquisition_date="2024-01-05")


def _sell(repo: Repo, holding: int, *, value: float = 1500.0, fees: float = 0.0, **options):
    return repo.record_investment_disposal(
        holding, sale_date=date.today().isoformat(), sale_value_eur=value,
        sale_fees_eur=fees, account="Conta principal", **options,
    )


def _month(repo: Repo) -> dict:
    today = date.today()
    start, end, _month_key = repo.month_period(today.year, today.month)
    return repo.totals_for_payment_period(start, end)


def test_sale_without_fees_is_saved_and_is_not_income(repo):
    repo.add_transaction(date.today().isoformat(), "Ordenado", 1000.0, "Rendimentos")
    before = _month(repo)
    cash = repo.cash_balance(date.today().isoformat())

    _sell(repo, _holding(repo))

    after = _month(repo)
    assert (after["income"], after["savings"]) == (before["income"], before["savings"])
    assert repo.cash_balance(date.today().isoformat()) == pytest.approx(cash + 1500)
    assert repo.q("SELECT COUNT(*) AS c FROM holdings")[0]["c"] == 0


def test_worthless_position_can_be_closed_without_a_bank_movement(repo):
    _sell(repo, _holding(repo), value=0.0)
    assert repo.movement_count() == 0


def test_several_sales_share_one_category(repo):
    repo.category_identity("Investimentos", create=True, kind="expense")
    for name in ("A", "B", "C"):
        _sell(repo, _holding(repo, name))
    assert {row[3] for row in _saved(repo)} == {"Venda de investimentos"}
    names = [row["name"] for row in repo.q("SELECT name FROM categories")]
    assert not [name for name in names if "(Receita" in name]


def test_a_name_clash_reuses_the_category_made_before(repo):
    repo.category_identity("Investimentos", create=True, kind="expense")
    first = repo.category_identity("Investimentos", create=True, kind="income")
    second = repo.category_identity("Investimentos", create=True, kind="income")
    assert first == second
    assert first[1] == "Investimentos (Receita)"


def test_sale_undo_and_category_health_still_work(repo):
    journal = ChangeJournalService(repo)
    _sell(repo, _holding(repo), journal=journal)
    sale = repo.q("SELECT id FROM transactions")[0]["id"]
    assert repo.transaction_full_by_id(sale)["category_inconsistent"] == 0
    assert journal.undo_latest()["status"] == "undone"
    assert repo.movement_count() == 0
    assert len(repo.holdings()) == 1


def test_net_worth_change_shows_the_sale_apart_from_income(repo):
    _sell(repo, _holding(repo))
    today = date.today()
    bridge = FinancialIntelligenceService(repo).net_worth_bridge(
        today.replace(day=1).isoformat(), today.isoformat()
    )
    assert bridge["income"] == 0
    assert bridge["investment_sale_cash"] == pytest.approx(1500)
    assert bridge["cash_adjustment"] == pytest.approx(0)


def test_account_can_have_a_zero_reference_balance(repo):
    repo.set_financial_account_reference(
        "Conta nova", 0.0, date.today().isoformat(), balance_known=True
    )
    row = next(r for r in repo.financial_accounts() if r["name"] == "Conta nova")
    assert (row["reference_balance"], row["balance_known"]) == (0.0, 1)
