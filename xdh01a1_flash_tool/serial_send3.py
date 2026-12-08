#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""serial_send3.py - 串口传输（cat 流式接收 + 分块 md5 确认）。

用法: python serial_send3.py --port COM3 --local ../llm_client/hello_min --remote /opt/hello_min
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
    ap.add_argument("--chunk", type=int, default=6144)
    args = ap.parse_args()

    raw = open(args.local, "rb").read()
    gz = gzip.compress(raw, compresslevel=9)
    full_md5 = hashlib.md5(raw).hexdigest()
    print("[PC] 原始 %d B, gzip %d B, MD5=%s" % (len(raw), len(gz), full_md5), flush=True)
    chunks = [gz[i:i+args.chunk] for i in range(0, len(gz), args.chunk)]
    print("[PC] %d 块 x %d B" % (len(chunks), args.chunk), flush=True)

    sh = RloginShell(args.port, quiet=True)
    if not sh.login():
        print("[FAIL] 登录失败"); return
    sh.cmd("echo 0 0 0 0 > /proc/sys/kernel/printk 2>/dev/null")
    sh.cmd("killall udhcpc 2>/dev/null")
    T = "/tmp/.wbtx"

    def dev(cmd, idle=1.0):
        return sh.cmd(cmd, wait=0.2, idle=idle)

    dev("rm -rf %s; mkdir -p %s; : > %s/gz" % (T, T, T))

    t0 = time.time()
    for idx, ch in enumerate(chunks):
        uu = make_uu(ch)
        uu_path = "%s/c%d.uu" % (T, idx)
        bin_path = "%s/c%d.bin" % (T, idx)
        # cat 流式接收（保持 echo 开启）
        sh.s.reset_input_buffer()
        sh.s.write(("cat > %s\n" % uu_path).encode()); time.sleep(0.25)
        sh.s.read(4096)
        # 分片发送，每片 256 字节，间隔 15ms
        for j in range(0, len(uu), 256):
            sh.s.write(uu[j:j+256].encode()); sh.s.flush()
            time.sleep(0.015)
        time.sleep(0.25)
        sh.s.write(b"\x04")  # EOF
        time.sleep(0.3)
        sh.s.read(4096)
        # 解码 + 追加 + 校验累计字节
        r2 = dev("uudecode -o %s %s 2>/dev/null && cat %s >> %s/gz && echo C%d_$(wc -c < %s/gz)" % (
            bin_path, uu_path, bin_path, T, idx, T), idle=0.7)
        expect = sum(len(c) for c in chunks[:idx+1])
        m = re.search(r"C%d_(\d+)" % idx, r2)
        if m and int(m.group(1)) == expect:
            if idx % 20 == 0 or idx == len(chunks)-1:
                print("  块 %d/%d OK (%d B, %.0fs)" % (idx+1, len(chunks), expect, time.time()-t0), flush=True)
        else:
            print("  块 %d 失败! r2=%r" % (idx, r2[-200:]), flush=True)
            sh.close(); return

    print("[TX] 完成 %.0fs" % (time.time()-t0), flush=True)
    # 注意：args.remote 若经 bash 命令行传入会被 MSYS 路径转换。
    # 这里从命令行参数获取时在 Python 内部就是正常的 "/opt/xxx"，直接构造命令用 serial 发送即可。
    dec = "gzip -d -c %s/gz > %s && chmod +x %s && echo FINAL_MD5=$(md5sum %s | cut -d' ' -f1) && ls -l %s" % (
        T, args.remote, args.remote, args.remote, args.remote)
    r = dev(dec, idle=3.0)
    print("[DEV] " + r[-400:], flush=True)
    m = re.search(r"FINAL_MD5=([0-9a-f]{32})", r)
    print("[OK] MD5 校验通过!" if m and m.group(1) == full_md5 else "[FAIL] MD5 不匹配(可用 finalize_transfer.py 补解压)", flush=True)
    sh.close()


if __name__ == "__main__":
    main()
