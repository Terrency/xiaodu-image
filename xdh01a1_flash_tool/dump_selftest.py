"""快速自检：读 bootloader 前 256 字节，base64 输出，验证协议。"""
import argparse
import time

import serial


def rx(ser, wait):
    time.sleep(wait)
    out = b""
    dl = time.time() + 0.4
    while time.time() < dl:
        d = ser.read(8192)
        if not d:
            break
        out += d
        dl = time.time() + 0.3
    return out.decode("utf-8", "replace")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    args = ap.parse_args()
    ser = serial.Serial(args.port, 115200, timeout=0.3)
    ser.reset_input_buffer()
    ser.write(b"\n")
    time.sleep(0.3)
    ser.write(b"echo 0 4 1 7 > /proc/sys/kernel/printk\n")
    time.sleep(1)
    r = rx(ser, 1.2)
    print("[*] shell:", repr(r[-100:]), flush=True)

    # 读 bootloader 前 256 字节并 base64（用 dd，快）
    cmd = "echo B64BEGIN; dd if=/dev/mtd0 bs=256 count=1 2>/dev/null | base64; echo B64END"
    print("$ " + cmd, flush=True)
    ser.write((cmd + "\n").encode())
    r = rx(ser, 2.5)
    print("返回:\n" + r, flush=True)
    ser.close()


if __name__ == "__main__":
    main()
