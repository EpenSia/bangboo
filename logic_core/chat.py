"""터미널에서 방부와 대화하기.

    python -m logic_core.chat

명령어: /help 도움말, /state 상태 보기, /memory 기억 보기, /tools 능력 목록, /energy 에너지 보기·충전, /debug 디버그 켜기·끄기, /quit 종료
"""

from dotenv import load_dotenv

from logic_core.abilities.apps import make_launch_tool
from logic_core.abilities.weather import make_weather_tool
from logic_core.commands import parse_energy_command
from logic_core.core import AnthropicLLM, LogicCore
from logic_core.settings import Settings
from logic_core.tools import ToolRegistry


def build_tools(settings: Settings) -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(make_weather_tool(settings))
    registry.register(make_launch_tool(settings.apps))   # 등록된 앱이 없으면 건너뜀
    return registry


def ask_approval(message: str) -> bool:
    answer = input(f"방부 > (허락이 필요해요) {message} 해도 될까요? [y/N] ").strip().lower()
    return answer in ("y", "yes", "ㅇ", "응")


HELP = """명령어
  /help    도움말
  /state   방부 상태 보기
  /memory  방부가 기억하는 것 보기
  /tools   방부가 할 수 있는 일 보기
  /energy  에너지 보기 (테스트용 충전: /energy charge full, /energy charge 50%)
  /debug   디버그 정보 켜기·끄기
  /quit    종료
"""


def notify(message: str) -> None:
    print(f"방부 > (알림) {message}")


def main() -> None:
    load_dotenv()
    settings = Settings.load()
    tools = build_tools(settings)
    core = LogicCore(AnthropicLLM(), tools=tools, approver=ask_approval, notifier=notify)
    debug = False

    print("방부가 깨어났어요! (명령어는 /help)\n")
    while True:
        try:
            text = input("나 > ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not text:
            continue
        if text == "/quit":
            break
        if text == "/state":
            core.state.tick()
            print(core.state.to_prompt(), "\n")
            continue
        if text == "/memory":
            print(core.memory.facts.to_prompt())
            for ep in core.memory.episodes.episodes:
                print(f"- ({ep.created_at:%m-%d}, 중요도 {ep.importance}) {ep.text}")
            print()
            continue
        if text == "/tools":
            for schema in tools.schemas():
                print(f"- {schema['name']} [{tools.get(schema['name']).permission}] {schema['description']}")
            print()
            continue
        if text == "/debug":
            debug = not debug
            print(f"디버그 {'켜짐' if debug else '꺼짐'}\n")
            continue
        if text.lower().startswith("/energy"):
            try:
                level = parse_energy_command(text)
            except ValueError as e:
                print(f"{e}\n")
                continue
            if level is not None:
                core.state.set_energy(level)
                core.save()
                print(f"에너지를 {level:g}%로 맞췄어요.")
            else:
                core.state.tick()
            print(f"현재 에너지: {core.state.energy:.0f}% / {core.state.to_prompt()}\n")
            continue
        if text == "/help":
            print(HELP)
            continue
        if text.startswith("/"):
            # 오타 난 명령이 LLM으로 넘어가 API 비용을 쓰지 않도록 여기서 막음
            print(f"'{text}'은(는) 모르는 명령이에요.\n{HELP}")
            continue

        reply = core.talk(text)
        print(f"방부 > {reply.speech}")
        print(f"       ({reply.subtitle})")
        if reply.remembered:
            print(f"       [기억함: {', '.join(r.get('value') or r.get('text', '') for r in reply.remembered)}]")
        if debug:
            print(f"       [감정 {reply.emotion} / 이벤트 {reply.user_event}]")
            for u in reply.tools_used:
                mark = "성공" if u["ok"] else "실패"
                print(f"       [도구 {u['name']} {u['input']} → {mark}] {u['result'][:200]}")
            print(f"       {reply.raw}")
        print()

    core.save()
    print("웅나... (방부가 잠들었어요)")


if __name__ == "__main__":
    main()
