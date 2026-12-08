import serial, time, re, binascii, zlib
s = serial.Serial('COM3', 115200, timeout=0.3); s.reset_input_buffer()

def send(cmd, w=1.0):
    s.reset_input_buffer()
    s.write((cmd + '\r\n').encode()); time.sleep(w)
    out = b''; end = time.time() + 0.3
    while time.time() < end:
        d = s.read(16384)
        if d: out += d; end = time.time() + 0.25
    return out.decode('utf-8', 'replace')

s.write(b'\r\n'); time.sleep(0.4); s.reset_input_buffer()
send('echo 0 0 0 0 > /proc/sys/kernel/printk', 1.0)

# 确认 nand_env 真实大小：读 128KB，看有效数据到哪
N = 131072
s.reset_input_buffer()
cmd = 'dd if=/dev/nand_env bs=%d count=1 2>/dev/null | od -An -tx1 -v' % N
s.write((cmd + '\r\n').encode())
blob = b''; end = time.time() + 40
while time.time() < end:
    d = s.read(65536)
    if d: blob += d; end = time.time() + 10
    else: time.sleep(0.05)
t = blob.decode('utf-8', 'replace')
good = [l.strip() for l in t.splitlines() if re.fullmatch(r'[0-9a-fA-F ]{16,48}', l.strip())]
hexchars = ''.join(''.join(l.split()) for l in good)
data = binascii.unhexlify(hexchars) if len(hexchars) % 2 == 0 else b''
print('导出 %d 字节' % len(data), flush=True)
# 找尾部非00位置
last_nz = len(data.rstrip(b'\x00'))
print('最后一个非00字节位置:', last_nz, flush=True)
print('头8字节:', data[:8].hex(' '), flush=True)
# 分析：env区可能是固定大小，CRC覆盖 "有效数据 + 补齐"
# 先保存
open('nand_env_full.bin', 'wb').write(data)
stored = int.from_bytes(data[:4], 'little')
print('存储CRC=0x%08x' % stored, flush=True)

# 关键：Amlogic 的 CRC 算法 —— 覆盖从 offset4 到 env区末尾，但 env区在nand里是固定size
# 尝试：对 body 的前 last_nz 长度算各种 crc
body = data[4:]
# 暴力：所有前缀长度 + 各种初始/异或
hits = []
for k in range(1, min(len(body), last_nz+10) + 1):
    c = zlib.crc32(body[:k]) & 0xffffffff
    if c == stored: hits.append(('prefix', k))
    if (~c & 0xffffffff) == stored: hits.append(('prefix_not', k))
print('前缀匹配:', hits[:10], flush=True)

# 尝试：CRC 覆盖固定块，body 后面补 0 或 FF 到 2的幂
for padbyte in [0x00, 0xff]:
    for tgt in [0x2000, 0x4000, 0x8000, 0x10000]:
        base = body[:tgt] if len(body) >= tgt else body + bytes([padbyte])*(tgt-len(body))
        c = zlib.crc32(base) & 0xffffffff
        if c == stored or (~c & 0xffffffff) == stored:
            print('PAD MATCH pad=%02x tgt=0x%x crc=0x%08x' % (padbyte, tgt, c), flush=True)
s.close()
