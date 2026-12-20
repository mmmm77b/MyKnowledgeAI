"""评估集打分逻辑的测试（不联网）。"""

import importlib.util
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


def test_eval_set_file_is_valid(ev):
    data = ev.load_eval_set(ROOT / "data" / "eval_set.json")
    assert len(data["items"]) >= 5
    for it in data["items"]:
        assert it.get("question")
        # 正例要有 expect_keywords；负例（negative=true）要有 forbidden_keywords
        if it.get("negative"):
            assert it.get("forbidden_keywords")
        else:
            assert it.get("expect_keywords")
