# NEXORQ MVP Implementation Plan

**Goal:** заменить служебную заглушку работающим новостным Telegram MVP.
**Architecture:** существующий модульный монолит, PostgreSQL и два процесса.
**Spec:** docs/superpowers/specs/2026-11-04-nexorq-mvp-design.md
**Tech Stack:** Python 3.12+, aiogram 3, SQLAlchemy 2, Alembic, aiohttp, PostgreSQL.

## Global Constraints

- Изменения локально в D:\Project\NEXORQ Bot; без commit/push.
- Не читать секреты в вывод; Telegram ID проверяется для каждого личного действия.
- Новости только из проверенных источников, без полных статей и выдуманных данных.
- Платные сервисы и LLM не подключаются без доступного разрешённого провайдера.
- Сетевой результат отправки unknown не повторяется автоматически.
- Реальные проверки не рассылают сообщения существующим пользователям.

## Review Focus

Чужие callback и данные; XML/URL источников; повторы и параллельные worker;
изменения настроек/удаление во время очереди; часовые пояса/DST/тихие часы.

## Task 1: постоянные данные и пользовательские сервисы

Files: domain/models.py, domain/store.py, migrations/versions/0001_mvp.py.
Session factory async_sessionmaker(engine, expire_on_commit=False).
User PK telegram_id; профиль, subscriptions, keywords, favorites, FSM, revision.
Article PK id, уникальные URL и fingerprint; Source; Delivery; Receipt; Audit.

- [x] Тесты на PostgreSQL: идемпотентный upsert профиля, валидация настроек,
  сохранение/отмена FSM, изоляция избранного, экспорт/удаление и уникальность данных.
- [x] Реализовать модели, первую Alembic revision, Store с явными транзакциями.
- [x] Применить миграцию только к тестовой БД и проверить тесты.

## Task 2: независимый загрузчик официальных RSS

Files: news/feeds.py, tests/unit/test_feeds.py, docs/sources.md.
SourceSpec(key,name,url,category,terms_url,notice); NewsItem(source_key,title,
summary,url,published_at,fetched_at,category,fingerprint).
async fetch_feed(spec, session=None) -> list[NewsItem]; SOURCES tuple.
Без БД, загрузка фиксированных URL, ограничение размера, безопасный XML,
разрешённые схемы и домены, нормализация дат, ссылок, текста и fingerprint.

- [x] Проверить актуальные RSS и условия официальных источников.
- [x] Тесты RSS/Atom, повреждённого XML, unsafe URL, одинаковых новостей,
  ограничений текста/размера и отсутствующей даты.
- [x] Реализовать адаптер и подтвердить реальные ответы без раскрытия секретов.

## Task 3: Telegram пользовательский интерфейс

Files: telegram/handlers.py, telegram/keyboards.py, telegram/render.py,
tests/integration/test_mvp_bot.py. Контракт store описан в docs/mvp-contract.md.
create_mvp_router(store, admin_ids) -> Router. Никакого владения engine.

- [x] Офлайн-тесты обновлений /start, настроек, категорий, поиска, избранного,
  некорректных callback, отмены ввода, экспорта и удаления.
- [x] Реализовать компактное меню и сохранённый FSM, проверку прав и владельца.
- [x] Обновить help: работающие функции и честные ограничения.

## Task 4: сбор, расписания и доставка

Files: news/service.py, delivery/schedule.py, delivery/worker.py,
bootstrap/worker.py; tests/unit/test_schedule.py; tests/integration/test_delivery.py.

- [x] Чистые тесты зон, DST, тишины через полночь и просроченного слота.
- [x] PostgreSQL-тесты дедупа, персональной выдачи, уникальности слота,
  claim двумя worker, unknown, RetryAfter, blocked, отмены после изменения/удаления.
- [x] Реализовать получение источников, безопасную подготовку и отправку очереди.

## Task 5: интеграция, эксплуатация и окончательная проверка

Files: bootstrap/bot.py, bootstrap/cli.py, infrastructure/settings.py,
docs/operations.md, README.md, docs/mvp-progress.md.

- [x] Проверить конфигурацию admin IDs и интервалов; запретить лишние привилегии.
- [x] Реализовать команды ingest-once и резервного копирования/восстановления.
- [x] Остановить только наши старые процессы перед применением локальной миграции.
- [x] Выполнить suite на отдельной PostgreSQL, lint, форматирование, сборку.
- [x] Независимый обзор, исправление важных проблем, свежая повторная проверка.
- [x] Применить локальную миграцию, собрать настоящие материалы, перезапустить
  bot/worker и проверить polling, health и отсутствие конфликтов.
- [x] Зафиксировать выполненные проверки и ограничения без обещания production SLA.
