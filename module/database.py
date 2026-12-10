# -*- coding: utf-8 -*-
"""Слой хранения: подключение к SQLite, схема таблиц и чтение данных.

Схема совпадает с diagrams/schema.sql и ER-диаграммой (ПЗ, рисунок 4).
Таблица import_log добавлена для журнала загрузок (ПЗ, п. 2.5).
Здесь нет расчётов: модуль отдаёт DataFrame, считает analytics.py.
"""
import os
import sqlite3

import pandas as pd

import config

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS category (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS product (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    sku         TEXT NOT NULL UNIQUE,
    unit        TEXT NOT NULL,
    category_id INTEGER NOT NULL REFERENCES category(id)
);

CREATE TABLE IF NOT EXISTS cost_item (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT NOT NULL,
    cost_type TEXT NOT NULL CHECK (cost_type IN ('variable', 'fixed'))
);

CREATE TABLE IF NOT EXISTS period (
    id    INTEGER PRIMARY KEY AUTOINCREMENT,
    year  INTEGER NOT NULL,
    month INTEGER NOT NULL CHECK (month BETWEEN 1 AND 12),
    UNIQUE (year, month)
);

CREATE TABLE IF NOT EXISTS price (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES product(id),
    period_id  INTEGER NOT NULL REFERENCES period(id),
    price      REAL NOT NULL CHECK (price > 0),
    UNIQUE (product_id, period_id)
);

CREATE TABLE IF NOT EXISTS sales (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES product(id),
    period_id  INTEGER NOT NULL REFERENCES period(id),
    quantity   REAL NOT NULL CHECK (quantity >= 0),
    UNIQUE (product_id, period_id)
);

CREATE TABLE IF NOT EXISTS product_cost (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id   INTEGER NOT NULL REFERENCES product(id),
    cost_item_id INTEGER NOT NULL REFERENCES cost_item(id),
    period_id    INTEGER NOT NULL REFERENCES period(id),
    amount       REAL NOT NULL CHECK (amount >= 0),
    UNIQUE (product_id, cost_item_id, period_id)
);

CREATE TABLE IF NOT EXISTS import_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    filename   TEXT NOT NULL,
    loaded_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    rows_total INTEGER NOT NULL DEFAULT 0,
    rows_ok    INTEGER NOT NULL DEFAULT 0,
    rows_error INTEGER NOT NULL DEFAULT 0,
    status     TEXT NOT NULL DEFAULT 'ok'
);

CREATE INDEX IF NOT EXISTS idx_product_category ON product(category_id);
CREATE INDEX IF NOT EXISTS idx_price_product_period ON price(product_id, period_id);
CREATE INDEX IF NOT EXISTS idx_sales_product_period ON sales(product_id, period_id);
CREATE INDEX IF NOT EXISTS idx_cost_product_item_period ON product_cost(product_id, cost_item_id, period_id);
"""


def get_connection():
    """Возвращает соединение с базой данных с включёнными внешними ключами."""
    config.ensure_dirs()
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    """Создаёт таблицы и индексы, если их ещё нет. Повторный вызов безопасен."""
    config.ensure_dirs()
    conn = get_connection()
    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
    finally:
        conn.close()


def _read(sql, params=()):
    """Выполняет запрос и возвращает DataFrame; при отсутствии базы создаёт схему."""
    if not os.path.exists(config.DB_PATH):
        init_db()
    conn = get_connection()
    try:
        return pd.read_sql_query(sql, conn, params=params)
    finally:
        conn.close()


def read_products():
    """Справочник продукции с названием категории."""
    return _read(
        "SELECT p.id AS product_id, p.name, p.sku, p.unit, c.name AS category "
        "FROM product p JOIN category c ON c.id = p.category_id "
        "ORDER BY c.name, p.name"
    )


def read_periods():
    """Справочник периодов по возрастанию даты."""
    return _read("SELECT id AS period_id, year, month FROM period ORDER BY year, month")


def read_cost_items():
    """Справочник статей затрат с признаком переменные или постоянные."""
    return _read(
        "SELECT id AS cost_item_id, name, cost_type FROM cost_item ORDER BY id"
    )


def read_prices(period_id=None):
    """Читает цены за период (или за все периоды)."""
    if period_id is None:
        return _read("SELECT product_id, period_id, price FROM price")
    return _read(
        "SELECT product_id, period_id, price FROM price WHERE period_id = ?",
        (period_id,),
    )


def read_sales(period_id=None):
    """Читает объёмы продаж за период (или за все периоды)."""
    if period_id is None:
        return _read("SELECT product_id, period_id, quantity FROM sales")
    return _read(
        "SELECT product_id, period_id, quantity FROM sales WHERE period_id = ?",
        (period_id,),
    )


def read_costs(period_id=None):
    """Читает значения затрат по продукции, статьям и периодам."""
    sql = (
        "SELECT pc.product_id, pc.period_id, pc.cost_item_id, ci.name AS cost_item, "
        "ci.cost_type, pc.amount "
        "FROM product_cost pc JOIN cost_item ci ON ci.id = pc.cost_item_id"
    )
    if period_id is None:
        return _read(sql)
    return _read(sql + " WHERE pc.period_id = ?", (period_id,))


def table_counts():
    """Возвращает количество строк по таблицам — удобно для проверки загрузки."""
    names = ("category", "product", "cost_item", "period",
             "price", "sales", "product_cost", "import_log")
    counts = {}
    for name in names:
        frame = _read("SELECT COUNT(*) AS n FROM %s" % name)
        counts[name] = int(frame["n"].iloc[0])
    return counts


def last_import_id():
    """Идентификатор последней записи журнала загрузок — ключ для кэша страниц."""
    frame = _read("SELECT COALESCE(MAX(id), 0) AS value FROM import_log")
    return int(frame["value"].iloc[0])


def read_import_log(limit=20):
    """Последние записи журнала загрузок."""
    return _read(
        "SELECT loaded_at, filename, rows_ok, rows_error, status "
        "FROM import_log ORDER BY id DESC LIMIT ?", (int(limit),)
    )


def add_category(name):
    """Добавляет категорию, если её ещё нет. Возвращает идентификатор."""
    conn = get_connection()
    try:
        with conn:
            conn.execute("INSERT OR IGNORE INTO category(name) VALUES (?)", (name.strip(),))
        row = conn.execute("SELECT id FROM category WHERE name = ?", (name.strip(),)).fetchone()
        return int(row["id"])
    finally:
        conn.close()


def add_product(name, sku, unit, category):
    """Добавляет позицию номенклатуры. Проверяет обязательные поля и уникальность артикула."""
    name, sku, unit, category = name.strip(), sku.strip(), unit.strip(), category.strip()
    if not all((name, sku, unit, category)):
        raise ValueError("заполните наименование, артикул, единицу измерения и категорию")
    category_id = add_category(category)
    conn = get_connection()
    try:
        with conn:
            cursor = conn.execute(
                "INSERT INTO product(name, sku, unit, category_id) VALUES (?, ?, ?, ?)",
                (name, sku, unit, category_id))
        return int(cursor.lastrowid)
    except sqlite3.IntegrityError:
        raise ValueError("артикул %s уже используется" % sku)
    finally:
        conn.close()


def product_has_facts(product_id):
    """Проверяет, есть ли по позиции данные о ценах, продажах или затратах."""
    frame = _read(
        "SELECT (SELECT COUNT(*) FROM price WHERE product_id = ?) + "
        "(SELECT COUNT(*) FROM sales WHERE product_id = ?) + "
        "(SELECT COUNT(*) FROM product_cost WHERE product_id = ?) AS total",
        (product_id, product_id, product_id))
    return int(frame["total"].iloc[0]) > 0


def delete_product(product_id, force=False):
    """Удаляет позицию. Позицию с данными удаляет только при явном подтверждении."""
    if product_has_facts(product_id) and not force:
        raise ValueError("по позиции есть данные о продажах или затратах")
    conn = get_connection()
    try:
        with conn:
            for table in ("price", "sales", "product_cost"):
                conn.execute("DELETE FROM %s WHERE product_id = ?" % table, (product_id,))
            conn.execute("DELETE FROM product WHERE id = ?", (product_id,))
    finally:
        conn.close()


def update_product(product_id, name, sku, unit, category):
    """Изменяет позицию номенклатуры (ТЗ 5.1.1 п. 2)."""
    name, sku, unit, category = name.strip(), sku.strip(), unit.strip(), category.strip()
    if not all((name, sku, unit, category)):
        raise ValueError("заполните наименование, артикул, единицу измерения и категорию")
    category_id = add_category(category)
    conn = get_connection()
    try:
        with conn:
            conn.execute(
                "UPDATE product SET name = ?, sku = ?, unit = ?, category_id = ? WHERE id = ?",
                (name, sku, unit, category_id, product_id))
    except sqlite3.IntegrityError:
        raise ValueError("артикул %s уже используется другой позицией" % sku)
    finally:
        conn.close()


def read_categories():
    """Категории с числом позиций в каждой."""
    return _read(
        "SELECT c.id AS category_id, c.name, COUNT(p.id) AS products "
        "FROM category c LEFT JOIN product p ON p.category_id = c.id "
        "GROUP BY c.id, c.name ORDER BY c.name"
    )


def category_has_products(category_id):
    """Проверяет, есть ли в категории позиции номенклатуры."""
    frame = _read("SELECT COUNT(*) AS n FROM product WHERE category_id = ?", (category_id,))
    return int(frame["n"].iloc[0]) > 0


def rename_category(category_id, name):
    """Переименовывает категорию (ТЗ 5.1.1 п. 1)."""
    name = name.strip()
    if not name:
        raise ValueError("укажите название категории")
    conn = get_connection()
    try:
        with conn:
            conn.execute("UPDATE category SET name = ? WHERE id = ?", (name, category_id))
    except sqlite3.IntegrityError:
        raise ValueError("категория «%s» уже существует" % name)
    finally:
        conn.close()


def delete_category(category_id):
    """Удаляет категорию, только если в ней нет позиций (ТЗ 5.1.1 п. 1, п. 5)."""
    if category_has_products(category_id):
        raise ValueError("в категории есть позиции номенклатуры")
    conn = get_connection()
    try:
        with conn:
            conn.execute("DELETE FROM category WHERE id = ?", (category_id,))
    finally:
        conn.close()


def read_cost_items_usage():
    """Статьи затрат с признаком типа и числом использований в данных."""
    return _read(
        "SELECT ci.id AS cost_item_id, ci.name, ci.cost_type, COUNT(pc.id) AS rows_used "
        "FROM cost_item ci LEFT JOIN product_cost pc ON pc.cost_item_id = ci.id "
        "GROUP BY ci.id, ci.name, ci.cost_type ORDER BY ci.id"
    )


def add_cost_item(name, cost_type):
    """Добавляет статью затрат с признаком переменной или постоянной (ТЗ 5.1.1 п. 3)."""
    name = name.strip()
    if not name:
        raise ValueError("укажите название статьи затрат")
    if cost_type not in config.COST_TYPES:
        raise ValueError("тип статьи должен быть variable или fixed")
    conn = get_connection()
    try:
        if conn.execute("SELECT 1 FROM cost_item WHERE name = ?", (name,)).fetchone():
            raise ValueError("статья «%s» уже есть в справочнике" % name)
        with conn:
            cursor = conn.execute("INSERT INTO cost_item(name, cost_type) VALUES (?, ?)",
                                  (name, cost_type))
        return int(cursor.lastrowid)
    finally:
        conn.close()


def update_cost_item(cost_item_id, name, cost_type):
    """Изменяет название и тип статьи затрат (ТЗ 5.1.1 п. 3)."""
    name = name.strip()
    if not name:
        raise ValueError("укажите название статьи затрат")
    if cost_type not in config.COST_TYPES:
        raise ValueError("тип статьи должен быть variable или fixed")
    conn = get_connection()
    try:
        clash = conn.execute("SELECT id FROM cost_item WHERE name = ? AND id <> ?",
                             (name, cost_item_id)).fetchone()
        if clash:
            raise ValueError("статья «%s» уже есть в справочнике" % name)
        with conn:
            conn.execute("UPDATE cost_item SET name = ?, cost_type = ? WHERE id = ?",
                         (name, cost_type, cost_item_id))
    finally:
        conn.close()


def cost_item_has_facts(cost_item_id):
    """Проверяет, используется ли статья затрат в загруженных данных."""
    frame = _read("SELECT COUNT(*) AS n FROM product_cost WHERE cost_item_id = ?",
                  (cost_item_id,))
    return int(frame["n"].iloc[0]) > 0


def delete_cost_item(cost_item_id):
    """Удаляет статью затрат, только если она не используется (ТЗ 5.1.1 п. 5)."""
    if cost_item_has_facts(cost_item_id):
        raise ValueError("по статье уже есть значения затрат")
    conn = get_connection()
    try:
        with conn:
            conn.execute("DELETE FROM cost_item WHERE id = ?", (cost_item_id,))
    finally:
        conn.close()
