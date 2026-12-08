"""流式实时串口监听：每收到一段数据就带时间戳打印，标注关键阶段，同时保存日志。
用法：python monitor_stream.py [--port COM3] [--seconds 180]
"""
import argparse
import sys
import time

import serial

MARKS = [
    ("BL1", "AXG:BL1"),
    ("BL2", "BL2 Built"),
    ("BL31安全启动", "BL31:"),
    ("U-Boot横幅", "U-Boot 2015"),
    ("NAND检测", "NAND init"),
    ("自动启动倒计时", "stop autoboot"),
    ("内核启动", "Starting kernel"),
    ("提示符axg_s420", "axg_s420_v1#"),
]

LOG = "monitor_stream.log"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--seconds", type=int, default=180)
    args = ap.parse_args()

    print(f"[*] 打开 {args.port} @ {args.baud}，流式监听 {args.seconds} 秒", flush=True)
    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    ser.reset_input_buffer()
    print("[READY] 开始实时流（下方带时间戳）。现在可断电/上电/短接操作。", flush=True)
    print("=" * 62, flush=True)

    t0 = time.time()
    seen = set()
    f = open(LOG, "a", encoding="utf-8", errors="replace")
    f.write(f"\n===== 会话开始 {time.strftime('%H:%M:%S')} =====\n")
    tail = ""
    try:
        while time.time() - t0 < args.seconds:
            d = ser.read(4096)
            if not d:
                continue
            ts = time.time() - t0
            text = d.decode("utf-8", "replace")
            # 实时打印（分段，带时间戳）
            sys.stdout.write(f"[{ts:6.1f}s] {text}")
            sys.stdout.flush()
            f.write(f"[{ts:6.1f}s] {text}")
            f.flush()
            tail = (tail + text)[-12000:]
            for name, marker in MARKS:
                if (name, marker) not in seen and marker in tail:
                    seen.add((name, marker))
                    line = f"\n>>> [{ts:6.1f}s] 阶段检测: {name} <<<\n"
                    print(line, flush=True)
                    f.write(line)
                    f.flush()
    finally:
        ser.close()
        f.write("===== 会话结束 =====\n")
        f.close()
    print("=" * 62, flush=True)
    print(f"[DONE] {args.seconds} 秒到。日志: {LOG}", flush=True)


if __name__ == "__main__":
    main()
