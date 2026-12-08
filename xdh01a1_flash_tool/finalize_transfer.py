import sys
from rlogin_shell import RloginShell

remote = sys.argv[1] if len(sys.argv) > 1 else "/opt/hello_min"
sh = RloginShell("COM3", quiet=True)
if not sh.login():
    print("[FAIL] 登录失败"); sys.exit(1)
sh.cmd("echo 0 0 0 0 > /proc/sys/kernel/printk 2>/dev/null")
# 用 Python 字符串构造命令，避免 MSYS 路径转换：/opt 前加转义或用变量
# MSYS 会把 /opt/xxx 当成路径转换。用 cd / && 相对路径，或用 $() 拼接
cmd = "T=/tmp/.wbtx; R=$(printf '\\057opt/hello_min'); gzip -d -c $T/gz > $R && chmod +x $R && echo FINAL_MD5=$(md5sum $R | cut -d' ' -f1) && ls -l $R"
# 上面 R 写死 hello_min，通用化：从参数取 basename
base = remote.rsplit("/", 1)[-1]
cmd = "T=/tmp/.wbtx; R=$(printf '\\057opt\\057%s'); gzip -d -c $T/gz > $R && chmod +x $R && echo FINAL_MD5=$(md5sum $R | cut -d' ' -f1) && ls -l $R" % base
r = sh.cmd(cmd, idle=3.0)
print(r)
sh.close()
