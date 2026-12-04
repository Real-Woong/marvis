"""Telegram 애플리케이션을 구성하고 Marvis 서비스를 실행합니다."""

import logging

from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters

from .handlers import (
    briefing_command,
    done_command,
    forget_all_command,
    handle_text,
    help_command,
    ideas_command,
    project_ideas_command,
    memory_command,
    on_error,
    project_update_command,
    projects_command,
    schedule_command,
    start,
)
from .logging_setup import configure_logging
from .migrate import run_migration_if_needed
from .secretary import format_sync_result
from .secretary import sync as sync_secretary_projects
from .reminders import start_reminder_thread
from .stackchan import start_stackchan_bridge
from .settings import TELEGRAM_BOT_TOKEN, validate_required_settings
from .webhook import start_webhook_server


def build_application(role="legacy"):
    from .settings import BOT_CONFIG
    from .handlers import wrong_command
    token = TELEGRAM_BOT_TOKEN if role == "legacy" else BOT_CONFIG[role]["token"]
    app = ApplicationBuilder().token(token).build()
    app.bot_data["role"] = role
    commands = {"start": start, "help": help_command, "briefing": briefing_command}
    if role in ("legacy", "personal"):
        commands.update(memory=memory_command, schedule=schedule_command,
                        done=done_command, forget_all_marvis=forget_all_command)
    if role in ("legacy", "project"):
        commands.update(projects=projects_command, project_update=project_update_command)
    if role == "legacy":
        commands["ideas"] = ideas_command
    elif role == "project":
        commands["ideas"] = project_ideas_command
    for command, handler in commands.items():
        app.add_handler(CommandHandler(command, handler))
    app.add_handler(MessageHandler(filters.COMMAND, wrong_command))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    app.add_error_handler(on_error)
    return app


async def run_applications(apps):
    import asyncio
    from contextlib import AsyncExitStack
    async with AsyncExitStack() as stack:
        for app in apps:
            await stack.enter_async_context(app)
            await app.start()
            stack.push_async_callback(app.stop)
            await app.updater.start_polling()
            stack.push_async_callback(app.updater.stop)
        loop = asyncio.get_running_loop()
        stopped = asyncio.Event()
        import signal
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stopped.set)
        await stopped.wait()


def acquire_runtime_lock():
    """같은 DB를 쓰는 두 번째 프로세스는 작업/폴링을 시작하기 전에 종료합니다."""
    import fcntl
    from .settings import DB_FILE
    lock = open(str(DB_FILE) + ".runtime.lock", "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        raise RuntimeError("Marvis is already running for this database") from None
    return lock


def main() -> None:
    import asyncio
    from .settings import SPLIT_BOTS, validate_bot_settings
    configure_logging()
    if SPLIT_BOTS:
        validate_bot_settings()
    else:
        validate_required_settings()
    runtime_lock = acquire_runtime_lock()
    try:
        run_migration_if_needed()
        try:
            logging.info("%s", format_sync_result(sync_secretary_projects(force=True)))
        except Exception:
            logging.exception("SECRETARY 동기화 실패, 이전 상태로 시작합니다")
        start_reminder_thread()
        start_webhook_server()
        start_stackchan_bridge()
        roles = ("personal", "project") if SPLIT_BOTS else ("legacy",)
        asyncio.run(run_applications([build_application(role) for role in roles]))
    finally:
        runtime_lock.close()
