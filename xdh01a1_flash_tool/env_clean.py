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
# 确认日志已关
send('echo 0 0 0 0 > /proc/sys/kernel/printk', 1.0)
# 裸 od 导出（刷屏已停，无需过滤）
N = 8192
s.reset_input_buffer()
cmd = 'dd if=/dev/nand_env bs=%d count=1 2>/dev/null | od -An -tx1 -v' % N
s.write((cmd + '\r\n').encode())
blob = b''; end = time.time() + 20
while time.time() < end:
    d = s.read(65536)
    if d: blob += d; end = time.time() + 6
    else: time.sleep(0.05)
t = blob.decode('utf-8', 'replace')
# 严格只取纯hex行（每行16个2位hex）
good = [l.strip() for l in t.splitlines() if re.fullmatch(r'[0-9a-fA-F ]{16,48}', l.strip())]
hexchars = ''.join(''.join(l.split()) for l in good)
data = binascii.unhexlify(hexchars) if len(hexchars) % 2 == 0 else b''
print('干净导出 %d 字节 (期望%d)' % (len(data), N), flush=True)
print('头32字节:', data[:32].hex(' '), flush=True)
if abs(len(data) - N) < 200:
    open('nand_env_clean.bin', 'wb').write(data)
    b = data.find(b'baudrate=')
    stored = int.from_bytes(data[b-4:b], 'little') if b >= 4 else 0
    print('baudrate@%d 存储CRC=0x%08x' % (b, stored), flush=True)
    body = data[b:]
    for name, region in [('full', body), ('no_trailing', body.rstrip(b'\x00')), ('to_ff', body.split(b'\xff\xff\xff\xff')[0])]:
        c = zlib.crc32(region) & 0xffffffff
        mark = '  <== MATCH' if c == stored else ''
        print('  %-14s len=%5d 0x%08x%s' % (name, len(region), c, mark), flush=True)
    print('bootargs片段:', repr(data[b+28:b+180]), flush=True)
s.close()
