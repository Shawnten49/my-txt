#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$project_dir"

uvicorn_bin="$project_dir/.venv/bin/uvicorn"
alembic_bin="$project_dir/.venv/bin/alembic"
run_dir="$project_dir/.run"
pid_file="$run_dir/novel-site.pid"
log_file="$run_dir/novel-site.log"
lan_mode=0
host="${NOVEL_HOST:-127.0.0.1}"
port="${NOVEL_PORT:-8000}"

usage() {
  cat <<'EOF'
用法：./start.sh [--lan]

  --lan   监听 0.0.0.0，并输出本机可用的局域网访问地址
  --help  显示帮助
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --lan)
      lan_mode=1
      host="0.0.0.0"
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "未知参数：$1"
      usage
      exit 2
      ;;
  esac
  shift
done

if [[ "$host" == "0.0.0.0" || "$host" == "::" ]]; then
  lan_mode=1
fi

detect_lan_ips() {
  {
    default_interface="$(
      {
        route -n get default 2>/dev/null |
          awk '/interface:/{print $2; exit}'
      } || true
    )"
    if [[ -n "${default_interface:-}" ]]; then
      ipconfig getifaddr "$default_interface" 2>/dev/null || true
    fi
    for interface_name in en0 en1 en2; do
      ipconfig getifaddr "$interface_name" 2>/dev/null || true
    done
    ifconfig 2>/dev/null |
      awk '/inet / && $2 !~ /^127\./ && $2 != "0.0.0.0" {print $2}' ||
      true
  } | awk 'NF && !seen[$0]++'
}

print_access_urls() {
  echo "本机地址：http://127.0.0.1:$port"
  if [[ "$lan_mode" -eq 1 ]]; then
    found_lan_ip=0
    while IFS= read -r lan_ip; do
      if [[ -n "$lan_ip" ]]; then
        found_lan_ip=1
        echo "局域网地址：http://$lan_ip:$port"
      fi
    done < <(detect_lan_ips)
    if [[ "$found_lan_ip" -eq 0 ]]; then
      echo "局域网地址：未检测到局域网 IPv4，请确认设备已连接局域网"
    fi
  elif [[ "$host" != "127.0.0.1" && "$host" != "localhost" ]]; then
    echo "监听地址：http://$host:$port"
  fi
}

if [[ ! -x "$uvicorn_bin" ]]; then
  echo "启动失败：未找到 $uvicorn_bin"
  echo "请先执行：python3 -m venv .venv && .venv/bin/python -m pip install -e '.[dev]'"
  exit 1
fi

mkdir -p "$run_dir"

if [[ -f "$pid_file" ]]; then
  existing_pid="$(tr -d '[:space:]' < "$pid_file")"
  if [[ "$existing_pid" =~ ^[0-9]+$ ]] && kill -0 "$existing_pid" 2>/dev/null; then
    echo "小说网站已经在运行，PID：$existing_pid"
    if [[ "$lan_mode" -eq 1 ]]; then
      echo "如需切换为局域网监听，请先执行 ./stop.sh，再运行 ./start.sh --lan"
    else
      print_access_urls
    fi
    exit 0
  fi
  rm -f "$pid_file"
fi

if /usr/sbin/lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
  echo "启动失败：端口 $port 已被其他进程占用。"
  /usr/sbin/lsof -nP -iTCP:"$port" -sTCP:LISTEN 2>/dev/null || true
  echo "请先关闭占用该端口的进程，或通过 NOVEL_PORT 指定其他端口。"
  exit 1
fi

"$alembic_bin" upgrade head

if [[ "${NOVEL_FOREGROUND:-0}" == "1" ]]; then
  echo "正在以前台模式启动小说网站..."
  printf '%s\n' "$$" > "$pid_file"
  exec "$uvicorn_bin" app.main:app \
    --host "$host" \
    --port "$port"
fi

echo "正在启动小说网站..."
nohup "$uvicorn_bin" app.main:app \
  --host "$host" \
  --port "$port" \
  >> "$log_file" 2>&1 &
server_pid=$!
printf '%s\n' "$server_pid" > "$pid_file"

check_host="$host"
if [[ "$check_host" == "0.0.0.0" ]]; then
  check_host="127.0.0.1"
elif [[ "$check_host" == "::" ]]; then
  check_host="::1"
fi

for _attempt in {1..20}; do
  if ! kill -0 "$server_pid" 2>/dev/null; then
    rm -f "$pid_file"
    echo "启动失败，服务进程已退出。最近日志："
    tail -n 20 "$log_file" || true
    exit 1
  fi

  if curl --silent --fail --max-time 1 "http://$check_host:$port/" >/dev/null 2>&1 &&
    /usr/sbin/lsof -nP -a -p "$server_pid" -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1; then
    echo "小说网站启动成功，PID：$server_pid"
    print_access_urls
    if [[ "$lan_mode" -eq 1 ]]; then
      echo "提示：局域网模式会允许同一网络中的设备访问管理页面，请仅在可信网络使用。"
    fi
    echo "日志：$log_file"
    exit 0
  fi
  sleep 0.25
done

echo "服务进程仍在运行，但页面健康检查未通过，PID：$server_pid"
echo "请检查日志：$log_file"
exit 1

