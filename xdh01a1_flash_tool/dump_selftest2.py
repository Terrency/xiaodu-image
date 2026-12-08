"""自检 xxd+gzip 解码链：读 bootloader 前 4KB。"""
import argparse
import gzip
import time

import serial

HEX = set(b"0123456789abcdefABCDEF")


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
    return out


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
    ser.write(b"stty -echo\n")
    time.sleep(0.8)
    ser.reset_input_buffer()

    cmd = "echo HEXBEGIN; dd if=/dev/mtd0 bs=4096 count=1 2>/dev/null | gzip -c -9 | xxd -p -c 256; echo HEXEND"
    print("$ " + cmd, flush=True)
    ser.write((cmd + "\n").encode())
    buf = b""
    t0 = time.time()
    while b"HEXBEGIN" not in buf and time.time() - t0 < 20:
        d = ser.read(4096)
        if d:
            buf += d
    buf = buf[buf.index(b"HEXBEGIN") + 8:]
    coll = bytearray()
    while b"HEXEND" not in buf and time.time() - t0 < 60:
        d = ser.read(8192)
        if d:
            buf += d
            for ch in d:
                if ch in HEX:
                    coll.append(ch)
    if b"HEXEND" in buf:
        for ch in buf[:buf.index(b"HEXEND")]:
            if ch in HEX:
                coll.append(ch)
    h = bytes(coll).decode()
    if len(h) % 2:
        h = h[:-1]
    comp = bytes.fromhex(h)
    raw = gzip.decompress(comp)
    print(f"[*] hex字符={len(coll)} 压缩后={len(comp)} 解压={len(raw)} 字节", flush=True)
    print(f"[*] 前32字节hex: {raw[:32].hex()}", flush=True)
    print("[OK] xxd+gzip 解码链正常" if len(raw) == 4096 else "[WARN] 大小不符", flush=True)
    ser.write(b"stty echo\n")
    ser.close()


if __name__ == "__main__":
    main()
