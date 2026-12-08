#!/bin/bash
# 交叉编译 llm_client 为 armhf (32位 ARM, 适配设备用户态)
cd "$(dirname "$0")"
export GOROOT="C:/Users/Junjun/WorkBuddy/2026-12-05-19-25-07/toolchain/go"
export GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0
"$GOROOT/bin/go.exe" build -ldflags="-s -w" -o llm_client main.go
if [ $? -eq 0 ]; then
    echo "BUILD_OK"
    ls -la llm_client
    python -c "
d=open('llm_client','rb').read()
print('ELF class=1(32bit):', d[4]==1, ' machine=0x28(ARM):', d[18]==0x28)
"
    echo "--- gzip 压缩后大小 ---"
    gzip -c -9 llm_client | wc -c
fi
