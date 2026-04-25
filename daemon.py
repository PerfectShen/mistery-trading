#!/usr/bin/env python3
"""
Mistery 交易系统 - 后台守护进程
启动后自动按计划执行扫描交易任务
"""
import os
import sys
import time
import signal
import subprocess
import threading
from datetime import datetime, time as dtime
import json
import schedule

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(BASE_DIR, "logs")
os.makedirs(LOG_DIR, exist_ok=True)

LOG_FILE = os.path.join(LOG_DIR, "daemon.log")

def log(msg):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line)
    with open(LOG_FILE, "a") as f:
        f.write(line + "\n")

def run_scan():
    """执行一次扫描交易"""
    log("=" * 40)
    log(f"🕐 定时扫描开始 @ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    try:
        result = subprocess.run(
            [sys.executable, os.path.join(BASE_DIR, "run.py"), "scan"],
            capture_output=True, text=True, timeout=120
        )
        if result.stdout:
            for line in (result.stdout if isinstance(result.stdout, str) else result.stdout.decode('utf-8', errors='ignore')).split('\n')[-20:]:
                if line.strip():
                    log("  " + line)
        if result.returncode != 0 and result.stderr:
            stderr = result.stderr if isinstance(result.stderr, str) else result.stderr.decode('utf-8', errors='ignore')
            log(f"  ⚠️ stderr: {stderr[:200]}")
        log(f"✅ 扫描完成")
    except subprocess.TimeoutExpired:
        log("❌ 扫描超时(120s)")
    except Exception as e:
        log(f"❌ 扫描失败: {e}")

def run_report():
    """发送晚间报告"""
    log(f"📋 生成晚间报告 @ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    try:
        result = subprocess.run(
            [sys.executable, os.path.join(BASE_DIR, "run.py"), "report"],
            capture_output=True, text=True, timeout=30
        )
        if result.stdout:
            log("📤 报告已生成")
    except Exception as e:
        log(f"❌ 报告生成失败: {e}")

def is_trading_day():
    """判断是否为交易日（简单判断：非周末）"""
    now = datetime.now()
    # 简单: 周一到周五
    return now.weekday() < 5

def update_position_prices():
    """每10分钟更新持仓股价格到数据库"""
    log("📡 更新持仓价格...")
    try:
        result = subprocess.run(
            [sys.executable, os.path.join(BASE_DIR, "update_prices.py")],
            capture_output=True, text=True, timeout=30
        )
        if result.returncode == 0:
            log("✅ 持仓价格已更新")
        else:
            log(f"⚠️ 价格更新失败")
    except Exception as e:
        log(f"⚠️ 更新持仓价格异常: {e}")

def save_daily_snapshot():
    """收盘后保存账户快照（盈亏曲线数据源）"""
    log("💾 保存账户快照...")
    try:
        result = subprocess.run(
            [sys.executable, os.path.join(BASE_DIR, "run.py"), "snapshot"],
            capture_output=True, text=True, timeout=30
        )
        if result.returncode == 0:
            log("✅ 账户快照已保存")
        else:
            log(f"⚠️ 快照保存失败")
    except Exception as e:
        log(f"⚠️ 快照保存异常: {e}")

def relay_notifications():
    """检查并发送未读通知（写入通知文件供OpenClaw拾取）"""
    try:
        sys.path.insert(0, BASE_DIR)
        from database import get_unsent_notifications, mark_notification_sent
        notifications = get_unsent_notifications()
        if not notifications:
            return

        # 写入通知文件，OpenClaw heartbeat会拾取并推送
        notify_file = os.path.join(BASE_DIR, "data", ".pending_notify.json")
        pending = []
        for n in notifications:
            pending.append({
                'id': n['id'],
                'title': n['title'],
                'content': n['content'],
                'ntype': n['ntype'],
                'time': n['created_at'],
            })
            mark_notification_sent(n['id'])

        with open(notify_file, 'w') as f:
            json.dump(pending, f, ensure_ascii=False)
        log(f"📨 {len(pending)}条通知已写入待发送队列")
    except Exception as e:
        log(f"⚠️ 通知中继异常: {e}")


def schedule_jobs():
    """设置定时任务"""
    # 交易时段: 09:15, 10:00, 11:30, 13:00, 14:30, 15:05
    schedule.every().day.at("09:15").do(run_scan)
    schedule.every().day.at("10:00").do(run_scan)
    schedule.every().day.at("10:30").do(run_scan)
    schedule.every().day.at("11:00").do(run_scan)
    schedule.every().day.at("11:30").do(run_scan)
    schedule.every().day.at("13:00").do(run_scan)
    schedule.every().day.at("13:30").do(run_scan)
    schedule.every().day.at("14:00").do(run_scan)
    schedule.every().day.at("14:30").do(run_scan)
    schedule.every().day.at("15:05").do(run_scan)
    # 收盘后保存账户快照
    schedule.every().day.at("15:10").do(save_daily_snapshot)
    # 每10分钟更新持仓价格（交易日）
    schedule.every(10).minutes.do(update_position_prices)
    # 每3分钟检查待发送通知
    schedule.every(3).minutes.do(relay_notifications)
    # 晚间报告
    schedule.every().day.at("20:00").do(run_report)
    
    log("📅 定时任务已设置:")
    log("  每3分钟: 检查并推送交易通知")
    log("  每10分钟: 更新持仓价格")
    log("  09:15 盘前扫描")
    log("  10:00 早盘扫描")
    log("  10:30 盘中扫描")
    log("  11:00 午前扫描")
    log("  11:30 午前收盘")
    log("  13:00 午后开盘")
    log("  13:30 盘中扫描")
    log("  14:00 盘中扫描")
    log("  14:30 尾盘前扫描")
    log("  15:05 收盘扫描")
    log("  15:10 收盘快照")
    log("  20:00 晚间报告")

def daemon_loop():
    """守护进程主循环"""
    log("🚀 Mistery交易守护进程启动")
    log(f"📂 工作目录: {BASE_DIR}")
    
    # 启动FastAPI后台
    api_process = None
    try:
        log("📊 启动Dashboard服务...")
        api_process = subprocess.Popen(
            [sys.executable, os.path.join(BASE_DIR, "api.py")],
            stdout=open(os.path.join(LOG_DIR, "api.log"), "a"),
            stderr=subprocess.STDOUT,
            cwd=BASE_DIR
        )
        log(f"✅ Dashboard服务已启动 (PID: {api_process.pid})")
        log(f"   访问地址: http://localhost:8899")
    except Exception as e:
        log(f"⚠️ Dashboard启动失败: {e}")
    
    # 设置定时任务
    schedule_jobs()
    
    # 主循环
    log("🔄 守护进程运行中，按Ctrl+C停止")
    while True:
        try:
            schedule.run_pending()
            time.sleep(30)  # 每30秒检查一次
        except KeyboardInterrupt:
            log("🛑 收到停止信号...")
            if api_process:
                api_process.terminate()
                log("✅ Dashboard已停止")
            log("👋 守护进程已退出")
            break
        except Exception as e:
            log(f"❌ 循环异常: {e}")
            time.sleep(60)

if __name__ == "__main__":
    daemon_loop()
