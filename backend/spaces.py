"""知识空间（多知识库）：spaces CRUD + 文档归属 + 过滤辅助。

约定：
- documents.space_id = 0 表示「未分组」（默认知识库，无需预先创建）；
- spaces 表按 user_id 隔离，同一用户下空间名唯一；
- 删除空间不删文档，只把空间内文档移回未分组（space_id=0）。
"""

from backend.database import get_connection

UNGROUPED_SPACE_ID = 0
UNGROUPED_LABEL = "未分组"
MAX_NAME_LEN = 40
MAX_DESC_LEN = 200


def _clean_name(name):
    value = str(name or "").strip()
    if not value:
        raise ValueError("知识空间名称不能为空")
    if len(value) > MAX_NAME_LEN:
        raise ValueError(f"知识空间名称不能超过 {MAX_NAME_LEN} 个字符")
    return value


def _clean_description(description):
    value = str(description or "").strip()
    if len(value) > MAX_DESC_LEN:
        raise ValueError(f"知识空间说明不能超过 {MAX_DESC_LEN} 个字符")
    return value


def _space_row(row):
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "name": row["name"],
        "description": row["description"] or "",
        "created_at": row["created_at"],
        "document_count": row["document_count"] if "document_count" in row.keys() else 0,
    }


def _name_exists(conn, user_id, name, exclude_id=None):
    sql = "SELECT id FROM spaces WHERE user_id = ? AND name = ?"
    args = [user_id, name]
    if exclude_id is not None:
        sql += " AND id != ?"
        args.append(exclude_id)
    return conn.execute(sql, args).fetchone() is not None


def list_spaces(user_id=None):
    """列出当前用户的知识空间（带文档数，按 id 升序）。"""
    conn = get_connection()
    try:
        sql = """
            SELECT s.id, s.user_id, s.name, s.description, s.created_at,
                   (SELECT COUNT(*) FROM documents d
                    WHERE d.space_id = s.id AND d.user_id = s.user_id)
                       AS document_count
            FROM spaces s
        """
        args = []
        if user_id is not None:
            sql += " WHERE s.user_id = ?"
            args.append(user_id)
        sql += " ORDER BY s.id"
        rows = conn.execute(sql, args).fetchall()
    finally:
        conn.close()
    return [_space_row(row) for row in rows]


def ungrouped_count(user_id=None):
    """未分组（space_id=0）文档数。"""
    conn = get_connection()
    try:
        sql = "SELECT COUNT(*) AS c FROM documents WHERE COALESCE(space_id, 0) = 0"
        args = []
        if user_id is not None:
            sql += " AND user_id = ?"
            args.append(user_id)
        row = conn.execute(sql, args).fetchone()
        return int(row["c"] or 0) if row else 0
    finally:
        conn.close()


def get_space(space_id, user_id=None):
    """取一个知识空间（含文档数）；不存在/不属于该用户返回 None。"""
    conn = get_connection()
    try:
        sql = """
            SELECT s.id, s.user_id, s.name, s.description, s.created_at,
                   (SELECT COUNT(*) FROM documents d
                    WHERE d.space_id = s.id AND d.user_id = s.user_id)
                       AS document_count
            FROM spaces s WHERE s.id = ?
        """
        args = [space_id]
        if user_id is not None:
            sql += " AND s.user_id = ?"
            args.append(user_id)
        row = conn.execute(sql, args).fetchone()
    finally:
        conn.close()
    return _space_row(row) if row else None


def create_space(name, description="", user_id=None):
    """新建知识空间；名称非法或重名抛 ValueError。"""
    name = _clean_name(name)
    description = _clean_description(description)
    conn = get_connection()
    try:
        if _name_exists(conn, user_id, name):
            raise ValueError("知识空间名称已存在")
        try:
            cur = conn.execute(
                "INSERT INTO spaces (user_id, name, description) VALUES (?, ?, ?)",
                (user_id, name, description),
            )
            conn.commit()
        except Exception as exc:
            conn.rollback()
            raise ValueError("知识空间名称已存在") from exc
        space_id = cur.lastrowid
    finally:
        conn.close()
    return get_space(space_id, user_id=user_id)


def update_space(space_id, name=None, description=None, user_id=None):
    """修改知识空间名称/说明；不存在返回 None，名称非法/重名抛 ValueError。"""
    fields = []
    args = []
    if name is not None:
        clean = _clean_name(name)
        fields.append("name = ?")
        args.append(clean)
    if description is not None:
        fields.append("description = ?")
        args.append(_clean_description(description))
    conn = get_connection()
    try:
        sql = "SELECT id FROM spaces WHERE id = ?"
        find_args = [space_id]
        if user_id is not None:
            sql += " AND user_id = ?"
            find_args.append(user_id)
        if conn.execute(sql, find_args).fetchone() is None:
            return None
        if name is not None and _name_exists(conn, user_id, clean, exclude_id=space_id):
            raise ValueError("知识空间名称已存在")
        if fields:
            sql = "UPDATE spaces SET " + ", ".join(fields) + " WHERE id = ?"
            upd_args = args + [space_id]
            if user_id is not None:
                sql += " AND user_id = ?"
                upd_args.append(user_id)
            conn.execute(sql, upd_args)
            conn.commit()
    finally:
        conn.close()
    return get_space(space_id, user_id=user_id)


def delete_space(space_id, user_id=None):
    """删除知识空间：其中文档移回未分组。不存在/不属于该用户返回 False。"""
    conn = get_connection()
    try:
        sql = "SELECT id FROM spaces WHERE id = ?"
        args = [space_id]
        if user_id is not None:
            sql += " AND user_id = ?"
            args.append(user_id)
        if conn.execute(sql, args).fetchone() is None:
            return False
        conn.execute("UPDATE documents SET space_id = 0 WHERE space_id = ?", (space_id,))
        conn.execute("DELETE FROM spaces WHERE id = ?", (space_id,))
        conn.commit()
        return True
    finally:
        conn.close()


def set_document_space(document_id, space_id, user_id=None):
    """把文档归到某个知识空间（space_id=0 表示移回未分组）。

    返回 {"document_id", "space_id"}；文档不存在返回 None；
    目标空间不存在抛 ValueError。
    """
    try:
        space_id = int(space_id)
    except (TypeError, ValueError):
        raise ValueError("space_id 必须是整数")
    if space_id < 0:
        raise ValueError("space_id 不能为负")
    conn = get_connection()
    try:
        sql = "SELECT id FROM documents WHERE id = ?"
        args = [document_id]
        if user_id is not None:
            sql += " AND user_id = ?"
            args.append(user_id)
        if conn.execute(sql, args).fetchone() is None:
            return None
        if space_id > UNGROUPED_SPACE_ID:
            space_sql = "SELECT id FROM spaces WHERE id = ?"
            space_args = [space_id]
            if user_id is not None:
                space_sql += " AND user_id = ?"
                space_args.append(user_id)
            if conn.execute(space_sql, space_args).fetchone() is None:
                raise ValueError("知识空间不存在")
        conn.execute(
            "UPDATE documents SET space_id = ? WHERE id = ?", (space_id, document_id)
        )
        conn.commit()
    finally:
        conn.close()
    return {"document_id": document_id, "space_id": space_id}
