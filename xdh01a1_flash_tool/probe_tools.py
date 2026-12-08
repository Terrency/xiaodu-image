"""探测设备上的编码/传输工具。"""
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

    for cmd in [
        "for t in base64 xxd od hexdump uuencode uudecode gzip xz nc netcat sz rz lsz lrz tftp wget; do command -v $t; done",
        "busybox --list 2>/dev/null | grep -E 'base64|xxd|od|hexdump|uu|gzip|nc|sz|rz|tftp'",
        "echo TESTDATA123 | od -An -tx1 | head -2",
        "echo TESTDATA123 | xxd -p 2>&1 | head -2",
        "ls /usr/bin/ /usr/sbin/ /bin/ /sbin/ 2>/dev/null | grep -iE 'base64|xxd|od|hex|nc|sz|rz|tftp|gzip' | head -20",
    ]:
        print("\n$ " + cmd, flush=True)
        ser.write((cmd + "\n").encode())
        print(rx(ser, 1.8), flush=True)

    ser.close()


if __name__ == "__main__":
    main()
