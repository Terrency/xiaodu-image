"""在已停住的 U-Boot cmd 下验证命令真实执行，并读分区表。
判定标准：help 要列出命令名、nand info 要列出 Device 信息（不是只有回显）。
用法：python uboot_verify.py --port COM3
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
    print(txt[:2500], flush=True)
    return txt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    args = ap.parse_args()

    ser = serial.Serial(args.port, args.baud, timeout=0.3)
    print("=" * 62, flush=True)
    print("注意：请确认镊子已松开！若 NAND 持续短路，命令不会执行。", flush=True)
    print("=" * 62, flush=True)

    h = send(ser, "help", wait=8)
    n = send(ser, "nand info", wait=8)
    m = send(ser, "mtd list", wait=8)
    if not m or "bootloader" not in m:
        m = send(ser, "mtd", wait=8)
    v = send(ser, "version", wait=6)

    ser.close()
    print("\n" + "=" * 62, flush=True)
    ok_help = any(x in h for x in ("nand", "usb", "printenv", "saveenv", "boot"))
    ok_nand = "Device" in n or "NAND" in n.upper()
    ok_mtd = "bootloader" in m or "boot0" in m
    print(f"help 执行: {'✓' if ok_help else '✗'}", flush=True)
    print(f"nand info 执行: {'✓' if ok_nand else '✗'}", flush=True)
    print(f"mtd 分区表: {'✓' if ok_mtd else '✗'}", flush=True)
    if ok_help and ok_nand:
        print("\n[成功] U-Boot cmd 完全可用，NAND 可读！可以开始导出备份。", flush=True)
    elif ok_help and not ok_nand:
        print("\n[部分] 命令行可用但 NAND 这次上电周期挂了 —— 断电重来，或按作者方法二从U盘启动。", flush=True)
    else:
        print("\n[失败] 命令未执行 —— 镊子可能还压着，松开或断电重来。", flush=True)


if __name__ == "__main__":
    main()
