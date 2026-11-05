LANGUAGES = {"ru": "Русский", "uk": "Українська", "en": "English"}


def normalize_language(value: str | None) -> str:
    code = (value or "").strip().lower().replace("_", "-").split("-", 1)[0]
    return code if code in LANGUAGES else "ru"


def tr(language: str, russian: str, **values: object) -> str:
    """Translate bot copy and interpolate any supplied values."""
    language = normalize_language(language)
    translations = _TRANSLATIONS.get(russian)
    template = russian
    if translations is not None and language != "ru":
        template = translations[0 if language == "uk" else 1]
    if not values:
        return template
    try:
        return template.format(**values)
    except (IndexError, KeyError, ValueError):
        return template


# Russian copy maps to the corresponding Ukrainian and English text.
_TRANSLATIONS: dict[str, tuple[str, str]] = {
    # Menu and navigation
    "Главное меню": ("Головне меню", "Main menu"),
    "Новости": ("Новини", "News"),
    "Интересы": ("Інтереси", "Interests"),
    "Уведомления": ("Сповіщення", "Notifications"),
    "Избранное": ("Обране", "Favorites"),
    "Настройки": ("Налаштування", "Settings"),
    "Помощь": ("Допомога", "Help"),
    "Выберите раздел": ("Виберіть розділ", "Choose a section"),
    "Назад": ("Назад", "Back"),
    "Далее": ("Далі", "Next"),
    "‹ Назад": ("‹ Назад", "‹ Back"),
    "Далее ›": ("Далі ›", "Next ›"),
    "Продолжить": ("Продовжити", "Continue"),
    "Продолжить настройку": ("Продовжити налаштування", "Continue setup"),
    "Готово": ("Готово", "Done"),
    "Готово — открыть новости": ("Готово — відкрити новини", "Done — open news"),
    "К настройкам": ("До налаштувань", "Back to settings"),
    "К уведомлениям": ("До сповіщень", "Back to notifications"),
    "Отмена": ("Скасувати", "Cancel"),
    "Кнопка устарела. Откройте нужный раздел заново.": (
        "Кнопка застаріла. Відкрийте потрібний розділ ще раз.",
        "This button has expired. Open the section again.",
    ),
    "Выберите раздел в меню. Для поиска откройте «Новости».": (
        "Виберіть розділ у меню. Для пошуку відкрийте «Новини».",
        "Choose a section from the menu. To search, open News.",
    ),
    # Onboarding and preferences
    "NEXORQ — новости по вашим интересам.": (
        "NEXORQ — новини за вашими інтересами.",
        "NEXORQ — news matched to your interests.",
    ),
    "Настройка NEXORQ": ("Налаштування NEXORQ", "Set up NEXORQ"),
    "Обложка NEXORQ": ("Обкладинка NEXORQ", "NEXORQ cover"),
    "Завершить настройку": ("Завершити налаштування", "Finish setup"),
    "Настройка завершена": ("Налаштування завершено", "Setup complete"),
    "Ваши настройки": ("Ваші налаштування", "Your settings"),
    "Язык": ("Мова", "Language"),
    "Выберите язык": ("Виберіть мову", "Choose a language"),
    "Язык: {name}": ("Мова: {name}", "Language: {name}"),
    "Континент": ("Континент", "Continent"),
    "Выберите континент": ("Виберіть континент", "Choose a continent"),
    "Континент: {continent}": ("Континент: {continent}", "Continent: {continent}"),
    "Страна": ("Країна", "Country"),
    "Выберите страну": ("Виберіть країну", "Choose a country"),
    "Страна: {country}": ("Країна: {country}", "Country: {country}"),
    "Регион": ("Регіон", "Region"),
    "Регион: {region}": ("Регіон: {region}", "Region: {region}"),
    "Весь мир": ("Увесь світ", "Worldwide"),
    "Украина в приоритете": ("Україна в пріоритеті", "Prioritize Ukraine"),
    (
        "Регион\n\n«Украина в приоритете» поднимает материалы об Украине в ленте. "
        "Язык и доступность публикаций зависят от источников."
    ): (
        "Регіон\n\n«Україна в пріоритеті» піднімає матеріали про Україну в стрічці. "
        "Мова й доступність публікацій залежать від джерел.",
        "Region\n\nPrioritize Ukraine places stories about Ukraine higher in your feed. "
        "The language and availability of articles depend on the sources.",
    ),
    "Часовой пояс": ("Часовий пояс", "Time zone"),
    "Выберите часовой пояс": ("Виберіть часовий пояс", "Choose a time zone"),
    "Часовой пояс: {timezone}": ("Часовий пояс: {timezone}", "Time zone: {timezone}"),
    " · нужно подтвердить": (" · потрібне підтвердження", " · needs confirmation"),
    " · подтверждён": (" · підтверджено", " · confirmed"),
    "Подтвердить {timezone}": ("Підтвердити {timezone}", "Confirm {timezone}"),
    "Другой часовой пояс": ("Інший часовий пояс", "Other time zone"),
    (
        "Подтвердите его, чтобы время сводок было верным. Затем выберем интересы. "
        "Рассылки можно включить позже."
    ): (
        "Підтвердьте часовий пояс, щоб отримувати зведення вчасно. "
        "Потім виберіть інтереси. Сповіщення можна ввімкнути пізніше.",
        "Confirm your time zone so digests arrive at the right time. "
        "Next, choose your interests. You can turn on notifications later.",
    ),
    "Расписание и уведомления": ("Розклад і сповіщення", "Schedule and notifications"),
    "не выбраны": ("не вибрано", "none selected"),
    "не выбран": ("не вибрано", "not selected"),
    "нет": ("немає", "none"),
    "вкл.": ("увімк.", "on"),
    "выкл.": ("вимк.", "off"),
    # Topics and the feed
    "Мир": ("Світ", "World"),
    "Моя страна": ("Моя країна", "My country"),
    "Украина": ("Україна", "Ukraine"),
    "Экономика": ("Економіка", "Economy"),
    "Бизнес": ("Бізнес", "Business"),
    "Технологии": ("Технології", "Technology"),
    "ИИ": ("ШІ", "AI"),
    "Наука": ("Наука", "Science"),
    "Криптовалюты": ("Криптовалюти", "Cryptocurrencies"),
    "Ваши интересы": ("Ваші інтереси", "Your interests"),
    "Темы ленты: {topics}": ("Теми стрічки: {topics}", "Feed topics: {topics}"),
    "Выбрано: {topics}": ("Вибрано: {topics}", "Selected: {topics}"),
    "Ключевые слова": ("Ключові слова", "Keywords"),
    "Ключевые слова: {keywords}": ("Ключові слова: {keywords}", "Keywords: {keywords}"),
    "Очистить ключевые слова": ("Очистити ключові слова", "Clear keywords"),
    (
        "Выберите темы персональной ленты. Ключевые слова добавляют подходящие "
        "публикации из других тем. Отсутствие материалов в теме не создаёт рассылку."
    ): (
        "Виберіть теми персональної стрічки. Ключові слова додають відповідні публікації "
        "з інших тем. Якщо в темі немає матеріалів, сповіщення не надсилаються.",
        "Choose topics for your personal feed. Keywords bring in matching articles from "
        "other topics. Notifications only go out when a topic has articles.",
    ),
    "Персональная лента": ("Персональна стрічка", "Personal feed"),
    "Моя лента": ("Моя стрічка", "My feed"),
    "Новость {number}": ("Новина {number}", "Story {number}"),
    "Категории": ("Категорії", "Categories"),
    "Поиск": ("Пошук", "Search"),
    "Новости · {category}": ("Новини · {category}", "News · {category}"),
    "Выберите страну, чтобы открыть её новости.": (
        "Виберіть країну, щоб відкрити її новини.",
        "Choose a country to see its news.",
    ),
    "Для этой страны пока нет подключённых источников.": (
        "Для цієї країни поки немає підключених джерел.",
        "There are no news sources connected for this country yet.",
    ),
    "Поиск в вашей ленте: {query}": ("Пошук у вашій стрічці: {query}", "Search your feed: {query}"),
    "Страница {page} · показано {count}": (
        "Сторінка {page} · показано {count}",
        "Page {page} · showing {count}",
    ),
    "Выберите категорию. Здесь можно смотреть темы вне вашей персональной ленты.": (
        "Виберіть категорію, щоб переглянути теми поза вашою персональною стрічкою.",
        "Choose a category to browse topics outside your personal feed.",
    ),
    "Пока пусто. Откройте новости и нажмите «Сохранить» под материалом.": (
        "Тут поки порожньо. Відкрийте новини й натисніть «Зберегти» під матеріалом.",
        "No favorites yet. Open News and tap Save under an article.",
    ),
    "Совпадений нет. Попробуйте другой запрос или измените интересы.": (
        "Збігів немає. Спробуйте інший запит або змініть інтереси.",
        "No matches. Try a different search or update your interests.",
    ),
    "На этой странице материалов больше нет. Вернитесь на предыдущую.": (
        "На цій сторінці більше немає матеріалів. Поверніться на попередню.",
        "There are no more articles on this page. Go back to the previous page.",
    ),
    (
        "Подходящих новостей пока нет. Попробуйте другую категорию или измените "
        "интересы. Лента появится после получения материалов из источников."
    ): (
        "Відповідних новин поки немає. Спробуйте іншу категорію або змініть інтереси. "
        "Стрічка оновиться, щойно з’являться матеріали з джерел.",
        "No matching news yet. Try another category or update your interests. "
        "Articles will appear in the feed as they come in from sources.",
    ),
    "Сохранить": ("Зберегти", "Save"),
    "Убрать из избранного": ("Вилучити з обраного", "Remove from favorites"),
    "Сохранено в избранном": ("Збережено в обраному", "Saved to favorites"),
    "Убрано из избранного": ("Вилучено з обраного", "Removed from favorites"),
    "Кратко": ("Коротко", "Brief"),
    "Подробнее": ("Докладніше", "Details"),
    "Подробнее ↗": ("Докладніше ↗", "Read more ↗"),
    "Оригинал ↗": ("Оригінал ↗", "Original ↗"),
    "Полная статья": ("Повна стаття", "Full article"),
    "Полный текст доступен по кнопке «Подробнее ↗».": (
        "Щоб прочитати повний текст, натисніть «Докладніше ↗».",
        "Tap Read more ↗ to read the full article.",
    ),
    "Короткий анонс источника. Полная статья — по кнопке «Оригинал».": (
        "Короткий анонс від джерела. Щоб прочитати повну статтю, натисніть «Оригінал».",
        "A short excerpt from the source. Tap Original to read the full article.",
    ),
    "Материал больше недоступен. Откройте свежую ленту.": (
        "Матеріал більше недоступний. Відкрийте свіжу стрічку.",
        "This article is no longer available. Open the latest feed.",
    ),
    # Digests and urgent alerts
    "Утренняя сводка": ("Ранкове зведення", "Morning digest"),
    "Вечерняя сводка": ("Вечірнє зведення", "Evening digest"),
    "Важное событие": ("Важлива подія", "Urgent news"),
    "Утро {time}: {state}": ("Ранок {time}: {state}", "Morning {time}: {state}"),
    "Вечер {time}: {state}": ("Вечір {time}: {state}", "Evening {time}: {state}"),
    "Время утра": ("Час ранкового зведення", "Morning time"),
    "Время вечера": ("Час вечірнього зведення", "Evening time"),
    "Включить утро": ("Увімкнути ранкове", "Enable morning digest"),
    "Выключить утро": ("Вимкнути ранкове", "Disable morning digest"),
    "Включить вечер": ("Увімкнути вечірнє", "Enable evening digest"),
    "Выключить вечер": ("Вимкнути вечірнє", "Disable evening digest"),
    "Включить срочные": ("Увімкнути термінові", "Enable urgent alerts"),
    "Выключить срочные": ("Вимкнути термінові", "Disable urgent alerts"),
    "Срочные: {state}": ("Термінові: {state}", "Urgent alerts: {state}"),
    "Срочные: {state}, до {limit} в местные сутки": (
        "Термінові: {state}, до {limit} на добу за місцевим часом",
        "Urgent alerts: {state}, up to {limit} per local day",
    ),
    "Лимит срочных": ("Ліміт термінових", "Urgent alert limit"),
    "Срочных в местные сутки: до {limit}. Выберите новый лимит.": (
        "До {limit} термінових сповіщень на добу за місцевим часом. Виберіть новий ліміт.",
        "Up to {limit} urgent alerts per local day. Choose a new limit.",
    ),
    "Темы уведомлений": ("Теми сповіщень", "Notification topics"),
    "Темы: {topics}": ("Теми: {topics}", "Topics: {topics}"),
    "Выберите темы сводок и срочных. Темы ручной ленты сохраняются отдельно.": (
        "Виберіть теми зведень і термінових сповіщень. Теми стрічки зберігаються окремо.",
        "Choose topics for digests and urgent alerts. Your feed topics are saved separately.",
    ),
    (
        "Срочные проверяет администратор. Тихие часы действуют для всех рассылок. "
        "Изменение времени само по себе не включает рассылку."
    ): (
        "Термінові сповіщення перевіряє адміністратор. Тихі години діють для всіх сповіщень. "
        "Якщо зведення вимкнено, увімкніть його окремо.",
        "An administrator reviews urgent alerts. Quiet hours apply to all notifications. "
        "If the digest is off, turn it on separately.",
    ),
    "Тихие часы": ("Тихі години", "Quiet hours"),
    "Тихие часы: {state}": ("Тихі години: {state}", "Quiet hours: {state}"),
    "Тихие часы: {state}, {start}–{end}": (
        "Тихі години: {state}, {start}–{end}",
        "Quiet hours: {state}, {start}–{end}",
    ),
    "Включить тихие часы": ("Увімкнути тихі години", "Enable quiet hours"),
    "Выключить тихие часы": ("Вимкнути тихі години", "Disable quiet hours"),
    "Начало": ("Початок", "Start"),
    "Конец": ("Кінець", "End"),
    (
        "В это время сводки и срочные не отправляются. Одинаковое начало и конец "
        "означают тишину на все сутки."
    ): (
        "У цей час зведення й термінові сповіщення призупинено. Однаковий час початку й кінця "
        "означає тишу на всю добу.",
        "Digests and urgent alerts pause during these hours. Setting the same start and end time "
        "pauses notifications all day.",
    ),
    # Input prompts and validation
    (
        "Отправьте часовой пояс IANA, например Europe/Kyiv, Europe/Warsaw "
        "или UTC. Это подтвердит выбранный пояс."
    ): (
        "Надішліть часовий пояс IANA, наприклад Europe/Kyiv, Europe/Warsaw або UTC. "
        "Це підтвердить вибраний пояс.",
        "Enter an IANA time zone such as Europe/Kyiv, Europe/Warsaw, or UTC to confirm it.",
    ),
    "Во сколько присылать утреннюю сводку? Формат ЧЧ:ММ, например 08:00.": (
        "О котрій надсилати ранкове зведення? Введіть час у форматі ГГ:ХХ, наприклад 08:00.",
        "When should the morning digest arrive? Enter the time as HH:MM, for example 08:00.",
    ),
    "Во сколько присылать вечернюю сводку? Формат ЧЧ:ММ, например 20:00.": (
        "О котрій надсилати вечірнє зведення? Введіть час у форматі ГГ:ХХ, наприклад 20:00.",
        "When should the evening digest arrive? Enter the time as HH:MM, for example 20:00.",
    ),
    "Начало тихих часов: ЧЧ:ММ, например 23:00.": (
        "Введіть час початку тихих годин у форматі ГГ:ХХ, наприклад 23:00.",
        "Enter the quiet hours start time as HH:MM, for example 23:00.",
    ),
    "Конец тихих часов: ЧЧ:ММ, например 07:00.": (
        "Введіть час завершення тихих годин у форматі ГГ:ХХ, наприклад 07:00.",
        "Enter the quiet hours end time as HH:MM, for example 07:00.",
    ),
    (
        "Отправьте до 10 ключевых слов или фраз через запятую. "
        "Каждое — от 2 до 60 символов. Новый список заменит прежний."
    ): (
        "Надішліть до 10 ключових слів або фраз через кому. Довжина кожного слова чи фрази — "
        "від 2 до 60 символів. Новий список замінить попередній.",
        "Send up to 10 comma-separated keywords or phrases, each 2 to 60 characters long. "
        "The new list will replace the previous one.",
    ),
    "Что найти в вашей ленте? Отправьте запрос от 2 до 100 символов.": (
        "Що знайти у вашій стрічці? Надішліть запит від 2 до 100 символів.",
        "What would you like to find in your feed? Enter 2 to 100 characters.",
    ),
    "Отменить: /cancel.": ("Щоб скасувати, надішліть /cancel.", "Send /cancel to cancel."),
    "Попробуйте ещё раз или /cancel.": (
        "Спробуйте ще раз або надішліть /cancel.",
        "Try again or send /cancel.",
    ),
    "Ввод отменён. Выберите раздел.": (
        "Введення скасовано. Виберіть розділ.",
        "Canceled. Choose a section.",
    ),
    "Ввод устарел. Выберите действие заново.": (
        "Час на введення вичерпано. Виберіть дію ще раз.",
        "This prompt has expired. Choose the action again.",
    ),
    "Отправьте слова через запятую или нажмите «Очистить».": (
        "Надішліть слова через кому або натисніть «Очистити ключові слова».",
        "Send comma-separated keywords or tap Clear keywords.",
    ),
    "Поисковый запрос: от 2 до 100 символов.": (
        "Введіть від 2 до 100 символів для пошуку.",
        "Enter 2 to 100 characters to search.",
    ),
    "Поисковый запрос: от 2 до 100 символов": (
        "Введіть від 2 до 100 символів для пошуку",
        "Enter 2 to 100 characters to search",
    ),
    "Неизвестная настройка": ("Невідоме налаштування", "Unknown setting"),
    "Время: ЧЧ:ММ, например 08:00": (
        "Введіть час у форматі ГГ:ХХ, наприклад 08:00",
        "Enter the time as HH:MM, for example 08:00",
    ),
    "Ожидалось включение или отключение": (
        "Виберіть, чи ввімкнути або вимкнути налаштування",
        "Choose whether to turn the setting on or off",
    ),
    "Укажите часовой пояс IANA, например Europe/Kyiv": (
        "Укажіть часовий пояс IANA, наприклад Europe/Kyiv",
        "Enter an IANA time zone such as Europe/Kyiv",
    ),
    "Регион: world или ua": ("Виберіть регіон world або ua", "Choose region world or ua"),
    "Выберите страну на указанном континенте": (
        "Виберіть країну на вказаному континенті",
        "Choose a country on the selected continent",
    ),
    "Выберите категории из списка": (
        "Виберіть категорії зі списку",
        "Choose categories from the list",
    ),
    "До 10 ключевых слов, каждое от 2 до 60 символов": (
        "До 10 ключових слів, кожне від 2 до 60 символів",
        "Up to 10 keywords, each 2 to 60 characters long",
    ),
    "Лимит срочных: от 1 до 5 в сутки": (
        "Ліміт термінових сповіщень — від 1 до 5 на добу",
        "Set a limit of 1 to 5 urgent alerts per day",
    ),
    "Сначала подтвердите часовой пояс в настройках": (
        "Спочатку підтвердьте часовий пояс у налаштуваннях",
        "Confirm your time zone in Settings first",
    ),
    "Неизвестная категория": ("Невідома категорія", "Unknown category"),
    "Карточка устарела. Откройте свежую ленту": (
        "Картка застаріла. Відкрийте свіжу стрічку",
        "This card has expired. Open the latest feed",
    ),
    "Слишком много нажатий. Подождите несколько секунд.": (
        "Забагато натискань. Зачекайте кілька секунд.",
        "Too many taps. Wait a few seconds.",
    ),
    # Help, profile and permissions
    (
        "NEXORQ — новости по вашим интересам.\n\n"
        "Новости: персональная лента, категории и поиск по вашей ленте. "
        "Кнопки «Назад» и «Далее» меняют текущую карточку. «Подробнее» раскрывает статью "
        "или открывает оригинал у источника. «Сохранить» добавляет новость в избранное.\n\n"
        "Интересы: темы ленты, регион и до 10 ключевых слов. "
        "Темы уведомлений выбираются отдельно.\n\n"
        "Уведомления: утренняя и вечерняя сводки, срочные после проверки "
        "администратором. По умолчанию рассылки выключены. Время — в вашем "
        "подтверждённом часовом поясе; тихие часы действуют и для срочных.\n\n"
        "Тексты новостей остаются на языке источника. "
        "В некоторых темах новостей пока может не быть.\n\n"
        "/menu — меню · /news — новости · /favorites — избранное\n"
        "/settings — настройки, экспорт и удаление\n"
        "/cancel — отменить ввод · /myid — ваш Telegram ID\n"
        "Незаконченный ввод хранится 30 минут."
    ): (
        "NEXORQ — новини за вашими інтересами.\n\n"
        "У розділі «Новини» є персональна стрічка, категорії й пошук у вашій стрічці. "
        "Кнопки «Назад» і «Далі» змінюють поточну картку. «Докладніше» розгортає статтю "
        "або відкриває оригінал у джерелі. «Зберегти» додає новину до обраного.\n\n"
        "У розділі «Інтереси» можна вибрати теми стрічки, регіон і до 10 ключових слів. "
        "Теми сповіщень вибираються окремо.\n\n"
        "У розділі «Сповіщення» можна налаштувати ранкові й вечірні зведення, а також "
        "термінові сповіщення, які перевіряє адміністратор. Сповіщення початково вимкнено. "
        "Час відповідає підтвердженому часовому поясу. Тихі години діють і для термінових.\n\n"
        "Тексти новин залишаються мовою джерела. "
        "У деяких темах новин поки може не бути.\n\n"
        "/menu — меню · /news — новини · /favorites — обране\n"
        "/settings — налаштування, експорт і видалення\n"
        "/cancel — скасувати введення · /myid — ваш Telegram ID\n"
        "Незавершене введення зберігається 30 хвилин.",
        "NEXORQ — news matched to your interests.\n\n"
        "Open News to browse your personal feed, choose a category, or search your feed. "
        "Back and Next update the current card. Read more expands the article or opens "
        "the publisher’s original. Save adds the story to your favorites.\n\n"
        "In Interests, choose your feed topics, region, and up to 10 keywords. "
        "Choose notification topics separately.\n\n"
        "In Notifications, set up morning and evening digests and urgent alerts reviewed by "
        "an administrator. Notifications are off by default. Times follow your confirmed time "
        "zone. Quiet hours also apply to urgent alerts.\n\n"
        "Stories remain in the publisher’s language. "
        "Some topics may have no articles yet.\n\n"
        "/menu — menu · /news — news · /favorites — favorites\n"
        "/settings — settings, export, and deletion\n"
        "/cancel — cancel input · /myid — your Telegram ID\n"
        "Unfinished input is kept for 30 minutes.",
    ),
    "Ваш Telegram ID: {user_id}": ("Ваш Telegram ID: {user_id}", "Your Telegram ID: {user_id}"),
    "Начните с /start": ("Почніть із /start", "Start with /start"),
    "Начните с /start, чтобы создать свой профиль.": (
        "Надішліть /start, щоб створити профіль.",
        "Send /start to create your profile.",
    ),
    "Профиля нет. Начните с /start.": (
        "Профілю немає. Надішліть /start.",
        "Profile not found. Send /start.",
    ),
    "Профиль не найден": ("Профіль не знайдено", "Profile not found"),
    "Откройте личный чат с ботом.": (
        "Відкрийте приватний чат із ботом.",
        "Open a private chat with the bot.",
    ),
    "Используйте личный чат с ботом": (
        "Скористайтеся приватним чатом із ботом",
        "Use a private chat with the bot",
    ),
    "Эта команда доступна только администратору.": (
        "Ця команда доступна лише адміністратору.",
        "Only administrators can use this command.",
    ),
    "Доступ только для администратора.": (
        "Доступ лише для адміністратора.",
        "Administrator access only.",
    ),
    "Экспорт моих данных JSON": ("Експорт моїх даних у JSON", "Export my data as JSON"),
    "Ваш профиль, настройки, избранное и история доставки.": (
        "Ваш профіль, налаштування, обране й історія доставлення сповіщень.",
        "Your profile, settings, favorites, and delivery history.",
    ),
    "Удалить профиль": ("Видалити профіль", "Delete profile"),
    "Да, удалить мой профиль": ("Так, видалити мій профіль", "Yes, delete my profile"),
    (
        "Удалить профиль?\n\n"
        "Настройки, избранное и незаконченный ввод будут удалены; рассылки прекратятся. "
        "Это действие нельзя отменить. Для нового профиля понадобится /start.\n\n"
        "Хеш ID и дата удаления сохраняются отдельно, чтобы профиль не вернулся "
        "в рассылку при восстановлении резервной копии."
    ): (
        "Видалити профіль?\n\n"
        "Налаштування, обране й незавершене введення буде видалено, а сповіщення припиняться. "
        "Видалення остаточне. Щоб створити новий профіль, надішліть /start.\n\n"
        "Хеш ID і дата видалення зберігаються окремо, щоб запобігти надсиланню сповіщень "
        "для видаленого профілю після відновлення з резервної копії.",
        "Delete your profile?\n\n"
        "This permanently removes your settings, favorites, and unfinished input and stops "
        "notifications. Send /start to create a new profile.\n\n"
        "We keep a hash of your ID and the deletion date separately to prevent notifications "
        "to deleted profiles after restoring from a backup.",
    ),
    "Профиль удалён. Рассылки остановлены. Создать новый: /start.": (
        "Профіль видалено. Сповіщення зупинено. Надішліть /start, щоб створити новий профіль.",
        "Profile deleted and notifications stopped. Send /start to create a new profile.",
    ),
    # Administration and source management
    "Администрирование": ("Адміністрування", "Administration"),
    "Пользователей: {count}": ("Користувачів: {count}", "Users: {count}"),
    "Материалов: {count}": ("Матеріалів: {count}", "Articles: {count}"),
    "Ожидают доставки: {count}": ("Очікують доставлення: {count}", "Pending delivery: {count}"),
    "Отправлено: {count}": ("Надіслано: {count}", "Sent: {count}"),
    "Неопределённый результат: {count}": (
        "Невідомий результат: {count}",
        "Unknown outcome: {count}",
    ),
    "Доставка: {state}": ("Доставлення: {state}", "Delivery: {state}"),
    "на паузе": ("на паузі", "paused"),
    "работает": ("активне", "active"),
    "Источники": ("Джерела", "Sources"),
    "Проверить срочные": ("Перевірити термінові", "Review urgent alerts"),
    "Возобновить доставку": ("Відновити доставлення", "Resume delivery"),
    "Поставить доставку на паузу": ("Призупинити доставлення", "Pause delivery"),
    "Источники ещё не настроены. После сбора они появятся здесь.": (
        "Джерела ще не налаштовано. Вони з’являться тут після першого збору.",
        "Sources will appear here after the first collection run.",
    ),
    "Источники\n\nКнопка включает или выключает сбор выбранного источника.": (
        "Джерела\n\nСкористайтеся кнопкою, щоб увімкнути або вимкнути збір із джерела.",
        "Sources\n\nUse the button to turn collection on or off for a source.",
    ),
    "ещё не было": ("ще не було", "never"),
    "Тема: {topic}": ("Тема: {topic}", "Topic: {topic}"),
    "Последний успешный сбор: {success}": (
        "Останній успішний збір: {success}",
        "Last successful collection: {success}",
    ),
    "Последняя ошибка: {error}": ("Остання помилка: {error}", "Last error: {error}"),
    "Включить источник": ("Увімкнути джерело", "Enable source"),
    "Выключить источник": ("Вимкнути джерело", "Disable source"),
    "Источник включён": ("Джерело ввімкнено", "Source enabled"),
    "Источник выключен": ("Джерело вимкнено", "Source disabled"),
    "Источник не найден": ("Джерело не знайдено", "Source not found"),
    "За последние сутки нет материалов для проверки срочной рассылки.": (
        "За останню добу немає матеріалів для перевірки термінових сповіщень.",
        "No articles from the past 24 hours are waiting for urgent alert review.",
    ),
    (
        "Проверка срочных\n\nМатериалы за последние сутки. Откройте предпросмотр и "
        "подтвердите важность. Пользователи получат материал только по своим настройкам."
    ): (
        "Перевірка термінових сповіщень\n\nМатеріали за останню добу. Перегляньте матеріал "
        "і підтвердьте його важливість. Доставлення залежить від налаштувань користувачів.",
        "Urgent alert review\n\nThese articles are from the past 24 hours. Preview an article "
        "and confirm that it warrants an alert. Delivery depends on each user’s settings.",
    ),
    "Предпросмотр срочной": ("Переглянути термінове", "Preview urgent alert"),
    "Подтвердить срочную": ("Підтвердити термінове", "Approve urgent alert"),
    "Подтверждение срочной": ("Підтвердження термінового сповіщення", "Approve urgent alert"),
    (
        "Подтвердите, что материал заслуживает срочной доставки. "
        "Планирование выполнит служба доставки с учётом интересов, тишины и лимитов."
    ): (
        "Підтвердьте, що матеріал вартий термінового сповіщення. Служба доставлення врахує "
        "інтереси користувачів, тихі години й ліміти.",
        "Confirm that this article warrants an urgent alert. Delivery will account for users’ "
        "interests, quiet hours, and limits.",
    ),
    "Материал уже проверен или устарел. Откройте /review.": (
        "Матеріал уже перевірено або він застарів. Відкрийте /review.",
        "This article was already reviewed or has expired. Open /review.",
    ),
    "Материал отмечен как срочный. Служба доставки учтёт настройки пользователей.": (
        "Матеріал позначено як терміновий. Служба доставлення врахує налаштування користувачів.",
        "Article marked urgent. Delivery will follow each user’s settings.",
    ),
}
