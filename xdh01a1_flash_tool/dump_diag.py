"""诊断：打印 xxd 输出的原始数据，找出 hex 流混入的杂字符。"""
import argparse
import time

import serial

HEX = set(b"0123456789abcdefABCDEF")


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

    # 用固定唯一标记，且先 stty -echo
    ser.write(b"stty -echo\n")
    time.sleep(0.5)
    ser.reset_input_buffer()

    cmd = "echo ZZBEGINZZ; dd if=/dev/mtd0 bs=512 count=1 2>/dev/null | xxd -p -c 512; echo ZZENDZZ"
    print("$ " + cmd, flush=True)
    ser.write((cmd + "\n").encode())

    buf = b""
    t0 = time.time()
    while time.time() - t0 < 15:
        d = ser.read(4096)
        if not d:
            continue
        buf += d
        if b"ZZENDZZ" in buf:
            break
    print(f"[*] 原始字节数={len(buf)}", flush=True)
    print("=== RAW REPR ===", flush=True)
    print(repr(buf[:1500]), flush=True)
    print("=== END ===", flush=True)
    # 提取 ZZBEGINZZ 到 ZZENDZZ 之间
    if b"ZZBEGINZZ" in buf and b"ZZENDZZ" in buf:
        s = buf.index(b"ZZBEGINZZ") + len(b"ZZBEGINZZ")
        e = buf.index(b"ZZENDZZ")
        mid = buf[s:e]
        coll = bytes(c for c in mid if c in HEX)
        print(f"[*] 区间字节={len(mid)} 提取hex={len(coll)}", flush=True)
        print(f"[*] hex开头: {coll[:80].decode()}", flush=True)
        print(f"[*] 中间原文: {repr(mid[:200])}", flush=True)
    ser.write(b"stty echo\n")
    ser.close()


if __name__ == "__main__":
    main()
