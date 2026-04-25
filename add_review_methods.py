#!/usr/bin/env python3
"""添加复盘方法到 engine.py"""
import re

METHODS_CODE = '''
    def generate_daily_review(self):
        """生成每日复盘报告（完整版）"""
        from database import get_trades, get_positions, save_daily_review
        today = datetime.now().strftime("%Y-%m-%d")
        
        # 1. 市场概况
        index_data = {}
        sectors = []
        limit_ups = []
        try:
            from scanner import MarketScanner
            sc = MarketScanner()
            index_data = sc.get_index_data()
            sectors = sc.get_hot_sectors(10)
            limit_ups = sc.get_limit_up_stocks(20)
        except Exception as e:
            logger.warning(f"复盘-获取市场数据失败: {e}")
        
        # 2. 账户概况
        portfolio = self.get_portfolio_value()
        
        # 3. 今日交易
        trades = get_trades(50)
        today_trades = [t for t in trades if t['trade_date'][:10] == today]
        buy_trades = [t for t in today_trades if t['action'] == 'buy']
        sell_trades = [t for t in today_trades if t['action'] in ('sell', 'stop_loss')]
        
        # 4. 持仓分析
        positions = portfolio.get('positions', [])
        
        # 5. 盈亏统计
        closed_trades = [t for t in trades if t['action'] in ('sell', 'stop_loss')]
        wins = [t for t in closed_trades if (t.get('pnl', 0) or 0) > 0]
        losses = [t for t in closed_trades if (t.get('pnl', 0) or 0) <= 0]
        
        # 6. 生成复盘内容
        review = {
            "date": today,
            "time": datetime.now().strftime("%H:%M"),
            "market": {"indices": [], "hot_sectors": [], "limit_up_count": len(limit_ups)},
            "account": {
                "total_value": portfolio.get('total_value', 500000),
                "cash": portfolio.get('cash', 500000),
                "position_value": portfolio.get('position_value', 0),
                "total_pnl": portfolio.get('total_pnl', 0),
                "total_pnl_pct": portfolio.get('total_pnl_pct', 0),
                "holding_count": len(positions),
            },
            "positions": positions,
            "today_trades": [
                {"action": t['action'], "name": t['name'], "code": t['code'], "price": t['price'], "quantity": t['quantity'], "pnl": t.get('pnl', 0)}
                for t in today_trades
            ],
            "buy_count": len(buy_trades),
            "sell_count": len(sell_trades),
            "stats": {
                "total_trades": len(closed_trades),
                "win_count": len(wins),
                "loss_count": len(losses),
                "win_rate": len(wins) / len(closed_trades) * 100 if closed_trades else 0,
            },
            "ai_review": "",
            "next_plan": "",
        }
        
        # 填充指数数据
        for name, info in (index_data or {}).items():
            review["market"]["indices"].append({
                "name": name,
                "close": info.get("收盘", 0),
                "change_pct": info.get("涨跌幅", 0),
            })
        
        # 填充热门板块
        for s in (sectors or [])[:5]:
            review["market"]["hot_sectors"].append({
                "name": s.get("板块名称", ""),
                "change_pct": s.get("涨跌幅", 0),
            })
        
        # 生成AI复盘思考
        ai_lines = []
        idx_changes = [i["change_pct"] for i in review["market"]["indices"]]
        if idx_changes:
            avg_change = sum(idx_changes) / len(idx_changes)
            if avg_change > 1:
                ai_lines.append(f"📈 今日市场整体走强，平均涨幅{avg_change:.2f}%，多头氛围浓厚。")
            elif avg_change > 0:
                ai_lines.append(f"📊 今日市场小幅上涨，平均涨幅{avg_change:.2f}%，震荡偏多。")
            elif avg_change > -1:
                ai_lines.append(f"📉 今日市场小幅下跌，平均跌幅{abs(avg_change):.2f}%，震荡偏弱。")
            else:
                ai_lines.append(f"⚠️ 今日市场明显走弱，平均跌幅{abs(avg_change):.2f}%，注意风险。")
        
        if limit_ups:
            ai_lines.append(f"🔥 涨停{len(limit_ups)}只，市场活跃度{'较高' if len(limit_ups) > 30 else '一般' if len(limit_ups) > 10 else '较低'}。")
        
        if positions:
            profitable = sum(1 for p in positions if p['pnl'] > 0)
            ai_lines.append(f"📦 当前持仓{len(positions)}只，{profitable}只盈利、{len(positions)-profitable}只亏损。")
            if positions:
                best = max(positions, key=lambda p: p['pnl_pct'])
                worst = min(positions, key=lambda p: p['pnl_pct'])
                if best['pnl_pct'] > 0:
                    ai_lines.append(f"🏆 最佳持仓: {best['name']} +{best['pnl_pct']*100:.1f}%")
                if worst['pnl_pct'] < 0:
                    ai_lines.append(f"💀 最差持仓: {worst['name']} {worst['pnl_pct']*100:.1f}%")
        else:
            ai_lines.append("📭 当前空仓，等待信号入场。")
        
        for t in sell_trades:
            pnl = t.get('pnl', 0) or 0
            if pnl > 0:
                ai_lines.append(f"✅ 卖出{t['name']}盈利{pnl:+,.0f}，操作正确。")
            else:
                ai_lines.append(f"❌ 卖出{t['name']}亏损{pnl:+,.0f}，需反思入场时机。")
        
        if len(positions) >= 5:
            ai_lines.append("⚠️ 持仓数量已达上限，不宜再开新仓。")
        
        review["ai_review"] = "\\n".join(ai_lines)
        
        # 明日计划
        plan_lines = []
        if positions:
            plan_lines.append("1. 盯紧持仓止损线，严格执行Mistery规则")
            plan_lines.append("2. 关注持仓股是否出现放量滞涨或均线死叉信号")
        if len(positions) < 3:
            plan_lines.append("3. 持仓偏少，可关注放量突破+MACD金叉的个股")
        if idx_changes and sum(idx_changes)/len(idx_changes) < -1:
            plan_lines.append("4. 大盘走弱，操作需谨慎，优先保护本金")
        plan_lines.append("5. 严守仓位纪律，单只不超20%，总仓位不超80%")
        review["next_plan"] = "\\n".join(plan_lines)
        
        # 保存到数据库
        try:
            save_daily_review(
                review_date=today,
                market_summary=json.dumps(review["market"], ensure_ascii=False),
                trade_summary=json.dumps({
                    "today_trades": review["today_trades"],
                    "buy_count": len(buy_trades),
                    "sell_count": len(sell_trades),
                    "account": review["account"],
                    "positions": positions,
                    "stats": review["stats"],
                }, ensure_ascii=False),
                learning=review["ai_review"],
                improvement="",
                next_plan=review["next_plan"],
            )
        except Exception as e:
            logger.warning(f"复盘保存失败: {e}")
        
        return review
    
    def generate_review_text(self, review=None):
        """生成复盘纯文本（用于飞书推送）"""
        if review is None:
            review = self.generate_daily_review()
        
        lines = []
        lines.append("📊 Mistery趋势交易系统 · 每日复盘")
        lines.append(f"📅 {review['date']} {review['time']}")
        lines.append("")
        
        # 指数
        lines.append("【市场概况】")
        for idx in review["market"]["indices"]:
            emoji = "🔴" if idx["change_pct"] >= 0 else "🟢"
            lines.append(f"  {emoji} {idx['name']}: {idx['close']:.2f} ({idx['change_pct']:+.2f}%)")
        
        # 板块
        if review["market"]["hot_sectors"]:
            lines.append("")
            lines.append("【热门板块 TOP5】")
            for s in review["market"]["hot_sectors"]:
                emoji = "🔴" if s["change_pct"] >= 0 else "🟢"
                lines.append(f"  {emoji} {s['name']} ({s['change_pct']:+.2f}%)")
        
        # 涨停
        lines.append(f"")
        lines.append(f"🔥 涨停: {review['market']['limit_up_count']}只")
        
        # 账户
        acc = review["account"]
        lines.append(f"")
        lines.append(f"【账户概况】")
        lines.append(f"  总资产: {acc['total_value']:,.0f}")
        lines.append(f"  持仓市值: {acc['position_value']:,.0f} | 现金: {acc['cash']:,.0f}")
        lines.append(f"  总盈亏: {acc['total_pnl']:+,.0f} ({acc['total_pnl_pct']*100:+.2f}%)")
        lines.append(f"  持仓: {acc['holding_count']}只")
        
        # 持仓明细
        if review["positions"]:
            lines.append(f"")
            lines.append(f"【持仓明细】")
            for p in review["positions"]:
                emoji = "🔴" if p["pnl"] >= 0 else "🟢"
                lines.append(f"  {emoji} {p['name']}({p['code']}) 成本:{p['buy_price']}→现价:{p['current_price']} | {p['pnl']:+,.0f}({p['pnl_pct']*100:+.1f}%)")
        
        # 今日交易
        if review["today_trades"]:
            lines.append(f"")
            lines.append(f"【今日交易】")
            for t in review["today_trades"]:
                emoji = "🔴" if t["action"] == "buy" else "🟢"
                lines.append(f"  {emoji} {t['action']} {t['name']} @{t['price']} x{t['quantity']}")
        
        # AI复盘
        if review["ai_review"]:
            lines.append(f"")
            lines.append(f"【AI复盘】")
            for line in review["ai_review"].split("\\n"):
                lines.append(f"  {line}")
        
        # 明日计划
        if review["next_plan"]:
            lines.append(f"")
            lines.append(f"【明日计划】")
            for line in review["next_plan"].split("\\n"):
                lines.append(f"  {line}")
        
        return "\\n".join(lines)

'''

def main():
    with open('engine.py') as f:
        content = f.read()
    
    # 找到 generate_trade_log 的位置并插入
    if 'def generate_daily_review' in content:
        print("⚠️ 方法已存在，跳过")
        return
    
    # 在 generate_trade_log 之前插入
    pattern = r'(    def generate_trade_log\(self\):)'
    replacement = METHODS_CODE + r'\1'
    content = re.sub(pattern, replacement, content)
    
    with open('engine.py', 'w') as f:
        f.write(content)
    
    print("✅ engine.py 已添加复盘方法")

if __name__ == '__main__':
    main()
