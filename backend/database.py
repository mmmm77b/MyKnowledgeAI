# 导入sqlite3，Python自带轻量关系型数据库
import sqlite3
# Path用于跨平台路径管理，自动适配Windows、Linux、macOS路径写法
from pathlib import Path
# 获取当前文件的上一级目录，也就是项目根目录
BASE_DIR = Path(__file__).resolve().parent.parent
# 定义存放数据的文件夹路径
DATA_DIR = BASE_DIR / "data"
# 文件夹不存在则新建，已存在不会报错
DATA_DIR.mkdir(exist_ok=True)
# sqlite数据库文件完整路径
DB_PATH = DATA_DIR / "knowledge.db"
def get_connection():
    """获取数据库连接
    row_factory=sqlite3.Row：支持通过字段名读取数据，类似字典
    """
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn
def init_db():
    """初始化数据库"""
    with get_connection() as conn:

        # 创建文档表
        conn.execute("""
            CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT NOT NULL,
                content TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # 创建知识片段表
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chunks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                document_id INTEGER NOT NULL,
                chunk_index INTEGER NOT NULL,
                content TEXT NOT NULL,
                embedding TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (document_id)
                    REFERENCES documents(id)
                    ON DELETE CASCADE
            )
        """)
        # 检查 chunks 表是否已经存在 embedding 字段
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(chunks)")
        columns = [row["name"] for row in cursor.fetchall()]

        # 如果不存在，就自动添加
        if "embedding" not in columns:
            cursor.execute("ALTER TABLE chunks ADD COLUMN embedding TEXT")
            print("已为 chunks 表添加 embedding 字段")

        # 热点采集用到的字段：文档来源、标题、结构化笔记
        _ensure_column(conn, "documents", "source_url", "TEXT")
        _ensure_column(conn, "documents", "title", "TEXT")
        _ensure_column(conn, "documents", "summary", "TEXT")

        # 采集源状态表：记录每个源最后用的后端、健康情况
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                weight REAL DEFAULT 1.0,
                backend TEXT,
                ok INTEGER,
                latency_ms INTEGER,
                last_run_at TEXT,
                last_error TEXT
            )
        """)

        # 抓到的条目。同一篇文章可能出现在多个源，
        # 所以 url_hash 不唯一，靠聚类做"多源佐证"。
        conn.execute("""
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id TEXT NOT NULL,
                external_id TEXT NOT NULL,
                title TEXT NOT NULL,
                url TEXT NOT NULL,
                url_hash TEXT NOT NULL,
                title_simhash TEXT,
                summary TEXT,
                published_at TEXT NOT NULL,
                engagement REAL DEFAULT 0,
                document_id INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (source_id, external_id)
            )
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_items_url_hash ON items(url_hash)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_items_published ON items(published_at)"
        )


def _ensure_column(conn, table, column, ddl):
    """SQLite 没有 ADD COLUMN IF NOT EXISTS，自己查一下再补。"""
    columns = [row["name"] for row in conn.execute(f"PRAGMA table_info({table})")]
    if column not in columns:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        print(f"已为 {table} 表添加 {column} 字段")
# 直接运行本文件时执行建表
if __name__ == "__main__":
    init_db()
