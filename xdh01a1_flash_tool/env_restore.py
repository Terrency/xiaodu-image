"""env_restore.py - 恢复原始 env 前 512 字节（撤销 init=/bin/sh 注入）
用法: python env_restore.py --port COM3
"""
import serial, time, re, binascii

WRITE_LEN = 1024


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


def main():
    orig = open("nand_env_full2.bin", "rb").read()[:WRITE_LEN]
    assert orig[:4].hex() == "7ed8dee6", "原始 dump 不对"
    s = open_ser("COM3")
    quiet(s)
    run_till_prompt(s, "\n", timeout=10)
    print("[restore] 写回原始前 %d 字节 ..." % WRITE_LEN)
    s.write(b"exec 3<> /dev/nand_env\n"); time.sleep(0.6); s.read(4096)
    for i in range(0, len(orig), 500):
        seg = orig[i:i + 500]
        esc = "".join("\\%03o" % b for b in seg)
        s.write(("printf '%s' >&3\n" % esc).encode()); time.sleep(1.2); s.read(4096)
    s.write(b"exec 3>&-\n"); time.sleep(0.6); s.read(4096)
    back = read_env(s, WRITE_LEN)
    ok = len(back) >= WRITE_LEN and back[:WRITE_LEN] == orig
    print("[restore] 校验: %s" % ("OK 已恢复原始 env" if ok else "FAIL"))
    restore_echo(s); s.close()


if __name__ == "__main__":
    main()
