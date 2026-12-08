#!/bin/sh
# ===== XDH-01-A1 设备端写回脚本 ===
# 运行环境：从 U 盘启动的自制 Linux（SlimFS/Buildroot）
# 用法：把本脚本和备份的 *.img 放到 U 盘，进系统后执行
#       sh flash-restore.sh /media/usb/backup
#
# 安全设计：
#   - 只处理白名单分区（boot0/boot1/system0/system1/opt/data）
#   - bootloader / tpl 绝不触碰
#   - 写回前校验镜像大小与分区大小一致
#   - 默认 dry-run，确认无误后把 DRY_RUN=1 改为 DRY_RUN=0

set -e
DRY_RUN=1          # <<< 确认无误后改成 0 才会真正写入
SRC=${1:-/media/usb/backup}

echo '==== 当前分区表（务必核对）===='
cat /proc/mtd

# ---- boot0 (内核 A（U-Boot 名 boot0）) ----
IMG="$SRC/boot0.img"
EXPECT=4194304
if [ ! -f "$IMG" ]; then
  echo "[SKIP] $IMG 不存在，跳过 boot0"
else
  ACTUAL=$(stat -c %s "$IMG")
  if [ "$ACTUAL" != "$EXPECT" ]; then
    echo "[FATAL] $IMG 大小=$ACTUAL 期望=$EXPECT，拒绝写入"; exit 1
  fi
  if [ "$DRY_RUN" = "1" ]; then
    echo "[DRY] flash_erase mtd1 0 0 && nandwrite -p mtd1 $IMG"
  else
    echo '[WRITE] boot0 ...'
    flash_erase mtd1 0 0
    nandwrite -p mtd1 "$IMG"
  fi
fi

# ---- boot1 (内核 B（优先启动）) ----
IMG="$SRC/boot1.img"
EXPECT=4194304
if [ ! -f "$IMG" ]; then
  echo "[SKIP] $IMG 不存在，跳过 boot1"
else
  ACTUAL=$(stat -c %s "$IMG")
  if [ "$ACTUAL" != "$EXPECT" ]; then
    echo "[FATAL] $IMG 大小=$ACTUAL 期望=$EXPECT，拒绝写入"; exit 1
  fi
  if [ "$DRY_RUN" = "1" ]; then
    echo "[DRY] flash_erase mtd2 0 0 && nandwrite -p mtd2 $IMG"
  else
    echo '[WRITE] boot1 ...'
    flash_erase mtd2 0 0
    nandwrite -p mtd2 "$IMG"
  fi
fi

# ---- system0 (根文件系统 A) ----
IMG="$SRC/system0.img"
EXPECT=20971520
if [ ! -f "$IMG" ]; then
  echo "[SKIP] $IMG 不存在，跳过 system0"
else
  ACTUAL=$(stat -c %s "$IMG")
  if [ "$ACTUAL" != "$EXPECT" ]; then
    echo "[FATAL] $IMG 大小=$ACTUAL 期望=$EXPECT，拒绝写入"; exit 1
  fi
  if [ "$DRY_RUN" = "1" ]; then
    echo "[DRY] flash_erase mtd3 0 0 && nandwrite -p mtd3 $IMG"
  else
    echo '[WRITE] system0 ...'
    flash_erase mtd3 0 0
    nandwrite -p mtd3 "$IMG"
  fi
fi

# ---- system1 (根文件系统 B（优先启动）) ----
IMG="$SRC/system1.img"
EXPECT=20971520
if [ ! -f "$IMG" ]; then
  echo "[SKIP] $IMG 不存在，跳过 system1"
else
  ACTUAL=$(stat -c %s "$IMG")
  if [ "$ACTUAL" != "$EXPECT" ]; then
    echo "[FATAL] $IMG 大小=$ACTUAL 期望=$EXPECT，拒绝写入"; exit 1
  fi
  if [ "$DRY_RUN" = "1" ]; then
    echo "[DRY] flash_erase mtd4 0 0 && nandwrite -p mtd4 $IMG"
  else
    echo '[WRITE] system1 ...'
    flash_erase mtd4 0 0
    nandwrite -p mtd4 "$IMG"
  fi
fi

# ---- opt (应用数据) ----
IMG="$SRC/opt.img"
EXPECT=56623104
if [ ! -f "$IMG" ]; then
  echo "[SKIP] $IMG 不存在，跳过 opt"
else
  ACTUAL=$(stat -c %s "$IMG")
  if [ "$ACTUAL" != "$EXPECT" ]; then
    echo "[FATAL] $IMG 大小=$ACTUAL 期望=$EXPECT，拒绝写入"; exit 1
  fi
  if [ "$DRY_RUN" = "1" ]; then
    echo "[DRY] flash_erase mtd5 0 0 && nandwrite -p mtd5 $IMG"
  else
    echo '[WRITE] opt ...'
    flash_erase mtd5 0 0
    nandwrite -p mtd5 "$IMG"
  fi
fi

# ---- data (用户数据/校准) ----
IMG="$SRC/data.img"
EXPECT=20709376
if [ ! -f "$IMG" ]; then
  echo "[SKIP] $IMG 不存在，跳过 data"
else
  ACTUAL=$(stat -c %s "$IMG")
  if [ "$ACTUAL" != "$EXPECT" ]; then
    echo "[FATAL] $IMG 大小=$ACTUAL 期望=$EXPECT，拒绝写入"; exit 1
  fi
  if [ "$DRY_RUN" = "1" ]; then
    echo "[DRY] flash_erase mtd6 0 0 && nandwrite -p mtd6 $IMG"
  else
    echo '[WRITE] data ...'
    flash_erase mtd6 0 0
    nandwrite -p mtd6 "$IMG"
  fi
fi

echo '==== 完成 ===='
echo '写回 system0/system1 后，需确认从哪个分区启动（boot_part）。'
echo '恢复官方启动：在自制系统里把 bootcmd 改回 storeboot 并 saveenv，或擦除 boot0/boot1 让 U-Boot 回落。'
