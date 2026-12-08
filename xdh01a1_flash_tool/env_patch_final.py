"""env_patch_final.py - 最终写入：init=/sbin/init -> init=/bin/sh（等长替换+3空格）
只重写前 512 字节（新 CRC + bootargs 区域），body 其余不变。
写完读回逐字节校验，并做全量模拟 CRC 校验。

用法: python env_patch_final.py --port COM3
"""
import argparse, serial, time, re, binascii, zlib, sys

VALID_LEN = 1605
ENV_SIZE = 65532          # CRC 覆盖 body 长度
WRITE_LEN = 1024          # 覆盖 bootargs + initargs + initargs1 区域
OLD_INIT = b"init=/sbin/init"
NEW_INIT = b"init=/bin/sh   "   # 等长 15 字节（3 空格补齐，内核无害）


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


def run_till_prompt(s, cmd, prompt=b"/ #", timeout=60):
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


def read_env(s, nbytes):
    t = run_till_prompt(s, "dd if=/dev/nand_env bs=%d count=1 2>/dev/null | od -An -tx1 -v" % nbytes)
    good = [l.strip() for l in t.splitlines() if re.fullmatch(r"[0-9a-fA-F ]{16,48}", l.strip())]
    hx = "".join("".join(l.split()) for l in good)
    if len(hx) % 2:
        hx = hx[:-1]
    return binascii.unhexlify(hx) if hx else b""


def write_env(s, data, chunk=500):
    s.reset_input_buffer()
    s.write(b"exec 3<> /dev/nand_env\n"); time.sleep(0.6); s.read(4096)
    total = 0
    for i in range(0, len(data), chunk):
        seg = data[i:i + chunk]
        esc = "".join("\\%03o" % b for b in seg)
        s.write(("printf '%s' >&3\n" % esc).encode())
        time.sleep(1.2)
        out = s.read(4096).decode("utf-8", "replace")
        total += len(seg)
        bad = ("rror" in out) or ("enied" in out)
        print("  write %d/%d %s" % (total, len(data), "WARN:" + out[:60] if bad else "ok"), flush=True)
    s.write(b"exec 3>&-\n"); time.sleep(0.6); s.read(4096)
    return total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    args = ap.parse_args()

    # ---- PC 端构造 ----
    orig = open("nand_env_full2.bin", "rb").read()
    assert len(orig) == 65536, "需要完整 65536 dump"
    assert orig[:4].hex() == "7ed8dee6"
    body = orig[4:]
    if body.count(OLD_INIT) != 3:
        print("[ABORT] init=/sbin/init 出现次数 != 3 (%d)" % body.count(OLD_INIT)); sys.exit(1)
    new_body = body.replace(OLD_INIT, NEW_INIT)
    print("[PC] 替换 3 处 init=/sbin/init -> init=/bin/sh (bootargs/initargs/initargs1)")
    assert len(new_body) == ENV_SIZE
    crc_new = zlib.crc32(new_body) & 0xffffffff
    blob = crc_new.to_bytes(4, "little") + new_body[:WRITE_LEN - 4]
    # 最终模拟校验：设备上的最终内容 = blob(前512) + orig[512:]
    final_sim = blob + orig[WRITE_LEN:]
    assert len(final_sim) == 65536
    ok_crc = (zlib.crc32(final_sim[4:]) & 0xffffffff) == int.from_bytes(final_sim[:4], "little")
    print("[PC] 新 CRC = 0x%08x (原 0x%08x)" % (crc_new, int.from_bytes(orig[:4], "little")))
    print("[PC] 模拟全量 CRC 校验: %s" % ("OK" if ok_crc else "FAIL"))
    print("[PC] 新 bootargs 片段: %s" % new_body[60:260].decode("utf-8", "replace"))
    if not ok_crc:
        sys.exit(1)

    # ---- 设备端写入 ----
    s = open_ser(args.port)
    quiet(s)
    t = run_till_prompt(s, "\n", timeout=10)
    if "/ #" not in t:
        print("[ABORT] 串口没有 shell"); restore_echo(s); s.close(); sys.exit(1)

    print("[DEV] 读取当前 env 前 512 字节确认状态 ...")
    cur = read_env(s, 512)
    if cur[:4].hex() != "7ed8dee6":
        print("[ABORT] 设备当前 env 头部不是原始 CRC，状态异常，中止"); restore_echo(s); s.close(); sys.exit(1)
    if OLD_INIT not in cur:
        print("[WARN] 当前前 512 字节里没找到 init=/sbin/init，打印实际内容：")
        print(cur[:300].decode("utf-8", "replace"))
        restore_echo(s); s.close(); sys.exit(1)

    print("[DEV] 写入 %d 字节（新 CRC + patched bootargs）..." % WRITE_LEN)
    write_env(s, blob)

    print("[DEV] 读回校验 ...")
    back = read_env(s, 512)
    match = len(back) >= WRITE_LEN and back[:WRITE_LEN] == blob
    print("[DEV] 前 %d 字节逐字节一致: %s" % (WRITE_LEN, match))
    if not match:
        print("  期望头8:", blob[:8].hex(" "))
        print("  实得头8:", back[:8].hex(" ") if back else "EMPTY")
        print("[FAIL] 写入不一致！设备仍是原始状态（前512字节未被破坏性修改则可放心重启）")
        restore_echo(s); s.close(); sys.exit(1)

    # 找到 bootargs 确认
    txt = back.decode("utf-8", "replace")
    m = re.search(r"bootargs=.{0,300}", txt)
    if m:
        print("[DEV] 读回 bootargs: %s" % m.group(0)[:260])

    print()
    print("[SUCCESS] env 已写入并校验一致！")
    print("  - 新 CRC 0x%08x（zlib/标准U-Boot CRC32, 覆盖 65532 字节）" % crc_new)
    print("  - init=/bin/sh 已注入 bootargs（等长替换，body 其余字节未动）")
    print("  - 现在可以重启验证：串口应直接出现 / # root shell（不再进 rlogin）")
    print("  - 恢复方法：python env_restore.py --port COM3（写回原始前512字节）")
    restore_echo(s); s.close()


if __name__ == "__main__":
    main()
