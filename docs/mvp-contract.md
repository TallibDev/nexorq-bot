# Контракт модулей MVP

Store(session_factory) из nexorq.domain.store, без собственного engine.
Все методы async; возвращаемые ORM-объекты доступны после закрытия сессии.
User.telegram_id == Telegram from_user.id; chat_id берём только из private chat.
Методы изменяют только переданного пользователя; UI никогда не принимает user_id
из callback. Категории TOPICS: dict[str,str] ключ -> русская подпись в store.py.

## Профиль и настройки

- ensure_user(user_id:int, chat_id:int) -> User (не сбрасывает existing настройки).
- get_user(user_id:int) -> User|None.
- update_user(user_id:int, **changes) -> User; разрешённые поля валидируются:
  timezone(str IANA), timezone_confirmed(bool), region('world'|'ua'),
  morning_time/evening_time/quiet_start/quiet_end ('HH:MM'),
  morning_enabled/evening_enabled/urgent_enabled/quiet_enabled(bool), urgent_limit(1..5),
  topics/notify_topics(list ключей TOPICS), keywords(list[str], max10, each2..60).
  Каждое изменение увеличивает revision и отменяет pending задания.
- toggle_topic(user_id:int, topic:str, *, notifications:bool=False) -> User.
- set_state(user_id:int,state:str,data:dict|None=None) -> None (TTL30min).
- get_state(user_id:int) -> tuple[str,dict]|None; clear_state(user_id:int) -> None.

User fields: telegram_id,chat_id,timezone,timezone_confirmed,region,topics,
notify_topics,keywords,morning_enabled,evening_enabled,urgent_enabled,
morning_time,evening_time,quiet_enabled,quiet_start,quiet_end,urgent_limit,revision,
blocked(bool),created_at(datetime). Рассылки по умолчанию выключены.

## Новости и избранное

- list_articles(user_id:int, *, category:str|None=None, query:str|None=None,
  offset:int=0, limit:int=5, favorites:bool=False) -> list[Article].
  Без query/category — персональная лента (topics OR keywords), category — фильтр,
  query — поиск в персональной ленте. Сортировка published_at desc, id desc.
- get_article(article_id:int) -> Article|None.
- toggle_favorite(user_id:int,article_id:int) -> bool (True если сохранено).
- is_favorite(user_id:int,article_id:int) -> bool.
- export_user(user_id:int) -> dict; delete_user(user_id:int) -> bool.

Article fields: id,source_key,source_name,title,summary,url,published_at,fetched_at,
category,urgent_approved(bool). Всё plain text; UI экранирует HTML либо parse_mode=None.

## Администрирование

Проверка admin_ids на каждом входе UI обязательна.
- stats() -> dict со счётчиками users,articles,pending,unknown,sent,paused.
- list_sources() -> list[Source] (key,name,url,category,enabled,last_success,last_error).
- toggle_source(key:str, actor_id:int) -> bool.
- delivery_paused() -> bool; set_delivery_paused(paused:bool,actor_id:int) -> None.
- review_candidates(limit:int=5) -> list[Article] последние не approved.
- approve_urgent(article_id:int,actor_id:int) -> bool (только пометка кандидата;
  worker формирует доставку по настройкам пользователей).

## Telegram

create_mvp_router(store:Store, admin_ids:tuple[int,...]=()) -> Router в
nexorq.telegram.handlers. Router private messages и private callback only.
Нужные кнопки работают сразу. /start,/help,/menu,/settings,/news,/favorites,
/cancel,/myid,/admin,/sources,/review,/pause_delivery,/resume_delivery.
export JSON через BufferedInputFile. delete profile — отдельное подтверждение.
Есть текущий бот @NexorqBot; токен не читать/показывать. Реальные отправки нельзя
использовать в тестах, только OfflineTelegramSession. Реальный polling root
перезапустит после проверки. Админ IDs root добавит через конфигурацию.
