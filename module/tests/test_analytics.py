# -*- coding: utf-8 -*-
"""Модульные тесты расчётного ядра (таблица 9 основной части).

Восемь тестов проверяют формулы (1)-(9), распределение постоянных затрат,
группы ABC и устойчивость к делению на ноль. Ожидаемые значения посчитаны
вручную по данным таблицы 11 основной части.
"""
import os
import sys

import pandas as pd
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import analytics  # noqa: E402

COLUMNS = ["name", "price", "quantity", "var_total", "fixed_total"]

# Позиция: цена, объём, переменные на единицу, постоянные за период (таблица 11 ПЗ)
CONTROL = {
    "Стол «Стандарт»": (12500, 120, 8200, 180000),
    "Кресло «Комфорт»": (6800, 260, 4100, 120000),
    "Шкаф «Архив»": (15400, 45, 11600, 95000),
    "Тумба «Мобильная»": (4300, 310, 3250, 60000),
    "Стол «Люкс»": (24000, 30, 19500, 85000),
}

# Ожидаемые значения: выручка, МД, прибыль, МД на единицу, точка безубыточности, ЗФП, ЭОР
EXPECTED = {
    "Стол «Стандарт»": (1500000, 516000, 336000, 4300, 41.8605, 65.1163, 1.5357),
    "Кресло «Комфорт»": (1768000, 702000, 582000, 2700, 44.4444, 82.9104, 1.2062),
    "Шкаф «Архив»": (693000, 171000, 76000, 3800, 25.0, 44.4444, 2.25),
    "Тумба «Мобильная»": (1333000, 325500, 265500, 1050, 57.1429, 81.5690, 1.2264),
    "Стол «Люкс»": (720000, 135000, 50000, 4500, 18.8889, 37.0370, 2.7),
}


def build_frame(rows):
    """Собирает расчётную таблицу: абсолютные показатели, коэффициенты, безубыточность."""
    frame = pd.DataFrame(rows, columns=COLUMNS)
    frame["revenue"] = frame["price"] * frame["quantity"]
    frame = analytics.calc_absolute(frame)
    frame = analytics.calc_ratios(frame)
    frame = analytics.allocate_fixed(frame, base=None)
    return analytics.calc_breakeven(frame)


def control_frame():
    rows = [(name, price, quantity, var_unit * quantity, fixed)
            for name, (price, quantity, var_unit, fixed) in CONTROL.items()]
    return build_frame(rows)


def test_marginal_income_per_unit():
    """Цена 1 200, переменные 700 - маржинальный доход 500 на единицу."""
    frame = build_frame([("Позиция", 1200, 100, 70000, 500000)])
    assert frame["md_unit"].iloc[0] == pytest.approx(500.0)
    assert frame["md"].iloc[0] == pytest.approx(50000.0)


def test_breakeven_point():
    """Постоянные 500 000, МД на единицу 500 - точка безубыточности 1 000 единиц."""
    frame = build_frame([("Позиция", 1200, 100, 70000, 500000)])
    assert frame["q_be"].iloc[0] == pytest.approx(1000.0)
    assert frame["v_be"].iloc[0] == pytest.approx(1200000.0)


def test_sales_profitability():
    """Выручка 1 500 000, прибыль 336 000 - рентабельность продаж 22,4 %."""
    price, quantity, var_unit, fixed = CONTROL["Стол «Стандарт»"]
    frame = build_frame([("Стол «Стандарт»", price, quantity, var_unit * quantity, fixed)])
    assert frame["rop"].iloc[0] == pytest.approx(22.4, abs=1e-6)
    assert frame["kmd"].iloc[0] == pytest.approx(0.344, abs=1e-6)


def test_allocate_fixed_by_margin():
    """Две позиции с разным МД - постоянные делятся пропорционально МД."""
    frame = build_frame([
        ("А", 1000, 1, 400, 1000),   # МД 600
        ("Б", 1000, 1, 600, 0),      # МД 400
    ])
    allocated = analytics.allocate_fixed(frame, base="margin")
    assert allocated["fixed_alloc"].tolist() == pytest.approx([600.0, 400.0])
    assert float(allocated["fixed_alloc"].sum()) == pytest.approx(1000.0)


def test_build_abc_groups():
    """Пять позиций - деление на группы по накопленной доле (80 % и 95 %)."""
    frame = build_frame([
        ("1", 100, 1, 50, 0),
        ("2", 100, 1, 75, 0),
        ("3", 100, 1, 85, 0),
        ("4", 100, 1, 93, 0),
        ("5", 100, 1, 97, 0),
    ])
    abc = analytics.build_abc(frame, metric="margin")
    # маржинальный доход: 50, 25, 15, 7, 3; накопленная доля 50, 75, 90, 97, 100 %
    assert abc["name"].tolist() == ["1", "2", "3", "4", "5"]
    assert abc["group"].tolist() == ["A", "A", "B", "C", "C"]
    assert abc["cum_share"].iloc[-1] == pytest.approx(1.0)

    # по выручке позиции равны: доли по 20 %, поэтому состав групп другой
    by_revenue = analytics.build_abc(frame, metric="revenue")
    assert by_revenue["cum_share"].tolist() == pytest.approx([0.2, 0.4, 0.6, 0.8, 1.0])
    assert by_revenue["group"].tolist() == ["A", "A", "A", "A", "C"]


def test_division_by_zero():
    """Нулевые постоянные затраты и нулевая выручка не приводят к аварийному завершению."""
    frame = build_frame([
        ("Без постоянных", 1000, 10, 6000, 0),
        ("Без продаж", 0, 0, 0, 0),
    ])
    first = frame[frame["name"] == "Без постоянных"].iloc[0]
    assert first["q_be"] == pytest.approx(0.0)

    empty = frame[frame["name"] == "Без продаж"].iloc[0]
    assert pd.isna(empty["kmd"])
    assert pd.isna(empty["q_be"])
    assert pd.isna(empty["zfp"])
    assert pd.isna(empty["eor"])


def test_product_cost_ratios():
    """Рентабельность продукции и затрат: 336 000 / 1 164 000 = 28,87 %."""
    frame = build_frame([("Стол «Стандарт»", 12500, 120, 8200 * 120, 180000)])
    assert frame["full_cost"].iloc[0] == pytest.approx(1164000.0)
    assert frame["rprod"].iloc[0] == pytest.approx(28.8659, abs=1e-3)
    assert frame["rcost"].iloc[0] == pytest.approx(28.8659, abs=1e-3)


def test_control_numbers():
    """Пять контрольных позиций совпадают с таблицей 10 и п. 9 отчёта."""
    frame = control_frame().set_index("name")
    for name, expected in EXPECTED.items():
        revenue, margin, profit, md_unit, q_be, zfp, eor = expected
        row = frame.loc[name]
        assert row["revenue"] == pytest.approx(revenue, abs=0.05)
        assert row["md"] == pytest.approx(margin, abs=0.05)
        assert row["profit"] == pytest.approx(profit, abs=0.05)
        assert row["md_unit"] == pytest.approx(md_unit, abs=0.05)
        assert row["q_be"] == pytest.approx(q_be, rel=1e-3)
        assert row["zfp"] == pytest.approx(zfp, rel=1e-3)
        assert row["eor"] == pytest.approx(eor, rel=1e-3)

    ledger = analytics.kpi(frame.reset_index())
    assert ledger["revenue"] == pytest.approx(1500000 + 1768000 + 693000 + 1333000 + 720000)
    assert ledger["loss_count"] == 0
    assert ledger["total"] == 5
