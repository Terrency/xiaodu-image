"""在已停在 U-Boot cmd 时执行只读探测命令：nand info / mtd / printenv bootcmd。
用法：python uboot_probe.py --port COM3
只读命令，不修改设备。
"""
import argparse
import time

import serial


def send(ser, cmd, wait=2.0):
    ser.reset_input_buffer()
    ser.write((cmd + "\r").encode("ascii"))
    out = bytearray()
    end = time.time() + wait
    while time.time() < end:
        d = ser.read(2048)
        if d:
            out.extend(d)
    return out.decode("utf-8", "replace")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    args = ap.parse_args()

    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    # 先敲几个回车唤醒提示符
    print("[*] 唤醒 U-Boot 提示符 ...", flush=True)
    ser.write(b"\r\r\r")
    time.sleep(1)

    allout = []
    for cmd in ["nand info", "mtd", "printenv bootcmd", "version"]:
        print(f"\n>>> {cmd}", flush=True)
        r = send(ser, cmd)
        print(r[:3000], flush=True)
        allout.append(f"=== {cmd} ===\n{r}")

    ser.close()
    with open("uboot_probe.log", "w", encoding="utf-8") as f:
        f.write("\n".join(allout))
    print("\n已保存 uboot_probe.log", flush=True)


if __name__ == "__main__":
    main()
