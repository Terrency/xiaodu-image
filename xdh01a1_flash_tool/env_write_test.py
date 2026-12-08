"""env_write_test.py - 验证 /dev/nand_env 驱动是否在 write 时自动重算 CRC。

流程（全自动，无需人工干预）：
  1. 设备端备份 env -> /dev/nand_env.bak
  2. 读 env 有效数据（od 方式，只读前 4KB，快）
  3. 构造测试 payload：原内容 + 在末尾双 \\0 前插入 "wbtest=1\\0"
  4. 用 exec 3<>（保持 fd，f_pos 连续）分段 printf 写入
  5. 读回，对比头 4 字节 CRC：
       CRC 变了   -> 驱动自动重算 CRC，免短接方案成立
       CRC 没变   -> 驱动是裸写，CRC 必须自己算对
  6. 无论结果如何，立即用同样方式写回原始字节，再读回确认恢复
  7. 输出 VERDICT

用法: python env_write_test.py --port COM3
"""
import argparse, serial, time, re, binascii, sys

VALID_LEN = 1605          # 原始 env 有效数据长度（含 CRC 头）
TESTVAR = b"wbtest=1\x00"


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


def run(s, cmd, w=2.0, idle=0.4, timeout=20):
    s.reset_input_buffer()
    s.write((cmd + "\n").encode())
    out = b""; end = time.time() + timeout
    while time.time() < end:
        d = s.read(16384)
        if d:
            out += d; end = min(end, time.time() + idle)
        else:
            time.sleep(0.05)
    return out.decode("utf-8", "replace")


def read_env(s, nbytes=4096):
    cmd = "dd if=/dev/nand_env bs=%d count=1 2>/dev/null | od -An -tx1 -v" % nbytes
    t = run(s, cmd, timeout=40)
    good = [l.strip() for l in t.splitlines() if re.fullmatch(r"[0-9a-fA-F ]{16,48}", l.strip())]
    hx = "".join("".join(l.split()) for l in good)
    if len(hx) % 2:
        hx = hx[:-1]
    return binascii.unhexlify(hx) if hx else b""


def write_env(s, data, chunk=600):
    """exec 3<> 保持同一 fd（f_pos 连续），分段 printf 八进制转义写入。"""
    s.reset_input_buffer()
    s.write(b"exec 3<> /dev/nand_env\n"); time.sleep(0.6)
    s.read(4096)
    total = 0
    for i in range(0, len(data), chunk):
        seg = data[i:i + chunk]
        esc = "".join("\\%03o" % b for b in seg)
        s.write(("printf '%s' >&3\n" % esc).encode())
        time.sleep(1.2)
        out = s.read(4096).decode("utf-8", "replace")
        bad = ("rror" in out) or ("enied" in out)
        total += len(seg)
        print("  write %d/%d %s" % (total, len(data), "WARN:" + out[:60] if bad else "ok"), flush=True)
    s.write(b"exec 3>&-\n"); time.sleep(0.6)
    s.read(4096)
    return total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    args = ap.parse_args()
    s = open_ser(args.port)
    quiet(s)
    log = open("env_write_test.log", "a", encoding="utf-8", errors="replace")

    def L(msg):
        print(msg, flush=True)
        log.write(msg + "\n"); log.flush()

    # 1. 设备端备份
    L("[1] 设备端备份 /dev/nand_env -> /dev/nand_env.bak")
    t = run(s, "dd if=/dev/nand_env of=/dev/nand_env.bak bs=65536 count=1 2>&1; ls -l /dev/nand_env.bak", timeout=25)
    L(t.strip()[:400])

    # 2. 读原始 env
    L("[2] 读取原始 env 前 4KB ...")
    base = read_env(s)
    L("    读到 %d 字节, 头8: %s" % (len(base), base[:8].hex(" ") if base else "EMPTY"))
    if len(base) < VALID_LEN or base[:4].hex() != "7ed8dee6":
        L("[ABORT] 读到的 env 头不是 7e d8 de e6，中止（不写任何东西）")
        restore_echo(s); s.close(); sys.exit(1)
    orig = base[:VALID_LEN]
    orig_crc = int.from_bytes(orig[:4], "little")
    L("    原始 CRC = 0x%08x, 有效 %d 字节" % (orig_crc, VALID_LEN))

    # 3. 构造测试 payload
    tail = orig[4:].rstrip(b"\x00")
    # 在末尾最后一个变量后追加 wbtest=1，再补双 \0 结尾
    payload = orig[:4] + tail + b"\x00" + TESTVAR + b"\x00"
    L("[3] 测试 payload %d 字节 (原 %d), 尾部: %s" % (len(payload), VALID_LEN, payload[-30:].hex(" ")))

    # 4. 写入测试 payload
    L("[4] 写入测试 payload ...")
    write_env(s, payload)
    time.sleep(1.0)
    back = read_env(s)
    L("    读回 %d 字节, 头8: %s" % (len(back), back[:8].hex(" ") if back else "EMPTY"))
    back_crc = int.from_bytes(back[:4], "little") if len(back) >= 4 else 0
    has_test = b"wbtest=1" in back
    L("    读回 CRC = 0x%08x  (原 0x%08x)  含 wbtest=%s" % (back_crc, orig_crc, has_test))

    verdict = None
    if has_test and back_crc != orig_crc:
        verdict = "DRIVER_RECOMPUTES_CRC"
        L("[VERDICT] ✅ 驱动自动重算 CRC！免短接方案成立，可以直接改 init=")
    elif has_test and back_crc == orig_crc:
        verdict = "RAW_WRITE_CRC_KEEP"
        L("[VERDICT] ⚠️ 驱动是裸写且保留原 CRC —— 写入的 CRC 必须自算正确")
    elif not has_test:
        verdict = "WRITE_REJECTED_OR_PARTIAL"
        L("[VERDICT] ❌ 写入未生效（驱动可能校验 CRC 后拒绝，或写法不对）")

    # 5. 恢复：写回原始字节
    L("[5] 恢复原始 env 内容 ...")
    write_env(s, orig)
    time.sleep(1.0)
    chk = read_env(s)
    chk_crc = int.from_bytes(chk[:4], "little") if len(chk) >= 4 else 0
    same = len(chk) >= VALID_LEN and chk[:VALID_LEN] == orig
    L("    恢复后 CRC = 0x%08x  逐字节一致=%s  含 wbtest=%s" % (chk_crc, same, b"wbtest" in chk))
    L("[6] RECOVERED=%s  VERDICT=%s" % ("YES" if (same and b"wbtest" not in chk) else "CHECK", verdict or "UNKNOWN"))
    log.write("FINAL VERDICT: %s\n" % verdict)
    restore_echo(s)
    log.close()
    s.close()
    print("[DONE] 日志: env_write_test.log", flush=True)


if __name__ == "__main__":
    main()
