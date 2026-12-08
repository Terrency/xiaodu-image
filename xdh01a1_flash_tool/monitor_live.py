"""持续监测启动阶段：实时播报 BL1/BL2/U-Boot/内核/应用层， U-Boot 提示符出现即蜂鸣。
用法：python monitor_live.py --port COM3 --seconds 120
用户操作时看着屏幕：断电->镊子搭好不压->上电->看到"现在短接"提示时压合。
"""
import argparse
import sys
import time

import serial

# 阶段标志（按启动顺序）
STAGES = [
    ("BL1",        "AXG:BL1"),
    ("BL2",        "BL2 Built"),
    ("BL31安全启动", "BL31:"),
    ("U-Boot",     "U-Boot 2015"),
    ("NAND初始化", "NAND init"),
    ("加载内核",   "Starting kernel"),
    ("Linux内核",  "Booting Linux on physical CPU"),
    ("应用层",     "rid  :"),
]
PROMPT = ("axg_s420_v1#", "g9a42d9e#")


def beep(times=3):
    try:
        import winsound
        for _ in range(times):
            winsound.Beep(1400, 200)
            time.sleep(0.1)
    except Exception:
        for _ in range(times):
            sys.stdout.write("\a"); sys.stdout.flush(); time.sleep(0.2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--seconds", type=int, default=120)
    args = ap.parse_args()

    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    ser.reset_input_buffer()
    print(f"[*] 持续监测 {args.seconds} 秒 — 现在可以断电重来并尝试短接", flush=True)
    print("[*] 每个启动阶段都会实时播报，盯紧『>>> 现在短接』提示\n", flush=True)

    start = time.time()
    buf = bytearray()
    seen = set()
    last_data = time.time()
    result = "timeout"

    while time.time() - start < args.seconds:
        d = ser.read(2048)
        if d:
            buf.extend(d)
            last_data = time.time()
            text = buf.decode("utf-8", "replace")
            # 逐阶段检测（用滚动窗口避免旧日志重复触发）
            for name, marker in STAGES:
                key = (name, marker)
                if key not in seen and marker in text[-12000:]:
                    seen.add(key)
                    t = time.time() - start
                    print(f"  [{t:6.1f}s] {name}", flush=True)
                    if name == "BL1":
                        print("\n" + "-" * 60, flush=True)
                        print("-- 已上电，镊子搭在引脚上但别压。等急促蜂鸣！ <<<", flush=True)
                        print("-" * 60 + "\n", flush=True)
                    if name == "BL31安全启动":
                        # 黄金窗口：U-Boot 已在 RAM，此刻短接只阻止读内核
                        print("\n" + "!" * 60, flush=True)
                        print("!!  >>> 压！现在立刻压合镊子，别犹豫！ <<<", flush=True)
                        print("!" * 60 + "\n", flush=True)
                        beep(5)  # 压合：连续急促，提前到 BL31
                    if name == "U-Boot":
                        print("  [i] U-Boot 已打印 —— 若刚才是听到 BL31 声压的，保持住别松手", flush=True)
            # 成功停在 U-Boot cmd
            if any(p in text[-3000:] for p in PROMPT):
                t = time.time() - start
                print("\n" + "=" * 60, flush=True)
                print(f"[成功] +{t:.1f}s 停在 U-Boot 命令行！松开镊子即可", flush=True)
                print("=" * 60, flush=True)
                beep(5)
                result = "uboot_prompt"
                break
            # 进入内核 = 这次没停住
            if "Booting Linux on physical CPU" in text[-12000:] and "SUCCESS_SENT" not in seen:
                # 只有当没成功停住时才报失败
                if not any(p in text for p in PROMPT):
                    print("  [!] 已进内核，这次没停住 —— 断电重来，短接再早一点\n", flush=True)
                    seen.add("SUCCESS_SENT")

        # 长时间无输出提示
        if time.time() - last_data > 12 and seen:
            print("  [..] 串口静默 12 秒 —— 可能卡死或已停在 cmd（试试敲回车）", flush=True)
            last_data = time.time()

    ser.close()
    text = buf.decode("utf-8", "replace")
    with open("monitor_live.log", "w", encoding="utf-8") as f:
        f.write(text)
    print("\n" + "=" * 60, flush=True)
    print(f"[结束] 结果={result}, 已历经阶段: {[s[0] for s in STAGES if (s[0],s[1]) in seen]}", flush=True)
    print("完整日志已保存 monitor_live.log", flush=True)


if __name__ == "__main__":
    main()
