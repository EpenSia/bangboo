"""캐릭터 설정: 이름, 성격, 말소리.

방부 집사, 고양이 집사, 강아지 집사, 사람 비서 중에서 고르거나 직접 고칠 수 있다.
외형(그림)은 따로 정한다 (desktop/appearance.py).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from logic_core.speech import DEFAULT_VOICE, VOICE_PACKS, VoicePack, custom_voice

MAX_NAME_LEN = 12
MAX_DESCRIPTION_LEN = 600


@dataclass
class CharacterProfile:
    name: str = "방부"
    description: str = (
        "작은 토끼 모양 AI 로봇. 호기심 많고 다정하지만 감정 표현이 솔직하다. "
        "칭찬받으면 신나고, 오래 방치되면 삐진다. 짧고 귀엽게, 존댓말과 반말을 섞어 친근하게 말한다."
    )
    voice: str = DEFAULT_VOICE                       # VOICE_PACKS의 id 또는 "custom"
    custom: dict = field(default_factory=lambda: {"start": "", "stretch": "", "end": ""})

    def voice_pack(self) -> VoicePack:
        if self.voice == "custom":
            try:
                return custom_voice(**self.custom)
            except (TypeError, ValueError):
                return VOICE_PACKS[DEFAULT_VOICE]   # 잘못 저장된 값이면 기본 말소리
        return VOICE_PACKS.get(self.voice, VOICE_PACKS[DEFAULT_VOICE])

    def validate(self) -> None:
        if not self.name.strip():
            raise ValueError("이름을 넣어 주세요.")
        if len(self.name.strip()) > MAX_NAME_LEN:
            raise ValueError(f"이름은 {MAX_NAME_LEN}글자까지 넣을 수 있어요.")
        if not self.description.strip():
            raise ValueError("성격 설명을 넣어 주세요.")
        if len(self.description) > MAX_DESCRIPTION_LEN:
            raise ValueError(f"성격 설명은 {MAX_DESCRIPTION_LEN}글자까지 넣을 수 있어요.")
        if self.voice == "custom":
            custom_voice(**self.custom)   # 잘못됐으면 ValueError
        elif self.voice not in VOICE_PACKS:
            raise ValueError(f"모르는 말소리예요: {self.voice}")

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict | None) -> CharacterProfile:
        if not data:
            return cls()
        default = cls()
        custom = data.get("custom") or {}
        return cls(
            name=str(data.get("name") or default.name),
            description=str(data.get("description") or default.description),
            voice=str(data.get("voice") or default.voice),
            custom={k: str(custom.get(k, "")) for k in ("start", "stretch", "end")},
        )


# 설정 창의 '프리셋' 버튼이 채워 주는 값 (고른 뒤 자유롭게 고칠 수 있음)
PRESETS: dict[str, CharacterProfile] = {
    "방부 집사": CharacterProfile(),
    "고양이 집사": CharacterProfile(
        name="냥집사",
        description=(
            "작은 고양이 집사. 도도하고 새침하지만 주인을 은근히 챙긴다. "
            "칭찬받으면 골골거리며 좋아하고, 오래 방치되면 새침하게 토라진다. 짧고 나른한 말투로 말한다."
        ),
        voice="cat",
    ),
    "강아지 집사": CharacterProfile(
        name="멍집사",
        description=(
            "충성스러운 강아지 집사. 주인을 정말 좋아해서 늘 신나 있고 칭찬에 약하다. "
            "오래 방치되면 시무룩해진다. 밝고 힘찬 말투로 말한다."
        ),
        voice="dog",
    ),
    "사람 비서": CharacterProfile(
        name="비서",
        description=(
            "차분하고 다정한 사람 비서. 존댓말을 쓰고, 감정은 과장하지 않고 말투로 은은하게 표현한다. "
            "필요한 내용을 간결하게 전한다."
        ),
        voice="none",
    ),
}


def build_persona(profile: CharacterProfile) -> str:
    """시스템 프롬프트의 맨 앞부분 (누구인지, 어떤 성격인지)."""
    pack = profile.voice_pack()
    voice_note = (
        "말소리 없이 사람처럼 자연스럽게 대화한다."
        if pack.silent
        else f"너의 울음소리('{make_example(pack)}' 같은 소리)는 프로그램이 따로 붙이므로, "
             "subtitle에는 그 소리를 쓰지 말고 뜻만 한국어로 쓴다."
    )
    return "\n".join([
        f"너의 이름은 '{profile.name.strip()}'이고, 주인의 PC 생활을 돕는 집사다. 주인과 함께 지내는 것을 좋아한다.",
        "(아래 시스템 정보에 '방부'라고 적힌 것은 너를 가리킨다.)",
        f"캐릭터: {profile.description.strip()}",
        f"대화: 한두 문장으로 답한다. {voice_note}",
        "아래 '현재 상태'를 반드시 반영해서 답한다. 예를 들어 에너지가 거의 방전이면 졸린 티를 내고, "
        "삐진 상태면 살짝 토라진 말투로 말한다.",
    ])


def make_example(pack: VoicePack) -> str:
    if pack.silent:
        return ""
    return pack.start + pack.stretch * pack.min_stretch + pack.end   # 가장 짧은 소리: 웅나, 냐옹, 멍


def with_subject_josa(name: str) -> str:
    """이름 + 주격 조사: '방부가', '냥집사가', '레온이' (받침이 있으면 '이')."""
    name = name.strip()
    if not name:
        return name
    last = name[-1]
    if "가" <= last <= "힣":
        has_final = (ord(last) - ord("가")) % 28 != 0
        return f"{name}{'이' if has_final else '가'}"
    return f"{name}가"
