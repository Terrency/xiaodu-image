"""晚压法：等 U-Boot 的 NAND 初始化成功后再短接，只让内核加载失败。
目标：停在 axg_s420_v1# 且 NAND 可用 → 自动固化 bootdelay=15。

手法（关键）：
- BL31 出现：一声短蜂鸣 = 准备（不压）
- U-Boot 横幅出现后，等 "stop autoboot" 倒计时提示 → 急促蜂鸣 = 立刻压住镊子
- 压住约 0.8 秒后松开（脚本用文字提示"松手"）
- 脚本自动验证 nand info；若 NAND 可用，自动 setenv bootdelay 15 + saveenv

用法：python nand_ok_interrupt.py --port COM3 --seconds 120
"""
import argparse
import sys
import time

import serial

try:
    import winsound
    HAS_SOUND = True
except Exception:
    HAS_SOUND = False

LOG = "nand_ok_interrupt.log"

MARKS = [
    ("BL1", "AXG:BL1"),
    ("BL2", "BL2 Built"),
    ("BL31安全启动", "BL31:"),
    ("U-Boot横幅", "U-Boot 2015"),
    ("NAND初始化成功", "NAND device:"),     # 关键：NAND 驱动 ok
    ("NAND初始化失败", "nand init faile"),   # 关键：短接太早
    ("自动启动倒计时", "stop autoboot"),     # 关键：此刻压镊子
    ("内核启动", "Starting kernel"),          # 失败标志
    ("提示符", "axg_s420_v1#"),
]


def beep(times=1, freq=1200, dur=0.12, gap=0.08):
    if not HAS_SOUND:
        return
    try:
        for _ in range(times):
            winsound.Beep(freq, int(dur * 1000))
            time.sleep(gap)
    except Exception:
        pass


def banner(msg, ch="!"):
    print("\n" + ch * 60, flush=True)
    print(msg, flush=True)
    print(ch * 60 + "\n", flush=True)


def send(ser, cmd, wait=2.0):
    ser.reset_input_buffer()
    ser.write((cmd + "\r").encode())
    time.sleep(wait)
    out = b""
    deadline = time.time() + 0.5
    while time.time() < deadline:
        d = ser.read(4096)
        if not d:
            break
        out += d
        deadline = time.time() + 0.3
    return out.decode("utf-8", "replace")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--seconds", type=int, default=120)
    args = ap.parse_args()

    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    ser.reset_input_buffer()
    f = open(LOG, "a", encoding="utf-8", errors="replace")
    f.write(f"\n===== 晚压法会话 {time.strftime('%H:%M:%S')} =====\n")
    f.flush()

    banner("[READY] 打开串口。请：镊子轻搭短接点(别压) → 断电 → 上电", "-")
    print("手法：BL31 一声短蜂鸣=准备 → 'stop autoboot' 急促蜂鸣=立刻压住 → 0.8秒后松手", flush=True)
    print("=" * 62, flush=True)

    t0 = time.time()
    seen = set()
    tail = ""
    nand_ok = False
    nand_bad = False
    pressed_at = None
    result = "TIMEOUT"

    try:
        while time.time() - t0 < args.seconds:
            d = ser.read(4096)
            if not d:
                # 压镊子后 0.8 秒提示松手
                if pressed_at and time.time() - pressed_at >= 0.8:
                    banner(">>> 松手！松开镊子 <<<", "-")
                    beep(1, 700, 0.15)
                    pressed_at = None
                continue
            ts = time.time() - t0
            text = d.decode("utf-8", "replace")
            sys.stdout.write(f"[{ts:6.1f}s] {text}")
            sys.stdout.flush()
            f.write(f"[{ts:6.1f}s] {text}")
            f.flush()
            tail = (tail + text)[-14000:]

            for name, marker in MARKS:
                if (name, marker) not in seen and marker in tail:
                    seen.add((name, marker))
                    line = f"\n>>> [{ts:6.1f}s] 阶段: {name} <<<\n"
                    print(line, flush=True)
                    f.write(line)
                    f.flush()

                    if name == "BL31安全启动":
                        beep(1, 900, 0.1)  # 准备
                    elif name == "NAND初始化成功":
                        nand_ok = True
                        print("  [i] NAND 驱动已就绪 —— 现在只等倒计时提示压镊子\n", flush=True)
                    elif name == "NAND初始化失败":
                        nand_bad = True
                        banner("这次又压太早了：nand init 失败。松手断电重来", "!")
                    elif name == "自动启动倒计时":
                        if nand_bad:
                            print("  [!] NAND 已坏，这次压了也没用。断电重来\n", flush=True)
                        else:
                            banner(">>> 现在压！压住镊子约 0.8 秒 <<<")
                            beep(5, 1400, 0.09, 0.05)  # 急促
                            pressed_at = time.time()
                    elif name == "内核启动":
                        banner("内核已启动 —— 这次没停住。松手断电重来", "!")
                        beep(2, 500, 0.2)
                    elif name == "提示符":
                        banner("看到 axg_s420_v1# 提示符！", "=")
                        beep(3, 1500, 0.12)
        # end while

        # ---- 自动验证 ----
        banner("[验证] 发送命令，检测 NAND 是否可用")
        time.sleep(0.5)
        r = send(ser, "nand info", wait=2.5)
        f.write("\n--- nand info 返回 ---\n" + r + "\n")
        f.flush()
        print("--- nand info 返回 ---")
        print(r[:1500])
        nand_alive = ("NAND device:" in r or "Device 0:" in r or "Manufacturer" in r)

        if not nand_alive:
            banner("[结果] NAND 不可用（这次上电周期坏）—— 断电重来，别灰心", "!")
            result = "NAND_DEAD"
        else:
            banner("[结果] NAND 可用！趁热固化 bootdelay=15", "=")
            print("--- setenv bootdelay 15 ---")
            print(send(ser, "setenv bootdelay 15", wait=1)[:500])
            print("--- saveenv ---")
            sv = send(ser, "saveenv", wait=3)
            print(sv[:1200])
            print("--- printenv bootdelay (内存值) ---")
            print(send(ser, "printenv bootdelay", wait=1)[:500])
            f.write("\n--- saveenv 返回 ---\n" + sv + "\n")
            f.flush()
            banner("[完成] 请断电重启验证：倒计时是否变成 15。是=成功，永远告别镊子！", "=")
            result = "NAND_OK_SAVED"

    finally:
        ser.close()
        f.write(f"\n===== 会话结束 result={result} =====\n")
        f.close()

    print(f"\n[DONE] result={result}，日志: {LOG}", flush=True)


if __name__ == "__main__":
    main()
