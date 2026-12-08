"""快速检测设备当前状态：读串口 -> 判断是否在 U-Boot cmd / Linux shell / 正常运行中。
用法：python state_check.py --port COM3
只读探测，不发任何会修改设备的命令。
"""
import argparse
import time

import serial


def drain(ser, seconds):
    out = bytearray()
    end = time.time() + seconds
    while time.time() < end:
        d = ser.read(2048)
        if d:
            out.extend(d)
    return bytes(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    args = ap.parse_args()

    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    ser.reset_input_buffer()

    print("[*] 读取当前串口 6 秒 ...", flush=True)
    data = drain(ser, 6)
    text = data.decode("utf-8", "replace")
    low = text.lower()

    print("=" * 60, flush=True)
    print("---- 最近 2000 字符 ----", flush=True)
    print(text[-2000:], flush=True)
    print("=" * 60, flush=True)

    # 发探测命令看有无回显
    print("[*] 发送探测命令 'echo SHELLCHECK_123' ...", flush=True)
    ser.reset_input_buffer()
    ser.write(b"echo SHELLCHECK_123\r\n")
    resp = drain(ser, 3).decode("utf-8", "replace")
    print("---- 命令回显 ----", flush=True)
    print(resp[-1500:], flush=True)
    print("=" * 60, flush=True)

    # 状态判定
    has_prompt = any(m in text for m in ("axg_s420_v1#", "g9a42d9e#"))
    echo_back = "SHELLCHECK_123" in resp
    has_uid = "uid=" in resp
    has_kernel_log = "Starting kernel" in text or "Booting Linux" in text
    in_userspace = "rid  :" in text or "curl:" in text or "udhcpc" in text

    print("[状态判定]", flush=True)
    if echo_back or has_uid:
        print("  >>> 已拿到可交互 shell（U-Boot cmd 或 Linux shell）！", flush=True)
        print("      现在可以直接敲命令。先执行 nand info 验证 NAND 是否可用。", flush=True)
    elif has_prompt:
        print("  >>> 看到 U-Boot 提示符但无命令回显 —— 可能刚停在 cmd，试着手动敲回车。", flush=True)
    elif in_userspace:
        print("  >>> 设备正常运行在 DuerOS 应用层（未停在 U-Boot）。", flush=True)
        print("      需要短接 NAND 才能停下。", flush=True)
    elif has_kernel_log and not in_userspace:
        print("  >>> 正在启动内核阶段 —— 等几秒再看，或短接时机偏晚。", flush=True)
    elif not text.strip():
        print("  >>> 串口无输出 —— 设备可能未上电，或短接过早卡死。", flush=True)
        print("      检查电源；若短接导致卡死，松开镊子断电重来。", flush=True)
    else:
        print("  >>> 状态不明确，看上面的原始输出判断。", flush=True)

    ser.close()
    with open("state_check.log", "w", encoding="utf-8") as f:
        f.write("=== 6秒读取 ===\n" + text + "\n=== 命令回显 ===\n" + resp)
    print("\n完整输出已保存 state_check.log", flush=True)


if __name__ == "__main__":
    main()
