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
    ]

    result = ev.summarize_by_category(details, k=3)

    assert result["article_facts"]["hit_at_k"] == 1.0
    assert result["technical_reference"]["hit_at_k"] == 0.0
    assert result["out_of_scope"]["negative_leaked"] == 1
    assert result["out_of_scope"]["negative_leak_rate"] == 0.5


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
    assert len(data["items"]) >= 5
    assert Counter(item.get("category") for item in data["items"]) == {
        "article_facts": 30,
        "technical_reference": 36,
        "out_of_scope": 10,
    }
    for it in data["items"]:
        assert it.get("question")
        assert it.get("category") in {"article_facts", "technical_reference", "out_of_scope"}
        # 正例要有 expect_keywords；负例（negative=true）要有 forbidden_keywords
        if it.get("negative"):
            assert it.get("forbidden_keywords")
        else:
            assert it.get("expect_keywords")
