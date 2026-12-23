# -*- coding: utf-8 -*-
"""Построение графиков. Каждая функция возвращает фигуру plotly.

Светлое оформление (шаблон plotly_white), без заголовков внутри фигуры:
подписи и подсказки ставит страница интерфейса.
"""
import plotly.express as px
import plotly.graph_objects as go

import config

ACCENT = "#1F4E79"
LIGHT = "#7FA3C4"
GREY = "#8C99A6"
MONTHS = ("январь", "февраль", "март", "апрель", "май", "июнь", "июль",
          "август", "сентябрь", "октябрь", "ноябрь", "декабрь")
METRIC_COLUMNS = {"margin": "md", "profit": "profit", "revenue": "revenue"}
METRIC_NAMES = {"margin": "маржинальный доход", "profit": "прибыль", "revenue": "выручка"}


def _layout(fig, height=340):
    fig.update_layout(template="plotly_white", height=height,
                      margin=dict(l=10, r=10, t=10, b=10),
                      font=dict(family="Arial", size=12),
                      legend=dict(orientation="h", yanchor="bottom", y=-0.25))
    return fig


def _empty(message="Нет данных за выбранный период", height=340):
    fig = go.Figure()
    fig.add_annotation(text=message, showarrow=False, font=dict(size=14, color=GREY))
    fig.update_layout(template="plotly_white", height=height)
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    return fig


def _column(metric):
    return METRIC_COLUMNS.get(metric, "md")


def costs_structure(df, product_id=None):
    """Структура затрат по выбранной позиции (или по всей выборке)."""
    part = df if product_id is None else df[df["product_id"] == product_id]
    if part is None or len(part) == 0:
        return _empty()
    variable = float(part["var_total"].sum())
    fixed_column = "fixed_alloc" if "fixed_alloc" in part.columns else "fixed_total"
    fixed = float(part[fixed_column].sum())
    if variable + fixed == 0:
        return _empty("Затраты не заданы")
    fig = go.Figure(go.Pie(
        labels=["Переменные затраты", "Постоянные затраты"],
        values=[variable, fixed], hole=0.5,
        marker=dict(colors=[ACCENT, LIGHT]),
        hovertemplate="%{label}: %{value:,.2f} (%{percent})<extra></extra>"))
    return _layout(fig, height=360)


def top_products(df, metric="margin", limit=10):
    """Столбчатая диаграмма рейтинга позиций."""
    if df is None or len(df) == 0:
        return _empty()
    column = _column(metric)
    top = df.nlargest(int(limit), column).sort_values(column)
    fig = go.Figure(go.Bar(
        x=top[column], y=top["name"], orientation="h",
        marker_color=ACCENT,
        hovertemplate="%{y}: %{x:,.2f}<extra></extra>"))
    fig.update_xaxes(title_text=METRIC_NAMES.get(metric, column))
    return _layout(fig, height=max(320, 26 * len(top) + 80))


def dynamics(df, product_id):
    """Динамика показателей по периодам для выбранной позиции."""
    part = df[df["product_id"] == product_id].copy()
    if len(part) == 0:
        return _empty()
    part["label"] = [MONTHS[int(month) - 1] for month in part["month"]]
    part = part.sort_values(["year", "month"])
    fig = go.Figure()
    for column, name, color in (("revenue", "Выручка", LIGHT),
                                ("md", "Маржинальный доход", ACCENT),
                                ("profit", "Прибыль", "#B3261E")):
        fig.add_trace(go.Scatter(x=part["label"], y=part[column], name=name,
                                 mode="lines+markers", line=dict(color=color, width=2)))
    fig.update_yaxes(title_text="руб.")
    return _layout(fig, height=360)


def pareto(df, metric="margin"):
    """Диаграмма Парето: столбцы показателя и накопленная доля в процентах.

    По оси X подписываются артикулы: полные наименования при 40 позициях
    не читаются. Пунктиром отмечены границы групп A (80 %) и B (95 %).
    """
    if df is None or len(df) == 0:
        return _empty()
    column = _column(metric)
    part = df.nlargest(len(df), column).copy()
    values = part[column].clip(lower=0)
    total = float(values.sum())
    if total == 0:
        return _empty("Показатель равен нулю")
    part["cum"] = values.cumsum() / total * 100

    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=part["sku"], y=part[column], name=METRIC_NAMES.get(metric),
        marker_color=LIGHT, customdata=part["name"],
        hovertemplate="%{customdata}<br>%{y:,.2f}<extra></extra>"))
    fig.add_trace(go.Scatter(
        x=part["sku"], y=part["cum"], name="Накопленная доля, %",
        mode="lines+markers", yaxis="y2", line=dict(color=ACCENT, width=2),
        hovertemplate="%{x}: %{y:.1f} %<extra></extra>"))
    for level in (config.ABC_BORDERS[0] * 100, config.ABC_BORDERS[1] * 100):
        fig.add_trace(go.Scatter(
            x=[part["sku"].iloc[0], part["sku"].iloc[-1]], y=[level, level],
            yaxis="y2", mode="lines", hoverinfo="skip", showlegend=False,
            line=dict(color=GREY, width=1, dash="dash")))

    fig.update_layout(
        yaxis2=dict(overlaying="y", side="right", range=[0, 100],
                    dtick=25, ticksuffix=" %",
                    title_text="накопленная доля, %"),
        xaxis=dict(tickangle=90, tickfont=dict(size=9)),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0))
    return _layout(fig, height=460)


def margin_vs_volume(df):
    """Точечная диаграмма: маржинальность и объём продаж."""
    if df is None or len(df) == 0:
        return _empty()
    part = df.copy()
    part["kmd_percent"] = part["kmd"] * 100
    fig = px.scatter(part, x="quantity", y="kmd_percent", size="revenue",
                     color="category", hover_name="name",
                     labels=dict(quantity="объём продаж, ед.",
                                 kmd_percent="маржинальность, %", category="категория"),
                     size_max=40, color_discrete_sequence=[ACCENT, LIGHT, GREY, "#B3261E"])
    return _layout(fig, height=400)


def scenario_curve(row, price_delta=0.0):
    """Прибыль в зависимости от цены: линия по диапазону и точка выбранного сценария."""
    price = float(row["price"])
    quantity = float(row["quantity"])
    var_unit = float(row.get("var_unit") or 0.0)
    fixed = float(row.get("fixed_alloc", row.get("fixed_total", 0.0)))
    factors = [0.80, 0.85, 0.90, 0.95, 1.00, 1.05, 1.10, 1.15, 1.20]
    prices = [price * factor for factor in factors]
    profits = [(value - var_unit) * quantity - fixed for value in prices]

    fig = go.Figure()
    fig.add_trace(go.Scatter(x=prices, y=profits, mode="lines+markers", name="прибыль",
                             line=dict(color=ACCENT, width=2),
                             hovertemplate="цена %{x:,.2f}: прибыль %{y:,.2f}<extra></extra>"))
    current_price = price * (1 + price_delta)
    current_profit = (current_price - var_unit) * quantity - fixed
    fig.add_trace(go.Scatter(x=[current_price], y=[current_profit], mode="markers",
                             name="выбранный сценарий",
                             marker=dict(size=14, color="#B3261E")))
    fig.add_hline(y=0, line_dash="dash", line_color=GREY)
    fig.update_xaxes(title_text="цена единицы, руб.")
    fig.update_yaxes(title_text="прибыль, руб.")
    return _layout(fig, height=380)
