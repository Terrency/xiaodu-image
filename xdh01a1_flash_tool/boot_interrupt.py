"""抓启动全过程 + 持续发中断键，测试能否停在 U-Boot 命令行。
用法：python boot_interrupt.py --port COM3 --seconds 35
配合：脚本启动后立刻进入监听，用户先断电再上电。
判断：日志中出现 axg_s420_v1# / "Hit any key to stop autoboot" = 可中断。
"""
import argparse
import time

import serial

PROMPT_MARKERS = ("axg_s420_v1#", "g9a42d9e#", "Hit any key", "autoboot", "uboot>", "=> ")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--seconds", type=int, default=35)
    ap.add_argument("--key", default="space", choices=["space", "enter", "both"])
    args = ap.parse_args()

    ser = serial.Serial(args.port, args.baud, timeout=0.1)
    ser.reset_input_buffer()
    print("[*] 已开始监听并持续发送中断键 —— 请现在给音箱断电再上电！", flush=True)
    print(f"[*] 窗口 {args.seconds} 秒，中断键={args.key}", flush=True)

    buf = bytearray()
    start = time.time()
    last_send = 0.0
    send_until = args.seconds - 6  # 最后 6 秒停止发送，避免刷屏
    interrupted_at = None

    while time.time() - start < args.seconds:
        d = ser.read(2048)
        if d:
            buf.extend(d)
        now = time.time()
        elapsed = now - start
        if elapsed < send_until and (now - last_send) > 0.2:
            if args.key in ("space", "both"):
                ser.write(b" ")
            if args.key in ("enter", "both"):
                ser.write(b"\r")
            last_send = now
        # 检测是否已进入提示符
        tail = bytes(buf[-3000:]).decode("utf-8", "replace")
        if interrupted_at is None and any(m in tail for m in PROMPT_MARKERS):
            interrupted_at = elapsed

    ser.close()
    text = buf.decode("utf-8", "replace")
    with open("boot_interrupt.log", "w", encoding="utf-8") as f:
        f.write(text)

    print("=" * 60, flush=True)
    print(f"[DONE] 共抓到 {len(text)} 字符，已保存 boot_interrupt.log", flush=True)
    low = text.lower()
    print("[特征] BL1:", "BL1" in text,
          "| BL2:", "BL2" in text,
          "| U-Boot:", "u-boot" in low,
          "| 提示符:", any(m in text for m in PROMPT_MARKERS), flush=True)
    if interrupted_at is not None:
        print(f"[OK] 在第 {interrupted_at:.1f} 秒检测到中断/提示符特征！", flush=True)
    else:
        print("[!] 未检测到提示符 —— 可能 bootdelay=0（需短接 NAND）或中断键无效。", flush=True)
    print("=" * 60, flush=True)
    print(text[:6000], flush=True)


if __name__ == "__main__":
    main()
