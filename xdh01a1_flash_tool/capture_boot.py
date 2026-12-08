"""抓完整启动日志：打开串口后持续读 30 秒，保存原始输出到 boot_capture.log。
用法：python capture_boot.py [--port COM3] [--seconds 30]
配合：先给音箱断电 -> 运行本脚本 -> 看到 READY 后给音箱上电。
"""
import argparse
import sys
import time

import serial


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--seconds", type=int, default=30)
    args = ap.parse_args()

    print(f"[*] 打开 {args.port} @ {args.baud} ...", flush=True)
    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    ser.reset_input_buffer()
    print("[READY] 串口已就绪，现在给音箱上电 —— 抓取 %d 秒启动日志" % args.seconds, flush=True)
    print("-" * 60, flush=True)

    buf = bytearray()
    end = time.time() + args.seconds
    while time.time() < end:
        d = ser.read(4096)
        if d:
            buf.extend(d)
    ser.close()

    text = buf.decode("utf-8", "replace")
    with open("boot_capture.log", "w", encoding="utf-8") as f:
        f.write(text)
    print("-" * 60, flush=True)
    print(f"[DONE] 共抓到 {len(text)} 字符，已保存 boot_capture.log", flush=True)
    low = text.lower()
    print("[特征] u-boot:", "u-boot" in low,
          "| axg_s420:", "axg_s420_v1" in text,
          "| secure boot:", "secure boot" in low, flush=True)
    print("=" * 60, flush=True)
    print(text[:5000], flush=True)


if __name__ == "__main__":
    main()
