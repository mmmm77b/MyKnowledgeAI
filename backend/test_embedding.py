import json

from backend.database import get_connection

conn = get_connection()
cursor = conn.cursor()

# 查询所有知识片段
cursor.execute("""
    SELECT id, document_id, content, embedding
    FROM chunks
    ORDER BY id DESC
""")

rows = cursor.fetchall()
conn.close()

if not rows:
    print("数据库中没有知识片段")
else:
    for row in rows:
        vector = (
            json.loads(row["embedding"])
            if row["embedding"]
            else []
        )

        print("-" * 50)
        print("知识片段 ID：", row["id"])
        print("文档 ID：", row["document_id"])
        print("片段内容：", row["content"][:50])
        print("向量维度：", len(vector))
        print("向量前 5 个数：", vector[:5])

        if len(vector) == 1024:
            print("状态：向量保存成功")
        elif not vector:
            print("状态：尚未生成向量")
        else:
            print("状态：向量维度异常")

