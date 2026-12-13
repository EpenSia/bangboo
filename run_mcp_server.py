"""방부 MCP 서버 실행 파일 (다른 AI 앱이 실행함, 표준 입출력으로 대화).

Claude Desktop·Claude Code·Cursor 등의 MCP 설정에 이 파일(설치본은 BangbooMCP.exe)을 등록한다.
어디서 실행되든 방부 폴더의 코드와 사용자 데이터를 쓴다.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from logic_core.mcp_server import main  # noqa: E402

raise SystemExit(main())
