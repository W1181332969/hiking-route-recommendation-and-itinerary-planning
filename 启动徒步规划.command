#!/bin/zsh
set -eu
cd "$(dirname "$0")/backend"
if [[ ! -x .venv/bin/python ]]; then
  if ! command -v uv >/dev/null; then
    echo "请先根据 README 安装 uv，或使用已配置的项目目录。"
    exit 1
  fi
  uv sync --locked
fi
echo '请在浏览器中打开 http://127.0.0.1:8011/ ，按 Ctrl+C 结束。'
exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8011
