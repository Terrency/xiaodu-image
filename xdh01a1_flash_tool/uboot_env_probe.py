"""U-Boot env 侦察：短接停在 cmd 后，抓 nand info + 完整 printenv，判断 bootargs 机制。
纯读取，不下任何写入命令。

用法：python uboot_env_probe.py --port COM3 --seconds 120
操作：脚本运行后，用户断电→上电→在 U-Boot 出现瞬间短接 NAND。
"""
import argparse
import re
import sys
import time

import serial

LOG = "uboot_env_probe.log"
PROMPT = b"axg_s420_v1#"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--seconds", type=int, default=120)
    args = ap.parse_args()

    print(f"[*] 打开 {args.port} @ {args.baud}，监听 {args.seconds}s", flush=True)
    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    ser.reset_input_buffer()
    f = open(LOG, "a", encoding="utf-8", errors="replace")
    f.write(f"\n===== U-Boot env 侦察 {time.strftime('%H:%M:%S')} =====\n")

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
                    print("\n\n>>> 检测到 U-Boot cmd 提示符！短接成功！<<<\n", flush=True)
                    time.sleep(0.5)
                    ser.reset_input_buffer()
                    break
            else:
                # 等待期也检查是否长时间静默（内核卡死）
                pass
    except KeyboardInterrupt:
        print("\n[中断]", flush=True)

    if not stopped:
        print(f"\n[FAIL] {args.seconds}s 内未进入 U-Boot cmd。可能短接时机不对或设备正常运行。", flush=True)
        ser.close(); f.close(); return

    # 已进入 U-Boot cmd，逐条侦察（纯读取）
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
        print(txt[:4000], flush=True)
        f.write(f"\n$ {cmd}\n{txt}\n")
        f.flush()
        return txt

    print("\n" + "=" * 62, flush=True)
    print(">>> 开始侦察（纯读取，不写入）<<<", flush=True)

    r1 = send("nand info", 2.5)
    nand_ok = "Device 0:" in r1 or "Device 1:" in r1 or "revision NAND" in r1
    print(f"\n[NAND状态] {'✅ NAND 可用（这个周期可以 saveenv）' if nand_ok else '❌ NAND 不可用（需重新短接换周期）'}", flush=True)

    r2 = send("printenv", 2.5)
    # 提取关键变量
    print("\n" + "=" * 62, flush=True)
    print(">>> 关键环境变量分析 <<<", flush=True)
    for line in r2.splitlines():
        if any(k in line.lower() for k in ["bootargs", "bootcmd", "storeboot", "init=", "root=", "bootfile", "loadaddr"]):
            print("  " + line.strip(), flush=True)

    # 找 bootargs 里的 init
    m = re.search(r"bootargs=(.*)", r2)
    if m:
        print(f"\n[bootargs] {m.group(1).strip()[:300]}", flush=True)

    ser.close()
    f.write("\n===== 侦察结束 =====\n")
    f.close()
    print(f"\n[DONE] 完整日志: {LOG}", flush=True)
    print("[提示] 把上面 printenv 的输出发给我，我据此生成精确的注入命令。", flush=True)


if __name__ == "__main__":
    main()
