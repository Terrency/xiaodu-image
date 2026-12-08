#!/bin/sh
# light_steady.sh - 停止小度音箱状态灯闪烁，改为常亮
# 原理：/usr/bin/hardware 服务周期性改 PWM 占空比造成闪烁（被 init respawn，kill 会自动重启）
#       用 kill -STOP 冻结它（不退出→不 respawn），再直接写 led_pwm 保持常亮。
# 用法：设备 root shell 下执行  sh /opt/light_steady.sh
#       PC 端：python rlogin_shell.py --port COM3 --script <含本脚本命令的文本>

PWM=/sys/class/led_pwm
DUTY=${1:-40000}   # 占空比 0~65535，越大越亮；默认 40000 约 61%

# 1. 冻结 hardware 服务（所有实例）
for p in $(pidof hardware 2>/dev/null); do
    kill -STOP "$p" 2>/dev/null
done

# 2. 设置三通道常亮（RGB 全开，duty 相同→白光）
echo "$DUTY" > $PWM/pwm1_duty
echo "$DUTY" > $PWM/pwm2_duty
echo "$DUTY" > $PWM/pwm3_duty
echo 1 > $PWM/pwm1_enable
echo 1 > $PWM/pwm2_enable
echo 1 > $PWM/pwm3_enable

echo "LED steady: duty=$DUTY, hardware stopped"
