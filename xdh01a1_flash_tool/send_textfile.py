#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""send_textfile.py - 通过串口发送小文本文件到设备（cat 流式接收 + md5 校验）。

用法: python send_textfile.py --port COM3 --local llm_client/llm_client.json --remote /opt/etc/llm_client.json
"""
import argparse, serial, time, hashlib, re
from rlogin_shell import RloginShell


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--local", required=True)
    ap.add_argument("--remote", required=True)
    args = ap.parse_args()

    raw = open(args.local, "rb").read()
    md5local = hashlib.md5(raw).hexdigest()
    print("[PC] %d B, MD5=%s" % (len(raw), md5local), flush=True)

    sh = RloginShell(args.port, quiet=True)
    if not sh.login():
        print("[FAIL] 登录失败"); return
    sh.cmd("echo 0 0 0 0 > /proc/sys/kernel/printk 2>/dev/null")
    sh.cmd("killall udhcpc 2>/dev/null")
    # mkdir 目标目录
    parent = args.remote.rsplit("/", 1)[0]
    sh.cmd("mkdir -p %s" % parent, idle=0.6)

    # cat 流式接收（保持 echo）
    sh.s.reset_input_buffer()
    sh.s.write(("cat > %s\n" % args.remote).encode()); time.sleep(0.3)
    sh.s.read(4096)
    # 逐行发送，每行后小停顿
    text = raw.decode("utf-8", "replace")
    # splitlines() 保留每行内容(不含换行)，逐行加单个 \n 重建，与原文一致
    for line in text.splitlines():
        sh.s.write((line + "\n").encode()); sh.s.flush(); time.sleep(0.02)
    # 若原文无结尾换行，splitlines 也不会多产生行，这里不额外补
    time.sleep(0.3); sh.s.write(b"\x04"); time.sleep(0.5); sh.s.read(4096)

    # 校验
    r = sh.cmd("echo TMD5=$(md5sum %s | cut -d' ' -f1); echo TSIZE=$(wc -c < %s)" % (
        args.remote, args.remote), idle=1.2)
    print(r, flush=True)
    m = re.search(r"TMD5=([0-9a-f]{32})", r)
    print("[OK] 文本传输成功" if m and m.group(1) == md5local else "[FAIL] MD5 不匹配(本地=%s)" % md5local, flush=True)
    sh.close()


if __name__ == "__main__":
    main()
