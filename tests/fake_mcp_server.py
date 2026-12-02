"""테스트용 가짜 MCP 서버 (stdio). 진짜 서버처럼 한 줄에 JSON 하나씩 주고받는다."""

import json
import os
import sys
import time

print("가짜 서버 시작 — 규칙을 어기고 stdout에 찍는 로그", flush=True)   # 클라이언트가 견뎌야 함
print("시작함", file=sys.stderr, flush=True)

TOOLS = [
    {"name": "echo", "description": "받은 글을 그대로 돌려줌",
     "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
    {"name": "fail", "description": "항상 실패"},
    {"name": "env", "description": "환경 변수 TOKEN 보기", "inputSchema": {"type": "object"}},
    {"name": "slow", "description": "오래 걸림"},
    {"name": "crash", "description": "서버가 죽음"},
    {"name": "한글 도구", "description": "이름에 한글"},
    {"name": "peek", "description": "읽기만 함", "annotations": {"readOnlyHint": True}},
]


def send(msg):
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    method, rid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if rid is None:
        continue                                          # 알림
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": params.get("protocolVersion"), "capabilities": {"tools": {}},
            "serverInfo": {"name": "fake-server", "version": "1.0"}}})
    elif method == "tools/list":
        if not params.get("cursor"):                      # 두 쪽으로 나눠 줌
            send({"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS[:3], "nextCursor": "p2"}})
        else:
            send({"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS[3:]}})
    elif method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        if name == "echo":
            send({"jsonrpc": "2.0", "method": "notifications/progress", "params": {}})   # 중간 알림
            send({"jsonrpc": "2.0", "id": 9999, "method": "ping"})                       # 서버가 묻는 것
            send({"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": f"echo: {args.get('text')}"},
                                                                     {"type": "image", "mimeType": "image/png", "data": "AAA"}]}})
        elif name == "fail":
            send({"jsonrpc": "2.0", "id": rid, "result": {"isError": True, "content": [{"type": "text", "text": "권한 없음"}]}})
        elif name == "env":
            send({"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": os.environ.get("TOKEN", "(없음)")}]}})
        elif name == "slow":
            time.sleep(5)
            send({"jsonrpc": "2.0", "id": rid, "result": {"content": []}})
        elif name == "crash":
            print("죽기 직전 마지막 말", file=sys.stderr, flush=True)
            sys.exit(3)
        else:
            send({"jsonrpc": "2.0", "id": rid, "result": {"structuredContent": {"ok": True}}})
    else:
        send({"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"모르는 메서드 {method}"}})
