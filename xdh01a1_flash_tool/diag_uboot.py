"""深度诊断：区分 U-Boot 停在命令行 / 卡在 NAND / 回显环回 三种状态。
用法：python diag_uboot.py --port COM3
"""
import argparse
import time

import serial


def send(ser, data, wait=5.0, label=""):
    ser.reset_input_buffer()
    if isinstance(data, str):
        data = data.encode("ascii")
    ser.write(data)
    out = bytearray()
    end = time.time() + wait
    while time.time() < end:
        d = ser.read(2048)
        if d:
            out.extend(d)
    txt = out.decode("utf-8", "replace")
    print(f">>> [{label}] 发送 {repr(data)[:60]} -> 收到 {len(out)} 字节", flush=True)
    if out:
        print("    " + repr(txt[:800]), flush=True)
    return txt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    args = ap.parse_args()

    ser = serial.Serial(args.port, args.baud, timeout=0.3)

    print("=" * 62, flush=True)
    print("[1] 静默监听 10 秒（看有没有自发输出/提示符）...", flush=True)
    ser.reset_input_buffer()
    quiet = bytearray()
    end = time.time() + 10
    while time.time() < end:
        d = ser.read(2048)
        if d:
            quiet.extend(d)
            print(f"    +{len(d)}B: {repr(d.decode('utf-8','replace')[:120])}", flush=True)
    if not quiet:
        print("    完全静默", flush=True)

    print("[2] 发 Ctrl+C（0x03）等 4 秒 —— U-Boot 对它有特殊响应", flush=True)
    send(ser, b"\x03", wait=4, label="Ctrl+C")

    print("[3] 发错误命令 xyzzy 等 6 秒 —— 若 console 活着应回 Unknown command", flush=True)
    send(ser, "xyzzy\r", wait=6, label="badcmd")

    print("[4] 发 version 等 15 秒（U-Boot 内置，不碰 NAND）", flush=True)
    v = send(ser, "version\r", wait=15, label="version")

    print("[5] 再静默监听 8 秒（NAND 超时后可能突然恢复）", flush=True)
    ser.reset_input_buffer()
    end = time.time() + 8
    tail = bytearray()
    while time.time() < end:
        d = ser.read(2048)
        if d:
            tail.extend(d)
            print(f"    +{len(d)}B: {repr(d.decode('utf-8','replace')[:120])}", flush=True)
    if not tail:
        print("    完全静默", flush=True)

    ser.close()
    print("=" * 62, flush=True)
    score = 0
    if "Unknown" in send.__defaults__ and False:
        pass
    alltxt = (v or "")
    if "U-Boot" in alltxt or "2015" in alltxt:
        score += 2
        print("[结论] version 有实质输出 —— U-Boot 命令行活着！", flush=True)
    elif "Unknown" in alltxt:
        score += 1
        print("[结论] 有 Unknown command —— console 主循环活着，但 version 没跑完", flush=True)
    else:
        print("[结论] 所有命令均无执行结果 —— 设备卡死（NAND 等待/早期启动），需断电重来", flush=True)
        print("       注意：松开镊子不会让已卡死的状态恢复，必须断电再上电。", flush=True)


if __name__ == "__main__":
    main()
