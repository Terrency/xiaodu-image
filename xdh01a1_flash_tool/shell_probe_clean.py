"""静默内核 UBIFS 刷屏 → 干净地摸 Linux shell 环境。
关键：echo 0 > /proc/sys/kernel/printk 关掉 console 日志（procfs 可写，不依赖损坏的 rootfs）
用法：python shell_probe_clean.py --port COM3
"""
import argparse
import time

import serial

LOG = "shell_probe_clean.log"
NOISE = ("UBIFS error", "UBIFS warning", "Call trace:", "dump_backtrace",
         "show_stack", "ubifs_", "path_", "do_", "SyS_", "el0_svc",
         "Hardware name:", "Not a node", "0x0000", "CPU:", "PID:", "Comm:",
         "nand:", "esp", "busybox")


def clean(text):
    out = []
    for ln in text.splitlines():
        s = ln.strip()
        if any(n in ln for n in NOISE):
            continue
        if not s or s.startswith("["):
            continue
        out.append(ln)
    return "\n".join(out)


def rx(ser, wait=1.5):
    time.sleep(wait)
    out = b""
    deadline = time.time() + 0.5
    while time.time() < deadline:
        d = ser.read(8192)
        if not d:
            break
        out += d
        deadline = time.time() + 0.3
    return out.decode("utf-8", "replace")


def run(ser, cmd, wait=1.5, show=2500):
    ser.write((cmd + "\n").encode())
    r = rx(ser, wait)
    c = clean(r)
    print(f"\n$ {cmd}\n{c[:show]}", flush=True)
    f.write(f"\n$ {cmd}\n{c}\n[RAW len={len(r)}]\n")
    f.flush()
    return r, c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    args = ap.parse_args()

    global f
    f = open(LOG, "a", encoding="utf-8", errors="replace")
    f.write(f"\n===== clean probe {time.strftime('%H:%M:%S')} =====\n")

    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    ser.reset_input_buffer()
    print("[*] 串口打开", flush=True)

    # 关键第一步：关掉内核 console 日志
    print("[*] 静默内核日志 ...", flush=True)
    ser.write(b"\n")
    time.sleep(0.3)
    r, c = run(ser, "echo 0 4 1 7 > /proc/sys/kernel/printk", wait=1.5)
    time.sleep(0.5)
    ser.reset_input_buffer()
    # 再发一个 echo 看是否干净了
    r2, c2 = run(ser, "echo CLEAN_TEST_OK", wait=1.5)
    print(f"\n[*] 静默后 CLEAN_TEST 原始字节数: {len(r2)}", flush=True)

    # 摸环境
    run(ser, "cat /proc/mtd", wait=1.5)
    run(ser, "ls -l /dev/mtd*", wait=1.5)
    run(ser, "echo PATH=$PATH", wait=1)
    run(ser, "which nanddump dd cat nc wget busybox 2>&1", wait=1.5)
    run(ser, "busybox --list 2>/dev/null | grep -E 'nand|dd|nc|wget|tftp' 2>&1", wait=1.5)
    run(ser, "cat /proc/mounts", wait=1.5, show=3000)
    run(ser, "id; uname -a", wait=1.5)

    ser.close()
    f.write("\n===== 结束 =====\n")
    f.close()
    print(f"\n[DONE] 日志: {LOG}", flush=True)


if __name__ == "__main__":
    main()
