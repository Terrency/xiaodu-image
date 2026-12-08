"""趁 Linux shell 存活，立刻验证 shell 并导出 NAND 分区。
设备上次短接后 drop 到 'Please press Enter to activate this console.'
在这个 shell 里 NAND 驱动正常，可直接 cat /proc/mtd + nanddump。
用法：python linux_shell_dump.py --port COM3 [--dump]
"""
import argparse
import sys
import time

import serial

LOG = "linux_shell_dump.log"


def rx(ser, wait=1.5):
    time.sleep(wait)
    out = b""
    deadline = time.time() + 0.6
    while time.time() < deadline:
        d = ser.read(8192)
        if not d:
            break
        out += d
        deadline = time.time() + 0.4
    return out.decode("utf-8", "replace")


def run(ser, cmd, wait=1.5, show=1200):
    ser.write((cmd + "\n").encode())
    r = rx(ser, wait)
    print(f"\n$ {cmd}\n{r[:show]}", flush=True)
    f.write(f"\n$ {cmd}\n{r}\n")
    f.flush()
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--dump", action="store_true", help="真的导出分区（默认只探测）")
    args = ap.parse_args()

    global f
    f = open(LOG, "a", encoding="utf-8", errors="replace")
    f.write(f"\n===== Linux shell dump 会话 {time.strftime('%H:%M:%S')} =====\n")

    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    ser.reset_input_buffer()
    print("[*] 串口已打开", flush=True)

    # 1. 敲回车激活 console
    print("[*] 发送回车激活 console ...", flush=True)
    ser.write(b"\n")
    time.sleep(0.5)
    ser.write(b"\n")
    r = rx(ser, 2)
    print(r[:1500], flush=True)
    f.write(r)

    # 2. 发探测命令
    r = run(ser, "echo XDH_SHELL_OK_9527", wait=1.5)
    shell_alive = "XDH_SHELL_OK_9527" in r and "not found" not in r
    # 注意回显里也会有这个字符串，找独立行
    lines = [ln.strip() for ln in r.splitlines()]
    shell_alive = "XDH_SHELL_OK_9527" in lines

    if not shell_alive:
        print("\n[!] shell 没响应（可能设备已断电/卡死，或还没到 console 提示）", flush=True)
        print("[*] 再发一次回车 + 探测:", flush=True)
        ser.write(b"\r")
        r = run(ser, "echo XDH_SHELL_OK_9527", wait=2)
        lines = [ln.strip() for ln in r.splitlines()]
        shell_alive = "XDH_SHELL_OK_9527" in lines

    if not shell_alive:
        print("\n[结果] 没有可用 shell。需要重新短接制造 console。", flush=True)
        ser.close()
        f.write("\n[结果] 无 shell\n===== 结束 =====\n")
        f.close()
        return

    print("\n" + "=" * 60, flush=True)
    print("[成功] Linux shell 活着！NAND 驱动正常，开始摸环境", flush=True)
    print("=" * 60, flush=True)

    # 3. 摸环境
    run(ser, "cat /proc/mtd", wait=1.5)
    run(ser, "ls -l /dev/mtd*", wait=1.5)
    run(ser, "which nanddump; which dd; which cat; id", wait=1.5)
    run(ser, "mount", wait=1.5, show=2000)
    run(ser, "df -h", wait=1.5)

    # 4. 找可写的导出目标（/tmp 可能没挂载）
    run(ser, "ls -ld /tmp /var /dev 2>&1; touch /tmp/xdh_test 2>&1 && echo TMP_WRITABLE || echo TMP_NOT_WRITABLE", wait=1.5)

    if args.dump:
        print("\n[*] 开始导出（这需要几分钟，128MB）", flush=True)
        # 逐个分区 nanddump 到 /tmp，之后通过串口或其他方式传走
        # 但串口传 128MB 不现实——实际方案应是 U 盘/网络。这里仅生成命令清单。
        mtds = ["tpl", "boot0", "boot1", "system0", "system1", "opt", "data"]
        print("[!] 注意：串口传 128MB 太慢。真实方案是导出到 U 盘或网络。", flush=True)
        print("[*] 生成设备端导出命令清单（在 shell 里手动执行）:", flush=True)
        for i, name in enumerate(mtds):
            print(f"  nanddump -f /tmp/{i:02d}_{name}.bin /dev/mtd{i}", flush=True)

    ser.close()
    f.write("\n===== 结束 =====\n")
    f.close()
    print(f"\n[DONE] 日志: {LOG}", flush=True)


if __name__ == "__main__":
    main()
