"""深度探测 U-Boot cmd 是否真的可交互：慢速发命令+长等待+统计字节。
用法：python uboot_probe2.py --port COM3
"""
import argparse
import time

import serial


def run(ser, cmd, wait=5.0):
    ser.reset_input_buffer()
    ser.write((cmd + "\r").encode("ascii"))
    out = bytearray()
    end = time.time() + wait
    while time.time() < end:
        d = ser.read(2048)
        if d:
            out.extend(d)
    txt = out.decode("utf-8", "replace")
    print(f">>> {cmd}  (收到 {len(out)} 字节)", flush=True)
    print(repr(txt[:1200]), flush=True)
    return txt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    args = ap.parse_args()

    ser = serial.Serial(args.port, args.baud, timeout=0.3)

    # 1. 先看静默状态下有没有自发输出
    print("[1] 静默监听 3 秒 ...", flush=True)
    ser.reset_input_buffer()
    quiet = bytearray()
    end = time.time() + 3
    while time.time() < end:
        d = ser.read(2048)
        if d:
            quiet.extend(d)
    print(f"    自发输出 {len(quiet)} 字节: {repr(quiet.decode('utf-8','replace')[:500])}", flush=True)

    # 2. 慢速敲回车看提示符
    print("[2] 慢速敲 3 次回车，每次等 1.5 秒 ...", flush=True)
    for _ in range(3):
        ser.write(b"\r")
        time.sleep(1.5)
        d = ser.read(2048)
        if d:
            print(f"    -> {repr(d.decode('utf-8','replace')[:400])}", flush=True)

    # 3. 发 help（U-Boot 内置，不依赖 NAND）
    print("[3] 发 help 命令（等待 6 秒）...", flush=True)
    h = run(ser, "help", wait=6)

    # 4. 发一个必然有输出的内置命令
    print("[4] 发 'echo 12345'（等待 5 秒）...", flush=True)
    e = run(ser, "echo 12345", wait=5)

    ser.close()
    print("\n" + "=" * 60, flush=True)
    if "U-Boot" in h or "?" in h or "nand" in h.lower():
        print("[OK] help 有实质输出，U-Boot 命令行活着！", flush=True)
    elif "12345" in e.replace("echo 12345", ""):
        print("[OK] echo 有独立结果行，shell 活着！", flush=True)
    else:
        print("[!] 命令只有回显无执行结果 —— U-Boot 可能卡在 NAND 等待中，或短接未松开。", flush=True)
        print("    建议：松开镊子，断电重来。", flush=True)


if __name__ == "__main__":
    main()
