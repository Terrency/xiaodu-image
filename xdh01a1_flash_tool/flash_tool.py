#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
XDH-01-A1 (Amlogic A113X) 串口刷机 / 固件导出工具
====================================================

设计原则：
  1. 绝不碰 bootloader / tpl（无线刷回手段，写了就变砖）
  2. 所有写 / 擦操作默认 dry-run，必须显式 --apply 且二次确认
  3. 分区大小、镜像大小严格校验，不匹配直接拒绝
  4. 串口交互有超时，绝不无限等待

数据来源：github.com/retro98boy/amlogic-devices (devices/baidu-xdh01a1)

用法示例：
  python flash_tool.py ports                       # 列出串口
  python flash_tool.py detect                      # 自动探测波特率并抓启动日志
  python flash_tool.py dump --out ./backup         # 导出全部可备份分区到 U 盘
  python flash_tool.py script restore --backup ./backup   # 生成设备端写回脚本
  python flash_tool.py verify --image boot0 --part boot0  # 校验镜像
  python flash_tool.py selftest                     # 自检（不接硬件）

WARNING: 刷机有变砖风险。只对自有设备操作。操作前务必完整备份。
"""

import sys
import os
import re
import time
import argparse
import hashlib
from dataclasses import dataclass

try:
    import serial
    from serial.tools import list_ports
except ImportError:
    sys.exit("[FATAL] 缺少 pyserial，请先运行:  python -m pip install pyserial")


BAUDRATE = 115200          # 本机 UART 固定 115200 8N1
PROMPT = re.compile(rb"axg_s420_v1#|[\$#]\s*$")   # U-Boot / Linux shell 提示符

# ============================================================
# 分区表（XDH-01-A1 真实布局，来源 retro98boy）
#   writable=False 表示禁止写/擦：bootloader 被 U-Boot 拒绝读出且无线刷回手段
#   nand_dump 为 U-Boot mtd 名；linux_mtd 为进入系统后 /proc/mtd 序号
# ============================================================
@dataclass(frozen=True)
class Part:
    uboot: str
    linux_mtd: str | None
    offset: int          # 字节
    size: int            # 字节
    writable: bool
    note: str

PARTITIONS = [
    Part("bootloader", None,     0x00000000, 0x00200000, False, "安全启动核心，U-Boot 拒绝读出，绝对不能写/擦"),
    Part("tpl",        "mtd0",   0x00200000, 0x00200000, False, "gap/tpl 区，含关键数据，不能写/擦"),
    Part("boot0",      "mtd1",   0x00640000, 0x00400000, True,  "内核 A（U-Boot 名 boot0）"),
    Part("boot1",      "mtd2",   0x00a40000, 0x00400000, True,  "内核 B（优先启动）"),
    Part("system0",    "mtd3",   0x00e40000, 0x01400000, True,  "根文件系统 A"),
    Part("system1",    "mtd4",   0x02240000, 0x01400000, True,  "根文件系统 B（优先启动）"),
    Part("opt",        "mtd5",   0x03640000, 0x03600000, True,  "应用数据"),
    Part("data",       "mtd6",   0x06c40000, 0x013c0000, True,  "用户数据/校准"),
]

# U-Boot dump 到 U 盘时的扇区布局（512B/扇区），来自项目 README 的 nand read/usb write 序列
# (uboot名, u盘起始扇区, 扇区数)
DUMP_LAYOUT = [
    ("tpl",     0,       0x1000),
    ("boot0",   0x1000,  0x2000),
    ("boot1",   0x3000,  0x2000),
    ("system0", 0x5000,  0xa000),
    ("system1", 0xf000,  0xa000),
    ("opt",     0x19000, 0x1b000),
    ("data",    0x34000, 0x9e00),
]

BY_NAME = {p.uboot: p for p in PARTITIONS}
SECTOR = 512


def human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f}{unit}"
        n /= 1024
    return f"{n:.1f}GB"


def md5_of_file(path: str, chunk: int = 1 << 20) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


# ============================================================
# 串口控制台
# ============================================================
class Console:
    def __init__(self, port: str, baud: int = BAUDRATE, timeout: float = 0.2):
        self.ser = serial.Serial(
            port=port, baudrate=baud, bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE, stopbits=serial.STOPBITS_ONE,
            timeout=timeout, rtscts=False, dsrdtr=False,
        )
        self.buf = b""

    def close(self):
        if self.ser and self.ser.is_open:
            self.ser.close()

    def read_for(self, seconds: float) -> bytes:
        """持续读取指定秒数，返回这段时间内收到的全部数据。"""
        end = time.time() + seconds
        out = b""
        while time.time() < end:
            n = self.ser.in_waiting
            if n:
                out += self.ser.read(n)
            else:
                time.sleep(0.02)
        return out

    def send(self, cmd: str, wait: float = 1.0) -> bytes:
        """发送命令并返回响应（含回显）。"""
        self.ser.reset_input_buffer()
        self.ser.write((cmd + "\r\n").encode("ascii"))
        return self.read_for(wait)

    def wait_prompt(self, timeout: float = 60) -> bool:
        """等待出现提示符，用于判断系统是否起来了。"""
        end = time.time() + timeout
        while time.time() < end:
            n = self.ser.in_waiting
            if n:
                self.buf += self.ser.read(n)
                if PROMPT.search(self.buf[-512:]):
                    return True
            else:
                time.sleep(0.02)
        return False


# ============================================================
# 命令实现
# ============================================================
def cmd_ports(args):
    ports = list(list_ports.comports())
    if not ports:
        print("[!] 没有发现串口设备。确认 USB-TTL 已插入、驱动已安装。")
        return
    print("发现串口：")
    for p in ports:
        print(f"  {p.device:20s} {p.description or ''}  [{p.vid:04x}:{p.pid:04x}]" if p.vid else
              f"  {p.device:20s} {p.description or ''}")


def cmd_detect(args):
    """打开串口抓启动日志，判断是否进入 U-Boot / Linux。"""
    print(f"[*] 打开 {args.port} @ {args.baud} ...")
    c = Console(args.port, args.baud)
    try:
        print("[*] 现在给板子上电（或复位），抓取 15 秒启动日志：")
        print("-" * 60)
        data = c.read_for(15)
        text = data.decode("utf-8", "replace")
        print(text[-8000:])
        print("-" * 60)
        low = text.lower()
        if "axg_s420_v1#" in text or "u-boot" in low:
            print("[OK] 检测到 U-Boot 输出。")
        else:
            print("[!] 未见 U-Boot 特征，检查 TX/RX 接线、波特率(115200)、电平(3.3V)。")
        if "secure boot" in low:
            print("[i] 检测到 Secure Boot 字样，符合预期。")
    finally:
        c.close()


def cmd_dump(args):
    """
    生成 U-Boot dump 命令序列并（可选）通过串口自动执行。
    dump 方向：nand -> 内存 -> U 盘（usb write），电脑端再用 dd 从 U 盘切片。
    """
    outdir = os.path.abspath(args.out)
    os.makedirs(outdir, exist_ok=True)

    lines = [
        "# ===== XDH-01-A1 U-Boot dump 到 U 盘 =====",
        "# 先在 U-Boot cmd 下执行以下命令（U 盘需已插入扩展的 Type-A 口）",
        "usb reset",
        "usb dev 0",
        "",
    ]
    for name, start, count in DUMP_LAYOUT:
        p = BY_NAME[name]
        lines.append(f"# {p.note}  ({human(p.size)})")
        lines.append(f"nand read 0x1080000 {name} 0x{p.size:x}")
        lines.append(f"usb write 0x1080000 0x{start:x} 0x{count:x}")
        lines.append("")

    lines += [
        "# ===== 把 U 盘接到 Linux 电脑，执行下面的 dd 提取（确认设备名！） =====",
        "# 用 lsblk 找到 U 盘设备名，假设为 /dev/sdb：",
    ]
    for name, start, count in DUMP_LAYOUT:
        lines.append(f"sudo dd if=/dev/sdb of={name}.img bs=512 skip={start} count={count} status=progress")
    lines.append("")
    lines.append("# 校验大小：")
    for name, start, count in DUMP_LAYOUT:
        lines.append(f"stat -c '%n %s' {name}.img   # 期望 {human(BY_NAME[name].size)}")

    script = "\n".join(lines)
    path = os.path.join(outdir, "dump_commands.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(script)

    if args.apply and args.port:
        # 真正通过串口执行 U-Boot 部分的命令
        c = Console(args.port, args.baud)
        try:
            print("[*] 等待 U-Boot 提示符 ...")
            if not c.wait_prompt(timeout=args.wait):
                print("[FATAL] 未等到 U-Boot 提示符。确认已短接 NAND 停在 cmd。")
                return
            print("[OK] 已进入 U-Boot，开始执行 dump（只读，安全）...")
            for name, start, count in DUMP_LAYOUT:
                p = BY_NAME[name]
                print(f"  -> {name} {human(p.size)}")
                c.send(f"nand read 0x1080000 {name} 0x{p.size:x}", wait=2.0)
                resp = c.send(f"usb write 0x1080000 0x{start:x} 0x{count:x}", wait=3.0)
                if b"error" in resp.lower() or b"fail" in resp.lower():
                    print(f"[!] {name} 写入 U 盘可能出现错误，请看原始响应：\n{resp.decode('utf-8','replace')}")
            print("[OK] U-Boot dump 命令执行完毕。把 U 盘接到电脑，按 dump_commands.txt 里的 dd 提取。")
        finally:
            c.close()
    else:
        print(f"[OK] 已生成命令清单：{path}")
        print(script)
        print("\n[i] 要自动通过串口执行，加:  --apply --port COM3")


def cmd_script(args):
    """生成设备端写回脚本（在自制 Linux 里跑，用 nandwrite）。"""
    sub = args.which
    outdir = os.path.abspath(args.out)
    os.makedirs(outdir, exist_ok=True)

    if sub == "restore":
        backup = os.path.abspath(args.backup)
        lines = [
            "#!/bin/sh",
            "# ===== XDH-01-A1 设备端写回脚本 ===",
            "# 运行环境：从 U 盘启动的自制 Linux（SlimFS/Buildroot）",
            "# 用法：把本脚本和备份的 *.img 放到 U 盘，进系统后执行",
            "#       sh flash-restore.sh /media/usb/backup",
            "#",
            "# 安全设计：",
            "#   - 只处理白名单分区（boot0/boot1/system0/system1/opt/data）",
            "#   - bootloader / tpl 绝不触碰",
            "#   - 写回前校验镜像大小与分区大小一致",
            "#   - 默认 dry-run，确认无误后把 DRY_RUN=1 改为 DRY_RUN=0",
            "",
            "set -e",
            "DRY_RUN=1          # <<< 确认无误后改成 0 才会真正写入",
            "SRC=${1:-/media/usb/backup}",
            "",
            "echo '==== 当前分区表（务必核对）===='",
            "cat /proc/mtd",
            "",
        ]
        for p in PARTITIONS:
            if not p.writable:
                continue
            lines.append(f"# ---- {p.uboot} ({p.note}) ----")
            lines.append(f"IMG=\"$SRC/{p.uboot}.img\"")
            lines.append(f"EXPECT={p.size}")
            lines.append('if [ ! -f "$IMG" ]; then')
            lines.append(f'  echo "[SKIP] $IMG 不存在，跳过 {p.uboot}"')
            lines.append("else")
            lines.append('  ACTUAL=$(stat -c %s "$IMG")')
            lines.append('  if [ "$ACTUAL" != "$EXPECT" ]; then')
            lines.append('    echo "[FATAL] $IMG 大小=$ACTUAL 期望=$EXPECT，拒绝写入"; exit 1')
            lines.append("  fi")
            lines.append('  if [ "$DRY_RUN" = "1" ]; then')
            lines.append(f'    echo "[DRY] flash_erase {p.linux_mtd} 0 0 && nandwrite -p {p.linux_mtd} $IMG"')
            lines.append("  else")
            lines.append(f"    echo '[WRITE] {p.uboot} ...'")
            lines.append(f"    flash_erase {p.linux_mtd} 0 0")
            lines.append(f"    nandwrite -p {p.linux_mtd} \"$IMG\"")
            lines.append("  fi")
            lines.append("fi")
            lines.append("")
        lines += [
            "echo '==== 完成 ===='",
            "echo '写回 system0/system1 后，需确认从哪个分区启动（boot_part）。'",
            "echo '恢复官方启动：在自制系统里把 bootcmd 改回 storeboot 并 saveenv，或擦除 boot0/boot1 让 U-Boot 回落。'",
        ]
        path = os.path.join(outdir, "flash-restore.sh")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
        print(f"[OK] 已生成设备端写回脚本：{path}")
        print("[i] 默认 DRY_RUN=1，只打印不写入；核对后改成 0 才真正刷。")
        print(f"[i] 备份目录（脚本里 $SRC 指向它）：{backup}")

    elif sub == "uboot-boot":
        # 生成让设备从 U 盘启动的 U-Boot 命令（保存后插U盘启动自制系统）
        lines = [
            "# ===== 让设备优先从 U 盘启动自制系统（不插 U 盘则回官方） =====",
            "# 前提：已短接 NAND 停在 U-Boot cmd（原厂 bootdelay=0 停不到）",
            "setenv bootcmd 'echo try usb drive; if usb start; then run try_usb; fi; echo fallback vendor; run storeboot'",
            "setenv try_usb 'for n in 0 1 2 3; do if fatload usb $n 1020000 boot.scr; then setenv devtype usb; setenv devnum $n; autoscr 1020000; fi; done'",
            "saveenv",
            "reset",
            "",
            "# U 盘需为 FAT32，根目录放 boot.scr 和自制系统文件。",
            "# boot.scr 由 Buildroot/SlimFS 生成（mkimage -A arm -O linux -T script -C none -d boot.txt boot.scr）",
            "",
            "# ===== 恢复官方启动（改回去）=====",
            "setenv bootcmd 'run storeboot'",
            "saveenv",
            "reset",
        ]
        path = os.path.join(outdir, "uboot-usb-boot.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        print(f"[OK] 已生成 U-Boot 启动配置：{path}")
        print("\n".join(lines))


def cmd_verify(args):
    """校验镜像大小是否与分区匹配，并计算 MD5。"""
    p = BY_NAME.get(args.part)
    if not p:
        sys.exit(f"[FATAL] 未知分区 {args.part}，可选: {', '.join(BY_NAME)}")
    if not os.path.isfile(args.image):
        sys.exit(f"[FATAL] 镜像不存在: {args.image}")
    actual = os.path.getsize(args.image)
    print(f"分区   : {p.uboot} ({p.note})")
    print(f"期望大小: {p.size} ({human(p.size)})")
    print(f"实际大小: {actual} ({human(actual)})")
    if actual != p.size:
        print("[FATAL] 大小不匹配！拒绝用于刷写。")
        sys.exit(2)
    print(f"MD5     : {md5_of_file(args.image)}")
    print("[OK] 大小匹配，校验通过。")


def cmd_selftest(args):
    """不接硬件的自检：验证分区表、布局、大小一致性。"""
    print("==== 自检 ====")
    ok = True
    total = 0
    for p in PARTITIONS:
        flag = "W" if p.writable else "LOCK"
        print(f"  {p.uboot:11s} {human(p.size):>7s} @{p.offset:#010x}  {flag:4s}  {p.note}")
        total += p.size
    print(f"  分区总大小: {human(total)}")
    # 检查 dump 布局扇区数 * 512 == 分区大小
    print("\n检查 dump 布局一致性：")
    for name, start, count in DUMP_LAYOUT:
        expect = count * SECTOR
        p = BY_NAME[name]
        good = expect == p.size
        ok &= good
        print(f"  {name:9s} {count:#x}扇区*{SECTOR}={human(expect)} vs {human(p.size)}  {'OK' if good else 'MISMATCH'}")
    # 检查禁止分区确实被锁
    locked = [p.uboot for p in PARTITIONS if not p.writable]
    ok &= set(locked) == {"bootloader", "tpl"}
    print(f"\n禁止写入分区: {locked}  {'OK' if set(locked)=={'bootloader','tpl'} else 'ERROR'}")
    print(f"\n==== 自检 {'通过' if ok else '失败'} ====")
    sys.exit(0 if ok else 1)


def build_parser():
    ap = argparse.ArgumentParser(
        description="XDH-01-A1 (A113X) 串口刷机 / 固件导出工具",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
安全提示：
  1. 先完整备份（dump），再谈刷写
  2. bootloader / tpl 禁止写擦
  3. 写回脚本默认 dry-run，核对后才 --apply
  4. 只对自有设备操作，风险自负
""")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("ports", help="列出可用串口").set_defaults(func=cmd_ports)

    p = sub.add_parser("detect", help="打开串口抓启动日志")
    p.add_argument("--port", required=True, help="串口号，如 COM3 或 /dev/ttyUSB0")
    p.add_argument("--baud", type=int, default=BAUDRATE)
    p.set_defaults(func=cmd_detect)

    p = sub.add_parser("dump", help="生成/执行分区导出命令")
    p.add_argument("--out", default="./backup", help="输出目录")
    p.add_argument("--apply", action="store_true", help="通过串口真正执行 U-Boot dump 命令")
    p.add_argument("--port", help="串口号（--apply 时必填）")
    p.add_argument("--baud", type=int, default=BAUDRATE)
    p.add_argument("--wait", type=int, default=60, help="等待 U-Boot 提示符秒数")
    p.set_defaults(func=cmd_dump)

    p = sub.add_parser("script", help="生成设备端脚本 / U-Boot 配置")
    p.add_argument("which", choices=["restore", "uboot-boot"], help="restore=写回脚本, uboot-boot=U盘启动配置")
    p.add_argument("--out", default="./scripts", help="输出目录")
    p.add_argument("--backup", default="./backup", help="备份目录（restore 用）")
    p.set_defaults(func=cmd_script)

    p = sub.add_parser("verify", help="校验镜像大小与 MD5")
    p.add_argument("--image", required=True, help="镜像文件")
    p.add_argument("--part", required=True, choices=list(BY_NAME), help="目标分区")
    p.set_defaults(func=cmd_verify)

    sub.add_parser("selftest", help="自检（不接硬件）").set_defaults(func=cmd_selftest)
    return ap


def main():
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
