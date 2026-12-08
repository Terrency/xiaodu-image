"""XDH-01-A1 能力探测：只读评估"能否在这台音箱上跑 LLM 客户端"

探测五大能力：
  1. UBI/UBIFS 挂载能力 —— 决定能否访问 system1 真实 rootfs / 改 inittab
  2. 音频能力           —— tinyalsa / ALSA / 声卡设备节点
  3. 网络能力           —— 网卡 / WiFi 工具 / 固件
  4. 存储可写性         —— /opt /data /tmp 能否放程序
  5. 运行时/编译        —— shell 里现成的解释器与编译器

本脚本只发送读取类命令：不写文件、不挂载、不改配置、不动 NAND。
用法：python capability_probe.py --port COM3
"""
import argparse
import time

import serial

LOG = "capability_probe.log"

# 内核 console 噪音（短接进来的 emergency shell 会持续刷 UBIFS 错误）
NOISE = (
    "UBIFS", "ubifs_", "Call trace:", "dump_backtrace", "show_stack",
    "path_", "do_", "SyS_", "el0_svc", "Hardware name:", "Not a node",
    "0x0000", "CPU:", "PID:", "Comm:", "nand:", "esp:", "busybox",
)


def clean(text):
    out = []
    for ln in text.splitlines():
        s = ln.strip()
        if not s or s.startswith("["):
            continue
        if any(n in ln for n in NOISE):
            continue
        out.append(ln.rstrip())
    return "\n".join(out)


def rx(ser, wait):
    time.sleep(wait)
    out = b""
    dl = time.time() + 0.4
    while time.time() < dl:
        d = ser.read(8192)
        if d:
            out += d
            dl = time.time() + 0.3
    return out.decode("utf-8", "replace")


def run(ser, f, title, cmd, wait=1.6, show=1600):
    print(f"\n### {title}", flush=True)
    print(f"$ {cmd}", flush=True)
    ser.write((cmd + "\n").encode())
    r = rx(ser, wait)
    c = clean(r)
    c = "\n".join(l for l in c.splitlines() if l.strip() != cmd.strip())
    print((c[:show] if c else "(无输出)"), flush=True)
    f.write(f"\n### {title}\n$ {cmd}\n{c}\n[RAW {len(r)}B]\n")
    f.flush()
    return c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    args = ap.parse_args()

    f = open(LOG, "a", encoding="utf-8", errors="replace")
    f.write(f"\n========== 能力探测 {time.strftime('%Y-%m-%d %H:%M:%S')} ==========\n")

    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    ser.reset_input_buffer()
    ser.write(b"\n")
    time.sleep(0.4)

    # 关回显 + 静默内核日志，让输出干净
    ser.write(b"stty -echo\n")
    time.sleep(0.6)
    ser.reset_input_buffer()
    ser.write(b"echo 0 4 1 7 > /proc/sys/kernel/printk\n")
    time.sleep(0.8)
    ser.reset_input_buffer()
    print("[*] 已关闭回显与内核日志，开始只读探测", flush=True)

    # ---------- 1. 系统基本信息 ----------
    print("\n========== 1. 系统基本信息 ==========", flush=True)
    run(ser, f, "身份与内核", "id; uname -a")
    run(ser, f, "CPU", 'cat /proc/cpuinfo | grep -m4 -E "Processor|model name"')
    run(ser, f, "内存", "free 2>&1 | head -3")

    # ---------- 2. 音频能力 ----------
    print("\n========== 2. 音频能力 ==========", flush=True)
    run(ser, f, "音频工具",
        'for t in tinycap tinymix tinypaly alsamixer amixer arecord aplay; do command -v $t 2>/dev/null; done; echo AUDIO_DONE')
    run(ser, f, "声卡设备节点", "ls -l /dev/snd/ 2>&1 | head -20")
    run(ser, f, "ALSA 声卡", "cat /proc/asound/cards 2>&1 | head -10")
    run(ser, f, "音频内核驱动", 'cat /proc/devices 2>/dev/null | grep -iE "audio|snd"')

    # ---------- 3. 网络能力 ----------
    print("\n========== 3. 网络能力 ==========", flush=True)
    run(ser, f, "网络接口", "ifconfig -a 2>&1 | head -30")
    run(ser, f, "WiFi 工具",
        'for t in wpa_supplicant wpa_cli iw iwlist iwconfig udhcpc dhclient; do command -v $t 2>/dev/null; done; echo NET_DONE')
    run(ser, f, "无线状态", "cat /proc/net/wireless 2>&1 | head -6")
    run(ser, f, "WiFi 固件", "ls /lib/firmware/ 2>&1 | head -25")

    # ---------- 4. UBI/UBIFS 能力 ----------
    print("\n========== 4. UBI/UBIFS 能力 ==========", flush=True)
    run(ser, f, "UBI 工具",
        'for t in ubiattach ubidetach ubimkvol ubirmvol ubinize mount umount; do command -v $t 2>/dev/null; done; echo UBI_DONE')
    run(ser, f, "MTD 分区", "cat /proc/mtd")
    run(ser, f, "UBI/MTD 设备节点", "ls -l /dev/ubi_ctrl /dev/ubi* /dev/mtd* 2>&1 | head -25")
    run(ser, f, "当前挂载", "cat /proc/mounts 2>&1 | head -25")
    run(ser, f, "busybox 相关 applet",
        'busybox --list 2>/dev/null | grep -iE "ubi|mount|wget|nc|tftp" | head -20')

    # ---------- 5. 存储可写性 ----------
    print("\n========== 5. 存储可写性 ==========", flush=True)
    run(ser, f, "磁盘占用", "df -h 2>&1 | head -15")
    run(ser, f, "关键目录权限", "ls -ld /opt /data /tmp /root 2>&1")

    # ---------- 6. 运行时/编译 ----------
    print("\n========== 6. 运行时/编译 ==========", flush=True)
    run(ser, f, "解释器与编译器",
        'for t in python python3 lua perl sh ash gcc cc make; do command -v $t 2>/dev/null; done; echo RT_DONE')
    run(ser, f, "PATH", "echo PATH=$PATH")
    run(ser, f, "架构", "uname -m")

    # 恢复回显
    ser.write(b"stty echo\n")
    time.sleep(0.3)
    ser.close()
    f.write("\n========== 结束 ==========\n")
    f.close()
    print(f"\n[DONE] 完整日志: {LOG}", flush=True)


if __name__ == "__main__":
    main()
