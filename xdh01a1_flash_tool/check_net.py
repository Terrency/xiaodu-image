"""探测 shell 网络连通性 + 分区大小，决定传输方式。"""
import argparse
import time

import serial

LOG = "check_net.log"
NOISE = ("UBIFS", "Call trace:", "dump_backtrace", "show_stack", "ubifs_",
         "path_", "do_", "SyS_", "el0_svc", "Hardware name:", "Not a node",
         "0x0000", "CPU:", "PID:", "Comm:", "nand:")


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
    print(f"$ {cmd}\n{c[:2000]}", flush=True)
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

    print("\n===== 网络接口 =====", flush=True)
    run(ser, "ifconfig", wait=1.5)
    print("\n===== 路由 =====", flush=True)
    run(ser, "cat /proc/net/route", wait=1.5)
    print("\n===== 分区大小 =====", flush=True)
    run(ser, "cat /proc/partitions", wait=1.5)
    print("\n===== 测试回环(设备能否 ping 自己网关) =====", flush=True)
    run(ser, "ping -c 2 -W 2 192.168.1.1 2>&1", wait=4)

    ser.close()
    f.close()
    print("\n[DONE]", flush=True)


if __name__ == "__main__":
    main()
