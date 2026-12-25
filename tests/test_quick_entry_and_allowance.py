"""Typing to record, asking before buying, and the money left to spend."""

from __future__ import annotations

from datetime import date

import pytest

from services.quick_entry import parse_entry, parse_question
from services.spending_allowance import answer_purchase, spending_allowance

TODAY = date(2026, 12, 25)  # sexta-feira


@pytest.mark.parametrize(
    ("text", "description", "amount", "day", "certain"),
    [
        ("almoço 12,50 ontem", "Almoço", -12.5, date(2026, 12, 24), True),
        ("12,50 almoço", "Almoço", -12.5, TODAY, True),
        ("Continente 1.234,56 €", "Continente", -1234.56, TODAY, True),
        ("renda 1 100 euros dia 3", "Renda", -1100.0, date(2026, 12, 3), True),
        ("gasolina 40 dia 28", "Gasolina", -40.0, date(2026, 11, 28), True),
        ("jantar 30 na segunda", "Jantar", -30.0, date(2026, 12, 21), True),
        ("jantar 30 na sexta", "Jantar", -30.0, date(2026, 12, 18), True),
        ("cinema 7.50 12/11", "Cinema", -7.5, date(2026, 11, 12), True),
        ("cinema 7,50 31/12", "Cinema", -7.5, date(2025, 12, 31), True),
        ("cinema 7,50 02/01/2026", "Cinema", -7.5, date(2026, 1, 2), True),
        ("salário 1500", "Salário", 1500.0, TODAY, False),
        ("recebi 20 da Ana", "Ana", 20.0, TODAY, True),
        ("paguei 45 de luz", "Luz", -45.0, TODAY, True),
        ("+50 prenda", "Prenda", 50.0, TODAY, True),
        ("supermercado 50", "Supermercado", -50.0, TODAY, False),
        ("7 up 1,20", "7 up", -1.2, TODAY, True),
        ("jantar 2 pessoas 35€", "Jantar 2 pessoas", -35.0, TODAY, True),
    ],
)
def test_sentences_become_movements(text, description, amount, day, certain) -> None:
    entry = parse_entry(text, TODAY)
    assert entry is not None
    assert (entry.description, entry.amount, entry.day, entry.certain) == (
        description,
        pytest.approx(amount),
        day,
        certain,
    )


@pytest.mark.parametrize(
    "text",
    ["", "   ", "orçamentos", "12,50", "€ 30", "0 café", "ontem", "12/11/2026", "irs a4x", "posso gastar 300"],
)
def test_ordinary_searches_are_left_alone(text) -> None:
    assert parse_entry(text, TODAY) is None


@pytest.mark.parametrize(
    ("text", "amount", "item"),
    [
        ("posso gastar 300", 300.0, ""),
        ("Posso comprar uma PS5 por 500 €?", 500.0, "PS5"),
        ("dá para gastar 1.200?", 1200.0, ""),
        ("quanto posso gastar", None, ""),
        ("quanto posso gastar hoje?", None, ""),
    ],
)
def test_questions_are_understood(text, amount, item) -> None:
    question = parse_question(text)
    assert question is not None
    assert (question.amount, question.item) == (amount, item)


def test_a_question_without_amount_is_not_answered() -> None:
    assert parse_question("posso comprar um carro") is None
    assert parse_question("posso") is None


EVENTS = [
    {"date": "2026-12-27", "amount": -20.0},
    {"date": "2027-01-10", "amount": -80.0},
    {"date": "2027-01-02", "amount": 2750.0},
    {"date": "2027-03-01", "amount": -999.0},
    {"date": "estragada", "amount": -999.0},
]


def test_the_budget_limits_spending_when_it_is_the_tighter_limit() -> None:
    allowance = spending_allowance(
        4000, EVENTS, [{"budget": 1000, "spent": 700}, {"budget": 0, "spent": 90}], TODAY
    )
    assert allowance.bills == 100 and allowance.cash_left == 3900
    assert allowance.budget_left == 280 == allowance.amount
    assert (allowance.limited_by, allowance.days, allowance.daily) == ("budget", 7, 40)
    assert allowance.tone == "positive"


def test_an_overspent_category_eats_into_the_others() -> None:
    rows = [{"budget": 100, "spent": 250}, {"budget": 300, "spent": 0}]
    allowance = spending_allowance(4000, [], rows, TODAY)
    assert allowance.budget_left == 150


def test_without_a_budget_the_cash_has_to_last_thirty_days() -> None:
    allowance = spending_allowance(400, EVENTS, [], TODAY)
    assert allowance.budget_left is None
    assert (allowance.limited_by, allowance.days, allowance.daily) == ("cash", 30, 10)
    assert allowance.tone == "warning"


def test_a_balance_that_does_not_cover_the_bills_is_a_warning_sign() -> None:
    allowance = spending_allowance(50, EVENTS, [], TODAY)
    assert allowance.daily == 0 and allowance.tone == "negative"


def test_the_answer_says_which_limit_decides() -> None:
    allowance = spending_allowance(
        1000, EVENTS, [{"budget": 1000, "spent": 700}], TODAY
    )
    yes = answer_purchase(allowance, 70)
    assert (yes.verdict, yes.left, yes.daily) == ("yes", 210, 30)
    over = answer_purchase(allowance, 300)
    assert (over.verdict, over.left) == ("budget", -20)
    no = answer_purchase(allowance, 950)
    assert (no.verdict, no.left) == ("no", -50)
