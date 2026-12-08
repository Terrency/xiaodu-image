import serial, time
s=serial.Serial('COM3',115200,timeout=0.4)
# 当前在续行 > 状态，根因是单引号未闭合。逐个尝试闭合
for probe in [b"'\r\n", b"'\r\n", b'"\r\n', b'\x03']:
    s.write(probe); time.sleep(0.8)
    d=s.read(8192)
    print(repr(probe),'->',repr(d.decode('utf-8','replace')[-200:]))
s.reset_input_buffer()
s.write(b'echo ALIVE_CHECK\n'); time.sleep(1.0)
print('probe:', repr(s.read(8192).decode('utf-8','replace')[-300:]))
s.close()
