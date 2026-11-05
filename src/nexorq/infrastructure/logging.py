import json
import logging
import re
from datetime import UTC, datetime
from urllib.parse import quote, quote_plus

from nexorq.infrastructure.settings import Settings


class RedactingJsonFormatter(logging.Formatter):
    def __init__(self, secrets: list[str]):
        super().__init__()
        self.secrets = sorted(
            {
                variant
                for secret in secrets
                if secret
                for variant in (secret, quote(secret, safe=""), quote_plus(secret))
            },
            key=len,
            reverse=True,
        )

    def redact(self, value: str) -> str:
        value = re.sub(r"(?i)([a-z][a-z0-9+.-]*://)[^\s/@]+@", r"\1[REDACTED]@", value)
        value = re.sub(r"(?i)bot\d+:[a-z0-9_-]+", "bot[REDACTED]", value)
        for secret in self.secrets:
            value = value.replace(secret, "[REDACTED]")
        return value

    def format(self, record: logging.LogRecord) -> str:
        document = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": self.redact(record.name),
            "event": self.redact(record.getMessage()),
        }
        if record.exc_info and record.exc_info[0]:
            document["error_type"] = self.redact(record.exc_info[0].__name__)
        return json.dumps(document, ensure_ascii=False)


def configure_logging(settings: Settings) -> None:
    secrets = [settings.database_url.get_secret_value()]
    password = settings.get_database_url().password
    if password:
        secrets.append(password)
    if settings.bot_token:
        secrets.append(settings.bot_token.get_secret_value())
    handler = logging.StreamHandler()
    handler.setFormatter(RedactingJsonFormatter(secrets))
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(settings.log_level)
