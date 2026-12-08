"""通过 Linux shell + nanddump 导出 NAND 分区，用 nc 传到电脑。
电脑端先起 nc 监听接收，设备端 nanddump | nc 发送。

用法：
  电脑端（另开窗口）: python shell_export.py --port COM3 --recv --out ./backup
  主流程:             python shell_export.py --port COM3 --send --pc-ip 192.168.1.100
"""
import argparse
import os
import socket
import subprocess
import sys
import threading
import time

import serial

LOG = "shell_export.log"
# 从设备 /proc/mtd 实测确认的分区布局（8 分区）
PARTITIONS = [
    (0, "bootloader", 0x00200000),
    (1, "tpl",        0x00200000),
    (2, "boot0",      0x00400000),
    (3, "boot1",      0x00400000),
    (4, "system0",    0x01400000),
    (5, "system1",    0x01400000),
    (6, "opt",        0x03600000),
    (7, "data",       0x013c0000),
]


def rx(ser, wait=1.5):
    time.sleep(wait)
    out = b""
    deadline = time.time() + 0.5
    while time.time() < deadline:
        d = ser.read(8192)
        if not d:
            break
        out += d
        deadline = time.time() + 0.3
    return out.decode("utf-8", "replace")


def clean(text):
    out = []
    for ln in text.splitlines():
        if ln.strip().startswith("["):
            continue
        out.append(ln)
    return "\n".join(out)


def run(ser, cmd, wait=2):
    ser.write((cmd + "\n").encode())
    r = rx(ser, wait)
    print(f"$ {cmd}\n{clean(r)[:2000]}", flush=True)
    return r


def open_shell(ser):
    ser.write(b"\n")
    time.sleep(0.3)
    run(ser, "echo 0 4 1 7 > /proc/sys/kernel/printk", wait=1)
    r = run(ser, "echo SHELL_READY_7788", wait=1.2)
    return "SHELL_READY_7788" in [l.strip() for l in r.splitlines()]


def find_pc_ip():
    """找本机局域网 IP"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--pc-ip", default=None, help="电脑IP，设备 nc 连这个地址")
    ap.add_argument("--recv", action="store_true", help="电脑端起 nc 监听接收分区")
    ap.add_argument("--send", action="store_true", help="设备端发送分区")
    ap.add_argument("--only", default=None, help="只导出指定分区名(逗号分隔)，默认全部")
    ap.add_argument("--port-tcp", type=int, default=8888, help="nc 监听端口")
    args = ap.parse_args()

    if args.recv:
        ip = find_pc_ip()
        print(f"[*] 本机局域网IP: {ip}", flush=True)
        print(f"[*] 在 {args.port_tcp} 端口监听接收 ...", flush=True)
        outdir = "./backup"
        os.makedirs(outdir, exist_ok=True)
        targets = args.only.split(",") if args.only else [p[1] for p in PARTITIONS]
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("0.0.0.0", args.port_tcp))
        srv.listen(1)
        print("[READY] 等设备连接。设备端准备好后会自动连上来。", flush=True)
        for name in targets:
            print(f"\n[*] 等待分区 {name} ...", flush=True)
            conn, addr = srv.accept()
            print(f"[*] {addr} 已连接，接收 {name} ...", flush=True)
            path = os.path.join(outdir, f"{name}.img")
            total = 0
            t0 = time.time()
            with open(path, "wb") as fh:
                while True:
                    data = conn.recv(65536)
                    if not data:
                        break
                    fh.write(data)
                    total += len(data)
            conn.close()
            dur = time.time() - t0
            spd = total / dur / 1024 if dur > 0 else 0
            print(f"[OK] {name}: {total} 字节, {dur:.1f}s, {spd:.0f} KB/s -> {path}", flush=True)
        srv.close()
        print("\n[DONE] 全部分区已接收。", flush=True)
        return

    # 设备端发送
    if not args.pc_ip:
        args.pc_ip = find_pc_ip()
        print(f"[*] 用本机IP作为目标: {args.pc_ip}", flush=True)
    print(f"[*] 打开串口 {args.port} ...", flush=True)
    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    ser.reset_input_buffer()
    if not open_shell(ser):
        print("[!] 没拿到 shell，请先短接进 console", flush=True)
        ser.close()
        return

    # 检查设备网络
    run(ser, "ifconfig 2>/dev/null | head -20", wait=1.5)
    run(ser, "cat /proc/net/route 2>/dev/null | head -5", wait=1.5)
    targets = args.only.split(",") if args.only else [p[1] for p in PARTITIONS]
    idx_by_name = {p[1]: p[0] for p in PARTITIONS}
    print(f"\n[*] 准备发送分区: {targets}", flush=True)
    print(f"[*] 目标电脑: {args.pc_ip}:{args.port_tcp}", flush=True)
    print("[!] 请先在另一个窗口启动 --recv 监听！", flush=True)
    print("[!] 按 Ctrl+C 取消，或回车确认开始 ...", flush=True)
    input()

    for name in targets:
        idx = idx_by_name.get(name)
        if idx is None:
            print(f"[!] 未知分区 {name}", flush=True)
            continue
        cmd = f"nanddump -f /tmp/{name}.img /dev/mtd{idx} && nc {args.pc_ip} {args.port_tcp} < /tmp/{name}.img"
        print(f"\n[{name}] 执行: {cmd}", flush=True)
        ser.write((cmd + "\n").encode())
        # nanddump 大分区可能很久，等接收端完成
        print(f"[{name}] 传输中（等待电脑端接收完成）...", flush=True)
        time.sleep(3)
    ser.close()
    print("\n[DONE]", flush=True)


if __name__ == "__main__":
    main()
