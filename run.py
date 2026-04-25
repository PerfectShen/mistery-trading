#!/usr/bin/env python3
"""
Mistery 模拟交易系统 - 主运行脚本
用法:
    python3 run.py scan          # 手动触发一次扫描+交易
    python3 run.py dashboard      # 启动看板
    python3 run.py report         # 生成晚间报告
    python3 run.py init           # 初始化数据库
"""
import sys
import os
import json
import argparse
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import *
from database import init_db, add_trade, add_position, get_positions, get_trades
from scanner import MarketScanner
from engine import TradingEngine
from database import add_scan

def run_scan_and_trade():
    """执行一次完整的扫描+交易"""
    print(f"\n{'='*50}")
    print(f"🔍 Mistery 扫描交易 @ {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"{'='*50}\n")
    
    # 初始化
    init_db()
    scanner = MarketScanner()
    engine = TradingEngine()
    
    # 执行市场扫描
    print("📊 正在扫描市场...")
    scan_result = scanner.scan_market()
    
    # 打印扫描结果摘要
    print(f"\n📈 市场状态: {scan_result['market_status']}")
    print(f"🔥 涨停家数: {scan_result['limit_up_count']}")
    print(f"🎯 信号数量: {len(scan_result['signals'])}")
    
    # 打印热门板块
    if scan_result['hot_sectors']:
        print(f"\n📂 热门板块 TOP5:")
        for i, s in enumerate(scan_result['hot_sectors'][:5], 1):
            print(f"  {i}. {s['板块名称']} {s['涨跌幅']:.1f}%")
    
    # 打印信号TOP5
    if scan_result['signals']:
        print(f"\n🎯 强势信号 TOP5:")
        for i, s in enumerate(scan_result['signals'][:5], 1):
            print(f"  {i}. {s['name']}({s['code']}) 类型:{s['type']} 涨幅:{s.get('change_pct',0):.1f}% 评分:{s.get('score',0):.1f}")
    
    # 监控持仓 + 执行交易
    print(f"\n🤖 交易引擎执行中...")
    trade_result = engine.monitor_and_trade(scan_result)
    
    # 打印交易结果
    if trade_result['sell_actions']:
        print(f"\n📤 卖出操作:")
        for a in trade_result['sell_actions']:
            print(f"  ❌ {a['type']} {a['name']} @{a['price']} 盈亏:{a['pnl']:+.0f}({a['pnl_pct']*100:+.1f}%)")
            print(f"     原因: {a['reason']}")
    
    if trade_result['buy_actions']:
        print(f"\n📥 买入操作:")
        for a in trade_result['buy_actions']:
            print(f"  ✅ 买入 {a['name']} @{a['price']} x{a['quantity']}")
            print(f"     原因: {a['reason']}")
    
    if not trade_result['sell_actions'] and not trade_result['buy_actions']:
        print("  ⏸️  无交易操作")
    
    # 打印当前持仓
    portfolio = engine.get_portfolio_value()
    print(f"\n💼 当前账户状态:")
    print(f"  总资产: ¥{portfolio['total_value']:,.0f}")
    print(f"  现金:   ¥{portfolio['cash']:,.0f}")
    print(f"  持仓:   ¥{portfolio['position_value']:,.0f}")
    print(f"  总盈亏: ¥{portfolio['total_pnl']:+,.0f}({portfolio['total_pnl_pct']*100:+.2f}%)")
    print(f"  持仓数: {len(portfolio['positions'])}只")
    
    if portfolio['positions']:
        print(f"\n📦 持仓明细:")
        for p in portfolio['positions']:
            emoji = "🟢" if p['pnl'] >= 0 else "🔴"
            print(f"  {emoji} {p['name']}({p['code']}) x{p['quantity']} 成本:{p['buy_price']} 现价:{p['current_price']} 盈亏:{p['pnl']:+,.0f}({p['pnl_pct']*100:+.1f}%)")
    
    # 记录扫描
    add_scan(
        market_status=scan_result['market_status'],
        hot_sectors=json.dumps(scan_result['hot_sectors'][:10], ensure_ascii=False),
        scan_result=json.dumps(scan_result['signals'][:10], ensure_ascii=False),
        signals_found=len(scan_result['signals']),
        trades_made=len(trade_result['buy_actions']) + len(trade_result['sell_actions']),
        notes=scan_result.get('ma_filter_stats', {}).get('passed_ma_filter', 0) > 0
            and f"均线过滤通过{scan_result['ma_filter_stats']['passed_ma_filter']}只" or "",
    )
    
    # 生成报告
    report = engine.generate_trade_log()
    print(f"\n{'='*50}")
    print("📋 飞书报告预览:")
    print(report)
    
    return {
        'scan_result': scan_result,
        'trade_result': trade_result,
        'portfolio': portfolio,
        'report': report,
    }

def main():
    parser = argparse.ArgumentParser(description='Mistery 模拟交易系统')
    parser.add_argument('action', choices=['scan', 'dashboard', 'report', 'init', 'test', 'snapshot'],
                       help='操作: scan=扫描交易, dashboard=启动看板, report=晚间报告, init=初始化数据库, snapshot=保存账户快照')
    args = parser.parse_args()
    
    if args.action == 'init':
        init_db()
        print("✅ 数据库初始化完成")
    
    elif args.action == 'scan':
        run_scan_and_trade()
    
    elif args.action == 'dashboard':
        import uvicorn
        print(f"🚀 启动看板: http://localhost:{DASHBOARD_PORT}")
        from api import app
        uvicorn.run(app, host=DASHBOARD_HOST, port=DASHBOARD_PORT)
    
    elif args.action == 'report':
        engine = TradingEngine()
        # 生成完整复盘报告
        print("📊 生成完整复盘报告...")
        review = engine.generate_daily_review()
        # 生成纯文本用于飞书推送
        report_text = engine.generate_review_text(review)
        print(report_text)
        
        # 飞书推送（如果配置了 webhook）
        if FEISHU_WEBHOOK:
            try:
                import requests
                resp = requests.post(FEISHU_WEBHOOK, json={
                    "msg_type": "text",
                    "content": {"text": report_text}
                }, timeout=10)
                if resp.status_code == 200:
                    print("\n✅ 复盘报告已推送到飞书")
                else:
                    print(f"\n⚠️ 飞书推送失败: {resp.status_code}")
            except Exception as e:
                print(f"\n⚠️ 飞书推送异常: {e}")
        else:
            print("\n💡 提示: 设置环境变量 FEISHU_WEBHOOK 可启用飞书推送")
    
    elif args.action == 'snapshot':
        """保存当日账户快照到数据库"""
        from database import save_account_snapshot, get_trades
        from database import init_db as _init_db
        _init_db()
        engine = TradingEngine()
        portfolio = engine.get_portfolio_value()
        
        # 统计已结算交易
        all_trades = get_trades(1000)
        closed = [t for t in all_trades if t['action'] in ('sell', 'stop_loss')]
        win_count = len([t for t in closed if (t.get('pnl', 0) or 0) > 0])
        loss_count = len([t for t in closed if (t.get('pnl', 0) or 0) <= 0])
        
        save_account_snapshot(
            total_value=portfolio['total_value'],
            cash=portfolio['cash'],
            position_value=portfolio['position_value'],
            total_pnl=portfolio['total_pnl'],
            total_pnl_pct=portfolio['total_pnl_pct'],
            win_count=win_count,
            loss_count=loss_count,
            total_trades=len(closed),
            holding_count=len(portfolio['positions']),
        )
        print(f"✅ 账户快照已保存: 总资产{portfolio['total_value']:,.0f} 盈亏{portfolio['total_pnl']:+,.0f}")
    
    elif args.action == 'test':
        init_db()
        scanner = MarketScanner()
        print("✅ 测试通过：扫描器初始化成功")

if __name__ == "__main__":
    main()
