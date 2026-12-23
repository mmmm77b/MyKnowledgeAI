"""GitHub Actions 工作流静态测试（离线，不调用 docker/网络）。"""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"


def _read(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


def _load(name: str) -> dict:
    data = yaml.safe_load(_read(name))
    assert isinstance(data, dict)
    return data


def test_docker_workflow_builds_without_push():
    text = _read("docker.yml")
    assert "docker/build-push-action@" in text
    assert "docker/setup-buildx-action@" in text
    assert "push: false" in text
    assert "load: true" in text
    # 不能出现推送相关动作 / 登录动作
    assert "docker/login-action@" not in text
    assert "push: true" not in text
    assert "import backend.main" in text

    data = _load("docker.yml")
    job = data["jobs"]["build"]
    assert job["runs-on"] == "ubuntu-latest"
    steps = job["steps"]
    build_steps = [s for s in steps if "docker/build-push-action@" in s.get("uses", "")]
    assert len(build_steps) == 1
    assert build_steps[0]["with"]["push"] is False
    assert build_steps[0]["with"]["load"] is True
    assert build_steps[0]["with"]["context"] == "."


def test_docker_workflow_triggers():
    data = _load("docker.yml")
    # YAML 1.1 里裸 on 会被解析成 True
    triggers = data.get("on", data.get(True))
    assert isinstance(triggers, dict)
    assert "push" in triggers and "pull_request" in triggers
    assert "workflow_dispatch" in triggers
    assert triggers["push"]["branches"] == ["main"]
    paths = triggers["push"]["paths"]
    assert "Dockerfile" in paths
    assert "requirements.txt" in paths
    assert ".github/workflows/docker.yml" in paths
    assert data["permissions"]["contents"] == "read"


def test_test_workflow_has_no_duplicate_docker_job():
    data = _load("test.yml")
    jobs = data["jobs"]
    assert "docker-build" not in jobs
    assert set(jobs) == {"test"}
    steps_text = _read("test.yml")
    assert "docker build" not in steps_text
    assert "python -m pytest tests -q" in steps_text
    assert "node --test tests/frontend/*.mjs" in steps_text


def test_workflows_have_basic_structure():
    files = sorted(WORKFLOWS.glob("*.yml"))
    assert {p.name for p in files} >= {"test.yml", "docker.yml"}
    for path in files:
        data = _load(path.name)
        assert "name" in data, path.name
        assert data.get("on", data.get(True)), path.name
        assert isinstance(data.get("jobs"), dict) and data["jobs"], path.name
