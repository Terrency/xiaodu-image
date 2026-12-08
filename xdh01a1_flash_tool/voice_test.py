#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""voice_test.py - XDH-01-A1 真人语音对话一键测试（PC 端，串口驱动）。

时序完全由你掌握：脚本倒数 3 秒后触发设备录音，听到「现在说话」就对着音箱讲。
脚本会自动等待一整轮（录音 -> Whisper -> Chat -> TTS -> 播放）结束并打印结果。

前置条件：
  1. 串口 COM3 已接好，设备已开机联网
  2. /opt/etc/llm_daemon.sh 正在运行，且 NOAUDIO=""（白天可播放）
  3. /opt/etc/llm_client.json 里 record_secs 已设为 15
  4. 设备有 AEC，喇叭声会被麦克风抵消 —— 必须真人说话，不能用音箱/手机外放代替

用法：
  python voice_test.py                    # 连续多轮语音测试
  python voice_test.py --once             # 只跑一轮
  python voice_test.py --mic 2            # 只做麦克风自检（录 4 秒看电平；本机麦克风在设备 2）
  python voice_test.py --text "今天天气怎么样"   # 文本触发（不出声也能验证 TTS/播放）
  python voice_test.py --port COM4        # 串口不是 COM3 时

注意：本脚本运行期间独占串口，请关闭其他串口终端。
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rlogin_shell import RloginShell

LOG = '/tmp/llm_client.log'
ANS = '/tmp/llm_answer'
DAEMON_LOG_TAIL = 80


def dev(sh, cmd, idle=1.2):
    """设备命令；输出走 stderr，避免 rlogin 的 stdout 不回显问题。"""
    return sh.cmd(cmd, idle=idle)


def check_ready(sh):
    out = dev(sh, 'ps | grep llm_daemon | grep -v grep 1>&2; '
                  'echo "--- ver ---" 1>&2; /opt/llm_client -v 1>&2; '
                  'echo "--- cfg ---" 1>&2; grep -E "record_secs|record_dev|record_rate" /opt/etc/llm_client.json 1>&2; '
                  'echo "--- noaudio ---" 1>&2; grep "^NOAUDIO=" /opt/etc/llm_daemon.sh 1>&2', idle=2.5)
    print(out.strip())
    if 'llm_daemon.sh' not in out:
        print('[错误] 守护进程没在跑，请先执行 /opt/etc/start_llm.sh start 或重启设备')
        return False
    if 'NOAUDIO=""' not in out:
        print('[警告] daemon 仍是 NOAUDIO="-no-audio"，本轮不会出声！')
    if 'record_dev' not in out:
        print('[提示] 配置里没有 record_dev，客户端将用默认值 2（PDM 麦克风）')
    return True


def mic_check(sh, dev_no, secs=4):
    """录音并报告峰值，用于确认麦克风通道真的能收到声音（需要你说话）。"""
    print('\n麦克风自检：录 %d 秒，请现在对着音箱说话（说任意内容）...' % secs)
    dev(sh, 'rm -f /tmp/wb_mic.wav', idle=0.6)
    dev(sh, '/usr/bin/tinycap /tmp/wb_mic.wav -D 0 -d %d -c 1 -r 16000 -b 16 -t %d '
            '>/dev/null 2>&1; echo cap_done 1>&2' % (dev_no, secs), idle=secs + 4)
    out = dev(sh, "od -An -v -td2 -j44 /tmp/wb_mic.wav | awk "
                  "'{for(i=1;i<=NF;i++){v=$i<0?-$i:$i; if(v>m)m=v; s+=v; n++; if(v>300)a++}} "
                  "END{if(n)printf \"n=%d max=%d avg=%.0f over300=%d\\n\", n,m,s/n,a; else print \"no data\"}' 1>&2",
              idle=4.0)
    print('  电平统计: %s' % out.strip())
    if 'max=' in out:
        try:
            mx = int(out.split('max=')[1].split()[0])
        except Exception:
            mx = -1
        if mx < 30:
            print('  [失败] 峰值 %d，这个通道没有声音输入。换 -d 试（0/1/2），本机麦克风在 2。' % mx)
        else:
            print('  [正常] 峰值 %d，麦克风通道可用。' % mx)


def run_round(sh, secs, text=None):
    """触发一轮并等待结束，返回 (是否完成, 输出文本)。"""
    mark = 'WB_VOICE_%d' % int(time.time() * 1000)
    # 关键：必须用 raw_cmd。cmd() 会自动追加 1>&2，会把 > / >> 重定向覆盖掉。
    sh.raw_cmd('echo "%s" >> %s' % (mark, LOG), idle=0.6)
    if text:
        sh.raw_cmd("echo '%s' > /tmp/llm_trigger" % text.replace("'", ""), idle=0.6)
        print('[文本触发] %s' % text)
    else:
        sh.raw_cmd('touch /tmp/llm_voice_trigger', idle=0.6)
        print('[录音中] 现在开始说话！约 %d 秒，说完稍等...' % secs)

    deadline = time.time() + 150
    while time.time() < deadline:
        time.sleep(1.5)
        log = dev(sh, 'tail -%d %s 1>&2' % (DAEMON_LOG_TAIL, LOG), idle=1.0)
        if mark in log:
            tail = log.split(mark, 1)[1]
            if 'round done' in tail or 'voice round done' in tail:
                ans = dev(sh, 'cat %s 1>&2' % ANS, idle=1.5)
                return True, (tail + '\n===== 客户端输出 =====\n' + ans)
            # 提前暴露常见失败
            if '录音是全静音' in tail:
                return False, ('录音是全静音 —— 麦克风通道不对（record_dev 应指向真实麦克风）\n' + tail)
            if 'STT 失败' in tail:
                return False, ('STT 请求失败（网络抖动或服务不可用）\n' + tail)
            if '未识别到语音内容' in tail:
                ans = dev(sh, 'cat %s 1>&2' % ANS, idle=1.5)
                return False, ('Whisper 没识别到内容（可能没说话 / 声音太小 / 被 AEC 抵消）\n' + ans)
    return False, '超时：150 秒内未结束，请检查 %s' % LOG


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', default='COM3')
    ap.add_argument('--secs', type=int, default=15, help='提示用的录音秒数，实际由设备配置决定')
    ap.add_argument('--once', action='store_true', help='只跑一轮')
    ap.add_argument('--text', default='', help='用文本触发代替语音输入')
    ap.add_argument('--mic', type=int, default=None,
                    help='只做麦克风自检，录 4 秒并报告电平（参数为 ALSA 采集设备号，本机麦克风是 2）')
    args = ap.parse_args()

    sh = RloginShell(args.port, quiet=True)
    try:
        dev(sh, 'echo 0 0 0 0 > /proc/sys/kernel/printk', idle=0.6)
        print('=' * 60)
        print('XDH-01-A1 语音对话测试')
        print('=' * 60)
        if not check_ready(sh):
            return
        if args.mic is not None:
            mic_check(sh, args.mic)
            return

        n = 0
        while True:
            n += 1
            print('\n---------- 第 %d 轮 ----------' % n)
            if not args.text:
                print('准备：把嘴靠近音箱，倒数结束后立刻说话。')
                for i in (3, 2, 1):
                    print('  %d ...' % i, flush=True)
                    time.sleep(1)
            ok, result = run_round(sh, args.secs, args.text or None)
            print('\n' + result.strip())
            print('\n>>> ' + ('本轮完成，音箱应该已经回答。' if ok else '本轮未成功。'))

            if args.once or args.text:
                break
            try:
                again = input('\n再来一轮？[y/N] ').strip().lower()
            except EOFError:
                break
            if again not in ('y', 'yes'):
                break
        print('\n测试结束。')
    finally:
        sh.s.close()


if __name__ == '__main__':
    main()
