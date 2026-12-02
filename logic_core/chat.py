"""터미널에서 방부와 대화하기.

    python -m logic_core.chat

명령어: /help 도움말, /state 상태 보기, /memory 기억 보기, /tools 능력 목록, /energy 에너지 보기·충전, /debug 디버그 켜기·끄기, /quit 종료
"""

from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from logic_core.abilities.apps import make_launch_tool
from logic_core.abilities.cleanup import make_cleanup_tool, make_memory_tool
from logic_core.abilities.documents import DOC_SYSTEM, Writer, make_document_tool, make_open_folder_tool
from logic_core.abilities.weather import make_weather_tool
from logic_core.abilities.web import (
    browser_path_for, make_open_site_tool, make_open_url_tool, make_opener, make_search_tool,
)
from logic_core.commands import handle_command, is_command
from logic_core.core import AnthropicLLM, LogicCore
from logic_core.errors import describe_error
from logic_core.keystore import KeyStore, resolve_api_key
from logic_core.logs import setup_logging
from logic_core.usage import UsageTracker, make_usage_tool, over_budget
from logic_core.persona import with_subject_josa
from logic_core.rag.assistant import RagIndexer, register_rag_tools
from logic_core.mcp import McpManager
from logic_core.rag.semantic import SemanticIndex
from logic_core.rag.index import DocumentIndex
from logic_core.speech import make_speech
from logic_core.reminders import ReminderStore, alarm_text, make_reminder_tools
from logic_core.settings import Settings
from logic_core.tools import ToolRegistry


def build_tools(settings: Settings, writer: Writer | None = None,
                reminders: ReminderStore | None = None) -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(make_weather_tool(settings))
    registry.register(make_launch_tool(settings.apps))   # 등록된 앱이 없으면 건너뜀
    registry.register(make_cleanup_tool(lambda: settings.cleanup.min_age_days))   # 임시 파일 정리 (승인 필수)
    registry.register(make_memory_tool())                                         # RAM 현황
    refresh_web_tools(registry, settings, writer)
    if reminders is not None:                                                     # 일정·알림
        for tool in make_reminder_tools(reminders):
            registry.register(tool)
    return registry


def refresh_web_tools(registry: ToolRegistry, settings: Settings, writer: Writer | None = None) -> None:
    """웹·문서 도구를 지금 설정으로 (다시) 만든다. 설정 창에서 즐겨찾기·브라우저를 바꿨을 때도 부른다."""
    opener = make_opener(browser_path_for(settings.browser, settings.apps))
    registry.replace("search_web", make_search_tool(opener))
    registry.replace("open_site", make_open_site_tool(settings.bookmarks, opener))   # 즐겨찾기가 없으면 빠짐
    registry.replace("open_url", make_open_url_tool(opener))
    registry.replace("open_documents_folder", make_open_folder_tool(settings.documents_folder()))
    if writer is not None:
        registry.replace("write_document", make_document_tool(settings.documents_folder(), writer))


def llm_writer(get_llm) -> Writer:
    """문서 작성용 writer. LLM은 키를 바꾸면 교체되므로, 쓸 때마다 지금 LLM을 가져온다."""
    return lambda prompt: get_llm().write(DOC_SYSTEM, prompt)


def ask_approval(message: str) -> bool:
    answer = input(f"방부 > (허락이 필요해요) {message} 해도 될까요? [y/N] ").strip().lower()
    return answer in ("y", "yes", "ㅇ", "응")


# 터미널에서만 쓰는 명령 (공통 명령은 logic_core/commands.py)
CLI_HELP = [("/usage", "이번 달 API 사용량·예상 비용"), ("/debug", "디버그 정보 켜기·끄기"), ("/quit", "종료")]


def notify(message: str) -> None:
    print(f"방부 > (알림) {message}")


def main() -> None:
    load_dotenv()
    setup_logging()
    settings = Settings.load()
    usage = UsageTracker()
    reminders = ReminderStore()
    tools = build_tools(settings, writer=llm_writer(lambda: core.llm), reminders=reminders)   # core는 아래에서 만들어짐
    # 문서 검색 (설정 창에서 켜고 폴더를 등록했을 때만). 방부 자신의 data 폴더는 읽지 않음
    doc_index = DocumentIndex()
    semantic = SemanticIndex()
    indexer = RagIndexer(doc_index, lambda: settings.rag, exclude=[Path("data")], semantic=semantic)
    register_rag_tools(tools, doc_index, lambda: settings.rag, semantic)
    mcp = McpManager(lambda: settings.mcp, tools)
    if settings.mcp.servers:
        mcp.sync_in_background()          # MCP 서버 연결 (배경에서, 다 될 때까지 기다리지 않음)
    if settings.rag.enabled:
        indexer.start()
    tools.register(make_usage_tool(usage, lambda: settings.general.budget_usd))
    key, _source = resolve_api_key(KeyStore())   # 자격 증명 관리자 → .env 순서
    llm = AnthropicLLM(api_key=key, model=settings.general.model_chat or None,
                       doc_model=settings.general.model_docs or None, on_usage=usage.record)
    core = LogicCore(llm, tools=tools, approver=ask_approval, notifier=notify,
                     profile=settings.character)
    name = settings.character.name
    debug = False

    print(f"{with_subject_josa(name)} 깨어났어요! (명령어는 /help)\n")
    def ring_reminders() -> None:
        # 터미널은 입력을 기다리는 동안 끼어들 수 없어서, 입력 앞뒤로 확인함
        for due in reminders.pop_due():
            print(f"{name} > ⏰ {alarm_text(due, datetime.now())}")

    while True:
        ring_reminders()
        try:
            text = input("나 > ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        if text == "/quit":
            break
        if text == "/debug":
            debug = not debug
            print(f"디버그 {'켜짐' if debug else '꺼짐'}\n")
            continue
        if text == "/usage":
            print(usage.summary(), "\n")
            continue
        if is_command(text):
            print(handle_command(core, text, CLI_HELP), "\n")
            continue

        if settings.general.stop_over_budget and over_budget(usage, settings.general.budget_usd):
            print(f"{name} > 이번 달 예산을 다 써서 쉬고 있어요. 설정 창 '일반' 탭에서 예산을 바꿀 수 있어요.\n")
            continue
        try:
            reply = core.talk(text)
        except Exception as e:   # API 오류가 나도 터미널 방부가 꺼지지 않게
            info = describe_error(f"{type(e).__name__}: {e}")
            print(f"{name} > (오류) {info.subtitle}")
            if debug:
                print(f"       {type(e).__name__}: {e}")
            print()
            continue
        if reply.speech:   # 말소리가 있으면 말소리 + (뜻), 사람처럼 말하기면 뜻만
            print(f"{name} > {reply.speech}")
            print(f"       ({reply.subtitle})")
        else:
            print(f"{name} > {reply.subtitle}")
        if reply.remembered:
            print(f"       [기억함: {', '.join(r.get('value') or r.get('text', '') for r in reply.remembered)}]")
        if debug:
            print(f"       [감정 {reply.emotion} / 이벤트 {reply.user_event}]")
            for u in reply.tools_used:
                mark = "성공" if u["ok"] else "실패"
                print(f"       [도구 {u['name']} {u['input']} → {mark}] {u['result'][:200]}")
            print(f"       {reply.raw}")
        print()

    mcp.stop_all()
    core.save()
    farewell = make_speech("잘 자요", "sleepy", settings.character.voice_pack())
    print(f"{farewell} ({with_subject_josa(name)} 잠들었어요)".strip())


if __name__ == "__main__":
    main()
