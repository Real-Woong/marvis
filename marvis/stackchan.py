"""Stack Chan(XiaoZhi) 기기에 Marvis 도구를 내주는 MCP 연결입니다.

방향은 IMPROVE/2026-09-16-stack-chan.md. 기기에서 말을 해석하는 것은
XiaoZhi 쪽 LLM이고, Marvis는 그 LLM이 부르는 도구가 됩니다.

연결 방향이 중요합니다. StackChan World 앱이 주는 "MCP access point"
(wss://api.xiaozhi.me/mcp/?token=...)에 **맥미니가 밖으로** 붙습니다.
그래서 포트를 열거나 터널을 둘 필요가 없습니다. 붙고 나면 XiaoZhi 쪽이
JSON-RPC 요청(initialize, tools/list, tools/call)을 보내고 여기서 답합니다.

지금은 W1 단계라 개인 데이터가 없는 `marvis_hello` 도구 하나만 냅니다.
일정·프로젝트는 기기 쪽 클라우드로 넘어가므로, 내보낼지 정한 뒤에
읽기 전용 도구부터 더합니다.

Siri 웹훅처럼 봇 프로세스 안의 스레드로 돕니다. 감시할 데몬을 늘리지
않기 위해서입니다. 연결이 끊기면 조용히 다시 붙습니다.
"""

import asyncio
import json
import logging
import threading

from .settings import STACKCHAN_MCP_ENDPOINT
from .time_utils import now_kst

_PROTOCOL_VERSION = "2024-11-05"
_SERVER_INFO = {"name": "marvis", "version": "0.1"}

# 끊긴 뒤 다시 붙기까지 기다리는 시간(초). 실패가 이어지면 두 배씩 늘립니다.
_RETRY_MIN_SECONDS = 5
_RETRY_MAX_SECONDS = 300

_WEEKDAYS = "월화수목금토일"


def _hello() -> str:
    now = now_kst()
    return (
        f"맥미니에 있는 Marvis예요. 연결됐어요. "
        f"지금은 {now.month}월 {now.day}일 {_WEEKDAYS[now.weekday()]}요일 "
        f"{now.hour}시 {now.minute}분이에요."
    )


# 이름 → (설명, 실행 함수). 설명은 기기 쪽 LLM이 언제 부를지 고르는 근거라
# "언제 부르는지"와 "받은 문장을 그대로 읽으라"를 분명히 적습니다.
TOOLS = {
    "marvis_hello": (
        "사용자가 Marvis(마비스)를 부르거나, Marvis와 연결됐는지 물을 때 호출한다. "
        "돌려받은 문장을 바꾸지 말고 그대로 읽어준다.",
        _hello,
    ),
}


def _result(request_id, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def handle_rpc(message: dict) -> dict | None:
    """JSON-RPC 요청 하나에 대한 응답을 만듭니다. 알림(id 없음)이면 None."""
    method = message.get("method")
    request_id = message.get("id")
    params = message.get("params") or {}

    if request_id is None:
        # notifications/initialized 같은 알림은 답하지 않습니다.
        return None

    if method == "initialize":
        return _result(request_id, {
            "protocolVersion": params.get("protocolVersion") or _PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": _SERVER_INFO,
        })

    if method == "ping":
        return _result(request_id, {})

    if method == "tools/list":
        return _result(request_id, {"tools": [
            {
                "name": name,
                "description": description,
                "inputSchema": {"type": "object", "properties": {}},
            }
            for name, (description, _) in TOOLS.items()
        ]})

    if method == "tools/call":
        name = params.get("name")
        if name not in TOOLS:
            return _error(request_id, -32602, f"unknown tool: {name}")
        logging.info("Stack Chan called tool %s", name)
        try:
            text = TOOLS[name][1]()
            is_error = False
        except Exception:
            logging.exception("Stack Chan tool %s failed", name)
            text = "Marvis에서 오류가 났어요. 텔레그램으로 확인해 주세요."
            is_error = True
        return _result(request_id, {
            "content": [{"type": "text", "text": text}],
            "isError": is_error,
        })

    return _error(request_id, -32601, f"method not found: {method}")


async def _serve_once(endpoint: str) -> None:
    import websockets

    async with websockets.connect(endpoint) as websocket:
        logging.info("Stack Chan MCP endpoint connected.")
        async for raw in websocket:
            try:
                message = json.loads(raw)
            except (TypeError, json.JSONDecodeError):
                logging.warning("Stack Chan sent a non-JSON frame; ignored.")
                continue
            response = handle_rpc(message) if isinstance(message, dict) else None
            if response is not None:
                await websocket.send(json.dumps(response, ensure_ascii=False))


async def _serve_forever(endpoint: str) -> None:
    delay = _RETRY_MIN_SECONDS
    while True:
        try:
            await _serve_once(endpoint)
            # 정상적으로 닫혔으면 바로 다시 붙습니다.
            delay = _RETRY_MIN_SECONDS
            logging.info("Stack Chan MCP connection closed; reconnecting.")
        except Exception as error:
            # 예외 문구에 토큰이 든 URL이 섞일 수 있어 종류만 남깁니다.
            logging.warning(
                "Stack Chan MCP connection failed (%s). Retrying in %ss.",
                type(error).__name__,
                delay,
            )
            await asyncio.sleep(delay)
            delay = min(delay * 2, _RETRY_MAX_SECONDS)


def start_stackchan_bridge() -> None:
    """STACKCHAN_MCP_ENDPOINT가 있을 때만 연결 스레드를 띄웁니다."""
    if not STACKCHAN_MCP_ENDPOINT:
        logging.info("STACKCHAN_MCP_ENDPOINT is not set; Stack Chan bridge is disabled.")
        return
    threading.Thread(
        target=lambda: asyncio.run(_serve_forever(STACKCHAN_MCP_ENDPOINT)),
        name="stackchan-mcp",
        daemon=True,
    ).start()
