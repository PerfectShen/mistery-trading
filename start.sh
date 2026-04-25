#!/bin/bash
# Mistery 交易系统 - 一键启动脚本
# 启动守护进程（含Dashboard + 自动定时扫描）

DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

echo "🚀 启动 Mistery 交易系统..."
echo "📂 目录: $DIR"
echo ""

# 检查Python
if ! command -v python3 &>/dev/null; then
    echo "❌ 未找到 python3，请先安装"
    exit 1
fi

# 检查依赖
echo "📦 检查依赖..."
python3 -c "import akshare, schedule, fastapi, uvicorn" 2>/dev/null
if [ $? -ne 0 ]; then
    echo "📦 安装依赖..."
    pip3 install akshare schedule fastapi uvicorn pandas numpy --quiet
fi

# 初始化数据库
echo "🗄️  初始化数据库..."
python3 run.py init

# 启动守护进程
echo "🤖 启动守护进程..."
echo ""
nohup python3 daemon.py > logs/startup.log 2>&1 &
PID=$!
echo $PID > logs/daemon.pid

echo "✅ 启动成功!"
echo ""
echo "📊 Dashboard:  http://localhost:8899"
echo "📁 日志目录:   $DIR/logs"
echo "🛑 停止:       kill \$(cat logs/daemon.pid)"
echo ""
echo "📝 最新日志:"
tail -20 logs/daemon.log
