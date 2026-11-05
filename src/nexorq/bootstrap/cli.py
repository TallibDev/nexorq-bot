import argparse
import asyncio
import json
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from nexorq.infrastructure.health import check_health
from nexorq.infrastructure.logging import configure_logging
from nexorq.infrastructure.runtime import new_event_loop
from nexorq.infrastructure.settings import Settings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="NEXORQ service processes")
    parser.add_argument(
        "command", choices=("check", "bot", "worker", "ingest-once", "backup", "restore")
    )
    parser.add_argument("--output", type=Path, help="Backup JSON path (new file only)")
    parser.add_argument("--backup", type=Path, help="Snapshot to restore")
    parser.add_argument("--database", help="New nexorq_restore_* database name")
    args = parser.parse_args(argv)
    try:
        settings = Settings()
    except ValidationError as error:
        fields = sorted({"NEXORQ_" + str(item["loc"][0]).upper() for item in error.errors()})
        print("Invalid configuration: " + ", ".join(fields), file=sys.stderr)
        return 2
    if args.command == "bot" and settings.bot_token is None:
        print("NEXORQ_BOT_TOKEN is required", file=sys.stderr)
        return 2
    configure_logging(settings)
    try:
        if args.command == "check":
            report = asyncio.run(check_health(settings), loop_factory=new_event_loop)
            print(json.dumps(report.to_dict()))
            return 0 if report.ok else 1
        if args.command == "ingest-once":
            from sqlalchemy.ext.asyncio import async_sessionmaker

            from nexorq.domain.store import Store
            from nexorq.infrastructure.database import create_database_engine
            from nexorq.news.service import NewsService

            async def collect():
                engine = create_database_engine(settings)
                try:
                    store = Store(async_sessionmaker(engine, expire_on_commit=False))
                    return await NewsService(store, settings.feed_interval).collect_once(force=True)
                finally:
                    await engine.dispose()

            result = asyncio.run(collect(), loop_factory=new_event_loop)
            print(json.dumps(result))
            return 0 if result["errors"] == 0 else 1
        if args.command == "backup":
            from nexorq.infrastructure.backup import backup_database

            output = args.output or Path(".superpowers/backups") / datetime.now(UTC).strftime(
                "nexorq-%Y%m%d-%H%M%S.json"
            )
            asyncio.run(backup_database(settings, output), loop_factory=new_event_loop)
            print(json.dumps({"status": "ok", "backup": str(output)}))
            return 0
        if args.command == "restore":
            from nexorq.infrastructure.backup import restore_database

            if args.backup is None or not args.database:
                print(
                    "restore requires --backup FILE and --database nexorq_restore_NAME",
                    file=sys.stderr,
                )
                return 2
            destination_url = (
                settings.get_database_url()
                .set(database=args.database)
                .render_as_string(hide_password=False)
            )
            removed = asyncio.run(
                restore_database(
                    settings,
                    args.backup,
                    destination_url=destination_url,
                    journal_path=settings.deletion_journal,
                ),
                loop_factory=new_event_loop,
            )
            print(
                json.dumps(
                    {
                        "status": "ok",
                        "database": args.database,
                        "deleted_profiles_removed": removed,
                        "delivery": "paused",
                    }
                )
            )
            return 0
        if args.command == "bot":
            from nexorq.bootstrap.bot import run_bot

            asyncio.run(run_bot(settings), loop_factory=new_event_loop)
        else:
            from nexorq.bootstrap.worker import run_worker

            asyncio.run(run_worker(settings), loop_factory=new_event_loop)
        return 0
    except KeyboardInterrupt:
        return 0
    except Exception:
        logging.getLogger(__name__).exception("process_failed")
        return 1
