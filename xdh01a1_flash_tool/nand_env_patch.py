#!/usr/bin/env python3
"""
nand_env_patch.py - 免短接方案：通过 /dev/nand_env 原地修改 bootargs，
把 init=/sbin/init 改成 init=/bin/sh，重启后串口直接进 root shell。

背景：
  Amlogic 把 U-Boot 环境变量暴露成字符设备 /dev/nand_env (243,0)。
  env 块结构：头 4 字节 CRC32(小端) + 若干 "key=value\\0" + "\\0\\0" 结尾。
  bootargs 是明文（不像 inittab 被压缩），可直接改。

用法：
  python nand_env_patch.py --port COM3 --mode probe   # 探测工具+读env明文+dump hex
  python nand_env_patch.py --port COM3 --mode patch   # 改init=并写回(需先probe确认)
  python nand_env_patch.py --port COM3 --mode revert  # 从备份恢复

安全：
  - patch 前先用读出的内容验证 CRC32 算法，不匹配则拒绝写。
  - 先在设备 /dev/ 下备份原 env 块，写回后 dd 读回校验。
  - 全程不改任何 UBIFS 分区。
"""
import argparse, serial, time, re, binascii, zlib, os, sys

ENV_DEV = "/dev/nand_env"
BAK_DEV = "/dev/nand_env.bak"
HEXDUMP_FILE = "nand_env_dump.bin"

# 已知原始 bootargs（来自上次明文读取）
OLD_INIT = b"init=/sbin/init"
NEW_INIT = b"init=/bin/sh"


def open_ser(port):
    s = serial.Serial(port, 115200, timeout=0.2)
    s.reset_input_buffer()
    return s


def quiet(s):
    s.write(b"\n"); time.sleep(0.4)
    s.write(b"stty -echo\n"); time.sleep(0.4)
    s.write(b"echo 0 4 1 7 > /proc/sys/kernel/printk\n"); time.sleep(0.8)
    s.reset_input_buffer()


def restore_echo(s):
    s.write(b"stty echo\n"); time.sleep(0.2)


NOISE = ('UBIFS','ubifs_','Call trace','show_stack','dump_backtrace','CPU:','PID:','Comm:',
         'nand:','Not a node','00000000:','[ ')


def clean(t):
    return '\n'.join(l for l in t.splitlines()
                     if l.strip() and not l.strip().startswith('[')
                     and not any(n in l for n in NOISE))


def run(s, cmd, w=1.8, show=3000):
    s.reset_input_buffer()
    s.write((cmd + '\n').encode())
    time.sleep(w)
    out = b''; end = time.time() + 0.4
    while time.time() < end:
        d = s.read(8192)
        if d: out += d; end = time.time() + 0.35
    return clean(out.decode('utf-8', 'replace'))[:show]


def dump_hex(s, nbytes):
    """用 od -An -tx1 -v 读字符设备（比 xxd 通用），完整接收不截断。"""
    s.reset_input_buffer()
    # 优先 od（busybox 必有），分块避免管道 SIGPIPE
    cmd = f"dd if={ENV_DEV} bs={nbytes} count=1 2>/dev/null | od -An -tx1 -v"
    s.write((cmd + '\n').encode())
    blob = b''; end = time.time() + 4
    while time.time() < end:
        d = s.read(65536)
        if d: blob += d; end = time.time() + 3
        else: time.sleep(0.05)
    t = blob.decode('utf-8', 'replace')
    hexchars = re.findall(r'\b[0-9a-fA-F]{2}\b', t)
    data = binascii.unhexlify(''.join(hexchars)) if len(hexchars) % 2 == 0 else b''
    return data, t


def write_hex(s, data):
    """用 printf 八进制转义写回字符设备，分段避免命令行过长。"""
    # busybox printf 支持 \ooo（3位八进制）
    esc = ''.join(f'\\{b:03o}' for b in data)
    CHUNK = 1500  # 每段字节数
    total = 0
    for i in range(0, len(data), CHUNK):
        seg = data[i:i+CHUNK]
        seg_esc = ''.join(f'\\{b:03o}' for b in seg)
        cmd = f"printf '{seg_esc}' >> {ENV_DEV}"
        s.reset_input_buffer()
        s.write((cmd + '\n').encode()); time.sleep(2.0)
        out = s.read(4096).decode('utf-8','replace')
        ok = 'error' not in out.lower() and 'denied' not in out.lower()
        total += len(seg)
        print(f"  写入 {total}/{len(data)} 字节 {'OK' if ok else 'WARN:'+out[:80]}")
    return total


def parse_env(data):
    """解析 env 块：返回 (crc_stored, body_pairs, end)"""
    if len(data) < 8:
        return None
    crc = int.from_bytes(data[:4], 'little')
    body = data[4:]
    # 按 \0 分割成 key=value
    parts = body.split(b'\x00')
    pairs = []
    for p in parts:
        if not p: continue
        if b'=' in p:
            k, v = p.split(b'=', 1)
            pairs.append((k, v))
    return crc, pairs


def crc_matches(data):
    """验证 CRC32 算法：尝试对 body 的不同范围算 crc，看哪个匹配头4字节。"""
    if len(data) < 8:
        return None, None
    stored = int.from_bytes(data[:4], 'little')
    body = data[4:]
    candidates = []
    # 常见：CRC 覆盖整个 body（到块尾），或到第一个 \0\0 结束
    for name, region in [
        ("body_all", body),
        ("body_no_trailing", body.rstrip(b'\x00')),
        ("body_first_pair", body.split(b'\x00\x00')[0]),
    ]:
        c = zlib.crc32(region) & 0xffffffff
        candidates.append((name, c, c == stored))
    return stored, candidates


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', default='COM3')
    ap.add_argument('--mode', choices=['probe','patch','revert'], default='probe')
    ap.add_argument('--env-size', type=int, default=8192, help='env块大小(probe后确认)')
    ap.add_argument('--yes', action='store_true', help='跳过确认')
    args = ap.parse_args()

    s = open_ser(args.port)
    quiet(s)

    if args.mode == 'probe':
        print("[PROBE] 工具探测:")
        for cmd in ['command -v od', 'command -v xxd', 'command -v printf',
                    'command -v dd', 'ls -l ' + ENV_DEV]:
            print(f"  $ {cmd}\n    {run(s, cmd, 1.5)}")
        print("\n[PROBE] bootargs 明文:")
        print(run(s, f"grep -a -o 'bootargs=[^\\x00]*' {ENV_DEV} 2>&1 | head -3", 2.0))
        print("\n[PROBE] dump env 前 4KB:")
        data, raw = dump_hex(s, 4096)
        print(f"  实收 {len(data)} 字节")
        if data:
            open(HEXDUMP_FILE, 'wb').write(data)
            print(f"  已保存 {HEXDUMP_FILE}")
            print("  头16字节:", data[:16].hex(' '))
            stored, cands = crc_matches(data)
            print(f"  存储CRC: 0x{stored:08x}" if stored is not None else "  CRC 读取失败")
            if cands:
                for name, c, ok in cands:
                    print(f"    {name:20s} crc=0x{c:08x} {'<== MATCH' if ok else ''}")
            parsed = parse_env(data)
            if parsed:
                _, pairs = parsed
                for k, v in pairs[:20]:
                    print(f"    {k.decode('utf-8','replace')} = {v[:120].decode('utf-8','replace')}")

    elif args.mode == 'patch':
        if not os.path.exists(HEXDUMP_FILE):
            print(f"[FAIL] 缺少 {HEXDUMP_FILE}，请先跑 probe"); restore_echo(s); s.close(); sys.exit(1)
        data = bytearray(open(HEXDUMP_FILE, 'rb').read())
        if OLD_INIT not in bytes(data):
            print("[FAIL] dump 中未找到 init=/sbin/init，可能 dump 不完整"); restore_echo(s); s.close(); sys.exit(1)
        stored, cands = crc_matches(bytes(data))
        match_name = next((n for n, c, ok in (cands or []) if ok), None)
        if not match_name:
            print("[FAIL] CRC 算法未确认，拒绝写入"); restore_echo(s); s.close(); sys.exit(1)
        print(f"[patch] CRC 算法确认: {match_name}")

        old = bytes(data)
        new = old.replace(OLD_INIT, NEW_INIT)
        # 补 \0 保持总长度不变（CRC 覆盖范围不变）
        new += b'\x00' * (len(old) - len(new))
        assert len(new) == len(old)

        # 重算 CRC：按匹配到的覆盖范围重算并写回头4字节
        body = new[4:]
        if match_name == 'body_all': region = body
        elif match_name == 'body_no_trailing': region = body.rstrip(b'\x00')
        elif match_name == 'body_first_pair': region = body.split(b'\x00\x00')[0]
        else: region = body
        newcrc = zlib.crc32(region) & 0xffffffff
        new = newcrc.to_bytes(4, 'little') + new[4:]
        print(f"[patch] 新 CRC: 0x{newcrc:08x}")

        if not args.yes:
            ans = input(f"确认写入 {ENV_DEV}? 新 bootargs 将用 init=/bin/sh [y/N]: ")
            if ans.strip().lower() != 'y':
                print("[取消]"); restore_echo(s); s.close(); sys.exit(0)

        print("[patch] 备份原 env 到 " + BAK_DEV)
        print(run(s, f"dd if={ENV_DEV} of={BAK_DEV} bs=1 count={len(old)} 2>&1 && echo BAK_OK", 3.0))
        # 清空目标再写
        s.write(f": > {ENV_DEV}\n".encode()); time.sleep(1.0)
        print(f"[patch] 写回 {len(new)} 字节")
        write_hex(s, bytes(new))
        # 读回验证
        back, _ = dump_hex(s, len(new))
        ok = (back == new)
        print(f"[patch] 读回校验: {'OK 逐字节一致' if ok else 'DIFF 不一致'}")
        if not ok and len(back) >= len(new):
            print("  前16字节 期望:", new[:16].hex(' '))
            print("  前16字节 实得:", back[:16].hex(' '))
        print("[patch] 完成。断电重启后串口应直接进 /bin/sh（无 rlogin）。")
        print("[patch] 如需恢复: python nand_env_patch.py --mode revert")

    elif args.mode == 'revert':
        print("[revert] 从备份恢复")
        print(run(s, f"dd if={BAK_DEV} of={ENV_DEV} bs=1 2>&1 && echo REVERT_OK", 3.0))

    restore_echo(s)
    s.close()


if __name__ == '__main__':
    main()
