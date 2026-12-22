"""requirements.txt 依赖版本锁定检查（round 67）。"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_requirements_are_pinned():
    lines = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    reqs = [l.strip() for l in lines if l.strip() and not l.strip().startswith("#")]
    assert reqs
    for r in reqs:
        assert "==" in r, f"未锁版本: {r}"
