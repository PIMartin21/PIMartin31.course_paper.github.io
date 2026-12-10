-- Схема базы данных модуля анализа прибыльности.
-- СУБД: SQLite 3. Соответствует ER-диаграмме и п. 5.2 технического задания.

PRAGMA foreign_keys = ON;

CREATE TABLE category (
    id   INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE product (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    sku         TEXT NOT NULL UNIQUE,
    unit        TEXT NOT NULL,
    category_id INTEGER NOT NULL REFERENCES category(id)
);

CREATE TABLE cost_item (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT NOT NULL,
    cost_type TEXT NOT NULL CHECK (cost_type IN ('variable', 'fixed'))
);

CREATE TABLE period (
    id    INTEGER PRIMARY KEY AUTOINCREMENT,
    year  INTEGER NOT NULL,
    month INTEGER NOT NULL CHECK (month BETWEEN 1 AND 12),
    UNIQUE (year, month)
);

CREATE TABLE price (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES product(id),
    period_id  INTEGER NOT NULL REFERENCES period(id),
    price      REAL NOT NULL CHECK (price > 0),
    UNIQUE (product_id, period_id)
);

CREATE TABLE sales (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL REFERENCES product(id),
    period_id  INTEGER NOT NULL REFERENCES period(id),
    quantity   REAL NOT NULL CHECK (quantity >= 0),
    UNIQUE (product_id, period_id)
);

CREATE TABLE product_cost (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id   INTEGER NOT NULL REFERENCES product(id),
    cost_item_id INTEGER NOT NULL REFERENCES cost_item(id),
    period_id    INTEGER NOT NULL REFERENCES period(id),
    amount       REAL NOT NULL CHECK (amount >= 0),
    UNIQUE (product_id, cost_item_id, period_id)
);

-- Журнал загрузок: одна запись на каждый импорт файла (ПЗ, п. 2.5)
CREATE TABLE import_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    filename   TEXT NOT NULL,
    loaded_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    rows_total INTEGER NOT NULL DEFAULT 0,
    rows_ok    INTEGER NOT NULL DEFAULT 0,
    rows_error INTEGER NOT NULL DEFAULT 0,
    status     TEXT NOT NULL DEFAULT 'ok'
);

CREATE INDEX idx_product_category ON product(category_id);
CREATE INDEX idx_price_product_period ON price(product_id, period_id);
CREATE INDEX idx_sales_product_period ON sales(product_id, period_id);
CREATE INDEX idx_cost_product_item_period ON product_cost(product_id, cost_item_id, period_id);
