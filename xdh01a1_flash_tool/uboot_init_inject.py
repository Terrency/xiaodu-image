"""U-Boot 注入 init=/bin/sh：短接停在 cmd 后，改 bootargs 让内核直接进 root shell。
绕过官方 rlogin，不碰任何 UBIFS 分区。

用法：python uboot_init_inject.py --port COM3 --seconds 120 --mode [probe|inject|revert]
  probe  = 只看 nand info + printenv（不写）
  inject = 备份原 bootargs → 设 init=/bin/sh → saveenv → 提示重启
  revert = 恢复原 bootargs → saveenv

操作：脚本运行后，用户断电→上电→在 U-Boot 出现瞬间短接 NAND。
"""
import argparse
import re
import sys
import time

import serial

LOG = "uboot_init_inject.log"
PROMPT = b"axg_s420_v1#"

# 正常启动的完整 bootargs（来自实测 /proc/cmdline），只把 init 改成 /bin/sh
BASE_BOOTARGS = "noinitrd ubi.mtd=4,2048 rootfstype=ubifs root=ubi0:rootfs console=ttyS0,115200 no_console_suspend earlycon=aml_uart,0xff803000"
SHELL_BOOTARGS = BASE_BOOTARGS + " init=/bin/sh"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--seconds", type=int, default=120)
    ap.add_argument("--mode", default="probe", choices=["probe", "inject", "revert"])
    ap.add_argument("--bootargs", default="", help="revert 时用的原始 bootargs（从侦察日志取）")
    args = ap.parse_args()

    print(f"[*] {args.port} @ {args.baud}，监听 {args.seconds}s，模式={args.mode}", flush=True)
    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    ser.reset_input_buffer()
    f = open(LOG, "a", encoding="utf-8", errors="replace")
    f.write(f"\n===== U-Boot 注入 {args.mode} {time.strftime('%H:%M:%S')} =====\n")

    print("[READY] 现在请：断电 → 上电 → U-Boot 横幅出现瞬间短接 NAND", flush=True)
    print("=" * 62, flush=True)

    t0 = time.time()
    buf = b""
    stopped = False
    try:
        while time.time() - t0 < args.seconds:
            d = ser.read(4096)
            if d:
                sys.stdout.write(d.decode("utf-8", "replace"))
                sys.stdout.flush()
                f.write(d.decode("utf-8", "replace"))
                f.flush()
                buf = (buf + d)[-8000:]
                if PROMPT in buf and not stopped:
                    stopped = True
                    print("\n\n>>> 检测到 U-Boot cmd！短接成功！<<<\n", flush=True)
                    time.sleep(0.5)
                    ser.reset_input_buffer()
                    break
    except KeyboardInterrupt:
        print("\n[中断]", flush=True)

    if not stopped:
        print(f"\n[FAIL] {args.seconds}s 内未进 U-Boot。短接时机不对，重试。", flush=True)
        ser.close(); f.close(); return

    def send(cmd, wait=2.0):
        print(f"\n$ {cmd}", flush=True)
        ser.write((cmd + "\n").encode())
        time.sleep(wait)
        out = b""
        end = time.time() + 1.0
        while time.time() < end:
            z = ser.read(8192)
            if z:
                out += z
                end = time.time() + 0.5
        txt = out.decode("utf-8", "replace")
        print(txt[:3000], flush=True)
        f.write(f"\n$ {cmd}\n{txt}\n")
        f.flush()
        return txt

    print("\n" + "=" * 62, flush=True)

    # 1. 确认 NAND 可用
    r1 = send("nand info", 2.5)
    nand_ok = ("Device 0:" in r1 or "revision NAND" in r1 or "sector size" in r1)
    if not nand_ok:
        print("\n[ABORT] 这个周期 NAND 不可用，saveenv 不会生效。请断电重来换一个周期。", flush=True)
        ser.close(); f.close(); return
    print("\n[NAND] ✅ 可用，可以 saveenv", flush=True)

    # 2. 抓当前 env
    r_env = send("printenv", 2.5)
    m = re.search(r"^bootargs=(.*)$", r_env, re.M)
    orig_bootargs = m.group(1).strip() if m else "(未找到 bootargs)"

    if args.mode == "probe":
        print(f"\n[原 bootargs] {orig_bootargs}", flush=True)
        print("[提示] 把这段发我，我用它生成精确注入命令。", flush=True)
    elif args.mode == "inject":
        print(f"\n[原 bootargs] {orig_bootargs}", flush=True)
        print(f"[新 bootargs] {SHELL_BOOTARGS}", flush=True)
        # 备份到 env 变量
        send(f"setenv bootargs_orig '{orig_bootargs}'", 1.0)
        # 注入
        send(f"setenv bootargs '{SHELL_BOOTARGS}'", 1.0)
        # 验证
        send("printenv bootargs", 1.5)
        # 持久化
        rr = send("saveenv", 3.0)
        if "Saving Environment" in rr or "OK" in rr or "done" in rr.lower():
            print("\n[SUCCESS] saveenv 成功！断电重启后应直接进 /bin/sh root shell。", flush=True)
        else:
            print("\n[WARN] saveenv 输出不明确，看上面日志确认。", flush=True)
        print("[提示] 现在可以断电重启（拔掉镊子），观察串口是否直接出现 / # 提示符。", flush=True)
    elif args.mode == "revert":
        ba = args.bootargs or orig_bootargs
        print(f"\n[恢复 bootargs] {ba}", flush=True)
        send(f"setenv bootargs '{ba}'", 1.0)
        send("saveenv", 3.0)
        print("\n[DONE] 已恢复原启动参数，断电重启回到官方系统。", flush=True)

    ser.close()
    f.write("\n===== 结束 =====\n")
    f.close()
    print(f"\n[DONE] 日志: {LOG}", flush=True)


if __name__ == "__main__":
    main()
