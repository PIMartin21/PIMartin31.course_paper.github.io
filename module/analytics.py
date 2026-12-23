# -*- coding: utf-8 -*-
"""Расчётное ядро: показатели прибыльности, безубыточности и ABC-анализ.

Формулы (1)-(12) приведены в первом разделе основной части.
Все функции принимают и возвращают pandas.DataFrame, не обращаются
к интерфейсу и не выполняют SQL — это позволяет проверять расчёты тестами.

Порядок расчёта: prepare_data -> calc_absolute -> allocate_fixed ->
calc_ratios -> calc_breakeven. Прибыль и полная себестоимость
пересчитываются после распределения постоянных затрат.
"""
import numpy as np
import pandas as pd

import config
import database


# Базы распределения постоянных затрат: подпись -> ключ.
ALLOCATION_BASES = (
    ("прямое отнесение", None),
    ("по маржинальному доходу", "margin"),
    ("по выручке", "revenue"),
    ("по переменным затратам", "variable"),
)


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
    revenue, var_total, fixed_total, has_var, has_fixed, has_costs.

    Отсутствие строк затрат не заменяется нулём: значение остаётся NaN,
    а признаки has_var/has_fixed показывают, есть ли данные по типу затрат.
    Ноль в данных — это строка со значением 0, а не отсутствие строки.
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

    frame["revenue"] = frame["price"] * frame["quantity"]
    frame["has_var"] = frame["var_total"].notna()
    frame["has_fixed"] = frame["fixed_total"].notna()
    frame["has_costs"] = frame["has_var"] & frame["has_fixed"]
    columns = ["product_id", "sku", "name", "category", "period_id", "year", "month",
               "price", "quantity", "revenue", "var_total", "fixed_total",
               "has_var", "has_fixed", "has_costs"]
    return frame[columns].reset_index(drop=True)


def incomplete(df):
    """Позиции, по которым нет полного набора данных о затратах."""
    if df is None or len(df) == 0:
        return pd.DataFrame()
    if "has_costs" not in df.columns:
        return df.iloc[0:0]
    return df[~df["has_costs"].fillna(False).astype(bool)]


def calc_absolute(df):
    """Выручка, маржинальный доход, МД на единицу, прибыль — формулы (1)-(4).

    Прибыль здесь предварительная: она считается по прямым постоянным затратам
    и пересчитывается в allocate_fixed после распределения.
    """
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
    """Распределяет постоянные затраты и пересчитывает прибыль.

    base="margin" - пропорционально маржинальному доходу (отрицательный МД
    не учитывается, иначе убыточная позиция получила бы отрицательные затраты),
    base="revenue" - по выручке, base="variable" - по переменным затратам,
    base=None/"direct" - постоянные остаются прямыми (без распределения).

    После распределения прибыль = МД - распределённые постоянные затраты,
    полная себестоимость = переменные + распределённые постоянные затраты.
    Сумма распределённых затрат равна сумме исходных, двойного учёта нет.
    """
    out = df.copy()
    if base in (None, "direct"):
        out["fixed_alloc"] = out["fixed_total"]
        out["profit"] = out["md"] - out["fixed_alloc"]
        out["full_cost"] = out["var_total"] + out["fixed_alloc"]
        return out

    if base == "revenue":
        weights = pd.to_numeric(out["revenue"], errors="coerce").fillna(0.0)
    elif base == "margin":
        weights = pd.to_numeric(out["md"], errors="coerce").fillna(0.0).clip(lower=0)
    elif base == "variable":
        weights = pd.to_numeric(out["var_total"], errors="coerce").fillna(0.0)
    else:
        raise ValueError("неизвестная база распределения: %r" % base)

    total_fixed = float(pd.to_numeric(out["fixed_total"], errors="coerce").fillna(0.0).sum())
    total_weight = float(weights.sum())
    if total_weight > 0:
        out["fixed_alloc"] = total_fixed * weights / total_weight
    else:
        # Откат: если положительных весов нет, распределяем по выручке, затем поровну.
        fallback = pd.to_numeric(out["revenue"], errors="coerce").fillna(0.0)
        if float(fallback.sum()) > 0:
            out["fixed_alloc"] = total_fixed * fallback / fallback.sum()
        elif len(out):
            out["fixed_alloc"] = total_fixed / len(out)
        else:
            out["fixed_alloc"] = 0.0

    out["profit"] = out["md"] - out["fixed_alloc"]
    out["full_cost"] = out["var_total"] + out["fixed_alloc"]
    return out


def calc_breakeven(df):
    """Точка безубыточности, запас финансовой прочности, операционный рычаг — (6)-(9).

    Если маржинальный доход на единицу не больше нуля, точка безубыточности
    не достигается: в объёме и в деньгах ставится прочерк, а в be_status —
    пояснение. Операционный рычаг при убытке также не рассчитывается.
    """
    out = df.copy()
    fixed = out["fixed_alloc"] if "fixed_alloc" in out.columns else out["fixed_total"]
    md_unit = pd.to_numeric(out["md_unit"], errors="coerce")
    kmd = (pd.to_numeric(out["kmd"], errors="coerce") if "kmd" in out.columns
           else _series_div(out["md"], out["revenue"]))

    out["q_be"] = _series_div(fixed, md_unit).where(md_unit > 0)
    out["v_be"] = _series_div(fixed, kmd).where(kmd > 0)
    out["zfp"] = _series_div(out["revenue"] - out["v_be"], out["revenue"]) * 100
    out["eor"] = _series_div(out["md"], out["profit"]).where(out["profit"] > 0)
    out["be_status"] = np.select(
        [md_unit <= 0, pd.to_numeric(fixed, errors="coerce").fillna(0.0) <= 0],
        ["не достигается", "порог пройден"],
        default="")
    return out


def build_abc(df, metric="margin", borders=None):
    """Сортировка, доля, накопленная доля, группы A/B/C по накопленной доле.

    Отрицательные значения (например, отрицательный маржинальный доход)
    не участвуют в накопленной доле и получают группу D. Доли считаются
    только по неотрицательным значениям, поэтому накопленная доля
    не убывает и не превышает 100 %.
    """
    column = "md" if metric == "margin" else "profit" if metric == "profit" else "revenue"
    borders = borders or config.ABC_BORDERS
    out = df.copy().sort_values(column, ascending=False, na_position="last").reset_index(drop=True)
    values = pd.to_numeric(out[column], errors="coerce")
    positive = values.clip(lower=0).fillna(0.0)
    total = float(positive.sum())
    if total == 0:
        out["share"] = 0.0
        out["cum_share"] = 0.0
        out["group"] = "—"
        return out
    out["share"] = positive / total
    out["cum_share"] = out["share"].cumsum()
    out["group"] = np.where(
        values < 0, "D",
        np.where(out["cum_share"] <= borders[0], "A",
                 np.where(out["cum_share"] <= borders[1], "B", "C")))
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


def compare_bases(df, bases=None):
    """Сравнивает прибыль и место в рейтинге при разных базах распределения.

    Возвращает (таблица по позициям, сводка по базам). Первая база — точка
    отсчёта для сдвига мест. Сумма прибыли по предприятию одинакова для всех
    баз: распределение меняет прибыль позиций, но не общий итог.
    """
    bases = list(bases or ALLOCATION_BASES)
    if df is None or len(df) == 0:
        return pd.DataFrame(), pd.DataFrame()
    result = df[["product_id", "name", "sku", "revenue", "md"]].reset_index(drop=True).copy()
    ranks = {}
    summary = []
    for label, key in bases:
        frame = calc_ratios(allocate_fixed(df, base=key))
        profit = pd.Series(frame["profit"].values)
        rank = profit.rank(ascending=False, method="min")
        result["прибыль: " + label] = profit.values
        result["место: " + label] = rank.astype(int).values
        ranks[label] = rank
        summary.append(dict(база=label, прибыль=float(profit.sum()),
                            убыточных=int((profit < 0).sum()),
                            мин_рент=float((profit / frame["revenue"] * 100).min()),
                            разброс=float(profit.max() - profit.min())))
    reference = ranks[bases[0][0]]
    for item in summary:
        shift = (ranks[item["база"]] - reference).abs()
        item["макс_сдвиг"] = int(shift.max())
        item["сменили_место"] = int((shift > 0).sum())
    return result, pd.DataFrame(summary)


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

    base_price = float(row["price"])
    base_var_total = float(row.get("var_total", 0.0))
    base_profit = float(row["profit"])
    breakeven_price = (var_unit + fixed / quantity) if quantity else None
    threshold_price = (((breakeven_price / base_price) - 1) * 100
                       if breakeven_price is not None and base_price else None)
    threshold_cost = (base_profit / base_var_total * 100) if base_var_total else None

    return dict(
        price=price,
        var_unit=var_unit,
        revenue=revenue,
        md=margin,
        profit=profit,
        md_unit=margin_unit,
        kmd=(margin / revenue) if revenue else None,
        rop=(profit / revenue * 100) if revenue else None,
        q_be=(fixed / margin_unit) if margin_unit > 0 else None,
        breakeven_price=breakeven_price,
        threshold_price=threshold_price,
        threshold_cost=threshold_cost,
        be_status="не достигается" if margin_unit <= 0 else "",
        base=dict(price=float(row["price"]), md=float(row["md"]),
                  profit=float(row["profit"])),
    )


def mass_scenario(df, price_delta=0.0, var_delta=0.0):
    """Пересчитывает прибыль по всему ассортименту.

    Возвращает таблицу: позиция, цена, выручка, МД, прибыль, изменение прибыли,
    порог цены (в процентах к текущей) и порог роста переменных затрат.
    Порог цены равен рентабельности продаж: при равном снижении цены позиция
    уходит в убыток, когда снижение превышает её рентабельность.
    """
    rows = []
    for _, row in df.iterrows():
        result = scenario(row, price_delta, var_delta)
        rows.append(dict(
            product_id=row["product_id"],
            name=row["name"],
            sku=row["sku"],
            price=result["price"],
            revenue=result["revenue"],
            md=result["md"],
            profit=result["profit"],
            base_profit=result["base"]["profit"],
            change=result["profit"] - result["base"]["profit"],
            threshold_price=result["threshold_price"],
            threshold_cost=result["threshold_cost"],
            loss=bool(result["profit"] < 0),
        ))
    return pd.DataFrame(rows)
