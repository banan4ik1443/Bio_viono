"""Конфигурация Iris: Био-войны. Секреты задаются переменными окружения."""
import os
DATA_DIR = os.getenv("IRIS_DATA_DIR", "data")
DB_PATH = os.getenv("IRIS_DB_PATH", os.path.join(DATA_DIR, "iris_bot.db"))
