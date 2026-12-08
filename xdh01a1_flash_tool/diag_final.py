"""终极诊断：多种触发方式 + 超长等待，判断设备停在哪一层。
用法：python diag_final.py --port COM3
"""
import argparse
import time

import serial


def read_for(ser, seconds, label="", show=True):
    out = bytearray()
    end = time.time() + seconds
    while time.time() < end:
        d = ser.read(2048)
        if d:
            out.extend(d)
            if show:
                print(f"    +{len(d)}B: {repr(d.decode('utf-8', 'replace')[:150])}", flush=True)
    if not out and show:
        print("    (静默)", flush=True)
    return out.decode("utf-8", "replace")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    args = ap.parse_args()

    ser = serial.Serial(args.port, args.baud, timeout=0.3)
    all_text = []

    print("[1] 静默 5 秒", flush=True)
    ser.reset_input_buffer()
    all_text.append(read_for(ser, 5))

    print("[2] Ctrl+U(清行)+Ctrl+C，等 2 秒", flush=True)
    ser.write(b"\x15\x03")
    all_text.append(read_for(ser, 2))

    print("[3] 发 CR+LF 连续 3 次，每次等 3 秒 —— 看有没有提示符刷出", flush=True)
    for i in range(3):
        ser.write(b"\r\n")
        t = read_for(ser, 3)
        all_text.append(t)
        if "#" in t:
            print("    ^^^ 看到提示符字符 # ！", flush=True)

    print("[4] 发 printenv，等 25 秒（长等待，NAND 超时后可能恢复）", flush=True)
    ser.write(b"printenv\r")
    t = read_for(ser, 25)
    all_text.append(t)

    print("[5] 发 nand info，等 15 秒", flush=True)
    ser.write(b"nand info\r")
    t = read_for(ser, 15)
    all_text.append(t)

    ser.close()
    blob = "".join(all_text)
    print("=" * 62, flush=True)
    if "bootargs" in blob or "baudrate" in blob:
        print("[结论] printenv 有输出 —— U-Boot 命令行完全可用！立即开始导出！", flush=True)
    elif "Unknown command" in blob:
        print("[结论] console 执行了命令 —— 命令行活着！可以交互，继续导出流程", flush=True)
    elif blob.count("#") > 3 and "axg" in blob:
        print("[结论] 疑似提示符出现，查看上面原始输出确认", flush=True)
    else:
        print("[结论] 依然无执行 —— 设备卡在内核/init 阶段，请断电重来", flush=True)
        print("       这次短接的结果是'卡死'而非'停在U-Boot'", flush=True)


if __name__ == "__main__":
    main()
