# MyKnowledgeAI 后端镜像
FROM python:3.13-slim

WORKDIR /app

# 依赖先装（利用层缓存）
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# 代码
COPY backend/ ./backend/
COPY scripts/ ./scripts/

# 数据目录（knowledge.db 运行时会自动建；sources.json 来自 repo）
ENV PYTHONUNBUFFERED=1

EXPOSE 8000

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
