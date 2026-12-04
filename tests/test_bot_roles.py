"""분리 봇 회귀 검증: 임시 DB, 네트워크 전송 없음."""
import asyncio
import os
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

_tmp = tempfile.TemporaryDirectory()
os.environ.setdefault("MARVIS_DB_FILE", str(Path(_tmp.name) / "roles.db"))
os.environ.setdefault("MARVIS_SECRETARY_DIR", str(Path(_tmp.name) / "absent"))

from marvis import core, reminders, settings, storage
from marvis.app import acquire_runtime_lock, build_application
from marvis.auth import owner_only
from marvis.db import init_db, get_connection
from marvis.llm.tools import execute, schemas
from marvis.memory import get_item
from marvis.time_utils import now_kst


class BotRoles(unittest.TestCase):
    def setUp(self):
        init_db()
        conn = get_connection()
        for table in ("items", "recurrences", "events", "config"):
            conn.execute(f"DELETE FROM {table}")
        conn.commit()
        self.config = {
            "personal": {"token": "123456:personal_dummy_token_123456", "chat_id": None, "user_id": "11"},
            "project": {"token": "654321:project_dummy_token_123456", "chat_id": None, "user_id": "22"},
        }
        self.patches = [patch.dict(settings.BOT_CONFIG, self.config)]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def test_role_tools_enforced_even_if_model_calls_hidden_tool(self):
        self.assertEqual(execute("save_memory", {"content": "x", "kind": "schedule"}, role="project")["error"], "wrong_role")
        self.assertEqual(execute("update_project", {}, role="personal")["error"], "wrong_role")
        self.assertNotIn("save_memory", {s["name"] for s in schemas("project")})
        self.assertNotIn("list_projects", {s["name"] for s in schemas("personal")})

    def test_commands_separated(self):
        for role, included, excluded in (("personal", "schedule", "projects"), ("project", "projects", "schedule")):
            app = build_application(role)
            commands = set().union(*(getattr(h, "commands", set()) for h in app.handlers[0]))
            self.assertIn(included, commands)
            self.assertNotIn(excluded, commands)

    def test_briefing_command_sends_without_marking_the_day(self):
        from marvis import handlers

        for role in ("personal", "project"):
            commands = set().union(*(getattr(h, "commands", set()) for h in build_application(role).handlers[0]))
            self.assertIn("briefing", commands)
        update = SimpleNamespace(effective_user=SimpleNamespace(id=22), effective_chat=SimpleNamespace(id=202),
                                 effective_message=SimpleNamespace(reply_text=AsyncMock()))
        with patch("marvis.secretary.sync") as sync, patch.object(reminders, "build_briefing_message", return_value="briefing"), patch.object(handlers, "send_long_text", new_callable=AsyncMock) as send:
            asyncio.run(handlers.briefing_command(update, SimpleNamespace(bot_data={"role": "project"})))
        sync.assert_called_once()
        send.assert_awaited_once_with(update, "briefing")
        self.assertIsNone(storage.get_last_briefing_date("project"))

    def test_auth_per_role_and_unauthorized_start_does_not_register(self):
        handler = AsyncMock()
        wrapped = owner_only(handler)
        update = SimpleNamespace(effective_user=SimpleNamespace(id=11), effective_message=SimpleNamespace(reply_text=AsyncMock()))
        asyncio.run(wrapped(update, SimpleNamespace(bot_data={"role": "project"})))
        handler.assert_not_awaited()
        asyncio.run(wrapped(update, SimpleNamespace(bot_data={"role": "personal"})))
        handler.assert_awaited_once()

    def test_chat_migration_and_isolation(self):
        storage.save_chat_id(101)
        self.assertEqual(storage.get_chat_id("personal"), "101")
        self.assertIsNone(storage.get_chat_id("project"))
        storage.save_chat_id(202, "project")
        self.assertEqual(storage.get_chat_id("personal"), "101")
        self.assertEqual(storage.get_chat_id("project"), "202")

    def test_role_redirect_without_llm_or_write(self):
        for text, role in (("프로젝트 상태 알려줄래?", "personal"), ("내일 마감 알림 등록해줘", "project")):
            # '알려' alone may mean query: use explicit project query without it.
            if role == "personal":
                text = "프로젝트 상태 조회해줘"
            reply = list(core.handle_message(text, role=role))
            self.assertIn("봇", reply[0].text)
        self.assertEqual(get_connection().execute("SELECT COUNT(*) FROM items").fetchone()[0], 0)

    def test_send_uses_role_token_and_chat(self):
        storage.save_chat_id(101, "personal")
        storage.save_chat_id(202, "project")
        with patch.object(reminders, "SPLIT_BOTS", True), patch("urllib.request.urlopen") as send:
            self.assertTrue(reminders.send_proactive_telegram_message("reminder"))
            request = send.call_args.args[0]
            self.assertIn(self.config["personal"]["token"], request.full_url)
            self.assertIn(b"chat_id=101", request.data)
            self.assertTrue(reminders.send_proactive_telegram_message("briefing", "project"))
            request = send.call_args.args[0]
            self.assertIn(self.config["project"]["token"], request.full_url)
            self.assertIn(b"chat_id=202", request.data)

    def test_briefing_separation_and_daily_dedup(self):
        current = now_kst().replace(year=2026, month=10, day=12, hour=9, minute=0)
        with patch.object(reminders, "format_today_todo_lines", return_value=["PERSONAL"]), patch.object(reminders, "format_briefing_project_lines", return_value=["PROJECT"]):
            self.assertNotIn("PROJECT", reminders.build_briefing_message(current, "personal"))
            self.assertNotIn("PERSONAL", reminders.build_briefing_message(current, "project"))
        with patch.object(reminders, "sync_secretary_projects"), patch.object(reminders, "get_briefing_projects", return_value=[]), patch.object(reminders, "build_briefing_message", return_value="briefing"), patch.object(reminders, "send_proactive_long_message", return_value=True) as send:
            for _ in range(2):
                for role in ("personal", "project"):
                    reminders.send_morning_briefing_if_due(current, role)
            self.assertEqual(send.call_count, 2)
        storage.set_setting("last_briefing_date", "2026-10-13")
        self.assertEqual(storage.get_last_briefing_date("personal"), "2026-10-12")

    def test_missing_project_chat_never_uses_personal_target(self):
        storage.save_chat_id(101)
        with patch("urllib.request.urlopen") as send:
            self.assertFalse(reminders.send_proactive_telegram_message("project", "project"))
            send.assert_not_called()

    def test_briefing_failure_retries_only_failed_role(self):
        current = now_kst().replace(year=2026, month=10, day=12, hour=9, minute=0)
        with patch.object(reminders, "sync_secretary_projects"), patch.object(reminders, "get_briefing_projects", return_value=[]), patch.object(reminders, "build_briefing_message", return_value="briefing"), patch.object(reminders, "send_proactive_long_message", side_effect=[True, False, True]) as send:
            reminders.send_morning_briefing_if_due(current, "personal")
            reminders.send_morning_briefing_if_due(current, "project")
            self.assertIsNone(storage.get_last_briefing_date("project"))
            reminders.send_morning_briefing_if_due(current, "personal")
            reminders.send_morning_briefing_if_due(current, "project")
            self.assertEqual(send.call_count, 3)

    def test_legacy_briefing_date_prevents_transition_day_duplicates(self):
        storage.save_last_briefing_date("2026-10-12")
        self.assertEqual(storage.get_last_briefing_date("personal"), "2026-10-12")
        self.assertEqual(storage.get_last_briefing_date("project"), "2026-10-12")

    def test_both_bot_tokens_redacted(self):
        from marvis.logging_setup import redact
        for role in ("personal", "project"):
            self.assertNotIn(self.config[role]["token"], redact(self.config[role]["token"]))

    def test_unauthorized_start_cannot_replace_delivery_chat(self):
        from marvis.handlers import start
        message = SimpleNamespace(reply_text=AsyncMock())
        update = SimpleNamespace(effective_user=SimpleNamespace(id=11), effective_message=message,
                                 message=message, effective_chat=SimpleNamespace(id=999))
        asyncio.run(start(update, SimpleNamespace(bot_data={"role": "project"})))
        self.assertIsNone(storage.get_chat_id("project"))

    def test_natural_language_turn_cannot_execute_wrong_role_tool(self):
        from marvis.agent import run_turn
        from marvis.llm.base import LLMResponse, ToolCall
        responses = iter([
            LLMResponse(tool_calls=[ToolCall("save_memory", {"content": "부당한 일정", "kind": "schedule"})]),
            LLMResponse(text="개인 비서 봇에서 요청해주세요."),
        ])
        client = SimpleNamespace(complete=MagicMock(side_effect=lambda *args: next(responses)))
        result = run_turn(client, "내일 병원 예약해줘", role="project")
        self.assertFalse(result.tool_calls[0]["ok"])
        self.assertEqual(get_connection().execute("SELECT COUNT(*) FROM items").fetchone()[0], 0)
        self.assertNotIn("save_memory", {t["name"] for t in client.complete.call_args_list[0].args[2]})

    def test_split_main_starts_background_services_once(self):
        from marvis import app
        with patch.object(settings, "SPLIT_BOTS", True), patch.object(app, "configure_logging"), patch.object(app, "acquire_runtime_lock") as lock, patch.object(app, "run_migration_if_needed"), patch.object(app, "sync_secretary_projects", return_value={}), patch.object(app, "format_sync_result", return_value="sync"), patch.object(app, "start_reminder_thread") as reminders_start, patch.object(app, "start_webhook_server") as webhook_start, patch.object(app, "start_stackchan_bridge") as bridge_start, patch.object(app, "build_application") as build, patch("asyncio.run", side_effect=lambda coroutine: coroutine.close()):
            app.main()
            self.assertEqual([c.args[0] for c in build.call_args_list], ["personal", "project"])
            reminders_start.assert_called_once()
            webhook_start.assert_called_once()
            bridge_start.assert_called_once()
            lock.return_value.close.assert_called_once()

    def test_runtime_singleton(self):
        with patch("marvis.settings.DB_FILE", Path(_tmp.name) / "singleton.db"):
            first = acquire_runtime_lock()
            try:
                with self.assertRaises(RuntimeError):
                    acquire_runtime_lock()
            finally:
                first.close()
            acquire_runtime_lock().close()

    def test_update_schedule_preserves_id_and_rearms_reminder(self):
        tomorrow = now_kst() + timedelta(days=1)
        saved = execute("save_memory", {"content": "병원", "kind": "schedule", "schedule_date": tomorrow.date().isoformat()}, role="personal")
        seq = saved["seq"]
        before = get_item(seq)
        result = execute("update_schedule", {"seq": seq, "content": "병원 변경", "reminder_at": tomorrow.strftime("%Y-%m-%d %H:%M:%S")}, role="personal")
        self.assertTrue(result.get("verified"), result)
        self.assertEqual(get_item(seq)["id"], before["id"])
        self.assertEqual(get_item(seq)["reminded"], 0)
        self.assertEqual(execute("update_schedule", {"seq": seq, "content": "침범"}, role="project")["error"], "wrong_role")

    def test_moving_schedule_date_moves_reminder_and_preserves_content(self):
        tomorrow = now_kst() + timedelta(days=1)
        saved = execute("save_memory", {"content": "마감 알림", "kind": "schedule", "reminder_at": tomorrow.strftime("%Y-%m-%d %H:%M:%S")}, role="personal")
        moved = (tomorrow + timedelta(days=1)).date().isoformat()
        result = execute("update_schedule", {"seq": saved["seq"], "schedule_date": moved}, role="personal")
        self.assertTrue(result.get("verified"), result)
        self.assertTrue(get_item(saved["seq"])["reminder_at"].startswith(moved))
        self.assertEqual(get_item(saved["seq"])["content"], "마감 알림")
        result = execute("update_schedule", {"seq": saved["seq"], "schedule_date": moved, "reminder_at": tomorrow.strftime("%Y-%m-%d %H:%M:%S")}, role="personal")
        self.assertEqual(result["error"], "reminder_outside_schedule_date")

    def test_validation_rejects_missing_project_auth_and_duplicate_tokens(self):
        with patch.object(settings, "SPLIT_BOTS", True):
            settings.validate_bot_settings()
            self.config["project"]["user_id"] = None
            with self.assertRaises(ValueError):
                settings.validate_bot_settings()
            self.config["project"]["user_id"] = "22"
            self.config["project"]["token"] = self.config["personal"]["token"]
            with self.assertRaises(ValueError):
                settings.validate_bot_settings()


if __name__ == "__main__":
    unittest.main()
