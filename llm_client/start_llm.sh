#!/bin/sh
# LLM 客户端启动脚本（由 /opt/etc/optinit 调用）
# 设计：后台常驻，检测 /tmp/llm_trigger 文件出现则执行一轮对话
# 触发方式：可通过串口 echo 1 > /tmp/llm_trigger，或后续接物理按键

LOG=/tmp/llm_client.log
BIN=/opt/llm_client
CFG=/opt/etc/llm_client.json
export SSL_CERT_FILE=/opt/certs/ca.pem

case "$1" in
  start)
    # 防止重复启动
    if [ -f /tmp/llm_daemon.pid ] && kill -0 $(cat /tmp/llm_daemon.pid) 2>/dev/null; then
        echo "LLM daemon already running"
        exit 0
    fi
    setsid sh /opt/etc/llm_daemon.sh >/dev/null 2>&1 &
    echo $! > /tmp/llm_daemon.pid
    echo "LLM daemon started pid=$!"
    ;;
  stop)
    [ -f /tmp/llm_daemon.pid ] && kill $(cat /tmp/llm_daemon.pid) 2>/dev/null
    rm -f /tmp/llm_daemon.pid
    echo "LLM daemon stopped"
    ;;
  once)
    # 前台执行一轮语音对话（调试用，静默不播放）
    $BIN -c "$CFG" -voice -no-audio
    ;;
  *)
    echo "Usage: $0 {start|stop|once}"
    ;;
esac
