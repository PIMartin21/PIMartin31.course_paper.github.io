# -*- coding: utf-8 -*-
"""Импорт данных из CSV и Excel с проверками (таблица 7 ПЗ, п. 5.1.2 ТЗ).

Порядок работы: read_file -> validate -> load. Проверки выполняются до записи,
запись идёт одной транзакцией, перед записью создаётся резервная копия базы,
результат фиксируется в журнале import_log.

Шесть проверок:
1) структура файла - наличие обязательных столбцов (config.REQUIRED_COLUMNS);
2) типы значений - числа читаются как числа, период разбирается на год и месяц;
3) содержательные ограничения - цена больше нуля, количество и сумма не отрицательны;
4) ссылочная целостность - артикул и статья затрат есть в справочниках;
5) дублирование - пара «позиция - период» и тройка «позиция - статья - период»;
6) период - год в допустимом диапазоне, месяц от 1 до 12.
"""
import os
import re
import shutil
from datetime import datetime

import pandas as pd

import config
import database

PERIOD_RE = re.compile(r"^(\d{4})-(\d{1,2})$")
YEAR_RANGE = (2000, 2100)


def _to_float(value):
    """Преобразует строку с числом в float; принимает пробелы и запятую как разделитель."""
    text = str(value).strip().replace("\u00a0", "").replace(" ", "").replace(",", ".")
    if text in ("", "nan", "None"):
        raise ValueError("пустое значение")
    return float(text)


def read_file(path):
    """Читает CSV (разделитель «точка с запятой») или Excel в DataFrame."""
    extension = os.path.splitext(str(path))[1].lower()
    if extension in (".csv", ".txt"):
        frame = pd.read_csv(path, sep=";", encoding="utf-8", dtype=str,
                            keep_default_na=False)
    elif extension in (".xlsx", ".xlsm", ".xls"):
        frame = pd.read_excel(path, dtype=str, keep_default_na=False)
    else:
        raise ValueError("неподдерживаемый формат файла: %s" % extension)

    frame.columns = [str(column).strip().lower() for column in frame.columns]
    for column in frame.columns:
        if frame[column].dtype == object:
            frame[column] = frame[column].astype(str).str.strip()
    return frame


def validate(frame, conn=None):
    """Выполняет шесть проверок. Возвращает (корректные строки, список ошибок).

    Ошибка - словарь с номером строки файла (1 - заголовок), столбцом и причиной.
    """
    errors = []
    missing = [column for column in config.REQUIRED_COLUMNS if column not in frame.columns]
    if missing:
        errors.append(dict(row=0, column=", ".join(missing),
                           reason="в файле нет обязательных столбцов"))
        return pd.DataFrame(), errors

    products = database.read_products()
    cost_items = database.read_cost_items()
    if products.empty:
        errors.append(dict(row=0, column="product",
                           reason="справочник продукции пуст: сначала заполните справочники"))
        return pd.DataFrame(), errors
    if cost_items.empty:
        errors.append(dict(row=0, column="cost_item",
                           reason="справочник статей затрат пуст"))
        return pd.DataFrame(), errors

    known_skus = set(products["sku"])
    known_items = set(cost_items["name"])

    good_rows = []
    seen_product_period = {}
    seen_cost = set()

    for position, row in frame.iterrows():
        row_no = int(position) + 2
        row_errors = []

        sku = str(row.get("sku", "")).strip()
        name = str(row.get("name", "")).strip()
        cost_item = str(row.get("cost_item", "")).strip()
        period = str(row.get("period", "")).strip()

        if not sku:
            row_errors.append(("sku", "не указан артикул"))
        if not name:
            row_errors.append(("name", "не указано наименование"))
        if not cost_item:
            row_errors.append(("cost_item", "не указана статья затрат"))

        # 2) типы значений
        numbers = {}
        for column in ("price", "quantity", "amount"):
            try:
                numbers[column] = _to_float(row.get(column, ""))
            except (TypeError, ValueError):
                row_errors.append((column, "значение не является числом: %r"
                                   % str(row.get(column, ""))[:20]))

        # 6) период
        match = PERIOD_RE.match(period)
        if not match:
            row_errors.append(("period", "период должен быть в формате ГГГГ-ММ"))
        else:
            year, month = int(match.group(1)), int(match.group(2))
            if not (YEAR_RANGE[0] <= year <= YEAR_RANGE[1]):
                row_errors.append(("period", "год вне диапазона %d-%d" % YEAR_RANGE))
            elif not 1 <= month <= 12:
                row_errors.append(("period", "месяц должен быть от 1 до 12"))

        # 3) содержательные ограничения
        if "price" in numbers and numbers["price"] <= 0:
            row_errors.append(("price", "цена должна быть больше нуля"))
        if "quantity" in numbers and numbers["quantity"] < 0:
            row_errors.append(("quantity", "количество не может быть отрицательным"))
        if "amount" in numbers and numbers["amount"] < 0:
            row_errors.append(("amount", "сумма затрат не может быть отрицательной"))

        # 4) ссылочная целостность
        if sku and sku not in known_skus:
            row_errors.append(("sku", "артикула нет в справочнике продукции"))
        if cost_item and cost_item not in known_items:
            row_errors.append(("cost_item", "статьи затрат нет в справочнике"))

        # 5) дублирование внутри файла: повтор тройки «позиция - статья - период»
        # и противоречивые цена или количество для одной пары «позиция - период»
        if sku and period and cost_item:
            key = (sku, cost_item, period)
            if key in seen_cost:
                row_errors.append(("cost_item", "повтор статьи «%s» для позиции %s "
                                   "за период %s" % (cost_item, sku, period)))
            seen_cost.add(key)
        if sku and period and numbers.get("price") is not None \
                and numbers.get("quantity") is not None:
            key = (sku, period)
            previous = seen_product_period.get(key)
            if previous is None:
                seen_product_period[key] = (numbers["price"], numbers["quantity"], row_no)
            elif (abs(previous[0] - numbers["price"]) > 1e-9
                  or abs(previous[1] - numbers["quantity"]) > 1e-9):
                row_errors.append(("price", "цена или количество различаются для позиции "
                                   "%s за период %s (строка %d)"
                                   % (sku, period, previous[2])))

        if row_errors:
            for column, reason in row_errors:
                errors.append(dict(row=row_no, column=column, reason=reason))
            continue

        year, month = int(match.group(1)), int(match.group(2))
        good_rows.append(dict(sku=sku, name=name, period=period, year=year,
                              month=month, price=numbers["price"],
                              quantity=numbers["quantity"], cost_item=cost_item,
                              amount=round(numbers["amount"], 2)))

    return pd.DataFrame(good_rows), errors


def _make_backup():
    """Создаёт резервную копию базы с датой в имени перед загрузкой."""
    config.ensure_dirs()
    if not os.path.exists(config.DB_PATH):
        return None
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = os.path.join(config.BACKUP_DIR, "app_%s.db" % stamp)
    shutil.copy2(config.DB_PATH, target)
    return target


def _period_id(conn, year, month):
    row = conn.execute("SELECT id FROM period WHERE year = ? AND month = ?",
                       (year, month)).fetchone()
    return int(row["id"]) if row else None


def _ensure_period(conn, year, month):
    period_id = _period_id(conn, year, month)
    if period_id is not None:
        return period_id
    cursor = conn.execute("INSERT INTO period(year, month) VALUES (?, ?)", (year, month))
    return int(cursor.lastrowid)


def _period_has_facts(conn, period_id):
    row = conn.execute("SELECT COUNT(*) AS n FROM sales WHERE period_id = ?",
                       (period_id,)).fetchone()
    return int(row["n"]) > 0


def load(good, filename="", replace=False):
    """Загружает проверенные строки в базу в одной транзакции.

    Возвращает словарь: status (ok, blocked, empty), число строк, список периодов,
    путь к резервной копии и список уже загруженных периодов при блокировке.
    """
    summary = dict(status="empty", rows_total=0, rows_ok=0, rows_error=0,
                   periods=[], blocked_periods=[], backup=None, warnings=[])
    if good is None or good.empty:
        return summary

    periods = sorted({"%04d-%02d" % (int(year), int(month))
                      for year, month in zip(good["year"], good["month"])})
    summary.update(rows_total=len(good), periods=periods)

    conn = database.get_connection()
    try:
        blocked = []
        for year, month in good[["year", "month"]].drop_duplicates().itertuples(index=False):
            period_id = _period_id(conn, int(year), int(month))
            if period_id is not None and _period_has_facts(conn, period_id):
                blocked.append("%04d-%02d" % (int(year), int(month)))
        if blocked and not replace:
            summary.update(status="blocked", blocked_periods=sorted(blocked))
            return summary

        summary["backup"] = _make_backup()

        product_id = {row["sku"]: int(row["id"]) for row in conn.execute("SELECT id, sku FROM product")}
        cost_id = {row["name"]: int(row["id"]) for row in conn.execute("SELECT id, name FROM cost_item")}

        with conn:
            for period in blocked:
                period_id = _period_id(conn, int(period[:4]), int(period[5:]))
                conn.execute("DELETE FROM price WHERE period_id = ?", (period_id,))
                conn.execute("DELETE FROM sales WHERE period_id = ?", (period_id,))
                conn.execute("DELETE FROM product_cost WHERE period_id = ?", (period_id,))

            for item in good.itertuples(index=False):
                period_id = _ensure_period(conn, int(item.year), int(item.month))
                pid = product_id[item.sku]
                cid = cost_id[item.cost_item]
                conn.execute(
                    "INSERT INTO price(product_id, period_id, price) VALUES (?, ?, ?) "
                    "ON CONFLICT(product_id, period_id) DO UPDATE SET price = excluded.price",
                    (pid, period_id, float(item.price)))
                conn.execute(
                    "INSERT INTO sales(product_id, period_id, quantity) VALUES (?, ?, ?) "
                    "ON CONFLICT(product_id, period_id) DO UPDATE SET quantity = excluded.quantity",
                    (pid, period_id, float(item.quantity)))
                conn.execute(
                    "INSERT INTO product_cost(product_id, cost_item_id, period_id, amount) "
                    "VALUES (?, ?, ?, ?) ON CONFLICT(product_id, cost_item_id, period_id) "
                    "DO UPDATE SET amount = excluded.amount",
                    (pid, cid, period_id, float(item.amount)))

            conn.execute(
                "INSERT INTO import_log(filename, rows_total, rows_ok, rows_error, status) "
                "VALUES (?, ?, ?, ?, ?)",
                (filename or "файл", summary["rows_total"], summary["rows_total"], 0,
                 "ok" if not blocked else "replace"))

        summary.update(status="ok", rows_ok=summary["rows_total"])
        return summary
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def import_file(path, replace=False):
    """Полный цикл импорта файла. Возвращает (сводка, список ошибок)."""
    frame = read_file(path)
    good, errors = validate(frame)
    summary = load(good, filename=os.path.basename(str(path)), replace=replace)
    summary["rows_error"] = len(errors)
    summary["warnings"] = cost_warnings(good)
    return summary, errors


def cost_warnings(good):
    """Предупреждения, если по позиции за период нет переменных или постоянных статей.

    Отсутствие строки затрат не заменяется нулём при расчёте, поэтому о таком
    неполном покрытии нужно сообщить пользователю ещё при загрузке.
    """
    if good is None or good.empty:
        return []
    items = database.read_cost_items()
    type_of = dict(zip(items["name"], items["cost_type"]))
    warnings = []
    for (sku, period), part in good.groupby(["sku", "period"], sort=False):
        types = {type_of.get(name) for name in part["cost_item"]}
        missing = [label for kind, label in (("variable", "переменных"),
                                             ("fixed", "постоянных"))
                   if kind not in types]
        if missing:
            warnings.append("позиция %s за %s: нет %s статей затрат"
                            % (sku, period, " и ".join(missing)))
    return warnings


def describe(summary, errors):
    """Формирует короткий отчёт о загрузке для интерфейса и протокола."""
    lines = []
    if summary["status"] == "empty":
        lines.append("Загружать нечего: корректных строк нет.")
    elif summary["status"] == "blocked":
        lines.append("Загрузка отклонена: периоды %s уже загружены. "
                     "Повторная загрузка выполняется с подтверждением."
                     % ", ".join(summary["blocked_periods"]))
    else:
        lines.append("Загружено строк: %d, периодов: %d."
                     % (summary["rows_ok"], len(summary["periods"])))
    if summary.get("backup"):
        lines.append("Резервная копия: %s" % os.path.basename(summary["backup"]))
    if errors:
        lines.append("Ошибок в файле: %d." % len(errors))
        for error in errors[:10]:
            lines.append("  строка %s, столбец %s: %s"
                         % (error["row"], error["column"], error["reason"]))
        if len(errors) > 10:
            lines.append("  ... ещё %d" % (len(errors) - 10))
    if summary.get("warnings"):
        lines.append("Предупреждения:")
        for warning in summary["warnings"][:10]:
            lines.append("  " + warning)
        if len(summary["warnings"]) > 10:
            lines.append("  ... ещё %d" % (len(summary["warnings"]) - 10))
    return "\n".join(lines)


if __name__ == "__main__":
    import sys

    database.init_db()
    path = sys.argv[1] if len(sys.argv) > 1 else config.DEMO_CSV
    result, problems = import_file(path)
    print(describe(result, problems))
