"""评估语料脚本（add_eval_corpus.py）的离线测试：语料唯一、幂等挑选、工作文档场景配套。"""

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_corpus_module():
    path = ROOT / "scripts" / "add_eval_corpus.py"
    spec = importlib.util.spec_from_file_location("add_eval_corpus", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_all_documents_unique_titles_and_nonempty():
    mod = _load_corpus_module()
    docs = mod.all_documents()
    titles = [title for title, _ in docs]
    assert len(docs) >= 26
    assert len(titles) == len(set(titles)), "语料标题必须唯一"
    assert all(isinstance(title, str) and title.strip() for title in titles)
    assert all(isinstance(text, str) and len(text.strip()) >= 100 for _, text in docs)


def test_work_docs_corpus_covers_work_scenarios():
    mod = _load_corpus_module()
    assert len(mod.WORK_DOCS) == 6
    titles = [title for title, _ in mod.WORK_DOCS]
    for expected in ("周会纪要", "README", "需求文档", "ADR-001", "Release Checklist", "复盘"):
        assert any(expected in title for title in titles), f"缺少工作场景语料: {expected}"
    text = "\n".join(content for _, content in mod.WORK_DOCS)
    assert "MKAI_DATA_DIR" in text
    assert "P95" in text
    assert "hit@k" in text


def test_select_new_documents_is_idempotent():
    mod = _load_corpus_module()
    docs = [("A", "正文 A"), ("B", "正文 B"), ("A", "重复标题取第一条")]

    first = mod.select_new_documents(set(), documents=docs)
    assert [title for title, _ in first] == ["A", "B"]
    assert first[0][1] == "正文 A"

    # 第二次运行：标题都已存在 → 不再新增（幂等）
    second = mod.select_new_documents({title for title, _ in first}, documents=docs)
    assert second == []

    # 只补缺失的那一篇
    partial = mod.select_new_documents({"A"}, documents=docs)
    assert [title for title, _ in partial] == ["B"]


def test_work_docs_questions_match_work_corpus_keywords():
    mod = _load_corpus_module()
    data = json.loads((ROOT / "data" / "eval_set.json").read_text(encoding="utf-8"))
    work_items = [it for it in data["items"] if it.get("category") == "work_docs"]
    assert len(work_items) == 8
    corpus_text = "\n".join(content for _, content in mod.WORK_DOCS).lower()
    for it in work_items:
        keywords = it.get("expect_keywords") or []
        assert keywords, f"work_docs 题缺少关键词: {it['question']}"
        assert any(k.lower() in corpus_text for k in keywords), (
            f"work_docs 题的关键词都未出现在工作文档语料中: {it['question']}"
        )
