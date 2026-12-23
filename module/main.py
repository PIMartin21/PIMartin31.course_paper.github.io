# -*- coding: utf-8 -*-
"""Точка входа: интерфейс на Streamlit.

Четыре страницы (см. п. 2.5 основной части):
1. Данные     - справочники, добавление, изменение и удаление записей, импорт, журнал.
2. Аналитика  - сводные показатели, таблица позиций, структура затрат, экспорт.
3. Сравнение  - рейтинги, диаграмма Парето, группы ABC по трём показателям.
4. Сценарии   - изменение цены и переменных затрат без записи в базу.
"""
import io
import os

import pandas as pd
import streamlit as st

import analytics
import charts
import config
import data_loader
import database
import seed

MONTHS = charts.MONTHS
DASH = "—"
METRIC_CHOICES = {"маржинальный доход": "margin", "прибыль": "profit", "выручка": "revenue"}
GROUP_LABELS = {"margin": "по маржинальному доходу", "profit": "по прибыли",
                "revenue": "по выручке"}
BASE_CHOICES = {"маржинальный доход": "margin", "выручка": "revenue",
                "по переменным затратам": "variable",
                "прямые затраты (без распределения)": None}
PAGES = ["Данные", "Аналитика", "Сравнение", "Сценарии"]
PAGE_ALIASES = {"data": "Данные", "analytics": "Аналитика",
                "comparison": "Сравнение", "scenarios": "Сценарии"}


def money(value):
    """Число с разделителями разрядов и двумя знаками; прочерк для пустых значений."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return DASH
    return f"{float(value):,.2f}".replace(",", " ").replace(".", ",")


def percent(value, digits=1):
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return DASH
    return f"{float(value):,.{digits}f}".replace(",", " ").replace(".", ",") + " %"


def number(value, digits=2):
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return DASH
    return f"{float(value):,.{digits}f}".replace(",", " ").replace(".", ",")


def period_label(year, month):
    return "%s %d" % (MONTHS[int(month) - 1], int(year))


def preferred_page():
    """Страница из адреса (?page=analytics): удобно для ссылок и снимков экрана."""
    try:
        raw = st.query_params.get("page", "")
    except Exception:  # noqa: BLE001
        return 0
    if isinstance(raw, list):
        raw = raw[0] if raw else ""
    page = PAGE_ALIASES.get(str(raw).lower())
    return PAGES.index(page) if page in PAGES else 0


@st.cache_data(show_spinner=False)
def load_period(period_id, category, base, version):
    """Готовит расчётную таблицу. Кэш сбрасывается после каждой загрузки файла."""
    frame = analytics.prepare_data(period_id=period_id, category=category)
    if frame.empty:
        return frame
    if "has_costs" in frame.columns:
        frame = frame[frame["has_costs"]].copy()
    if frame.empty:
        return frame
    frame = analytics.calc_absolute(frame)
    frame = analytics.allocate_fixed(frame, base=base)
    frame = analytics.calc_ratios(frame)
    return analytics.calc_breakeven(frame)


@st.cache_data(show_spinner=False)
def load_missing(period_id, category, version):
    """Позиции, по которым не хватает данных о затратах."""
    frame = analytics.prepare_data(period_id=period_id, category=category)
    if frame.empty or "has_costs" not in frame.columns:
        return frame.iloc[0:0]
    return frame[~frame["has_costs"]]


def show_missing(period_id, category, version):
    """Предупреждение о позициях, исключённых из расчёта из-за неполных данных."""
    missing = load_missing(period_id, category, version)
    if len(missing):
        names = ", ".join(str(name) for name in missing["name"].head(10))
        st.warning("Позиций без полных данных о затратах: %d. "
                   "В расчёты не включены: %s" % (len(missing), names))


def frame_version():
    try:
        return database.last_import_id()
    except Exception:  # noqa: BLE001
        return 0


def excel_bytes(frame):
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        frame.to_excel(writer, index=False, sheet_name="Аналитика")
    return buffer.getvalue()


def csv_bytes(frame):
    return frame.to_csv(sep=";", index=False, decimal=",").encode("utf-8-sig")


def display_table(frame):
    """Таблица для вывода и экспорта: те же строки, что видит пользователь."""
    return pd.DataFrame({
        "Позиция": frame["name"],
        "Артикул": frame["sku"],
        "Категория": frame["category"],
        "Цена": frame["price"].map(money),
        "Объём": frame["quantity"].map(lambda value: number(value, 0)),
        "Выручка": frame["revenue"].map(money),
        "МД": frame["md"].map(money),
        "Постоянные (распред.)": frame["fixed_alloc"].map(money),
        "Прибыль": frame["profit"].map(money),
        "Маржинальность, %": frame["kmd"].map(
            lambda value: percent(value * 100 if pd.notna(value) else value)),
        "Рент. продаж, %": frame["rop"].map(percent),
        "Точка безуб., ед.": frame["q_be"].map(number),
        "ЗФП, %": frame["zfp"].map(percent),
    })


def top_filters():
    """Фильтры периода, категории и базы распределения в верхней части страницы.

    Требование ТЗ 5.4 п. 3: фильтры располагаются сверху, навигация - в боковой панели.
    Возвращает словарь выбранных значений или None, если данных в базе нет.
    """
    try:
        periods = database.read_periods()
        products = database.read_products()
    except Exception as error:  # noqa: BLE001
        st.error("Не удалось прочитать базу: %s" % error)
        return None
    if periods.empty:
        return None

    labels = [period_label(year, month)
              for year, month in zip(periods["year"], periods["month"])]
    categories = ["все категории"] + sorted(products["category"].unique().tolist())

    first, second, third, _rest = st.columns([1.1, 1.1, 1.3, 1.5])
    index = first.selectbox("Период", range(len(labels)),
                            format_func=lambda position: labels[position])
    category = second.selectbox("Категория", categories)
    base_label = third.selectbox("База распределения постоянных затрат", list(BASE_CHOICES))
    return dict(period_id=int(periods.iloc[index]["period_id"]), category=category,
                base=BASE_CHOICES[base_label], base_label=base_label,
                label=labels[index])


def page_data():
    st.header("Данные")
    counts = database.table_counts()
    st.caption("В базе: позиций %d, статей затрат %d, периодов %d, строк затрат %d."
               % (counts["product"], counts["cost_item"], counts["period"],
                  counts["product_cost"]))

    with st.expander("Демонстрационный набор", expanded=counts["product"] == 0):
        st.write("Справочники: 4 категории, 40 позиций, 8 статей затрат "
                 "(5 переменных, 3 постоянных). Набор генерируется детерминированно.")
        replace_demo = st.checkbox(
            "Перезаписать уже загруженные периоды (данные за них будут заменены)",
            key="demo_replace")
        one, two, three = st.columns(3)
        if one.button("Заполнить справочники"):
            st.success("Справочники заполнены: %s" % seed.ensure_reference())
        if two.button("Сгенерировать demo.csv"):
            st.success("Файл создан, строк: %d" % seed.generate())
        if three.button("Загрузить demo.csv"):
            summary, errors = data_loader.import_file(config.DEMO_CSV, replace=replace_demo)
            st.text(data_loader.describe(summary, errors))
            if summary["status"] == "ok":
                st.cache_data.clear()

    with st.expander("Загрузка файла CSV или Excel"):
        uploaded = st.file_uploader("Файл импорта", type=["csv", "xlsx", "xls"])
        replace = st.checkbox("Перезаписать данные, если период уже загружен")
        if uploaded is not None and st.button("Проверить и загрузить"):
            target = os.path.join(config.DATA_DIR, "upload_" + uploaded.name)
            with open(target, "wb") as handle:
                handle.write(uploaded.getbuffer())
            summary, errors = data_loader.import_file(target, replace=replace)
            st.text(data_loader.describe(summary, errors))
            if errors:
                st.dataframe(pd.DataFrame(errors), hide_index=True)
            if summary["status"] == "ok":
                st.cache_data.clear()

    st.subheader("Журнал загрузок")
    journal = database.read_import_log()
    if journal.empty:
        st.caption("Загрузок ещё не было.")
    else:
        st.dataframe(journal, hide_index=True)

    st.subheader("Справочники")
    tab_products, tab_items, tab_periods = st.tabs(["Продукция", "Статьи затрат", "Периоды"])
    with tab_products:
        st.dataframe(database.read_products(), hide_index=True)
    with tab_items:
        st.dataframe(database.read_cost_items_usage(), hide_index=True)
    with tab_periods:
        periods = database.read_periods()
        if not periods.empty:
            periods = periods.assign(Период=[period_label(row.year, row.month)
                                             for row in periods.itertuples()])
        st.dataframe(periods, hide_index=True)

    with st.expander("Добавление позиции"):
        with st.form("add_product", clear_on_submit=True):
            name = st.text_input("Наименование")
            sku = st.text_input("Артикул")
            unit = st.text_input("Единица измерения", value="шт.")
            category = st.text_input("Категория", value="Прочее")
            if st.form_submit_button("Добавить"):
                try:
                    database.add_product(name, sku, unit, category)
                    st.success("Позиция добавлена.")
                    st.cache_data.clear()
                except ValueError as error:
                    st.error(str(error))

    with st.expander("Изменение позиции"):
        products = database.read_products()
        if products.empty:
            st.caption("Справочник продукции пуст.")
        else:
            index = st.selectbox("Какую позицию изменить", range(len(products)),
                                 format_func=lambda position: "%s (%s)"
                                 % (products.iloc[position]["name"],
                                    products.iloc[position]["sku"]))
            row = products.iloc[index]
            with st.form("edit_product"):
                name = st.text_input("Наименование", value=row["name"])
                sku = st.text_input("Артикул", value=row["sku"])
                unit = st.text_input("Единица измерения", value=row["unit"])
                category = st.text_input("Категория", value=row["category"])
                if st.form_submit_button("Сохранить изменения"):
                    try:
                        database.update_product(int(row["product_id"]), name, sku, unit, category)
                        st.success("Позиция изменена.")
                        st.cache_data.clear()
                    except ValueError as error:
                        st.error(str(error))

    with st.expander("Удаление позиции"):
        products = database.read_products()
        if products.empty:
            st.caption("Справочник продукции пуст.")
        else:
            index = st.selectbox("Позиция для удаления", range(len(products)),
                                 format_func=lambda position: "%s (%s)"
                                 % (products.iloc[position]["name"],
                                    products.iloc[position]["sku"]))
            product_id = int(products.iloc[index]["product_id"])
            if database.product_has_facts(product_id):
                st.warning("По позиции есть данные о продажах или затратах.")
                confirm = st.checkbox("Подтверждаю удаление вместе с данными")
            else:
                confirm = True
            if st.button("Удалить позицию"):
                try:
                    database.delete_product(product_id, force=confirm)
                    st.success("Позиция удалена.")
                    st.cache_data.clear()
                except ValueError as error:
                    st.error("%s. Поставьте подтверждение, если удаление осознано." % error)

    with st.expander("Категории продукции"):
        categories = database.read_categories()
        st.dataframe(categories, hide_index=True)
        if not categories.empty:
            index = st.selectbox("Категория для изменения", range(len(categories)),
                                 format_func=lambda position: categories.iloc[position]["name"])
            category_id = int(categories.iloc[index]["category_id"])
            new_name = st.text_input("Новое название категории",
                                     value=categories.iloc[index]["name"])
            first, second = st.columns(2)
            if first.button("Переименовать категорию"):
                try:
                    database.rename_category(category_id, new_name)
                    st.success("Категория переименована.")
                    st.cache_data.clear()
                except ValueError as error:
                    st.error(str(error))
            if second.button("Удалить категорию"):
                try:
                    database.delete_category(category_id)
                    st.success("Категория удалена.")
                    st.cache_data.clear()
                except ValueError as error:
                    st.error("%s." % error)

    with st.expander("Статьи затрат"):
        items = database.read_cost_items_usage()
        st.dataframe(items[["name", "cost_type", "rows_used"]], hide_index=True)
        with st.form("add_cost_item", clear_on_submit=True):
            item_name = st.text_input("Название новой статьи")
            item_type = st.selectbox(
                "Тип статьи", ["variable", "fixed"],
                format_func=lambda value: "переменная" if value == "variable" else "постоянная")
            if st.form_submit_button("Добавить статью"):
                try:
                    database.add_cost_item(item_name, item_type)
                    st.success("Статья добавлена.")
                    st.cache_data.clear()
                except ValueError as error:
                    st.error(str(error))
        if not items.empty:
            index = st.selectbox("Статья для изменения", range(len(items)),
                                 format_func=lambda position: items.iloc[position]["name"])
            row = items.iloc[index]
            with st.form("edit_cost_item"):
                new_name = st.text_input("Название статьи", value=row["name"])
                new_type = st.selectbox(
                    "Тип статьи", ["variable", "fixed"],
                    index=0 if row["cost_type"] == "variable" else 1,
                    format_func=lambda value: "переменная" if value == "variable" else "постоянная")
                if st.form_submit_button("Сохранить статью"):
                    try:
                        database.update_cost_item(int(row["cost_item_id"]), new_name, new_type)
                        st.success("Статья изменена.")
                        st.cache_data.clear()
                    except ValueError as error:
                        st.error(str(error))
            if st.button("Удалить статью"):
                try:
                    database.delete_cost_item(int(row["cost_item_id"]))
                    st.success("Статья удалена.")
                    st.cache_data.clear()
                except ValueError as error:
                    st.error("%s." % error)


def page_analytics():
    active = top_filters()
    if active is None:
        st.header("Аналитика")
        st.info("Данных нет. Начните со страницы «Данные».")
        return
    st.header("Аналитика за %s" % active["label"])
    frame = load_period(active["period_id"], active["category"], active["base"], frame_version())
    show_missing(active["period_id"], active["category"], frame_version())
    if frame.empty:
        st.info("За выбранный период и категорию данных нет.")
        return

    led = analytics.kpi(frame)
    top = st.columns(5)
    top[0].metric("Выручка", money(led["revenue"]))
    top[1].metric("Маржинальный доход", money(led["md"]))
    top[2].metric("Прибыль", money(led["profit"]))
    top[3].metric("Средняя маржинальность",
                  percent(led["kmd"] * 100) if led["kmd"] else DASH)
    top[4].metric("Убыточных позиций", "%d из %d" % (led["loss_count"], led["total"]))
    st.caption("Прибыль и рентабельности рассчитаны после распределения постоянных "
               "затрат (%s)." % active["base_label"])

    left, right = st.columns([2, 1])
    search = left.text_input("Поиск по позиции или артикулу")
    threshold = right.slider("Рентабельность продаж не ниже, %", -50, 100, -50)

    view = frame.copy()
    if search:
        mask = (view["name"].str.contains(search, case=False)
                | view["sku"].str.contains(search, case=False))
        view = view[mask]
    view = view[view["rop"].fillna(-999) >= threshold]
    if view.empty:
        st.info("Под заданные условия не попала ни одна позиция.")
        return

    table = display_table(view)
    st.dataframe(table, hide_index=True)

    st.markdown("---")
    left, right = st.columns([1, 1])
    index = left.selectbox("Позиция для карточки", range(len(view)),
                           format_func=lambda position: view.iloc[position]["name"])
    row = view.iloc[index]
    with left:
        st.markdown("**Карточка позиции**")
        st.caption("Артикул %s, категория %s" % (row["sku"], row["category"]))
        details = pd.DataFrame([
            ("Цена", "%s руб." % money(row["price"])),
            ("Объём продаж", "%s ед." % number(row["quantity"], 0)),
            ("Выручка", "%s руб." % money(row["revenue"])),
            ("Переменные затраты", "%s руб." % money(row["var_total"])),
            ("Постоянные затраты (прямые)", "%s руб." % money(row["fixed_total"])),
            ("Постоянные затраты (распределённые)", "%s руб." % money(row["fixed_alloc"])),
            ("Маржинальный доход", "%s руб." % money(row["md"])),
            ("Прибыль от продаж", "%s руб." % money(row["profit"])),
            ("Точка безубыточности", "%s ед." % number(row["q_be"])),
            ("Запас прочности", percent(row["zfp"])),
            ("Операционный рычаг", number(row["eor"])),
        ], columns=["Показатель", "Значение"])
        st.dataframe(details, hide_index=True)
        if row.get("be_status") == "не достигается":
            st.caption("Точка безубыточности не достигается: маржинальный доход "
                       "на единицу не больше нуля.")
    with right:
        st.markdown("**Структура затрат**")
        st.plotly_chart(charts.costs_structure(view, int(row["product_id"])))
        st.markdown("**Динамика по месяцам**")
        history = load_period(None, active["category"], active["base"], frame_version())
        st.plotly_chart(charts.dynamics(history, int(row["product_id"])))

    st.markdown("---")
    st.markdown("**Экспорт**")
    left, right = st.columns(2)
    left.download_button("Скачать Excel", excel_bytes(table), file_name="analitika.xlsx",
                         mime="application/vnd.openxmlformats-officedocument."
                              "spreadsheetml.sheet")
    right.download_button("Скачать CSV", csv_bytes(table), file_name="analitika.csv",
                          mime="text/csv")


def page_comparison():
    active = top_filters()
    if active is None:
        st.header("Сравнение позиций")
        st.info("Данных нет. Начните со страницы «Данные».")
        return
    st.header("Сравнение позиций и групп ABC за %s" % active["label"])
    frame = load_period(active["period_id"], active["category"], active["base"], frame_version())
    show_missing(active["period_id"], active["category"], frame_version())
    if frame.empty:
        st.info("За выбранный период данных нет.")
        return

    choice = st.selectbox("Показатель для рейтинга", list(METRIC_CHOICES))
    metric = METRIC_CHOICES[choice]

    left, right = st.columns(2)
    with left:
        st.markdown("**Рейтинг позиций**")
        st.plotly_chart(charts.top_products(frame, metric))
    with right:
        st.markdown("**Диаграмма Парето**")
        st.plotly_chart(charts.pareto(frame, metric))

    abc = analytics.build_abc(frame, metric)
    st.markdown("**Группы ABC по показателю «%s»**" % choice)
    st.dataframe(pd.DataFrame({
        "Позиция": abc["name"],
        "Группа": abc["group"],
        "Выручка": abc["revenue"].map(money),
        "МД": abc["md"].map(money),
        "Прибыль": abc["profit"].map(money),
        "Накопленная доля, %": abc["cum_share"].map(lambda value: percent(value * 100)),
    }), hide_index=True)
    if "D" in set(abc["group"]):
        st.caption("D — позиции с отрицательным значением показателя: "
                   "они не участвуют в накопленной доле.")

    st.markdown("**Сравнение баз распределения постоянных затрат**")
    compare, summary = analytics.compare_bases(frame)
    if len(summary):
        summary_view = summary.copy()
        summary_view["прибыль"] = summary_view["прибыль"].map(money)
        summary_view["разброс"] = summary_view["разброс"].map(money)
        summary_view["мин_рент"] = summary_view["мин_рент"].map(percent)
        summary_view = summary_view.rename(columns={
            "база": "База", "прибыль": "Прибыль, руб.", "убыточных": "Убыточных",
            "мин_рент": "Мин. рентабельность, %", "разброс": "Разброс, руб.",
            "макс_сдвиг": "Макс. сдвиг мест", "сменили_место": "Сменили место"})
        st.dataframe(summary_view, hide_index=True)

        profit_columns = [column for column in compare.columns
                          if column.startswith("прибыль: ")]
        rank_columns = [column for column in compare.columns
                        if column.startswith("место: ")]
        if len(rank_columns) > 1:
            compare["макс. сдвиг"] = (compare[rank_columns]
                                      .sub(compare[rank_columns[0]], axis=0)
                                      .abs().max(axis=1))
            movers = compare.sort_values("макс. сдвиг", ascending=False).head(10)
        else:
            movers = compare.head(10)
        view = movers[["name", "sku"] + profit_columns].copy()
        for column in profit_columns:
            view[column] = view[column].map(money)
        view = view.rename(columns={"name": "Позиция", "sku": "Артикул"})
        st.dataframe(view, hide_index=True)
        st.caption("Сумма прибыли по предприятию при смене базы не меняется; "
                   "меняются прибыль позиций и их места в рейтинге. При базе "
                   "«по маржинальному доходу» прибыль пропорциональна МД, поэтому "
                   "рейтинг по прибыли совпадает с рейтингом по МД.")

    st.markdown("**Позиция в разных группах**")
    groups = frame[["product_id", "name"]].copy()
    for key in ("revenue", "margin", "profit"):
        groups = groups.merge(
            analytics.build_abc(frame, key)[["product_id", "group"]]
            .rename(columns={"group": GROUP_LABELS[key]}),
            on="product_id", how="left")
    st.dataframe(groups, hide_index=True)

    st.markdown("**Маржинальность и объём продаж**")
    st.plotly_chart(charts.margin_vs_volume(frame))


def page_scenarios():
    active = top_filters()
    if active is None:
        st.header("Сценарии")
        st.info("Данных нет. Начните со страницы «Данные».")
        return
    st.header("Сценарии: цена и переменные затраты")
    frame = load_period(active["period_id"], active["category"], active["base"], frame_version())
    show_missing(active["period_id"], active["category"], frame_version())
    if frame.empty:
        st.info("За выбранный период данных нет.")
        return

    mode = st.radio("Режим", ["одна позиция", "весь ассортимент"], horizontal=True)
    if mode == "весь ассортимент":
        left, right = st.columns(2)
        price_delta = left.slider("Изменение цены, %", -30, 30, 0, step=1) / 100
        var_delta = right.slider("Изменение переменных затрат, %", -30, 30, 0, step=1) / 100

        result = analytics.mass_scenario(frame, price_delta, var_delta)
        result = result.sort_values("profit").reset_index(drop=True)
        loss = result[result["loss"]]

        columns = st.columns(3)
        columns[0].metric("Убыточных позиций", "%d из %d" % (len(loss), len(result)))
        columns[1].metric("Прибыль по ассортименту", money(result["profit"].sum()))
        columns[2].metric("Изменение прибыли",
                          money(result["profit"].sum() - result["base_profit"].sum()))

        table = pd.DataFrame({
            "Позиция": result["name"],
            "Артикул": result["sku"],
            "Цена": result["price"].map(money),
            "Прибыль": result["profit"].map(money),
            "Было": result["base_profit"].map(money),
            "Изменение": result["change"].map(money),
            "Порог цены, %": result["threshold_price"].map(percent),
            "Порог затрат, %": result["threshold_cost"].map(percent),
            "Убыток": result["loss"].map(lambda flag: "да" if flag else ""),
        })
        st.dataframe(table, hide_index=True)

        if len(loss):
            first = loss.sort_values("threshold_price", ascending=False).iloc[0]
            st.warning("Первой в убыток уходит «%s»: порог снижения цены %s, "
                       "текущая прибыль %s руб."
                       % (first["name"], percent(first["threshold_price"]),
                          money(first["profit"])))
        st.caption("Порог цены — снижение цены, при котором прибыль становится нулевой; "
                   "он равен рентабельности продаж. Порог затрат — рост переменных "
                   "затрат до нулевой прибыли. Данные в базе не изменяются.")
        return

    index = st.selectbox("Позиция", range(len(frame)),
                         format_func=lambda position: frame.iloc[position]["name"])
    row = frame.iloc[index]

    left, right = st.columns(2)
    price_delta = left.slider("Изменение цены, %", -30, 30, 0, step=1) / 100
    var_delta = right.slider("Изменение переменных затрат, %", -30, 30, 0, step=1) / 100

    result = analytics.scenario(row, price_delta, var_delta)
    base_profit = result["base"]["profit"]

    columns = st.columns(4)
    columns[0].metric("Цена", "%s руб." % money(result["price"]),
                      "%+0.1f %%" % (price_delta * 100))
    columns[1].metric("Маржинальный доход", money(result["md"]),
                      "%+0.1f %%" % ((result["md"] - result["base"]["md"])
                                    / result["base"]["md"] * 100
                                    if result["base"]["md"] else 0))
    columns[2].metric("Прибыль", money(result["profit"]),
                      "%+0.1f %%" % ((result["profit"] - base_profit) / base_profit * 100
                                    if base_profit else 0))
    zfp_value = None
    if result["q_be"] is not None and result["revenue"]:
        zfp_value = (result["revenue"] - result["q_be"] * result["price"]) \
                    / result["revenue"] * 100
    columns[3].metric("Запас прочности", percent(zfp_value))

    st.markdown("**Сравнение с текущим состоянием**")
    st.dataframe(pd.DataFrame([
        ("Цена, руб.", money(row["price"]), money(result["price"])),
        ("Маржинальный доход, руб.", money(row["md"]), money(result["md"])),
        ("Прибыль от продаж, руб.", money(row["profit"]), money(result["profit"])),
        ("Точка безубыточности, ед.", number(row["q_be"]), number(result["q_be"])),
        ("Маржинальность, %",
         percent(row["kmd"] * 100) if pd.notna(row["kmd"]) else DASH,
         percent(result["kmd"] * 100) if result["kmd"] else DASH),
    ], columns=["Показатель", "Сейчас", "После изменения"]), hide_index=True)

    if result["breakeven_price"]:
        st.info("Порог убыточности: цена %s руб., это %s %s к текущей. "
                "Дальнейшее снижение делает позицию убыточной."
                % (money(result["breakeven_price"]),
                   percent((result["breakeven_price"] / row["price"] - 1) * 100),
                   "снижения" if result["breakeven_price"] < row["price"] else "роста"))
    st.plotly_chart(charts.scenario_curve(row, price_delta))
    st.caption("Данные в базе не изменяются: сценарий рассчитывается в памяти.")


def main():
    st.set_page_config(page_title="Анализ прибыльности продукции", layout="wide")
    database.init_db()

    st.sidebar.title("Анализ прибыльности продукции")
    page = st.sidebar.radio("Раздел", PAGES, index=preferred_page())
    st.sidebar.markdown("---")

    if page == "Данные":
        page_data()
    elif page == "Аналитика":
        page_analytics()
    elif page == "Сравнение":
        page_comparison()
    else:
        page_scenarios()


if __name__ == "__main__":
    main()
