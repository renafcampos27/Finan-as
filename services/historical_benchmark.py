"""Validated local price-index observations for portfolio comparison."""

from __future__ import annotations

import csv
import io
import json
import math
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path


_MAX_FILE_BYTES = 4 * 1024 * 1024
_MAX_OBSERVATIONS = 20_000
_MAX_QUOTE_AGE_DAYS = 4
_METADATA_FIELDS = ("name", "currency", "return_type", "source")
_CSV_FIELDS = ("date", "value", *_METADATA_FIELDS)


@dataclass(frozen=True, slots=True)
class HistoricalBenchmark:
    """EUR price-index levels with their declared identity and source."""

    name: str
    currency: str
    return_type: str
    source: str
    observations: tuple[tuple[date, float], ...]

    def __post_init__(self) -> None:
        if self.currency != "EUR" or self.return_type != "price":
            raise ValueError(
                "A comparação da carteira exige um índice de preços em EUR "
                "(currency=EUR, return_type=price). Os dividendos em dinheiro "
                "são registados à parte."
            )
        if (
            not isinstance(self.name, str)
            or not self.name.strip()
            or len(self.name) > 80
            or not self.name.isprintable()
            or not isinstance(self.source, str)
            or not self.source.strip()
            or len(self.source) > 240
            or not self.source.isprintable()
        ):
            raise ValueError("Indica um nome e uma fonte válidos para o índice.")
        if not 2 <= len(self.observations) <= _MAX_OBSERVATIONS:
            raise ValueError("O histórico deve conter entre 2 e 20 000 observações.")
        dates = [day for day, _level in self.observations]
        if dates != sorted(set(dates)):
            raise ValueError("O histórico contém datas repetidas ou fora de ordem.")
        levels = [level for _day, level in self.observations]
        if any(not math.isfinite(level) or level <= 0 for level in levels):
            raise ValueError("Os níveis do índice devem ser números positivos e finitos.")
        if not math.isfinite(max(levels) / min(levels) * 100):
            raise ValueError("A amplitude dos níveis não permite calcular a base 100.")

    def to_setting(self) -> str:
        return json.dumps(
            {
                "name": self.name,
                "currency": self.currency,
                "return_type": self.return_type,
                "source": self.source,
                "observations": [(day.isoformat(), level) for day, level in self.observations],
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )

    @classmethod
    def from_setting(cls, value: str) -> HistoricalBenchmark:
        if len(value) > _MAX_FILE_BYTES:
            raise ValueError("O histórico de referência guardado é demasiado grande.")
        try:
            payload = json.loads(value)
            name, currency, return_type, source = (payload[field] for field in _METADATA_FIELDS)
            rows = payload["observations"]
            if not isinstance(rows, list) or not 2 <= len(rows) <= _MAX_OBSERVATIONS:
                raise ValueError()
            observations = tuple(_observation(day, level) for day, level in rows)
        except (KeyError, TypeError, ValueError, RecursionError) as exc:
            raise ValueError("O histórico de referência guardado é inválido.") from exc
        return cls(name, currency, return_type, source, observations)

    def align(self, snapshot_dates: Sequence[date]) -> list[tuple[date, float] | None]:
        """Select the most recent known level at each snapshot, within four days."""
        dates = [day for day, _level in self.observations]
        aligned: list[tuple[date, float] | None] = []
        for snapshot_day in snapshot_dates:
            index = bisect_right(dates, snapshot_day) - 1
            if index < 0 or (snapshot_day - dates[index]).days > _MAX_QUOTE_AGE_DAYS:
                aligned.append(None)
            else:
                aligned.append(self.observations[index])
        return aligned


def _observation(raw_day: object, raw_level: object) -> tuple[date, float]:
    try:
        day = date.fromisoformat(str(raw_day))
        if day.isoformat() != raw_day:
            raise ValueError()
        level = float(str(raw_level).replace(",", "."))
        if not math.isfinite(level) or level <= 0:
            raise ValueError()
    except (ValueError, OverflowError) as exc:
        raise ValueError("Usa datas AAAA-MM-DD e níveis positivos e finitos.") from exc
    return day, level


def load_historical_benchmark_csv(path: str | Path) -> HistoricalBenchmark:
    """Read UTF-8 CSV with explicit and consistent index metadata on every row."""
    with Path(path).open("rb") as source_file:
        raw = source_file.read(_MAX_FILE_BYTES + 1)
    if len(raw) > _MAX_FILE_BYTES:
        raise ValueError("O ficheiro do índice excede 4 MiB.")
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Guarda o CSV do índice em UTF-8.") from exc
    header = content.partition("\n")[0]
    reader = csv.reader(
        io.StringIO(content, newline=""),
        delimiter=";" if ";" in header else ",",
        strict=True,
    )
    observations: list[tuple[date, float]] = []
    metadata: tuple[str, str, str, str] | None = None
    try:
        fields = [field.strip().lower() for field in next(reader, [])]
        if len(fields) != len(_CSV_FIELDS) or set(fields) != set(_CSV_FIELDS):
            raise ValueError("O CSV deve ter as colunas date, value, name, currency, return_type, source.")
        positions = [fields.index(field) for field in _CSV_FIELDS]
        for row in reader:
            if not row:
                continue
            if len(row) != len(_CSV_FIELDS):
                raise ValueError(f"Linha {reader.line_num} do CSV tem colunas em falta ou a mais.")
            if len(observations) >= _MAX_OBSERVATIONS:
                raise ValueError("O histórico não pode exceder 20 000 observações.")
            day, level, name, currency, return_type, source = [row[index].strip() for index in positions]
            row_metadata = (name, currency.upper(), return_type.lower(), source)
            if metadata is not None and row_metadata != metadata:
                raise ValueError(f"Os dados do índice não coincidem na linha {reader.line_num}.")
            metadata = row_metadata
            try:
                observations.append(_observation(day, level))
            except ValueError as exc:
                raise ValueError(f"Linha {reader.line_num}: {exc}") from exc
    except csv.Error as exc:
        raise ValueError(f"CSV inválido junto à linha {reader.line_num}.") from exc
    if metadata is None:
        raise ValueError("O ficheiro não contém observações do índice.")
    return HistoricalBenchmark(*metadata, tuple(sorted(observations)))
