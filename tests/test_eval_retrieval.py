"""评估集打分逻辑的测试（不联网）。"""

import importlib.util
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load_eval_module():
    path = ROOT / "scripts" / "eval_retrieval.py"
    spec = importlib.util.spec_from_file_location("eval_retrieval", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def ev():
    return _load_eval_module()


def test_hit_rank_finds_first_match(ev):
    results = [
        {"content": "无关内容"},
        {"content": "这里提到 Hyper3D Low-Poly"},
        {"content": "hyper3d low-poly 另一条"},
    ]
    assert ev.hit_rank(results, ["Hyper3D"]) == 2


def test_hit_rank_case_insensitive(ev):
    assert ev.hit_rank([{"content": "MEDIASTORMBENCH"}], ["MediaStormBench"]) == 1


def test_hit_rank_none_when_not_found(ev):
    assert ev.hit_rank([{"content": "abc"}], ["nope"]) is None


def test_summarize_metrics(ev):
    details = [
        {"hit": True, "rank": 1},
        {"hit": True, "rank": 2},
        {"hit": False, "rank": None},
        {"hit": False, "rank": None},
    ]
    s = ev.summarize(details, k=3)
    assert s["n"] == 4
    assert s["hit_at_k"] == 0.5
    assert s["hit_at_1"] == 0.25
    # MRR = (1/1 + 1/2) / 4 = 0.375
    assert abs(s["mrr"] - 0.375) < 1e-6


def test_summarize_by_category_separates_positive_and_negative_metrics(ev):
    details = [
        {"category": "article_facts", "negative": False, "hit": True, "rank": 1},
        {"category": "technical_reference", "negative": False, "hit": False, "rank": None},
        {"category": "out_of_scope", "negative": True, "leaked": True, "leak_rank": 2},
        {"category": "out_of_scope", "negative": True, "leaked": False, "leak_rank": None},
        {"category": "out_of_scope", "negative": True, "leaked": True, "leak_rank": 1},
    ]

    result = ev.summarize_by_category(details, k=3)

    assert result["article_facts"]["hit_at_k"] == 1.0
    assert result["technical_reference"]["hit_at_k"] == 0.0
    assert result["out_of_scope"]["negative_leaked"] == 2
    assert result["out_of_scope"]["negative_leak_rate"] == 0.6667
    assert result["out_of_scope"]["negative_leaked_at_1"] == 1
    assert result["out_of_scope"]["negative_leak_rate_at_1"] == 0.3333


def test_evaluate_does_not_return_retrieved_text(ev, monkeypatch):
    from backend import hybrid_search

    monkeypatch.setattr(
        hybrid_search,
        "hybrid_search",
        lambda *args, **kwargs: [{"content": "private snippet marker", "score": 0.03}],
    )

    details = ev.evaluate(
        [{"question": "q", "category": "article_facts", "expect_keywords": ["private"]}],
        top_k=1,
        use_rerank=False,
    )

    assert details[0]["hit"] is True
    assert "top1" not in details[0]
    assert "content" not in details[0]
    assert "private snippet marker" not in str(details)


def test_summarize_news_coverage_counts_linked_items_and_distinct_documents(ev):
    rows = [
        {"document_id": 7},
        {"document_id": 7},
        {"document_id": None},
    ]

    result = ev.summarize_news_coverage(rows, hours=24)

    assert result == {
        "window_hours": 24,
        "recent_items": 3,
        "indexed_items": 2,
        "indexed_documents": 1,
        "index_rate": 0.6667,
    }


def test_summarize_news_coverage_handles_empty_window(ev):
    result = ev.summarize_news_coverage([], hours=24)
    assert result["recent_items"] == 0
    assert result["index_rate"] == 0.0


def test_eval_set_file_is_valid(ev):
    data = ev.load_eval_set(ROOT / "data" / "eval_set.json")
    assert data["version"] == 5
    assert len(data["items"]) == 88
    assert Counter(item.get("category") for item in data["items"]) == {
        "article_facts": 30,
        "technical_reference": 36,
        "work_docs": 8,
        "out_of_scope": 14,
    }
    questions = [item.get("question") for item in data["items"]]
    assert len(questions) == len(set(questions)), "评估题 question 不应重复"
    allowed = {"article_facts", "technical_reference", "work_docs", "out_of_scope"}
    for it in data["items"]:
        assert it.get("question")
        assert it.get("category") in allowed
        # 正例要有 expect_keywords；负例（negative=true）要有 forbidden_keywords
        if it.get("negative"):
            assert it.get("forbidden_keywords")
        else:
            assert it.get("expect_keywords")
    # 个人工作文档场景都是正例，越界负例 14 题里 10 个旧负例 + 4 个新生活负例
    assert all(not it.get("negative") for it in data["items"] if it["category"] == "work_docs")
    assert sum(1 for it in data["items"]
               if it["category"] == "out_of_scope" and it.get("negative")) == 14
    assert ev.CATEGORY_LABELS.get("work_docs") == "个人工作文档"


def test_match_keyword_returns_rank_and_original_keyword(ev):
    results = [
        {"content": "无关内容"},
        {"content": "这里有 Hyper3D Low-Poly"},
    ]
    assert ev.match_keyword(results, ["hyper3d", "Low-Poly"]) == (2, "hyper3d")
    assert ev.match_keyword(results, ["nope"]) == (None, None)


def test_select_items_by_index_qid_and_limit(ev):
    items = [{"question": "a"}, {"question": "b"}, {"question": "c"}]
    assert [it["question"] for it in ev.select_items(items, ids="3,1")] == ["c", "a"]
    # 2 / q2 指向同一题，去重
    assert [it["question"] for it in ev.select_items(items, ids="q2,2,3")] == ["b", "c"]
    assert [it["question"] for it in ev.select_items(items, ids="q2,q3", limit=1)] == ["b"]
    assert ev.select_items(items) == items
    with pytest.raises(ValueError):
        ev.select_items(items, ids="1,nope")
    with pytest.raises(ValueError):
        ev.select_items(items, ids="q9")


def test_select_items_supports_explicit_id(ev):
    items = [{"id": "foo", "question": "a"}, {"question": "b"}]
    assert ev.select_items(items, ids="foo") == [items[0]]
    assert ev.select_items(items, ids="q2") == [items[1]]


def test_evaluate_detail_exposes_metadata_not_snippet(ev, monkeypatch):
    from backend import hybrid_search

    monkeypatch.setattr(
        hybrid_search,
        "hybrid_search",
        lambda *args, **kwargs: [
            {"content": "alpha private text", "score": 0.81234, "document_id": 7,
             "chunk_id": 11, "title": "Doc A"},
            {"content": "beta", "score": 0.2, "document_id": 8,
             "chunk_id": 12, "title": "Doc B"},
        ],
    )
    items = [{"question": "q", "category": "article_facts", "expect_keywords": ["alpha"]}]

    plain = ev.evaluate(items, top_k=2, use_rerank=False)
    assert "top" not in plain[0]
    assert "matched_keyword" not in plain[0]

    detailed = ev.evaluate(items, top_k=2, use_rerank=False, detail=True)[0]
    assert detailed["matched_keyword"] == "alpha"
    assert detailed["top"] == [
        {"rank": 1, "score": 0.8123, "document_id": 7, "chunk_id": 11,
         "title": "Doc A", "matched": "alpha"},
        {"rank": 2, "score": 0.2, "document_id": 8, "chunk_id": 12,
         "title": "Doc B", "matched": None},
    ]
    assert "content" not in detailed["top"][0]
    assert "private text" not in str(detailed)


def test_evaluate_detail_negative_records_leaked_keyword(ev, monkeypatch):
    from backend import hybrid_search

    monkeypatch.setattr(
        hybrid_search,
        "hybrid_search",
        lambda *args, **kwargs: [
            {"content": "这道题不该命中 alpha", "score": 0.5, "document_id": 3,
             "chunk_id": 4, "title": "Doc C"},
        ],
    )
    items = [{"question": "q", "negative": True, "category": "out_of_scope",
              "forbidden_keywords": ["alpha"]}]

    detailed = ev.evaluate(items, top_k=1, use_rerank=False, detail=True)[0]

    assert detailed["leaked"] is True
    assert detailed["leak_rank"] == 1
    assert detailed["leaked_keyword"] == "alpha"
    assert detailed["top"][0]["matched"] == "alpha"
    assert "private" not in str(detailed)


def test_main_supports_ids_limit_detail_and_unknown_ids(ev, monkeypatch, capsys):
    import json
    import sys
    from backend import hybrid_search

    calls = []

    def fake_search(question, top_k=3, use_rerank=False, **kwargs):
        calls.append(question)
        return [{"content": "alpha snippet", "score": 0.9, "document_id": 1,
                 "chunk_id": 2, "title": "T"}]

    monkeypatch.setattr(hybrid_search, "hybrid_search", fake_search)
    monkeypatch.setattr(ev, "recent_news_coverage", lambda hours=24: {
        "window_hours": hours, "recent_items": 0, "indexed_items": 0,
        "indexed_documents": 0, "index_rate": 0.0})

    monkeypatch.setattr(sys, "argv", [
        "eval_retrieval.py", "--ids", "2", "--limit", "1",
        "--no-rerank", "--json", "--detail",
    ])
    rc = ev.main()
    data = json.loads(capsys.readouterr().out)
    assert rc in (0, 1)
    assert len(calls) == 1
    assert len(data["details"]) == 1
    assert "top" in data["details"][0]

    monkeypatch.setattr(sys, "argv", ["eval_retrieval.py", "--ids", "999"])
    rc = ev.main()
    err = capsys.readouterr().err
    assert rc == 2
    assert "未知" in err
