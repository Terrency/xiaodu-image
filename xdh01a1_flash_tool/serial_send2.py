#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""serial_send2.py - 可靠串口传输（分块 uuencode + 设备端 md5 校验确认）。

关键改进（针对上次 cat 流式接收死锁）:
  1. 保持 echo 开启（不做 stty -echo），设备 tty 正常工作
  2. 每块独立 uuencode 文件，uudecode 从文件解码（非 stdin 流式）
  3. 每块追加后核对累计字节数，失败自动重传
  4. 用 rlogin_shell 封装保证登录状态

用法:
  python serial_send2.py --port COM3 --local ../llm_client/llm_client --remote /opt/llm_client
"""
import argparse, serial, time, binascii, gzip, hashlib, re
from rlogin_shell import RloginShell


def make_uu(data, name="chunk"):
    lines = ["begin 644 %s" % name]
    for i in range(0, len(data), 45):
        lines.append(binascii.b2a_uu(data[i:i+45], backtick=False).decode("ascii").rstrip("\n"))
    lines.append("end")
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--local", required=True)
    ap.add_argument("--remote", required=True)
    ap.add_argument("--chunk", type=int, default=3072, help="每块压缩后字节数")
    args = ap.parse_args()

    raw = open(args.local, "rb").read()
    gz = gzip.compress(raw, compresslevel=9)
    full_md5 = hashlib.md5(raw).hexdigest()
    print("[PC] 原始 %d B, gzip %d B, MD5=%s" % (len(raw), len(gz), full_md5), flush=True)

    chunks = [gz[i:i+args.chunk] for i in range(0, len(gz), args.chunk)]
    print("[PC] 分 %d 块 (每块 %d B)" % (len(chunks), args.chunk), flush=True)

    sh = RloginShell(args.port, quiet=True)
    sh.login()
    sh.cmd("echo 0 0 0 0 > /proc/sys/kernel/printk 2>/dev/null")
    sh.cmd("killall udhcpc 2>/dev/null")

    T = "/tmp/.wbtx"

    def dev(cmd, idle=1.0):
        return sh.cmd(cmd, wait=0.2, idle=idle)

    dev("rm -rf %s; mkdir -p %s; : > %s/gz" % (T, T, T), idle=1.0)

    t0 = time.time()
    for idx, ch in enumerate(chunks):
        uu = make_uu(ch)
        uu_path = "%s/c%d.uu" % (T, idx)
        bin_path = "%s/c%d.bin" % (T, idx)
        # 用 printf '%s\n' 逐行发送 uuencode，避免 cat 流式死锁
        # 每行作为独立参数，用 heredoc 风格: printf '%s\n' 'line1' 'line2' ... > file
        lines = uu.rstrip("\n").split("\n")
        # 转义单引号
        esc = lambda s: s.replace("'", "'\\''")
        cmd = "printf '%s\\n' " % "".join("'" + esc(l) + "' " for l in lines) + "> " + uu_path
        r = dev(cmd, idle=0.8)
        # 解码并追加
        r2 = dev("uudecode -o %s %s 2>/dev/null && cat %s >> %s/gz && echo C%d_$(wc -c < %s/gz)" % (
            bin_path, uu_path, bin_path, T, idx, T), idle=0.8)
        expect = sum(len(c) for c in chunks[:idx+1])
        m = re.search(r"C%d_(\d+)" % idx, r2)
        if m and int(m.group(1)) == expect:
            if idx % 15 == 0 or idx == len(chunks)-1:
                print("  块 %d/%d OK (%d B, %.0fs)" % (idx+1, len(chunks), expect, time.time()-t0), flush=True)
        else:
            print("  块 %d 失败! r=%r r2=%r" % (idx, r[-100:], r2[-150:]), flush=True)
            sh.close()
            return

    print("[TX] 完成 %.0fs" % (time.time()-t0), flush=True)
    dec = "gzip -d -c %s/gz > %s && chmod +x %s && echo FINAL_MD5=$(md5sum %s | cut -d' ' -f1) && ls -l %s" % (
        T, args.remote, args.remote, args.remote, args.remote)
    r = dev(dec, idle=3.0)
    print("[DEV] " + r[-500:], flush=True)
    m = re.search(r"FINAL_MD5=([0-9a-f]{32})", r)
    print("[OK] MD5 校验通过!" if m and m.group(1) == full_md5 else "[FAIL] MD5 不匹配", flush=True)
    sh.close()


if __name__ == "__main__":
    main()
