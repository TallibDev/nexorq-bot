from collections import OrderedDict
from time import monotonic

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message

from nexorq.telegram.i18n import normalize_language, tr


class UserLimiter:
    def __init__(self, burst: int = 20, refill_per_second: float = 1, max_users: int = 4096):
        self.burst, self.refill, self.max_users = burst, refill_per_second, max_users
        self.entries = OrderedDict()

    def allow(self, user_id: int, *, now: float | None = None) -> bool:
        now = monotonic() if now is None else now
        tokens, previous = self.entries.pop(user_id, (float(self.burst), now))
        tokens = min(self.burst, tokens + max(0, now - previous) * self.refill)
        allowed = tokens >= 1
        self.entries[user_id] = (tokens - 1 if allowed else tokens, now)
        while len(self.entries) > self.max_users:
            self.entries.popitem(last=False)
        return allowed


class RateLimitMiddleware(BaseMiddleware):
    def __init__(self):
        self.limiter = UserLimiter()

    async def __call__(self, handler, event, data):
        sender = getattr(event, "from_user", None)
        if sender is None or self.limiter.allow(sender.id):
            return await handler(event, data)
        if isinstance(event, CallbackQuery):
            await event.answer(
                tr(
                    normalize_language(event.from_user.language_code),
                    "Слишком много нажатий. Подождите несколько секунд.",
                )
            )
        elif isinstance(event, Message):
            # Avoid turning a flood into a flood of responses.
            return None
        return None
