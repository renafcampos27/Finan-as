"""Accounts and categories can be created, renamed and retired without losses."""

from __future__ import annotations

import pytest

from database.engine import FinanceDB
from database.repo import Repo
from utils import category_style
from utils.category_style import category_color, category_icon, clean_styles


@pytest.fixture
def repo(tmp_path):
    repo = Repo(FinanceDB(tmp_path / "catalog.sqlite3"))
    yield repo
    repo.db.conn.close()
    category_style.use_styles({})


def _balance(repo, name: str) -> float:
    return next(r["balance"] for r in repo.account_balances() if r["account"] == name)


def test_a_new_profile_has_no_invented_budget(repo) -> None:
    assert sum(row["budget"] for row in repo.category_rows()) == 0


def test_the_balance_is_unknown_until_it_is_given_or_income_appears(repo) -> None:
    assert not repo.balance_is_known()
    repo.add_transaction("2026-12-01", "Café", -1.2, "Restaurantes", "Conta principal")
    assert not repo.balance_is_known(), "só despesas não dizem o saldo"
    repo.set_financial_account_reference(
        "Conta principal", 500, "2026-12-02", balance_known=True
    )
    assert repo.balance_is_known()


def test_create_and_refuse_repeated_or_empty_names(repo) -> None:
    assert repo.create_account("Poupança BPI") == "Poupança BPI"
    assert repo.create_category("Jardim") == "Jardim"
    assert "Jardim" in repo.categories("expense")
    for call in (
        lambda: repo.create_account("  "),
        lambda: repo.create_account("poupança bpi"),
        lambda: repo.create_category("jardim"),
        lambda: repo.create_category("x" * 41),
        lambda: repo.create_category("Transferência Interna"),
    ):
        with pytest.raises(ValueError):
            call()


def test_renaming_a_category_moves_everything_and_can_be_undone(repo) -> None:
    tx = repo.add_transaction("2026-12-01", "Ténis", -60, "Desporto", "Conta principal")
    repo.set_category_budget("Desporto", 80, "2026-12")
    repo.set_category_style("Desporto", colour="#112233", icon="⭐")
    bucket = repo.category_budget_buckets()["Desporto"]
    repo.rename_entry("category", "Desporto", "Ginásio e corrida")
    assert repo.transaction_by_id(tx)["category"] == "Ginásio e corrida"
    assert repo.category_budget("Ginásio e corrida", "2026-12") == 80
    assert repo.category_budget_buckets()["Ginásio e corrida"] == bucket
    assert category_color("Ginásio e corrida") == "#112233"
    assert category_icon("Ginásio e corrida") == "⭐"
    assert "Desporto" not in repo.categories()
    # An import with the old name still finds its home.
    assert repo.category_identity("Desporto")[1] == "Ginásio e corrida"

    repo.rename_entry("category", "Ginásio e corrida", "Desporto")
    assert repo.transaction_by_id(tx)["category"] == "Desporto"
    assert repo.category_budget("Desporto", "2026-12") == 80
    assert "Ginásio e corrida" not in repo.categories()


def test_renaming_an_account_keeps_its_confirmed_balance(repo) -> None:
    repo.set_financial_account_reference(
        "Conta principal", 1000, "2026-12-01", balance_known=True
    )
    tx = repo.add_transaction("2026-12-05", "Renda", -300, "Casa e contas", "Conta principal")
    before = _balance(repo, "Conta principal")
    repo.rename_entry("account", "Conta principal", "CGD")
    assert repo.transaction_by_id(tx)["account"] == "CGD"
    assert _balance(repo, "CGD") == before
    row = next(r for r in repo.financial_accounts() if r["name"] == "CGD")
    assert (row["reference_balance"], row["reference_date"], row["balance_known"]) == (
        1000,
        "2026-12-01",
        1,
    )
    repo.rename_entry("account", "CGD", "Conta principal")
    assert _balance(repo, "Conta principal") == before


def test_nothing_is_removed_without_a_destination(repo) -> None:
    tx = repo.add_transaction("2026-12-01", "Livro", -20, "Educação", "Conta principal")
    assert repo.entry_usage("category", "Educação") == 1
    with pytest.raises(ValueError, match="para onde vão"):
        repo.remove_entry("category", "Educação")
    repo.remove_entry("category", "Educação", "Lazer")
    assert repo.transaction_by_id(tx)["category"] == "Lazer"
    unused = repo.entry_usage("category", "Animais")
    assert unused == 0
    repo.remove_entry("category", "Animais")
    assert "Animais" not in repo.categories()
    repo.create_category("Animais")
    assert "Animais" in repo.categories()


def test_the_last_account_and_the_fixed_categories_stay(repo) -> None:
    repo.canonical_account_name("Conta principal")
    repo.db.conn.commit()
    while len(repo.financial_accounts()) > 1:
        rows = repo.financial_accounts()
        repo.remove_entry("account", rows[1]["name"], rows[0]["name"])
    with pytest.raises(ValueError, match="pelo menos uma conta"):
        repo.remove_entry("account", repo.financial_accounts()[0]["name"])
    for call in (
        lambda: repo.rename_entry("category", "Subscrições", "Streaming"),
        lambda: repo.remove_entry("category", "Diversos", "Lazer"),
    ):
        with pytest.raises(ValueError, match="A app precisa"):
            call()


def test_a_failed_rename_changes_nothing(repo, monkeypatch) -> None:
    tx = repo.add_transaction("2026-12-01", "Livro", -20, "Educação", "Conta principal")
    monkeypatch.setattr(
        repo,
        "merge_financial_identities",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("falhou")),
    )
    with pytest.raises(RuntimeError):
        repo.rename_entry("category", "Educação", "Cursos")
    assert repo.transaction_by_id(tx)["category"] == "Educação"
    assert "Educação" in repo.categories() and "Cursos" not in repo.categories()


def test_damaged_styles_are_ignored() -> None:
    assert clean_styles("isto não é json") == {}
    assert clean_styles('{"Lazer": {"colour": "url(x)", "icon": "abc"}, "X": 3}') == {}
    assert clean_styles({"Saúde": {"colour": "#AABBCC", "icon": "💊"}}) == {
        "saude": {"colour": "#AABBCC", "icon": "💊"}
    }
    assert category_color("Casa e contas") == category_color("casa e contas")
