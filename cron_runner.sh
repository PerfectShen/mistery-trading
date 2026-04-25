#!/bin/bash
# Mistery 交易系统 - Cron执行脚本
# 由OpenClaw定时调用

BASE_DIR="/Users/wangshen/.qclaw/workspace/mistery-trading"
LOG_DIR="${BASE_DIR}/logs"
PYTHON_BIN="/usr/bin/python3"

mkdir -p "$LOG_DIR"

LOG_FILE="${LOG_DIR}/scan_$(date +%Y%m%d_%H%M).log"

echo "🚀 Mistery交易扫描开始 @ $(date)" >> "$LOG_FILE"
echo "======================================" >> "$LOG_FILE"

cd "$BASE_DIR"
"$PYTHON_BIN" run.py scan >> "$LOG_FILE" 2>&1

echo "✅ 完成 @ $(date)" >> "$LOG_FILE"
echo "" >> "$LOG_FILE"
