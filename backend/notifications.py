"""站内通知：automations 跑完 → 一条未读通知（也用 /notifications 接口读）。"""

from backend.database import get_connection


def add(user_id, text):
    """写入站内通知；若配置了 SMTP 顺带推送一封邮件（后台线程，失败不影响落库）。"""
    conn = get_connection()
    try:
        cur = conn.execute(
            "INSERT INTO notifications (user_id, text) VALUES (?, ?)", (user_id, text)
        )
        conn.commit()
        nid = cur.lastrowid
    finally:
        conn.close()
    try:
        from backend import mailer
        mailer.notify(text)
    except Exception:
        pass
    try:
        from backend import apprise_notify
        apprise_notify.notify_async(text)
    except Exception:
        pass
    return nid


def list_notifications(user_id=None, unread_only=False):
    conn = get_connection()
    try:
        sql = "SELECT * FROM notifications"
        args = []
        where = []
        if user_id is not None:
            where.append("user_id = ?")
            args.append(user_id)
        if unread_only:
            where.append("read = 0")
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY id DESC LIMIT 100"
        rows = conn.execute(sql, args).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def unread_count(user_id=None):
    conn = get_connection()
    try:
        if user_id is None:
            row = conn.execute("SELECT COUNT(*) c FROM notifications WHERE read = 0").fetchone()
        else:
            row = conn.execute(
                "SELECT COUNT(*) c FROM notifications WHERE read = 0 AND user_id = ?",
                (user_id,),
            ).fetchone()
        return row["c"] if row else 0
    finally:
        conn.close()


def mark_read(nid, user_id=None):
    conn = get_connection()
    try:
        if user_id is None:
            cur = conn.execute("UPDATE notifications SET read = 1 WHERE id = ?", (nid,))
        else:
            cur = conn.execute(
                "UPDATE notifications SET read = 1 WHERE id = ? AND user_id = ?",
                (nid, user_id),
            )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def mark_all_read(user_id=None):
    conn = get_connection()
    try:
        if user_id is None:
            cur = conn.execute("UPDATE notifications SET read = 1 WHERE read = 0")
        else:
            cur = conn.execute(
                "UPDATE notifications SET read = 1 WHERE read = 0 AND user_id = ?",
                (user_id,),
            )
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()


def delete_notification(nid, user_id=None):
    """删除单条通知；不存在或不属于该用户返回 False。"""
    conn = get_connection()
    try:
        if user_id is None:
            cur = conn.execute("DELETE FROM notifications WHERE id = ?", (nid,))
        else:
            cur = conn.execute(
                "DELETE FROM notifications WHERE id = ? AND user_id = ?", (nid, user_id)
            )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def clear_read(user_id=None):
    """清空已读通知，返回删除条数（未读保留）。"""
    conn = get_connection()
    try:
        if user_id is None:
            cur = conn.execute("DELETE FROM notifications WHERE read = 1")
        else:
            cur = conn.execute(
                "DELETE FROM notifications WHERE read = 1 AND user_id = ?", (user_id,)
            )
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()
