"""趁 U-Boot cmd 活着，尝试固化 bootdelay=15（成功则断电即可中断，无需短接）。
用法：python bootdelay_set.py --port COM3
注意：若本次上电周期 NAND 已挂，saveenv 会失败，断电重来即可，不会损坏设备。
"""
import argparse
import time

import serial


def send(ser, cmd, wait=6.0):
    ser.reset_input_buffer()
    ser.write((cmd + "\r").encode("ascii"))
    out = bytearray()
    end = time.time() + wait
    while time.time() < end:
        d = ser.read(2048)
        if d:
            out.extend(d)
    txt = out.decode("utf-8", "replace")
    print(f"\n>>> {cmd}  (收 {len(out)} 字节)", flush=True)
    print(txt[:1500], flush=True)
    return txt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    args = ap.parse_args()

    ser = serial.Serial(args.port, args.baud, timeout=0.3)
    print("=" * 62, flush=True)
    print("趁 U-Boot cmd 活着，尝试固化 bootdelay=15", flush=True)
    print("若 NAND 本次周期已挂，saveenv 会失败 —— 属正常，断电重来即可", flush=True)
    print("=" * 62, flush=True)

    send(ser, "printenv", 6)
    send(ser, "setenv bootdelay 15", 4)
    s = send(ser, "saveenv", 12)
    p2 = send(ser, "printenv bootdelay", 6)

    ser.close()
    print("\n" + "=" * 62, flush=True)
    if "bootdelay=15" in p2:
        print("[成功] bootdelay=15 已固化！", flush=True)
        print("以后：断电→上电→看到倒计时按回车即可停进 U-Boot，无需短接/U盘。", flush=True)
    elif "Saving Environment" in s or "saving env" in s.lower():
        print("[存疑] saveenv 有动作但确认不到 bootdelay=15 —— 可能 NAND 挂了，断电重来。", flush=True)
    else:
        print("[失败] saveenv 无输出 —— NAND 本次上电周期已挂。断电重来再短接。", flush=True)


if __name__ == "__main__":
    main()
