# -*- coding: utf-8 -*-
"""Расчётное ядро: показатели прибыльности, безубыточности и ABC-анализ.

Формулы (1)-(12) приведены в первом разделе основной части.
Все функции принимают и возвращают pandas.DataFrame, не обращаются
к интерфейсу и не выполняют SQL — это позволяет проверять расчёты тестами.
"""
import numpy as np
import pandas as pd

import config
import database


def _series_div(numerator, denominator):
    """Поэлементное деление с защитой от нуля: в нулевых случаях возвращает None."""
    left = pd.to_numeric(numerator, errors="coerce")
    right = pd.to_numeric(denominator, errors="coerce")
    safe = right.where(right != 0)
    return left / safe


def prepare_data(period_id=None, category=None):
    """Собирает продажи, цены и затраты в одну таблицу, разносит затраты по типам.

    Возвращает таблицу с исходными данными и суммой затрат по типам:
    product_id, sku, name, category, period_id, year, month, price, quantity,
    revenue, var_total, fixed_total.
    """
    prices = database.read_prices(period_id)
    sales = database.read_sales(period_id)
    costs = database.read_costs(period_id)
    products = database.read_products()
    periods = database.read_periods()

    frame = (prices
             .merge(sales, on=["product_id", "period_id"], how="inner")
             .merge(products, on="product_id", how="inner")
             .merge(periods, on="period_id", how="inner"))

    if category and category != "все категории":
        frame = frame[frame["category"] == category].copy()

    for kind, target in (("variable", "var_total"), ("fixed", "fixed_total")):
        part = (costs[costs["cost_type"] == kind]
                .groupby(["product_id", "period_id"])["amount"].sum()
                .rename(target))
        frame = frame.merge(part, on=["product_id", "period_id"], how="left")
        frame[target] = frame[target].fillna(0.0)

    frame["revenue"] = frame["price"] * frame["quantity"]
    columns = ["product_id", "sku", "name", "category", "period_id", "year", "month",
               "price", "quantity", "revenue", "var_total", "fixed_total"]
    return frame[columns].reset_index(drop=True)

def calc_absolute(df):
    """Выручка, маржинальный доход, МД на единицу, прибыль — формулы (1)-(4)."""
    out = df.copy()
    out["var_unit"] = _series_div(out["var_total"], out["quantity"])
    out["md"] = out["revenue"] - out["var_total"]
    out["md_unit"] = out["price"] - out["var_unit"]
    out["profit"] = out["md"] - out["fixed_total"]
    out["full_cost"] = out["var_total"] + out["fixed_total"]
    return out

def calc_ratios(df):
    """Маржинальность, рентабельность продаж, продукции и затрат — (5), (10)-(12).

    Коэффициент маржинальности хранится в долях единицы, рентабельности — в процентах.
    При полном отнесении затрат рентабельность продукции и рентабельность затрат
    численно совпадают, поскольку полная себестоимость равна сумме затрат.
    """
    out = df.copy()
    out["kmd"] = _series_div(out["md"], out["revenue"])
    out["rop"] = _series_div(out["profit"], out["revenue"]) * 100
    out["rprod"] = _series_div(out["profit"], out["full_cost"]) * 100
    out["rcost"] = out["rprod"]
    return out


def allocate_fixed(df, base=None):
    """Распределяет постоянные затраты по позициям.

    base="margin" - пропорционально маржинальному доходу, base="revenue" - по выручке,
    base=None - постоянные остаются прямыми (затраты уже отнесены на позицию).
    Сумма распределённых затрат равна сумме исходных, двойного учёта не возникает.
    """
    out = df.copy()
    if base in (None, "direct"):
        out["fixed_alloc"] = out["fixed_total"]
        return out
    if base == "revenue":
        weights = out["revenue"]
    elif base == "margin":
        weights = out["md"]
    else:
        raise ValueError("неизвестная база распределения: %r" % base)

    total_fixed = float(out["fixed_total"].sum())
    total_weight = float(weights.sum())
    if total_weight > 0:
        out["fixed_alloc"] = total_fixed * weights / total_weight
    else:
        out["fixed_alloc"] = out["fixed_total"]
    return out


def calc_breakeven(df):
    """Точка безубыточности, запас финансовой прочности, операционный рычаг — (6)-(9)."""
    out = df.copy()
    fixed = out["fixed_alloc"] if "fixed_alloc" in out.columns else out["fixed_total"]
    out["q_be"] = _series_div(fixed, out["md_unit"])
    out["v_be"] = _series_div(fixed, _series_div(out["md"], out["revenue"]))
    out["zfp"] = _series_div(out["revenue"] - out["v_be"], out["revenue"]) * 100
    out["eor"] = _series_div(out["md"], out["profit"])
    return out


def build_abc(df, metric="margin", borders=None):
    """Сортировка, доля, накопленная доля, группы A/B/C по накопленной доле."""
    column = "md" if metric == "margin" else "profit" if metric == "profit" else "revenue"
    borders = borders or config.ABC_BORDERS
    out = df.copy().sort_values(column, ascending=False).reset_index(drop=True)
    total = float(out[column].sum())
    if total == 0:
        out["share"] = None
        out["cum_share"] = 0.0
        out["group"] = "C"
        return out
    out["share"] = out[column] / total
    out["cum_share"] = out["share"].cumsum()
    out["group"] = np.where(out["cum_share"] <= borders[0], "A",
                            np.where(out["cum_share"] <= borders[1], "B", "C"))
    return out


def kpi(df):
    """Ключевые показатели периода для страницы аналитики."""
    if df is None or len(df) == 0:
        return dict(revenue=0.0, md=0.0, profit=0.0, kmd=None,
                    loss_count=0, total=0)
    revenue = float(df["revenue"].sum())
    margin = float(df["md"].sum())
    profit = float(df["profit"].sum())
    loss_count = int((df["profit"] < 0).sum())
    return dict(revenue=revenue, md=margin, profit=profit,
                kmd=(margin / revenue) if revenue else None,
                loss_count=loss_count, total=int(len(df)))


def scenario(row, price_delta=0.0, var_delta=0.0):
    """Пересчитывает показатели позиции при изменении цены и переменных затрат.

    price_delta и var_delta - относительные изменения (0.05 = +5 %).
    Исходные данные не меняются: возвращается новый словарь значений.
    """
    price = float(row["price"]) * (1 + price_delta)
    var_unit = float(row.get("var_unit", 0.0)) * (1 + var_delta)
    quantity = float(row["quantity"])
    fixed = float(row.get("fixed_alloc", row.get("fixed_total", 0.0)))

    revenue = price * quantity
    var_total = var_unit * quantity
    margin = revenue - var_total
    profit = margin - fixed
    margin_unit = price - var_unit

    return dict(
        price=price,
        var_unit=var_unit,
        revenue=revenue,
        md=margin,
        profit=profit,
        md_unit=margin_unit,
        kmd=(margin / revenue) if revenue else None,
        rop=(profit / revenue * 100) if revenue else None,
        q_be=(fixed / margin_unit) if margin_unit else None,
        breakeven_price=(var_unit + fixed / quantity) if quantity else None,
        base=dict(price=float(row["price"]), md=float(row["md"]),
                  profit=float(row["profit"])),
    )
