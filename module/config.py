# -*- coding: utf-8 -*-
"""Настройки модуля: пути, границы групп ABC, форматы вывода."""
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
BACKUP_DIR = os.path.join(DATA_DIR, "backup")
EXPORT_DIR = os.path.join(DATA_DIR, "export")
DB_PATH = os.path.join(DATA_DIR, "app.db")
DEMO_CSV = os.path.join(DATA_DIR, "demo.csv")

# Границы групп ABC по накопленной доле результата (доли единицы)
ABC_BORDERS = (0.80, 0.95)

# База распределения постоянных затрат: "margin" - по маржинальному доходу, "revenue" - по выручке
FIXED_ALLOCATION_BASE = "margin"

# Форматы вывода чисел
MONEY_FORMAT = "#,##0.00"
PERCENT_FORMAT = "0.0"

# Справочник типов статей затрат
COST_TYPES = ("variable", "fixed")

# Обязательные столбцы файла импорта (ТЗ 5.2)
REQUIRED_COLUMNS = ("sku", "name", "period", "price", "quantity", "cost_item", "amount")


def ensure_dirs():
    """Создаёт каталоги данных, резервных копий и выгрузок. Повторный вызов безопасен."""
    for path in (DATA_DIR, BACKUP_DIR, EXPORT_DIR):
        os.makedirs(path, exist_ok=True)
