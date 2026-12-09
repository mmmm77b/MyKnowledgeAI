"""收录任务状态落库（ingest_tasks）的测试，全部离线。"""

from backend import hotspot


def test_task_roundtrip_and_note_serialization(test_db):
    item_id = 42
    # 初始：未知
    assert hotspot.ingest_status(item_id)["unknown"] is True

    hotspot._write_task(item_id, running=True, chunks=0, note=None, started_at="t0")
    state = hotspot.ingest_status(item_id)
    assert state["running"] is True
    assert state["note"] is None

    # note 是 dict，写进去要能 json 序列化、读出来能反序列化
    hotspot._write_task(
        item_id, running=False, note={"tldr": "摘要"}, chunks=3, finished_at="t1"
    )
    state = hotspot.ingest_status(item_id)
    assert state["running"] is False
    assert state["note"] == {"tldr": "摘要"}
    assert state["chunks"] == 3


def test_recover_marks_stale_running_as_failed(test_db):
    hotspot._write_task(1, running=True, started_at="t0")
    hotspot._write_task(2, running=False, started_at="t0")

    n = hotspot.recover_ingest_tasks()

    assert n == 1
    assert hotspot.ingest_status(1)["running"] is False
    assert hotspot.ingest_status(1)["error"] != ""   # 有明确提示
    assert hotspot.ingest_status(2)["error"] == ""
