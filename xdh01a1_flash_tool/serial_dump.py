"""通过串口 base64 流式导出 NAND 分区到电脑。
设备端: nanddump -q -f - /dev/mtdX | base64 | tr -d '\\n'
电脑端: 识别 __BEGIN__/__END__ 标记，收集 base64，解码保存。

用法:
  python serial_dump.py --port COM3 --parts bootloader              # 先传一个测试
  python serial_dump.py --port COM3 --parts bootloader,tpl,boot0,boot1
  python serial_dump.py --port COM3 --all                            # 全部
"""
import argparse
import base64
import os
import re
import sys
import time

import serial

LOG = "serial_dump.log"
PARTITIONS = {
    "bootloader": (0, 0x00200000),
    "tpl":        (1, 0x00200000),
    "boot0":      (2, 0x00400000),
    "boot1":      (3, 0x00400000),
    "system0":    (4, 0x01400000),
    "system1":    (5, 0x01400000),
    "opt":        (6, 0x03600000),
    "data":       (7, 0x013c0000),
}
HEXCHARS = set(b"0123456789abcdefABCDEF")


def log(msg):
    print(msg, flush=True)
    with open(LOG, "a", encoding="utf-8", errors="replace") as fh:
        fh.write(msg + "\n")


def rx(ser, wait):
    time.sleep(wait)
    out = b""
    dl = time.time() + 0.4
    while time.time() < dl:
        d = ser.read(8192)
        if not d:
            break
        out += d
        dl = time.time() + 0.3
    return out


def run(ser, cmd, wait=1.5):
    ser.write((cmd + "\n").encode())
    r = rx(ser, wait)
    txt = r.decode("utf-8", "replace")
    line = "$ " + cmd + " -> " + repr(txt[-300:])
    log(line)
    return txt


def prep_shell(ser):
    ser.write(b"\n")
    time.sleep(0.3)
    run(ser, "echo 0 4 1 7 > /proc/sys/kernel/printk", wait=1)
    r = run(ser, "echo SHELLOK_3355", wait=1.2)
    if "SHELLOK_3355" not in [l.strip() for l in r.splitlines()]:
        return False
    # 关闭回显，并清空缓冲区里残留的回显字符
    ser.write(b"stty -echo\n")
    time.sleep(0.8)
    ser.reset_input_buffer()
    return True


def transfer(ser, name, idx, expect_size, outdir, compress=True):
    begin = ("__BEGIN_" + name + "__").encode()
    end = ("__END_" + name + "__").encode()
    # 用 dd 读 MTD 字符设备输出到 stdout（nanddump -f - 不支持 stdout，会当文件名）
    # 可选 gzip 压缩后再 xxd -p 输出纯 hex
    if compress:
        cmd = ("echo __BEGIN_%s__; dd if=/dev/mtd%d bs=64k 2>/dev/null | gzip -c -9 | xxd -p -c 256; "
               "echo __END_%s__") % (name, idx, name)
    else:
        cmd = ("echo __BEGIN_%s__; dd if=/dev/mtd%d bs=64k 2>/dev/null | xxd -p -c 256; "
               "echo __END_%s__") % (name, idx, name)
    log(f"\n===== 开始传输 {name} (mtd{idx}, 期望 {expect_size} 字节, compress={compress}) =====")
    ser.reset_input_buffer()
    ser.write((cmd + "\n").encode())

    buf = b""
    t0 = time.time()
    timeout = max(900, expect_size / 5000 * 3)  # 宽松超时
    # 一次性读到 END 标记为止（dump_diag 验证过的稳健逻辑）
    got_begin = False
    while time.time() - t0 < timeout:
        d = ser.read(8192)
        if not d:
            continue
        buf += d
        if not got_begin and begin in buf:
            got_begin = True
            log(f"[*] 收到 BEGIN 标记 ({time.time()-t0:.1f}s)")
            # 只保留 BEGIN 之后的内容
            buf = buf[buf.index(begin) + len(begin):]
        if got_begin and end in buf:
            break
        if got_begin and len(buf) % 400000 < 8192 and len(buf) > 0:
            log(f"  [{name}] 已收 {len(buf)/1024/1024:.2f}MB(原始)")

    if not got_begin or end not in buf:
        log(f"[FAIL] 未完整收到 BEGIN/END (got_begin={got_begin}, end={end in buf}, buf={len(buf)})")
        return None

    # 从 BEGIN 和 END 之间的区间提取 hex（过滤所有非 hex 字符）
    mid = buf[:buf.index(end)]
    collected = bytearray(c for c in mid if c in HEXCHARS)
    log(f"[*] 区间 {len(mid)} 字节，提取 hex {len(collected)} 字符")
    try:
        h = bytes(collected).decode()
        if len(h) % 2:
            h = h[:-1]
        comp = bytes.fromhex(h)
        raw = __import__("gzip").decompress(comp) if compress else comp
    except Exception as e:
        log(f"[FAIL] hex/gzip 解码失败: {e}")
        return None

    dur = time.time() - t0
    log(f"[*] 解码得到 {len(raw)} 字节，耗时 {dur:.1f}s，{len(raw)/dur/1024:.1f}KB/s")
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, f"{name}.img")
    with open(path, "wb") as fh:
        fh.write(raw)

    if len(raw) == expect_size:
        log(f"[OK] {name} 大小正确 -> {path}")
    else:
        log(f"[WARN] {name} 大小 {len(raw)} != 期望 {expect_size}（可能有坏块跳过），已保存 -> {path}")
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--parts", default=None, help="逗号分隔的分区名")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--no-compress", action="store_true", help="禁用 gzip 压缩（代码镜像压缩率高，默认开）")
    ap.add_argument("--out", default="./backup")
    args = ap.parse_args()

    log(f"\n===== 串口导出会话 {time.strftime('%H:%M:%S')} =====")
    if args.all:
        parts = list(PARTITIONS)
    elif args.parts:
        parts = [p.strip() for p in args.parts.split(",")]
    else:
        parts = ["bootloader"]

    ser = serial.Serial(args.port, args.baud, timeout=0.3)
    ser.reset_input_buffer()
    log(f"[*] 串口 {args.port} @ {args.baud} 已打开")
    if not prep_shell(ser):
        log("[FAIL] 没拿到 shell，请先短接进 console")
        ser.close()
        return
    log("[*] shell 就绪，回显已关闭")

    ok = []
    for name in parts:
        if name not in PARTITIONS:
            log(f"[!] 未知分区 {name}，跳过")
            continue
        idx, size = PARTITIONS[name]
        p = transfer(ser, name, idx, size, args.out, compress=not args.no_compress)
        if p:
            ok.append(name)

    # 恢复回显
    try:
        ser.write(b"stty echo\n")
        time.sleep(0.3)
    except Exception:
        pass
    ser.close()
    log(f"\n[DONE] 成功导出: {ok}")
    log(f"[*] 文件在 {os.path.abspath(args.out)}")


if __name__ == "__main__":
    main()
