from datetime import datetime, timedelta

import pytest

from logic_core.memory import BangbooMemory, Episode, EpisodicMemory, ShortTermMemory, similarity

NOW = datetime(2026, 11, 23, 9, 0)


# ── 유사도 ────────────────────────────────────────────────
def test_similarity_handles_korean_particles():
    # 조사가 달라도 같은 단어면 관련 있다고 봐야 한다
    assert similarity("시험이 어려웠어", "시험을 봤다") > 0.2


def test_similarity_unrelated_is_low():
    assert similarity("시험 공부", "간식 먹기") < 0.08


def test_similarity_empty():
    assert similarity("", "시험") == 0.0


# ── 단기 기억 ─────────────────────────────────────────────
def test_short_term_keeps_only_recent_turns():
    st = ShortTermMemory(max_turns=2)
    for i in range(5):
        st.add("user", f"질문{i}")
        st.add("assistant", f"답{i}")
    msgs = st.to_messages()
    assert len(msgs) == 4
    assert msgs[0]["content"] == "질문3"


def test_short_term_rejects_bad_role():
    with pytest.raises(ValueError):
        ShortTermMemory().add("system", "x")


# ── 사실 기억 ─────────────────────────────────────────────
def test_facts_set_overwrites_and_remove():
    mem = BangbooMemory()
    mem.facts.set("이름", "민준", NOW)
    mem.facts.set("이름", "민준이", NOW)
    assert mem.facts.get("이름") == "민준이"
    mem.facts.remove("이름")
    assert mem.facts.get("이름") is None


# ── 에피소드 기억 ─────────────────────────────────────────
def test_importance_is_clamped():
    assert Episode("x", importance=9).importance == 5
    assert Episode("x", importance=0).importance == 1


def test_search_finds_related_and_skips_unrelated():
    em = EpisodicMemory()
    em.add("주인이 시험 때문에 힘들어했다", now=NOW)
    em.add("주인이 새 키보드를 샀다", now=NOW)
    results = [ep.text for ep, _ in em.search("시험 잘 봤어?", now=NOW)]
    assert results == ["주인이 시험 때문에 힘들어했다"]


def test_search_returns_nothing_for_unrelated_query():
    em = EpisodicMemory()
    em.add("주인이 시험 때문에 힘들어했다", now=NOW)
    assert em.search("오늘 날씨 어때?", now=NOW) == []


def test_recent_and_important_rank_higher_when_equally_related():
    # 같은 문장은 add()에서 합쳐지므로, 순위 비교를 위해 직접 넣는다
    em = EpisodicMemory()
    old = Episode("주인이 시험을 봤다", importance=3, created_at=NOW - timedelta(days=60))
    new = Episode("주인이 시험을 봤다", importance=3, created_at=NOW - timedelta(days=1))
    em.episodes += [old, new]
    ranked = [ep.id for ep, _ in em.search("시험", now=NOW)]
    assert ranked[0] == new.id and ranked[1] == old.id

    em2 = EpisodicMemory()
    low = Episode("주인이 시험을 봤다", importance=1, created_at=NOW)
    high = Episode("주인이 시험을 봤다", importance=5, created_at=NOW)
    em2.episodes += [low, high]
    assert em2.search("시험", now=NOW)[0][0].id == high.id


def test_search_respects_k():
    em = EpisodicMemory()
    for text in [
        "주인이 수학 시험 공부를 하다가 밤을 새웠다",
        "주인이 영어 시험 결과에 실망했다",
        "주인이 시험 끝나고 친구들과 여행을 갔다",
        "주인이 자격증 시험 접수를 깜빡했다",
        "주인이 시험공부용 새 노트를 샀다",
    ]:
        em.add(text, now=NOW)
    assert len(em.episodes) == 5
    assert len(em.search("시험 공부", k=3, now=NOW)) == 3


def test_remove_episode():
    em = EpisodicMemory()
    ep = em.add("지울 기억", now=NOW)
    em.remove(ep.id)
    assert em.episodes == []


# ── 프롬프트 / 저장 ───────────────────────────────────────
def test_to_prompt_contains_facts_and_related_episode():
    mem = BangbooMemory()
    mem.facts.set("이름", "민준", NOW)
    mem.episodes.add("주인이 시험에 합격했다", now=NOW)
    prompt = mem.to_prompt("시험 결과 어땠지?", now=NOW)
    assert "민준" in prompt and "합격" in prompt


def test_to_prompt_without_anything():
    assert "아직 없음" in BangbooMemory().to_prompt("안녕")


def test_save_and_load_roundtrip(tmp_path):
    mem = BangbooMemory()
    mem.facts.set("이름", "민준", NOW)
    ep = mem.episodes.add("주인이 시험에 합격했다", importance=5, now=NOW)
    mem.short.add("user", "이건 저장 안 됨")
    mem.save(tmp_path)

    loaded = BangbooMemory.load(tmp_path)
    assert loaded.facts.get("이름") == "민준"
    assert loaded.episodes.episodes == [ep]
    assert loaded.short.to_messages() == []


def test_load_from_empty_folder(tmp_path):
    mem = BangbooMemory.load(tmp_path / "없는폴더")
    assert mem.facts.facts == {} and mem.episodes.episodes == []


# ── 중복 기억 ─────────────────────────────────────────────
def test_near_duplicate_episodes_are_merged():
    # 실제로 세 번 중복 저장됐던 문장들
    em = EpisodicMemory()
    em.add("주인이 이직 준비 중이라 바빠서 방부를 오랫동안 찾지 못했다", importance=3, now=NOW)
    em.add("주인이 요즘 이직 준비 중이라 바빴다고 했다", importance=2, now=NOW + timedelta(minutes=1))
    last = em.add("주인이 이직 준비 중이라 바빠서 오랜만에 찾아왔다고 했다", importance=3,
                  now=NOW + timedelta(minutes=2))
    assert len(em.episodes) == 1
    assert em.episodes[0] is last
    assert last.text == "주인이 이직 준비 중이라 바빠서 오랜만에 찾아왔다고 했다"
    assert last.created_at == NOW + timedelta(minutes=2)
    assert last.importance == 3


def test_different_events_on_same_topic_are_kept():
    em = EpisodicMemory()
    em.add("주인이 다음 주에 시험을 본다", now=NOW)
    em.add("주인이 시험에 합격했다", now=NOW)
    em.add("주인이 이직에 성공했다", now=NOW)
    assert len(em.episodes) == 3


def test_merge_keeps_higher_importance():
    em = EpisodicMemory()
    em.add("주인이 이직 준비 중이라 바빴다", importance=5, now=NOW)
    ep = em.add("주인이 요즘 이직 준비 중이라 바빴다", importance=2, now=NOW)
    assert len(em.episodes) == 1 and ep.importance == 5


def test_load_merges_old_duplicates(tmp_path):
    # 수정 전에 중복 저장된 파일도 불러올 때 정리된다
    import json
    path = tmp_path / "episodes.json"
    rows = [
        {"text": "주인이 이직 준비 중이라 바빠서 방부를 오랫동안 찾지 못했다", "importance": 3,
         "created_at": NOW.isoformat(), "id": "a"},
        {"text": "주인이 요즘 이직 준비 중이라 바빴다고 했다", "importance": 3,
         "created_at": (NOW + timedelta(minutes=1)).isoformat(), "id": "b"},
        {"text": "주인이 새 키보드를 샀다", "importance": 2,
         "created_at": NOW.isoformat(), "id": "c"},
    ]
    path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    mem = BangbooMemory.load(tmp_path)
    texts = sorted(e.text for e in mem.episodes.episodes)
    assert texts == ["주인이 새 키보드를 샀다", "주인이 요즘 이직 준비 중이라 바빴다고 했다"]
