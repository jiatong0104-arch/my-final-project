# 燭光家教網的正式環境映像檔：web、worker、video、beat 四個服務共用同一個映像檔，只是啟動指令不同
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    PATH="/opt/venv/bin:$PATH"

# uv：和本機一樣用 uv 安裝套件，版本照 uv.lock 鎖定
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv

# ffmpeg：把老師上傳的試教影片壓成 720p
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 先只複製套件清單再安裝：程式碼改了、套件沒改時，這一層可以沿用快取，重新 build 比較快
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY . .

# 不用 root 執行；/app/data 放 SQLite 資料庫與 Beat 的排程紀錄（由 docker-compose 掛載成資料卷）
RUN useradd --create-home --uid 1000 app \
    && mkdir -p /app/data /app/staticfiles \
    && chown -R app:app /app
USER app

EXPOSE 8000
