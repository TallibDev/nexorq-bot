import json
import logging


def test_log_formatter_redacts_bound_secrets_and_database_password():
    from nexorq.infrastructure.logging import RedactingJsonFormatter

    token = "123456789:synthetic-token-for-tests-only-abcde"
    formatter = RedactingJsonFormatter([token, "fixture-password"])
    record = logging.LogRecord(
        "nexorq",
        logging.ERROR,
        "test.py",
        1,
        "request %s postgresql://user:fixture-password@localhost/nexorq",
        (token,),
        None,
    )
    result = formatter.format(record)
    assert token not in result
    assert "fixture-password" not in result
    document = json.loads(result)
    assert document["level"] == "ERROR"
    assert "[REDACTED]" in document["event"]


def test_log_formatter_does_not_render_exception_message_or_traceback():
    from nexorq.infrastructure.logging import RedactingJsonFormatter

    exception = RuntimeError("unregistered-sensitive-exception-value")
    record = logging.LogRecord(
        "nexorq",
        logging.ERROR,
        "test.py",
        1,
        "database_unavailable",
        (),
        (RuntimeError, exception, None),
    )
    result = RedactingJsonFormatter([]).format(record)
    assert "unregistered-sensitive-exception-value" not in result
    assert json.loads(result)["error_type"] == "RuntimeError"


def test_log_formatter_redacts_unknown_url_credentials_and_bot_url():
    from nexorq.infrastructure.logging import RedactingJsonFormatter

    record = logging.LogRecord(
        "http.client",
        logging.WARNING,
        "test.py",
        1,
        "https://api.telegram.org/bot123456789:synthetic-test-token-abcdefgh/getMe "
        "postgresql+psycopg://other:unknown-db-password@localhost/other",
        (),
        None,
    )
    result = RedactingJsonFormatter([]).format(record)
    assert "synthetic-test-token" not in result
    assert "unknown-db-password" not in result
