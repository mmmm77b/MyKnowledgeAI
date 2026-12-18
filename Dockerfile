# MyKnowledgeAI 后端镜像
FROM python:3.13-slim

WORKDIR /app

# 依赖先装（利用层缓存）
COPY requirements.txt ./
# pip 源：默认清华镜像（国内快）；可用 --build-arg PIP_INDEX_URL=... 换回官方源
ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
RUN pip install --no-cache-dir -i $PIP_INDEX_URL -r requirements.txt

# 代码
COPY backend/ ./backend/
COPY scripts/ ./scripts/

# 数据目录（knowledge.db 运行时会自动建；sources.json 来自 repo）
ENV PYTHONUNBUFFERED=1

EXPOSE 8000

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
