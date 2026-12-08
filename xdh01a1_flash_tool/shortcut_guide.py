"""短接时机引导器：实时监听串口，在 U-Boot 出现的精确时刻报警提示"现在短接 NAND"。
用法：python shortcut_guide.py --port COM3
流程：
  1. 运行脚本 → 提示"镊子搭在短接点上，先不要接通；然后给板子上电"
  2. 脚本实时读串口，一旦日志出现 U-Boot 标志（说明已进入 U-Boot cmd 阶段），
     立即蜂鸣 + 屏幕大字提示 → 此时立刻用镊子短接 NAND
  3. 短接后 U-Boot 无法加载内核 → 停在 axg_s420_v1# 提示符
  4. 检测到提示符后提示"成功，可以松开镊子"
注意：短接是物理动作，本脚本只负责把握时机，在正确时刻提醒你。
"""
import argparse
import sys
import time

import serial

# U-Boot 已经跑起来、即将尝试加载内核的阶段标志
UBOOT_MARKERS = ("U-Boot 2015", "DRAM:  128 MiB", "NAND:  get_sys_clk", "Creating 1 MTD")
# 成功停在 U-Boot 命令行的标志
PROMPT_MARKERS = ("axg_s420_v1#", "g9a42d9e#")
# 内核已启动 = 短接太晚的失败标志
KERNEL_MARKERS = ("Starting kernel", "Booting Linux on physical CPU")


def beep(times=3):
    """跨平台蜂鸣（Windows 用 winsound，其他平台打印响铃字符）。"""
    try:
        import winsound
        for _ in range(times):
            winsound.Beep(1200, 150)
            time.sleep(0.08)
    except Exception:
        for _ in range(times):
            sys.stdout.write("\a")
            sys.stdout.flush()
            time.sleep(0.15)


def banner(msg):
    print("\n" + "!" * 70, flush=True)
    print("!!  " + msg, flush=True)
    print("!" * 70 + "\n", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--seconds", type=int, default=40)
    args = ap.parse_args()

    ser = serial.Serial(args.port, args.baud, timeout=0.1)
    ser.reset_input_buffer()

    banner("准备：把镊子搭在 NAND 短接点上，但先不要接通！")
    print("然后给音箱上电。脚本会在 U-Boot 出现的瞬间报警，听到蜂鸣立刻短接。", flush=True)
    print(f"监听窗口 {args.seconds} 秒，开始...\n", flush=True)

    buf = bytearray()
    start = time.time()
    phase = "wait_uboot"
    log = []

    while time.time() - start < args.seconds:
        d = ser.read(1024)
        if not d:
            continue
        buf.extend(d)
        text = buf.decode("utf-8", "replace")
        low = text.lower()

        if phase == "wait_uboot":
            if any(m in text for m in UBOOT_MARKERS):
                phase = "short_now"
                banner("蜂鸣 = 现在立刻短接 NAND！（U-Boot 已出现，正要加载内核）")
                beep(5)
                log.append((time.time() - start, "SHORT_NOW"))
            elif any(m in text for m in KERNEL_MARKERS):
                phase = "too_late"
                banner("太晚了！内核已启动 —— 这次短接失败，断电重来，听到蜂鸣马上短接")
                beep(2)

        if phase == "short_now":
            if any(m in text for m in PROMPT_MARKERS):
                phase = "success"
                banner("成功！已停在 U-Boot 命令行 axg_s420_v1# —— 可以松开镊子了")
                beep(3)
                log.append((time.time() - start, "PROMPT_OK"))
                break
            elif any(m in text for m in KERNEL_MARKERS):
                phase = "too_late"
                banner("短接晚了/松开早了，内核起来了 —— 断电重来")
                beep(2)

    ser.close()
    with open("shortcut_guide.log", "w", encoding="utf-8") as f:
        f.write(buf.decode("utf-8", "replace"))

    print("\n" + "=" * 60, flush=True)
    print("事件时间线：", flush=True)
    for t, ev in log:
        print(f"  +{t:6.2f}s  {ev}", flush=True)
    print(f"最终状态: {phase}", flush=True)
    print("完整日志已保存 shortcut_guide.log", flush=True)


if __name__ == "__main__":
    main()
