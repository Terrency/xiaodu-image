"""env_redump.py - 1) 清理残留恢复原始env  2) 分块完整重新dump env（防截断）
用法: python env_redump.py --port COM3
"""
import argparse, serial, time, re, binascii, sys

VALID_LEN = 1605


def open_ser(port):
    s = serial.Serial(port, 115200, timeout=0.2)
    s.reset_input_buffer()
    return s


def quiet(s):
    s.write(b"\n"); time.sleep(0.5)
    s.write(b"stty -echo\n"); time.sleep(0.5)
    s.write(b"echo 0 0 0 0 > /proc/sys/kernel/printk\n"); time.sleep(0.6)
    s.write(b"dmesg -n 1\n"); time.sleep(0.6)
    s.reset_input_buffer()


def restore_echo(s):
    s.write(b"stty echo\n"); time.sleep(0.3)


def run_till_prompt(s, cmd, prompt=b"/ #", timeout=120):
    s.reset_input_buffer()
    s.write((cmd + "\n").encode())
    out = b""; end = time.time() + timeout
    while time.time() < end:
        d = s.read(16384)
        if d:
            out += d
            if out.rstrip().endswith(prompt):
                break
        else:
            time.sleep(0.05)
    return out.decode("utf-8", "replace")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    args = ap.parse_args()
    s = open_ser(args.port)
    quiet(s)
    log = open("env_redump.log", "a", encoding="utf-8", errors="replace")

    def L(m):
        print(m, flush=True); log.write(m + "\n"); log.flush()

    # 0. 确认 shell
    t = run_till_prompt(s, "\n", timeout=10)
    if "/ #" not in t:
        L("[ABORT] 串口没有 shell 提示符，确认设备已启动完成再跑")
        restore_echo(s); s.close(); sys.exit(1)
    L("[0] shell OK")

    # 1. 清理残留：原始1605字节 + 00 填充到 8192
    orig = open("nand_env_full.bin", "rb").read()[:VALID_LEN]
    if orig[:4].hex() != "7ed8dee6":
        L("[ABORT] 本地 nand_env_full.bin 头部不对")
        restore_echo(s); s.close(); sys.exit(1)
    clean = orig + b"\x00" * (8192 - VALID_LEN)
    L("[1] 清理 0-8192 区间，恢复原始内容 ...")
    s.write(b"exec 3<> /dev/nand_env\n"); time.sleep(0.6); s.read(4096)
    for i in range(0, len(clean), 600):
        seg = clean[i:i + 600]
        esc = "".join("\\%03o" % b for b in seg)
        s.write(("printf '%s' >&3\n" % esc).encode()); time.sleep(1.2); s.read(4096)
    s.write(b"exec 3>&-\n"); time.sleep(0.6); s.read(4096)
    L("    写完，读回验证 ...")
    t = run_till_prompt(s, "dd if=/dev/nand_env bs=8192 count=1 2>/dev/null | od -An -tx1 -v | grep -c 'wb74 65 73 74' ; echo GREP_DONE")
    L("    wbtest 残留 grep 计数: " + t.split("GREP_DONE")[0].strip().splitlines()[-1] if "GREP_DONE" in t else t[:200])

    # 2. 分块完整 dump：128KB，8KB一块，32块
    L("[2] 完整重新 dump env (128KB / 32 x 8KB) ...")
    t = run_till_prompt(s,
        "for i in 0 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31; do "
        "dd if=/dev/nand_env bs=8192 count=1 skip=$i 2>/dev/null | od -An -tx1 -v; done; echo DUMP_END",
        timeout=200)
    good = [l.strip() for l in t.splitlines() if re.fullmatch(r"[0-9a-fA-F ]{16,48}", l.strip())]
    hx = "".join("".join(l.split()) for l in good)
    if len(hx) % 2:
        hx = hx[:-1]
    data = binascii.unhexlify(hx) if hx else b""
    L("    收到 %d 字节" % len(data))
    open("nand_env_full2.bin", "wb").write(data)
    L("    头8: %s" % data[:8].hex(" "))
    last_nz = len(data.rstrip(b"\x00"))
    last_ff = len(data.rstrip(b"\xff"))
    L("    最后非00位置: %d, 最后非FF位置: %d" % (last_nz, last_ff))
    L("[DONE] 保存 nand_env_full2.bin")
    restore_echo(s); log.close(); s.close()


if __name__ == "__main__":
    main()
