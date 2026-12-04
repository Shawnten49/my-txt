#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
pid_file="$project_dir/.run/novel-site.pid"

if [[ ! -f "$pid_file" ]]; then
  echo "小说网站未在运行：没有找到 PID 文件"
  exit 0
fi

server_pid="$(tr -d '[:space:]' < "$pid_file")"
if [[ ! "$server_pid" =~ ^[0-9]+$ ]]; then
  echo "PID 文件内容无效，已删除：$pid_file"
  rm -f "$pid_file"
  exit 1
fi

if ! kill -0 "$server_pid" 2>/dev/null; then
  echo "服务进程不存在，已清理旧 PID 文件"
  rm -f "$pid_file"
  exit 0
fi

server_command="$(ps -p "$server_pid" -o command= 2>/dev/null || true)"
if [[ "$server_command" != *"uvicorn"* || "$server_command" != *"app.main:app"* ]]; then
  echo "拒绝关闭 PID $server_pid：该进程不是本小说网站服务"
  exit 1
fi

echo "正在关闭小说网站，PID：$server_pid"
kill -TERM "$server_pid"

for _attempt in {1..20}; do
  if ! kill -0 "$server_pid" 2>/dev/null; then
    rm -f "$pid_file"
    echo "小说网站已关闭"
    exit 0
  fi
  sleep 0.25
done

echo "关闭超时，服务仍在运行，PID：$server_pid"
exit 1

