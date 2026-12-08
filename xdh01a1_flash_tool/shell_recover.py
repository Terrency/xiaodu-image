import serial, time
s=serial.Serial('COM3',115200,timeout=0.3)
probes=[b"'\n", b'"\n', b'\x03', b'\n', b"'\x03", b'\x03', b'echo RECOV2\n', b'\n']
for probe in probes:
    s.write(probe); time.sleep(0.6)
    d=s.read(8192)
    print(repr(probe),'->',repr(d.decode('utf-8','replace')[-150:]))
s.close()
