"""手动挂全 proc/sys，探测 USB 盘 / 网卡，选最快的固件导出通道。"""
import argparse
import time

import serial

LOG = "probe_transport.log"
NOISE = ("UBIFS", "Call trace:", "dump_backtrace", "show_stack", "ubifs_",
         "path_", "do_", "SyS_", "el0_svc", "Hardware name:", "Not a node",
         "0x0000", "CPU:", "PID:", "Comm:", "nand:", "message")


def clean(t):
    return "\n".join(ln for ln in t.splitlines()
                     if not any(n in ln for n in NOISE) and not ln.strip().startswith("["))


def rx(ser, wait=1.5):
    time.sleep(wait)
    out = b""
    dl = time.time() + 0.5
    while time.time() < dl:
        d = ser.read(8192)
        if not d:
            break
        out += d
        dl = time.time() + 0.3
    return out.decode("utf-8", "replace")


def run(ser, cmd, wait=1.5):
    ser.write((cmd + "\n").encode())
    r = rx(ser, wait)
    c = clean(r)
    print(f"$ {cmd}\n{c[:2500]}", flush=True)
    f.write(f"$ {cmd}\n{c}\n")
    f.flush()
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    args = ap.parse_args()
    global f
    f = open(LOG, "a", encoding="utf-8", errors="replace")

    ser = serial.Serial(args.port, 115200, timeout=0.2)
    ser.reset_input_buffer()
    ser.write(b"\n")
    time.sleep(0.3)
    run(ser, "echo 0 4 1 7 > /proc/sys/kernel/printk", wait=1)

    print("\n===== 挂载 proc/sys =====", flush=True)
    run(ser, "mount -t proc proc /proc 2>&1; mount -t sysfs sysfs /sys 2>&1", wait=1.5)
    run(ser, "cat /proc/mtd 2>&1", wait=1.5)
    run(ser, "cat /proc/net/dev 2>&1", wait=1.5)

    print("\n===== 网卡 =====", flush=True)
    run(ser, "ls /sys/class/net/ 2>&1", wait=1.5)
    run(ser, "/sbin/ifconfig -a 2>&1 || ifconfig -a 2>&1", wait=1.5)

    print("\n===== USB 存储 =====", flush=True)
    run(ser, "ls -l /dev/sd* 2>&1", wait=1.5)
    run(ser, "ls -l /dev/ubab* /dev/mmc* 2>&1", wait=1.5)

    print("\n===== 可用空间 =====", flush=True)
    run(ser, "df -h 2>&1", wait=1.5)
    run(ser, "cat /proc/meminfo 2>&1 | head -5", wait=1.5)

    ser.close()
    f.close()
    print("\n[DONE]", flush=True)


if __name__ == "__main__":
    main()
