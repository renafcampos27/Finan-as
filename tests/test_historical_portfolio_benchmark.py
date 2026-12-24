from datetime import date

import pytest

from services.investment_performance import (
    HistoricalBenchmark,
    build_portfolio_quant_metrics,
    load_historical_benchmark_csv,
)


@pytest.fixture
def benchmark_csv(tmp_path):
    file = tmp_path / "synthetic-index.csv"
    file.write_text(
        "date;value;name;currency;return_type;source\n"
        "2026-10-12;110,0;Índice exemplo;EUR;price;Fonte de teste\n"
        "2026-10-02;100,0;Índice exemplo;EUR;price;Fonte de teste\n"
        "2026-10-06;105,0;Índice exemplo;EUR;price;Fonte de teste\n",
        encoding="utf-8-sig",
    )
    return file


def _snapshots(*rows):
    return [{"date": day, "invested": 1000, "total": total} for day, total in rows]


def test_historical_benchmark_matches_and_rebases_without_looking_ahead(benchmark_csv):
    benchmark = load_historical_benchmark_csv(benchmark_csv)
    assert HistoricalBenchmark.from_setting(benchmark.to_setting()) == benchmark
    snapshots = _snapshots(("2026-10-05", 1000), ("2026-10-06", 1060), ("2026-10-12", 1120))

    result = build_portfolio_quant_metrics([], snapshots, historical_benchmark=benchmark)
    simulated = build_portfolio_quant_metrics([], snapshots)

    assert result["benchmark_kind"] == "historical"
    assert result["benchmark_label"] == "Histórico · Índice exemplo"
    assert result["benchmark_source"] == "Fonte de teste"
    assert result["benchmark_annual_pct"] is None
    assert "observação anterior" in result["benchmark_status"]
    assert "Fonte de teste" not in result["benchmark_status"]
    assert [row["benchmark_observation_date"] for row in result["series"]] == [
        "2026-10-02",
        "2026-10-06",
        "2026-10-12",
    ]
    assert [row["benchmark_index"] for row in result["series"]] == [100, 105, 110]
    assert result["benchmark_return_pct"] == 10
    assert result["alpha_vs_benchmark_pp"] == 2
    assert simulated["benchmark_kind"] == "simulated"
    assert simulated["benchmark_annual_pct"] == 7.0
    assert simulated["benchmark_return_pct"] == pytest.approx(0.13)
    for key in ("twrr_pct", "xirr_pct", "max_drawdown_pct", "sharpe_ratio"):
        assert result[key] == simulated[key]


def test_missing_index_observation_leaves_a_gap_and_disables_summary(benchmark_csv):
    result = build_portfolio_quant_metrics(
        [],
        _snapshots(("2026-10-06", 1000), ("2026-10-11", 1060), ("2026-10-12", 1120)),
        historical_benchmark=load_historical_benchmark_csv(benchmark_csv),
    )
    assert "2/3 datas cobertas" in result["benchmark_status"]
    assert [row["benchmark_index"] for row in result["series"]] == [
        100, None, pytest.approx(104.7619),
    ]
    assert result["series"][1]["benchmark_observation_date"] is None
    assert result["series"][1]["alpha_pp"] is None
    assert result["benchmark_return_pct"] is None
    assert result["alpha_vs_benchmark_pp"] is None


def test_missing_initial_quote_prevents_rebasing_later_observations(benchmark_csv):
    result = build_portfolio_quant_metrics(
        [],
        _snapshots(("2026-10-01", 1000), ("2026-10-06", 1060), ("2026-10-12", 1120)),
        historical_benchmark=load_historical_benchmark_csv(benchmark_csv),
    )
    assert "Falta a observação inicial" in result["benchmark_status"]
    assert all(row["benchmark_index"] is None for row in result["series"])
    assert result["benchmark_return_pct"] is None


@pytest.mark.parametrize(
    ("old", "new", "error"),
    [
        (";EUR;price;", ";USD;price;", "índice de preços em EUR"),
        (";EUR;price;", ";EUR;total_return;", "índice de preços em EUR"),
        ("05,0;", "NaN;", "níveis positivos e finitos"),
        ("2026-10-06", "2026-10-02", "datas repetidas"),
        ("110,0;Índice exemplo", "110,0;Outro", "não coincidem"),
        ("2026-10-06", "20261006", "datas AAAA-MM-DD"),
    ],
)
def test_rejects_malformed_or_incompatible_csv(benchmark_csv, old, new, error):
    content = benchmark_csv.read_text(encoding="utf-8-sig")
    benchmark_csv.write_text(content.replace(old, new), encoding="utf-8")
    with pytest.raises(ValueError, match=error):
        load_historical_benchmark_csv(benchmark_csv)


def test_settings_validation_rejects_invalid_serialized_observations(benchmark_csv):
    value = load_historical_benchmark_csv(benchmark_csv).to_setting()
    with pytest.raises(ValueError):
        HistoricalBenchmark.from_setting(value.replace("2026-10-06", "2026-10-02"))
    with pytest.raises(ValueError):
        HistoricalBenchmark.from_setting('{"observations": ["abc", "def"]}')
    assert load_historical_benchmark_csv(benchmark_csv).observations[0] == (
        date(2026, 10, 2), 100
    )
