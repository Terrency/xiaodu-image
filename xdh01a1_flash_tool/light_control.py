#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""light_control.py - 探测并控制 XDH-01-A1 状态灯（停止闪烁 / 常亮）。

小度音箱灯效通常由以下之一控制：
  A) sysfs: /sys/class/leds/*/brightness 与 trigger
  B) duer 灯效服务进程（kill 后停闪）
  C) 自定义 /sys 或 /proc 节点 / 设备节点（需从 duer 脚本推断）

用法:
  python light_control.py --port COM3 --probe   # 只探测，不改动
  python light_control.py --port COM3 --steady  # 尝试让灯常亮/停闪
  python light_control.py --port COM3 --off     # 关灯
"""
import argparse, sys
from rlogin_shell import RloginShell


def probe(sh):
    lines = [
        "echo '--- sysfs leds ---'",
        "ls -la /sys/class/leds/ 2>&1 | head -30",
        "echo '--- trigger/brightness ---'",
        "for d in /sys/class/leds/*; do echo DIR=$d; cat $d/trigger 2>/dev/null; cat $d/brightness 2>/dev/null; done",
        "echo '--- duer led/light procs ---'",
        "ps | grep -iE 'led|light|effect|duer' | grep -v grep",
        "echo '--- /opt/duer scripts with led ---'",
        "grep -rilE 'led|light' /opt/duer/*.sh 2>/dev/null | head",
        "echo '--- sysfs misc ---'",
        "find /sys -maxdepth 4 -iname '*led*' 2>/dev/null | head -30",
    ]
    for c in lines:
        print("=== " + c + " ===")
        print(sh.cmd(c, idle=1.0), flush=True)


def steady(sh):
    # 方式 A：写 sysfs，设 trigger=none，brightness=最大（常亮）
    print("[A] sysfs 常亮尝试", flush=True)
    cmds = [
        "for d in /sys/class/leds/*; do echo none > $d/trigger 2>/dev/null; echo 255 > $d/brightness 2>/dev/null; done",
        "echo DONE_A",
    ]
    for c in cmds:
        print(sh.cmd(c, idle=0.8), flush=True)


def off(sh):
    print("[OFF] 关灯尝试", flush=True)
    cmds = [
        "for d in /sys/class/leds/*; do echo none > $d/trigger 2>/dev/null; echo 0 > $d/brightness 2>/dev/null; done",
        "echo DONE_OFF",
    ]
    for c in cmds:
        print(sh.cmd(c, idle=0.8), flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--steady", action="store_true")
    ap.add_argument("--off", action="store_true")
    args = ap.parse_args()

    sh = RloginShell(args.port, quiet=True)
    if not sh.login():
        print("[FAIL] rlogin 登录失败"); sys.exit(1)
    print("[OK] 已登录", flush=True)
    sh.cmd("echo 0 0 0 0 > /proc/sys/kernel/printk 2>/dev/null")

    if args.probe:
        probe(sh)
    elif args.steady:
        steady(sh)
    elif args.off:
        off(sh)
    else:
        print("请指定 --probe / --steady / --off")
    sh.close()


if __name__ == "__main__":
    main()
