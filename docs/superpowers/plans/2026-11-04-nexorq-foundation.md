# NEXORQ Foundation Implementation Plan

> For agentic workers: use executing-plans to implement this plan task by task.

**Goal:** создать и проверить локальный фундамент NEXORQ без публикации.

**Architecture:** один Python-пакет, отдельные процессы bot/worker, PostgreSQL.
Только служебные команды Telegram; прикладные таблицы и сбор новостей отложены.

**Tech Stack:** Python 3.12+, aiogram 3, SQLAlchemy 2.1, psycopg 3, Alembic,
pydantic-settings, pytest, Ruff, uv; PostgreSQL через необязательный Compose.

**Spec:** docs/architecture.md

## Global Constraints

- Имя проекта и интерфейса — NEXORQ.
- Никаких платных сервисов, внешних LLM, публикации и реальных рассылок.
- Изменения остаются в локальной папке, коммиты и push ожидают подтверждения.
- Использовать имеющийся Python 3.12 вместо обязательной установки нового runtime.
- Не создавать прикладные таблицы или фиктивную новостную функциональность.

## Review Focus

- Ошибки подключения и исключения не должны раскрывать токен или пароль.
- Пустые и неверные настройки должны завершать запуск безопасной ошибкой.
- Проверка БД должна отличать недоступность от успешного реального запроса.
- Процессы должны закрывать сетевые и DB-ресурсы при завершении.
- Локальные файлы секретов и сборочные артефакты не должны попадать в Git.

## Task 1: конфигурация и безопасные логи

Files: pyproject.toml, .env.example, .gitignore; infrastructure/settings.py,
infrastructure/logging.py; tests/unit/test_settings.py, test_logging.py.

Interfaces: Settings loads NEXORQ_*; get_database_url() returns a SQLAlchemy URL.
RedactingJsonFormatter produces JSON with redacted secrets, configure_logging
installs it for application and dependency logs.

- [x] Создать тесты отклонения отсутствующей/неверной БД, чтения .env и приоритета
  окружения, сокрытия настроек и секретов в обычных сообщениях и исключениях.
- [x] Запустить тесты; убедиться, что они падают из-за отсутствующей реализации.
- [x] Реализовать настройки и логирование; повторить тесты и Ruff.

## Task 2: диагностика PostgreSQL и миграции

Files: infrastructure/database.py, infrastructure/health.py, alembic.ini,
migrations/env.py, migrations/script.py.mako, migrations/README.md, compose.yaml;
tests/unit/test_health.py, tests/integration/test_postgres.py.

Interfaces: create_database_engine(Settings) -> AsyncEngine;
check_health(Settings) -> HealthReport; report.to_dict() has no credentials.

- [x] Проверить неуспешный запрос и отсутствие исходного текста исключения.
- [x] Проверить реальный SELECT 1 и недоступный локальный порт; до реализации
  убедиться в ожидаемом падении тестов.
- [x] Реализовать подключение и health, закрытие engine в finally.
- [x] Настроить Alembic без прикладных ревизий и Compose с loopback-портом.
- [x] Проверить health и Alembic на отдельной локальной тестовой БД.

## Task 3: запуск процессов и документация

Files: bootstrap/cli.py, bootstrap/bot.py, bootstrap/worker.py, __main__.py;
tests/unit/test_cli.py, tests/unit/test_bot.py, tests/integration/test_worker.py;
README.md, docs/operations.md.

Interfaces: main(argv=None) -> int; create_dispatcher() -> Dispatcher;
run_bot(Settings) -> None; run_worker(Settings, stop_event=None) -> None.

- [x] Написать тесты CLI-кодов 0/1/2, служебного ответа в личном чате,
  безопасного отсутствия токена и остановки worker.
- [x] Увидеть ожидаемые падения, реализовать только описанный фундамент.
- [x] Запустить всю suite с реальной тестовой PostgreSQL, Ruff, сборку wheel,
  CLI health, Alembic и проверку игнорирования .env.
- [x] Выполнить свежий независимый обзор локальных изменений, устранить важные
  находки и повторить затронутые проверки.
- [x] Записать результаты и представить локальные файлы пользователю.
- [ ] Commit/push: отложены до явного подтверждения владельца.
