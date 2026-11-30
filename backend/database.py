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
# 直接运行本文件时执行建表
if __name__ == "__main__":
    init_db()
