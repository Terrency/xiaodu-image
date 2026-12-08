"""验证 bootdelay 是否真持久化：断电重启后抓 autoboot 倒计时，窗口内自动发回车停进 U-Boot。
用法：python verify_persist.py --port COM3 --seconds 40
配合：先断电 → 运行脚本 → 上电。
"""
import argparse
import re
import sys
import time

import serial


def beep(n=3, freq=1400, dur=0.15):
    try:
        import winsound
        for _ in range(n):
            winsound.Beep(freq, int(dur * 1000))
            time.sleep(0.03)
    except Exception:
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--seconds", type=int, default=40)
    args = ap.parse_args()

    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    ser.reset_input_buffer()
    print("[READY] 现在：断电 → 等2秒 → 上电。我抓 autoboot 倒计时并在窗口内自动回车。", flush=True)
    print("=" * 62, flush=True)

    t0 = time.time()
    buf = bytearray()
    autoboot_val = None
    prompt = False
    sent_enter = False
    last_enter = 0.0
    log = open("verify_persist.log", "w", encoding="utf-8", errors="replace")

    while time.time() - t0 < args.seconds:
        d = ser.read(4096)
        now = time.time() - t0
        if d:
            buf.extend(d)
            txt = d.decode("utf-8", "replace")
            sys.stdout.write(f"[{now:6.1f}s] {txt}")
            sys.stdout.flush()
            log.write(f"[{now:6.1f}s] {txt}")
            log.flush()
            tail = bytes(buf[-8000:]).decode("utf-8", "replace")

            # 提取 autoboot 倒计时值
            m = re.search(r"stop autoboot\s*--\s*:\s*(\d+)", tail)
            if m and autoboot_val is None:
                autoboot_val = int(m.group(1))
                print(f"\n>>> [判定] autoboot 倒计时 = {autoboot_val} 秒 <<<\n", flush=True)
                log.write(f"\n>>> autoboot={autoboot_val} <<<\n")
                log.flush()
                beep(2)

            # 看到倒计时>0，开始周期性发回车停在 U-Boot
            if autoboot_val is not None and autoboot_val > 0 and not prompt:
                if now - last_enter > 0.5:
                    ser.write(b"\r")
                    last_enter = now
                    sent_enter = True

            if "axg_s420_v1#" in tail:
                prompt = True

    # 若停进了 U-Boot，确认 bootdelay
    if prompt:
        print("\n[停进 U-Boot] 发送 printenv bootdelay 确认...", flush=True)
        ser.reset_input_buffer()
        ser.write(b"printenv bootdelay\r")
        out = bytearray()
        end = time.time() + 5
        while time.time() < end:
            dd = ser.read(2048)
            if dd:
                out.extend(dd)
        conf = out.decode("utf-8", "replace")
        print(conf, flush=True)
        log.write("\n[confirm]\n" + conf)
        log.flush()

    ser.close()
    log.close()
    print("\n" + "=" * 62, flush=True)
    if autoboot_val is None:
        print("[无结果] 没抓到 autoboot 倒计时（可能没上电/已停在cmd）", flush=True)
    elif autoboot_val > 0:
        print(f"[成功] 倒计时={autoboot_val}>0 → bootdelay 已持久化！以后上电按回车即可停进 U-Boot。", flush=True)
    else:
        print("[失败] 倒计时=0 → saveenv 没写进去。断电重来再短接，这次需在 U-Boot 存活时先跑 setenv+saveenv。", flush=True)


if __name__ == "__main__":
    main()
