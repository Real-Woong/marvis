"""Telegram 어댑터입니다. 무엇을 할지는 core가 정하고, 여기서는 보내기만 합니다."""

import asyncio
import logging

from telegram import Update
from telegram.error import NetworkError, TimedOut
from telegram.ext import ContextTypes

from .auth import owner_only
from .core import SOURCE_TELEGRAM, handle_message
from .memory import (
    archive_all_memories,
    format_memories,
    format_schedule_by_date,
    get_ideas,
    get_recent_memories,
    mark_done,
)
from .projects import (
    STATUS_STOPPED,
    STATUSES,
    SUB_STATUS_OPTIONS,
    format_all_projects,
    update_project,
)
from .secretary import WriteBackError
from .settings import MAX_IDEA_CONTEXT_ITEMS
from .storage import save_chat_id
from .voice import send_long_text, send_text_and_voice


@owner_only
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """채팅 ID를 등록하고 Marvis의 주요 사용 방법을 안내합니다."""
    save_chat_id(update.effective_chat.id, context.bot_data.get("role", "legacy"))
    role = context.bot_data.get("role", "legacy")
    if role != "legacy":
        commands = ("/schedule /memory /done — 개인 일정·할 일·리마인더" if role == "personal"
                    else "/projects /project_update /ideas — 프로젝트 상태·다음 할 일·막힘·아이디어")
        await update.message.reply_text(commands + "\n자연어로 요청해도 됩니다. 다른 역할의 업무는 담당 봇으로 안내합니다.")
        return

    message = (
        "안녕하세요. 저는 Marvis입니다.\n\n"
        "이제부터 사용자가 보내는 메시지를 기억하고, 일정/아이디어/할 일을 비서처럼 정리해드릴게요.\n\n"
        "시간이 포함된 일정은 제가 먼저 알림도 보내드립니다.\n\n"
        "예시:\n"
        "- 내일 오후 3시에 병원 예약 확인해야 해\n"
        "- 10분 뒤 물 마시라고 알려줘\n"
        "- 5.25 09:00 GitHub README 정리하기\n"
        "- 방금 새 프로젝트 아이디어가 생각났어\n"
        "- 내가 오늘 뭐 해야 해?\n"
        "- OO프로젝트 시작할거야 새로 추가해줘\n"
        "- 프로젝트OO 중단으로 수정해줘\n"
        "- 프로젝트OO 다음할일은 배포 확인이야\n"
        "- 프로젝트OO 잠깐 멈출게\n\n"
        "반복 알림:\n"
        "- 평일 06:10 보고서 확인 반복 알림\n"
        "- 월수금 20시 운동 반복, 2026-12-31까지\n\n"
        "고치기/지우기:\n"
        "- [12] 지워줘   (번호는 !원본 에서 확인)\n"
        "- /done 12      (완료 표시)\n\n"
        "명령어:\n"
        "!스케쥴 - 날짜별 스케쥴 확인\n"
        "!원본 - 저장된 레코드를 각색 없이 그대로 확인\n"
        "!반복 - 저장된 반복 규칙 확인\n"
        "/memory - 최근 기억 확인\n"
        "/schedule - 저장된 일정/할 일 확인\n"
        "/ideas - 저장된 아이디어 확인\n"
        "/projects - 프로젝트 진행 상태 확인\n"
        "/project_update - 프로젝트 상태/할 일 갱신\n"
        "/done 1 - 1번 항목 완료 처리\n"
        "/forget_all_marvis - 전체 기억 보관 처리"
    )
    await update.message.reply_text(message)


@owner_only
async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """지원하는 입력 예시와 명령어를 안내합니다."""
    save_chat_id(update.effective_chat.id, context.bot_data.get("role", "legacy"))
    role = context.bot_data.get("role", "legacy")
    if role != "legacy":
        commands = ("/schedule /memory /done — 개인 일정·할 일·리마인더" if role == "personal"
                    else "/projects /project_update /ideas — 프로젝트 상태·다음 할 일·막힘·아이디어")
        await update.message.reply_text(commands + "\n/briefing — 브리핑 지금 받기\n자연어로 요청해도 됩니다. 다른 역할의 업무는 담당 봇으로 안내합니다.")
        return

    message = (
        "Marvis 사용 방법:\n\n"
        "브리핑 지금 받기: /briefing\n\n"
        "1. 그냥 말하면 됩니다.\n예: 내일 병원 예약 확인해야 해\n\n"
        "2. 시간 알림도 가능합니다.\n"
        "예: 오늘 오후 8시에 운동하라고 알려줘\n"
        "예: 30분 뒤 물 마시라고 알려줘\n\n"
        "3. 날짜별 스케쥴 확인\n!스케쥴 또는 /schedule\n\n"
        "3-1. 반복 알림\n"
        "예: 평일 06:10 보고서 확인 반복 알림\n"
        "예: 월수금 20시 운동 반복, 2026-12-31까지\n"
        "저장된 규칙 확인: !반복\n\n"
        "3-2. 저장된 원본 그대로 보기\n"
        "!원본 - 요약이 아니라 레코드 필드(번호·종류·시각·기간)를 그대로 보여줍니다.\n"
        "요약이 원본과 다르면 그건 버그이니 알려주세요.\n\n"
        "3-3. 지우기\n"
        "예: [12] 지워줘\n"
        "번호는 !원본 에서 확인합니다. 저장된 내용의 본문을 그 자리에서 고치는 "
        "기능은 아직 없습니다.\n\n"
        "4. 저장된 아이디어 확인\n/ideas\n\n"
        "5. 최근 기억 확인\n/memory\n\n"
        "6. 완료 처리\n/done 1\n\n"
        "7. 전체 기억 보관 처리\n/forget_all_marvis\n\n"
        "8. 프로젝트 진행 상태 확인\n/projects 또는 \"프로젝트 스케쥴\", \"프로젝트 할일\"이라고 물어보기\n\n"
        "9. 프로젝트 상태/할 일 갱신\n"
        "말로 하면 됩니다.\n"
        "예: OO프로젝트 시작할거야 새로 추가해줘\n"
        "예: 프로젝트OO 중단으로 수정해줘\n"
        "예: 프로젝트OO 다음할일은 배포 확인이야\n"
        "예: 프로젝트OO 잠깐 멈출게\n"
        "또는 /project_update 1 진행중 다음 할 일 내용\n\n"
        "주의: 일반 메시지도 기억에 저장되며, 지난 날짜의 스케쥴은 조회에서 자동으로 빠집니다.\n"
        "여러 일정이 섞인 긴 메시지는 통째로 저장하지 않고 되묻습니다. "
        "한 건씩 보내주세요."
    )
    await update.message.reply_text(message)


@owner_only
async def briefing_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """이 봇의 아침 브리핑을 지금 한 번 보냅니다.

    '오늘 보냄' 기록은 남기지 않습니다. 확인하려고 불렀다가 다음 정기
    브리핑이 빠지면 안 됩니다.
    """
    from .reminders import build_briefing_message
    from .secretary import sync
    from .time_utils import now_kst

    role = context.bot_data.get("role", "legacy")
    save_chat_id(update.effective_chat.id, role)
    if role != "personal":
        try:
            sync(force=True)
        except Exception as error:
            # 정기 브리핑처럼, 동기화가 실패해도 이전 상태로 보냅니다.
            logging.exception("SECRETARY 동기화 실패, 이전 상태로 브리핑합니다: %s", error)
    await send_long_text(update, build_briefing_message(now_kst(), role))


@owner_only
async def memory_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """최근 기억 20개를 보여줍니다."""
    save_chat_id(update.effective_chat.id, context.bot_data.get("role", "legacy"))
    text = "최근 저장된 기억입니다:\n\n" + format_memories(get_recent_memories(limit=20))
    # 목록은 음성으로 들을 수 없는 길이라 텍스트로만 보냅니다.
    await send_long_text(update, text)


@owner_only
async def schedule_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """현재 남아 있는 일정을 날짜별로 전송합니다."""
    save_chat_id(update.effective_chat.id, context.bot_data.get("role", "legacy"))
    await send_text_and_voice(update, format_schedule_by_date())


@owner_only
async def ideas_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """최근 아이디어를 보여줍니다."""
    save_chat_id(update.effective_chat.id, context.bot_data.get("role", "legacy"))
    ideas = get_ideas()[-MAX_IDEA_CONTEXT_ITEMS:]
    await send_long_text(update, "최근 저장된 아이디어입니다:\n\n" + format_memories(ideas))


@owner_only
async def projects_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """등록된 프로젝트를 진행중/중단으로 묶어 전송합니다."""
    save_chat_id(update.effective_chat.id, context.bot_data.get("role", "legacy"))
    await send_text_and_voice(update, format_all_projects())


@owner_only
async def project_update_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """프로젝트 번호의 상태와 다음 할 일/메모를 갱신합니다."""
    save_chat_id(update.effective_chat.id, context.bot_data.get("role", "legacy"))
    usage = (
        "사용법: /project_update <번호> <진행중|중단> [내용]\n"
        "예: /project_update 1 진행중 검증, Latency 개선\n"
        "예: /project_update 2 중단 일시정지 팀원 합류 대기중\n\n"
        f"중단 상태 태그(선택): {', '.join(SUB_STATUS_OPTIONS)}"
    )
    if len(context.args) < 2:
        await update.message.reply_text(usage)
        return

    try:
        project_seq = int(context.args[0])
    except ValueError:
        await update.message.reply_text("번호는 숫자로 입력해주세요.\n\n" + usage)
        return

    status = context.args[1]
    if status not in STATUSES:
        await update.message.reply_text("상태는 '진행중' 또는 '중단'만 가능합니다.\n\n" + usage)
        return

    rest = context.args[2:]
    sub_status = None
    if status == STATUS_STOPPED and rest and rest[0] in SUB_STATUS_OPTIONS:
        sub_status = rest[0]
        rest = rest[1:]
    content = " ".join(rest) if rest else None

    try:
        if status == STATUS_STOPPED:
            updated = update_project(
                project_seq, status=status, sub_status=sub_status, note=content)
        else:
            updated = update_project(project_seq, status=status, next_steps=content)
    except WriteBackError as error:
        # SECRETARY가 원본인 프로젝트입니다. 파일을 못 고쳤으면 DB도 안 바뀌었습니다.
        await update.message.reply_text(
            f"{project_seq}번 프로젝트의 _STATUS.md를 고치지 못해 "
            f"아무것도 저장하지 않았습니다.\n{error}"
        )
        return

    if updated:
        await update.message.reply_text(f"{project_seq}번 프로젝트를 갱신했습니다.")
    else:
        await update.message.reply_text(f"{project_seq}번 프로젝트를 찾지 못했습니다.")


@owner_only
async def done_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """명령어 인수로 받은 기억 번호를 완료 처리합니다."""
    save_chat_id(update.effective_chat.id, context.bot_data.get("role", "legacy"))
    if not context.args:
        await update.message.reply_text("완료 처리할 번호를 입력해주세요. 예: /done 1")
        return
    try:
        seq = int(context.args[0])
    except ValueError:
        await update.message.reply_text("번호는 숫자로 입력해주세요. 예: /done 1")
        return
    if mark_done(seq):
        await update.message.reply_text(f"{seq}번 항목을 완료 처리했습니다.")
    else:
        await update.message.reply_text(f"{seq}번 항목을 찾지 못했습니다.")


@owner_only
async def forget_all_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """전체 기억을 보관 처리합니다(조회에서 빠지지만 데이터는 남습니다)."""
    save_chat_id(update.effective_chat.id, context.bot_data.get("role", "legacy"))
    count = archive_all_memories()
    await update.message.reply_text(
        f"기억 {count}건을 보관 처리했습니다. 앞으로 조회와 답변에 사용하지 않습니다."
    )


@owner_only
async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """일반 메시지를 core로 넘기고, 나오는 응답을 순서대로 전송합니다."""
    save_chat_id(update.effective_chat.id, context.bot_data.get("role", "legacy"))

    try:
        role = context.bot_data.get("role", "legacy")
        if role == "legacy":
            replies = handle_message(update.message.text, source=SOURCE_TELEGRAM)
        else:
            # 느린 LLM 요청이 다른 봇의 polling/답장을 붙잡지 않게 합니다.
            replies = await asyncio.to_thread(
                lambda: list(handle_message(update.message.text, source=SOURCE_TELEGRAM, role=role))
            )
        for reply in replies:
            if reply.speak:
                await send_text_and_voice(update, reply.text)
            else:
                # 원본 목록은 길어질 수 있습니다. reply_text 로 그냥 보내면
                # 4096자를 넘는 순간 전송이 실패하고, 사용자에게는 답변 대신
                # 오류 안내만 갑니다.
                await send_long_text(update, reply.text)
    except Exception:
        logging.exception("Error while handling a Telegram message")
        await update.message.reply_text("처리하는 중 오류가 발생했습니다.")


# 텔레그램 API가 잠깐 502나 타임아웃을 내는 것은 고장이 아닙니다.
# python-telegram-bot이 알아서 다시 시도하고 실제로 복구됩니다. 이걸 전체
# 트레이스백으로 남기면 진짜 고장이 그 사이에 묻힙니다.
_TRANSIENT_ERRORS = (NetworkError, TimedOut)


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """어느 핸들러에서도 잡히지 않은 예외를 받습니다.

    이 함수가 없으면 python-telegram-bot은 "No error handlers are registered"
    한 줄과 트레이스백만 남기고 끝냅니다. 로그에는 남지만 보낸 사람에게는
    아무 말도 가지 않습니다. 봇이 조용히 씹은 것과 구별되지 않습니다.

    /projects 같은 명령 핸들러에는 각자의 try/except가 없으므로, 여기가
    사용자에게 "안 됐다"고 알려 주는 마지막 지점입니다.
    """
    error = context.error
    # 답장할 대화방이 있는지가 판단 기준입니다. 없으면 사용자 메시지를
    # 처리하다 난 게 아니라 polling 루프 자체에서 난 오류입니다.
    message = getattr(update, "effective_message", None)

    if message is None and isinstance(error, _TRANSIENT_ERRORS):
        logging.warning("텔레그램 통신이 잠시 끊겼습니다(재시도 중): %s", error)
        return

    logging.error("처리하지 못한 예외입니다", exc_info=error)

    if message is None:
        return

    try:
        # 무엇이 저장됐는지 확신할 수 없으므로 됐다고 말하지 않습니다.
        await message.reply_text(
            "처리하는 중 오류가 발생했습니다. "
            "방금 보낸 내용은 저장되지 않았을 수 있습니다."
        )
    except Exception:
        # 안내조차 못 보내면 더 할 수 있는 게 없습니다. 여기서 예외를 다시
        # 올리면 오류 핸들러가 자기 자신을 부르게 됩니다.
        logging.exception("오류 안내 메시지도 보내지 못했습니다")


@owner_only
async def wrong_command(update, context):
    role = context.bot_data.get("role", "legacy")
    await update.effective_message.reply_text(
        "프로젝트 업무는 프로젝트 봇에서 요청해주세요." if role == "personal"
        else "개인 일정·할 일·마감 리마인더는 개인 비서 봇에서 요청해주세요."
    )


@owner_only
async def project_ideas_command(update, context):
    """LLM 요약 없이 원본에 기록한 프로젝트별 아이디어와 막힘을 표시합니다."""
    from .projects import load_projects
    from .secretary import project_details, sync
    save_chat_id(update.effective_chat.id, "project")
    sync()
    lines = []
    for project in load_projects():
        details = project_details(project["status_path"]) if project["status_path"] else {}
        notes = details.get("ideas_and_notes") or project.get("note") or "기록 없음"
        blockers = ", ".join(details.get("blockers", [])) or "없음"
        lines.append(f"[{project['seq']}] {project['name']}\n막힘: {blockers}\n{notes}")
    await send_long_text(update, "\n\n".join(lines) or "등록된 프로젝트가 없습니다.")
