#!/bin/sh
# LLM 对话守护进程：支持文本触发与语音触发
# 文本触发：echo "问题文本" > /tmp/llm_trigger
# 语音触发：touch /tmp/llm_voice_trigger，然后对着音箱说话（录音 15 秒）
# 结果写入 /tmp/llm_answer，WAV 写入 /tmp/llm_client/out.wav
# 白天正常播放：NOAUDIO=""；夜间静默改为 NOAUDIO="-no-audio" 并重启本脚本
LOG=/tmp/llm_client.log
BIN=/opt/llm_client
CFG=/opt/etc/llm_client.json
TRIG=/tmp/llm_trigger
VTRIG=/tmp/llm_voice_trigger
ANS=/tmp/llm_answer
NOAUDIO=""           # 白天正常播放；夜间静默改为 NOAUDIO="-no-audio"
export SSL_CERT_FILE=/opt/certs/ca.pem

echo "$(date): LLM daemon started (text+voice)" >> $LOG
while true; do
    if [ -f "$VTRIG" ]; then
        rm -f "$VTRIG"
        echo "$(date): voice trigger, recording..." >> $LOG
        $BIN -c "$CFG" -voice $NOAUDIO > "$ANS" 2>> "$LOG"
        echo "$(date): voice round done" >> $LOG
    elif [ -f "$TRIG" ]; then
        TEXT=$(cat "$TRIG" 2>/dev/null)
        rm -f "$TRIG"
        [ -z "$TEXT" ] && continue
        echo "$(date): trigger: $TEXT" >> $LOG
        $BIN -c "$CFG" -text "$TEXT" $NOAUDIO > "$ANS" 2>> "$LOG"
        echo "$(date): round done" >> $LOG
    fi
    sleep 0.5
done
