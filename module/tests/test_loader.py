# -*- coding: utf-8 -*-
"""Модульные тесты импорта данных (таблица 7 основной части).

Каждый тест работает на отдельном файле базы внутри data/; рабочая база
data/app.db не затрагивается, временные файлы удаляются после проверки.
"""
import csv
import pathlib
import sys
import uuid

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import config  # noqa: E402
import database  # noqa: E402
import data_loader  # noqa: E402
import seed  # noqa: E402

COLUMNS = ["sku", "name", "period", "price", "quantity", "cost_item", "amount"]


@pytest.fixture()
def data_dir(monkeypatch):
    """Подменяет путь к базе и создаёт справочники демонстрационного набора."""
    directory = pathlib.Path(config.DATA_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    before = {path.name for path in directory.iterdir()}
    monkeypatch.setattr(config, "DB_PATH",
                        str(directory / ("_test_%s.db" % uuid.uuid4().hex[:8])))
    monkeypatch.setattr(config, "BACKUP_DIR", str(directory))
    monkeypatch.setattr(config, "EXPORT_DIR", str(directory))
    database.init_db()
    seed.ensure_reference()
    try:
        yield directory
    finally:
        for path in directory.iterdir():
            if path.name in before or not path.is_file():
                continue
            if path.name.startswith(("_test_", "app_")):
                path.unlink(missing_ok=True)


def write_csv(directory, name, rows, columns=COLUMNS):
    """Пишет файл для импорта и возвращает путь к нему."""
    path = pathlib.Path(directory) / ("_test_%s_%s" % (uuid.uuid4().hex[:6], name))
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=";", lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)
    return str(path)


def good_rows():
    """Корректные строки: одна позиция за январь, две статьи затрат."""
    return [
        ("ST-001", "Стол «Стандарт»", "2026-01", "12500", "120", "Материалы", "590400"),
        ("ST-001", "Стол «Стандарт»", "2026-01", "12500", "120", "Аренда помещений", "90000"),
    ]


def count(table):
    return database.table_counts()[table]


def test_correct_file(data_dir):
    """Корректный файл загружается: строки добавлены, дубликатов нет, есть копия."""
    path = write_csv(data_dir, "ok.csv", good_rows())
    summary, errors = data_loader.import_file(path)

    assert errors == []
    assert summary["status"] == "ok"
    assert summary["warnings"] == []
    assert summary["rows_ok"] == 2
    assert summary["periods"] == ["2026-01"]
    assert summary["backup"] and pathlib.Path(summary["backup"]).exists()

    assert count("sales") == 1
    assert count("price") == 1
    assert count("product_cost") == 2
    assert count("import_log") == 1

    january = database.read_periods().iloc[0]["period_id"]
    sales = database.read_sales(int(january))
    assert float(sales["quantity"].iloc[0]) == 120.0


def test_negative_price(data_dir):
    """Отрицательная цена отклоняется с указанием строки и причины."""
    rows = good_rows()
    rows[0] = ("ST-001", "Стол «Стандарт»", "2026-01", "-12500", "120", "Материалы", "590400")
    path = write_csv(data_dir, "bad_price.csv", rows)

    summary, errors = data_loader.import_file(path)

    assert summary["status"] == "empty"
    assert any(error["row"] == 2 and error["column"] == "price" for error in errors)
    assert any("цена должна быть больше нуля" in error["reason"] for error in errors)
    assert count("sales") == 0
    assert count("import_log") == 0


def test_duplicate_rows(data_dir):
    """Повтор тройки «позиция - статья - период» помечается как ошибка."""
    rows = good_rows()
    rows.append(rows[0])
    path = write_csv(data_dir, "duplicate.csv", rows)

    summary, errors = data_loader.import_file(path)

    assert any(error["row"] == 4 for error in errors)
    assert any("повтор статьи" in error["reason"] for error in errors)
    assert summary["rows_ok"] == 2
    assert count("product_cost") == 2


def test_second_import_blocked(data_dir):
    """Повторная загрузка того же периода блокируется без изменения данных."""
    path = write_csv(data_dir, "first.csv", good_rows())
    first, _ = data_loader.import_file(path)
    assert first["status"] == "ok"
    before = database.table_counts()

    second, errors = data_loader.import_file(path)

    assert second["status"] == "blocked"
    assert second["blocked_periods"] == ["2026-01"]
    assert errors == []
    assert database.table_counts() == before


def test_import_warns_missing_fixed_costs(data_dir):
    """Если по позиции нет постоянных статей, импорт предупреждает, а не обнуляет."""
    rows = [("ST-001", "Стол «Стандарт»", "2026-01", "12500", "120",
             "Материалы", "590400")]
    path = write_csv(data_dir, "no_fixed.csv", rows)

    summary, errors = data_loader.import_file(path)

    assert errors == []
    assert summary["status"] == "ok"
    assert summary["warnings"]
    assert any("постоянных" in warning for warning in summary["warnings"])
    assert "постоянных" in data_loader.describe(summary, errors)
