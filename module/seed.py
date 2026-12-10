# -*- coding: utf-8 -*-
"""Генератор демонстрационного набора: 40 позиций, 4 категории, 12 месяцев,
8 статей затрат (5 переменных, 3 постоянных). Пять контрольных позиций
совпадают с таблицей 11 основной части, их показатели — с таблицей 10.

Набор детерминирован: при повторном запуске файл получается тем же.
"""
import csv
import random

import config

YEAR = 2026
MONTHS = range(1, 13)

CONTROL_PRODUCTS = {
    # название: артикул, цена, объём за январь, переменные на единицу, постоянные за период
    "Стол «Стандарт»": dict(sku="ST-001", price=12500, quantity=120, var_unit=8200, fixed=180000),
    "Кресло «Комфорт»": dict(sku="KR-001", price=6800, quantity=260, var_unit=4100, fixed=120000),
    "Шкаф «Архив»": dict(sku="SH-001", price=15400, quantity=45, var_unit=11600, fixed=95000),
    "Тумба «Мобильная»": dict(sku="TB-001", price=4300, quantity=310, var_unit=3250, fixed=60000),
    "Стол «Люкс»": dict(sku="ST-002", price=24000, quantity=30, var_unit=19500, fixed=85000),
}

# Контрольные позиции стоят первыми в своих категориях: артикулы вида ST-001 совпадают
CATALOG = {
    ("Столы", "ST"): [
        "Стол «Стандарт»", "Стол «Люкс»", "Стол «Угловой»", "Стол «Прямой»",
        "Стол «Письменный»", "Стол «Приставной»", "Стол «Рабочий»",
        "Стол «Компьютерный»", "Стол «Переговорный»", "Стол «Складной»",
        "Стол «Журнальный»",
    ],
    ("Кресла", "KR"): [
        "Кресло «Комфорт»", "Кресло «Бюджет»", "Кресло «Руководитель»",
        "Кресло «Оператор»", "Кресло «Гость»", "Кресло «Эргономик»",
        "Кресло «Мягкое»", "Кресло «Сетчатое»", "Кресло «Визит»",
        "Кресло «Складное»",
    ],
    ("Шкафы", "SH"): [
        "Шкаф «Архив»", "Шкаф «Купе»", "Шкаф «Открытый»", "Шкаф «Закрытый»",
        "Шкаф «Полка»", "Шкаф «Картотека»", "Шкаф «Гардероб»", "Шкаф «Сейф»",
        "Шкаф «Пенал»",
    ],
    ("Тумбы", "TB"): [
        "Тумба «Мобильная»", "Тумба «Приставная»", "Тумба «Подкатная»",
        "Тумба «Узкая»", "Тумба «Широкая»", "Тумба «Офисная»",
        "Тумба «Архивная»", "Тумба «Угловая»", "Тумба «Высокая»",
        "Тумба «Низкая»",
    ],
}

UNIT = "шт."

# Пять переменных статей и три постоянных, доли распределения суммы затрат
VARIABLE_ITEMS = [
    ("Материалы", 0.45),
    ("Комплектующие", 0.20),
    ("Сдельная оплата труда", 0.25),
    ("Упаковка", 0.05),
    ("Доставка", 0.05),
]
FIXED_ITEMS = [
    ("Аренда помещений", 0.50),
    ("Оклады АУП", 0.35),
    ("Амортизация оборудования", 0.15),
]

CSV_COLUMNS = ("sku", "name", "period", "price", "quantity", "cost_item", "amount")

CATEGORY_RANGES = {
    "Столы": (4000, 26000),
    "Кресла": (3000, 12000),
    "Шкафы": (7000, 22000),
    "Тумбы": (2500, 9000),
}
FIXED_CHOICES = (30000, 45000, 60000, 75000, 90000, 120000)


def build_products():
    """Возвращает список словарей: название, артикул, категория и базовые параметры."""
    rnd = random.Random(2026)
    products = []
    for (category, prefix), names in CATALOG.items():
        low, high = CATEGORY_RANGES[category]
        for number, name in enumerate(names, start=1):
            sku = "%s-%03d" % (prefix, number)
            if name in CONTROL_PRODUCTS:
                base = dict(CONTROL_PRODUCTS[name])
            else:
                price = round(rnd.uniform(low, high), -1)
                base = dict(
                    sku=sku,
                    price=price,
                    quantity=rnd.randint(20, 320),
                    var_unit=round(price * rnd.uniform(0.62, 0.78), 2),
                    fixed=rnd.choice(FIXED_CHOICES),
                )
            base.update(name=name, category=category, sku=sku)
            products.append(base)
    return products


def split_amount(total, items):
    """Делит сумму по долям с округлением до копеек, остаток отдаёт последней статье."""
    result = []
    rest = round(total, 2)
    for index, (name, share) in enumerate(items):
        if index == len(items) - 1:
            amount = round(max(rest, 0), 2)
        else:
            amount = round(total * share, 2)
            rest -= amount
        result.append((name, amount))
    return result


def month_factors(month, index):
    """Сезонные коэффициенты цены и объёма: январь всегда равен базовому значению."""
    if month == 1:
        return 1.0, 1.0
    price_factor = 1 + 0.02 * (((month * 7 + index) % 5) - 2)
    quantity_factor = 1 + 0.05 * (((month * 3 + index) % 5) - 2)
    return price_factor, quantity_factor


def build_rows(products=None):
    """Формирует строки файла импорта: по строке на каждую статью затрат."""
    products = products or build_products()
    rows = []
    for index, product in enumerate(products):
        for month in MONTHS:
            price_factor, quantity_factor = month_factors(month, index)
            price = round(product["price"] * price_factor, 2)
            quantity = round(product["quantity"] * quantity_factor, 2)
            period = "%d-%02d" % (YEAR, month)

            for item, amount in split_amount(product["var_unit"] * quantity, VARIABLE_ITEMS):
                rows.append((product["sku"], product["name"], period, price,
                             quantity, item, amount))
            for item, amount in split_amount(product["fixed"], FIXED_ITEMS):
                rows.append((product["sku"], product["name"], period, price,
                             quantity, item, amount))
    return rows


def ensure_reference(conn=None):
    """Записывает справочники демо-набора в базу, если их там ещё нет.

    Нужна перед загрузкой файла: импорт фактов опирается на артикулы и статьи
    затрат из справочников. Повторный вызов безопасен.
    """
    import database

    config.ensure_dirs()
    own_connection = conn is None
    conn = conn or database.get_connection()
    try:
        products = build_products()
        categories = sorted({item["category"] for item in products})
        for name in categories:
            conn.execute("INSERT OR IGNORE INTO category(name) VALUES (?)", (name,))
        category_id = {row["name"]: row["id"]
                       for row in conn.execute("SELECT id, name FROM category")}
        for item in products:
            conn.execute(
                "INSERT OR IGNORE INTO product(name, sku, unit, category_id) VALUES (?, ?, ?, ?)",
                (item["name"], item["sku"], UNIT, category_id[item["category"]]))

        existing = {row["name"] for row in conn.execute("SELECT name FROM cost_item")}
        for name, _share in VARIABLE_ITEMS:
            if name not in existing:
                conn.execute("INSERT INTO cost_item(name, cost_type) VALUES (?, 'variable')", (name,))
        for name, _share in FIXED_ITEMS:
            if name not in existing:
                conn.execute("INSERT INTO cost_item(name, cost_type) VALUES (?, 'fixed')", (name,))
        conn.commit()
        return dict(categories=len(categories), products=len(products),
                    cost_items=len(VARIABLE_ITEMS) + len(FIXED_ITEMS))
    finally:
        if own_connection:
            conn.close()


def generate(path=None):
    """Создаёт data/demo.csv с демонстрационным набором. Возвращает число строк."""
    config.ensure_dirs()
    path = path or config.DEMO_CSV
    rows = build_rows()
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, delimiter=";", lineterminator="\n")
        writer.writerow(CSV_COLUMNS)
        writer.writerows(rows)
    return len(rows)


if __name__ == "__main__":
    count = generate()
    print("создан %s, строк: %d" % (config.DEMO_CSV, count))
