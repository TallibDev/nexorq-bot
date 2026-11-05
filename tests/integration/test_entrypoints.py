import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]


def test_cli_and_alembic_connect_on_current_platform(database_settings):
    environment = {key: value for key, value in os.environ.items() if not key.startswith("NEXORQ_")}
    environment["NEXORQ_DATABASE_URL"] = database_settings.database_url.get_secret_value()
    for arguments in (["-m", "nexorq", "check"], ["-m", "alembic", "current"]):
        result = subprocess.run(
            [sys.executable, *arguments],
            cwd=ROOT,
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert result.returncode == 0, result.stdout + result.stderr
    assert "fixture-password" not in result.stdout + result.stderr
