"""
Mistery 模拟交易系统 - 交易引擎
基于Mistery规则执行模拟买卖
"""
import pandas as pd
import numpy as np
import akshare as ak
from datetime import datetime, timedelta
import warnings
import logging
import json
import sqlite3
from config import *

warnings.filterwarnings('ignore')
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class TradingEngine:
    """交易引擎"""
    
    def __init__(self):
        self.initial_capital = INITIAL_CAPITAL
        self.cash = INITIAL_CAPITAL
        self.positions = {}  # {code: {name, quantity, buy_price, buy_date, stop_loss}}
        self.load_positions()
    
    def load_positions(self):
        """从数据库加载持仓"""
        from database import get_positions
        positions = get_positions()
        for p in positions:
            cost = p['buy_price'] * p['quantity']
            self.cash -= cost  # 扣除持仓成本，保持资金不重复计算
            self.positions[p['code']] = {
                'name': p['name'],
                'quantity': p['quantity'],
                'buy_price': p['buy_price'],
                'current_price': p.get('current_price', p['buy_price']),
                'buy_date': p['buy_date'],
                'stop_loss': p.get('stop_loss', 0),
                'high_price': p.get('current_price', p['buy_price']) or p['buy_price'],
            }
        logger.info(f"📦 加载持仓: {len(self.positions)}只，剩余现金: {self.cash:.2f}")
    
    def get_current_prices(self, codes, timeout=8):
        """批量获取当前价格，带超时保护"""
        if not codes:
            return {}
        
        import threading
        result = {}
        done = threading.Event()
        
        def _fetch():
            try:
                # 给akshare全局注入socket超时，防止网络卡死
                import requests
                _orig_send = requests.adapters.HTTPAdapter.send
                def _patched_send(self, request, *args, **kwargs):
                    if 'timeout' not in kwargs:
                        kwargs['timeout'] = (5, 10)
                    return _orig_send(self, request, *args, **kwargs)
                requests.adapters.HTTPAdapter.send = _patched_send
                
                df = ak.stock_zh_a_spot_em()
                if df is None or df.empty:
                    print("⚠️ 全市场数据为空")
                else:
                    for code in codes:
                        row = df[df['代码'] == code]
                        if not row.empty:
                            result[code] = {
                                'price': float(row['最新价'].values[0]),
                                'change_pct': float(row['涨跌幅'].values[0]),
                                'volume': float(row['成交额'].values[0]),
                                'turnover': float(row['换手率'].values[0]),
                            }
                    print(f"📈 获取{len(result)}/{len(codes)}只持仓价格")
            except Exception as e:
                logger.error(f"获取价格失败: {e}")
                print(f"⚠️ get_current_prices异常: {e}")
            finally:
                done.set()
        
        t = threading.Thread(target=_fetch)
        t.daemon = True
        t.start()
        if not done.wait(timeout=timeout):
            print(f"⚠️ 全市场数据获取超时({timeout}s)，使用上次价格")
        return result
    
    def check_stop_loss(self, code, current_price, name):
        """检查是否触发止损"""
        if code not in self.positions:
            return False, ""
        
        pos = self.positions[code]
        buy_price = pos['buy_price']
        loss_pct = (current_price - buy_price) / buy_price
        
        # 更新持仓最高价
        if current_price > pos['high_price']:
            pos['high_price'] = current_price
        
        # 硬止损：亏损超过STOP_LOSS_PCT
        if loss_pct <= -STOP_LOSS_PCT:
            return True, f"触发硬止损：当前价{current_price}，买入价{buy_price}，亏损{abs(loss_pct)*100:.1f}%"
        
        # 移动止盈止损：从前高回撤超过TRAILING_STOP_PCT
        if pos['high_price'] > buy_price:
            drawdown = (current_price - pos['high_price']) / pos['high_price']
            if drawdown <= -TRAILING_STOP_PCT:
                return True, f"触发移动止盈：从前高{pos['high_price']}回撤{abs(drawdown)*100:.1f}%"
        
        # 时间止损：持有超过TIME止损_DAYS交易日无明显上涨
        try:
            buy_dt = datetime.strptime(pos['buy_date'], "%Y-%m-%d")
            days_held = (datetime.now() - buy_dt).days
            price_change = (current_price - buy_price) / buy_price
            
            # 7个交易日涨幅不足3%，考虑减仓
            if days_held >= TIME止损_DAYS and price_change < 0.03:
                return True, f"触发时间止损：持有{days_held}天，涨幅{price_change*100:.1f}%不足3%"
        except:
            pass
        
        return False, ""
    
    def check_take_profit(self, code, current_price):
        """检查是否触发止盈"""
        if code not in self.positions:
            return False, 0, ""
        
        pos = self.positions[code]
        buy_price = pos['buy_price']
        profit_pct = (current_price - buy_price) / buy_price
        
        if profit_pct >= TAKE_PROFIT_PCT:
            # 触发止盈：减仓50%
            return True, int(pos['quantity'] * 0.5), f"触发止盈：涨幅{profit_pct*100:.1f}%，减仓50%"
        
        return False, 0, ""
    
    def execute_buy(self, code, name, price, quantity, reason, signal_type, **kwargs):
        """执行买入"""
        from database import add_trade, add_position
        
        amount = price * quantity
        
        if amount > self.cash:
            logger.warning(f"资金不足：需要{amount}，剩余{self.cash}")
            return False, "资金不足"
        
        # 检查是否已持仓
        if code in self.positions:
            logger.info(f"{code} {name} 已在持仓中，跳过")
            return False, "已在持仓"
        
        # 检查是否超过最大持仓数
        if len(self.positions) >= MAX_POSITIONS:
            logger.warning(f"已达最大持仓数{MAX_POSITIONS}，跳过买入")
            return False, "已达最大持仓数"
        
        # 检查是否涨停（涨停买入排不上队，实际无法成交）
        # 根据股票代码判断涨停阈值
        limit_up_pct = 10.0  # 默认主板10%
        if code.startswith(('30', '68')):  # 创业板/科创板20%
            limit_up_pct = 20.0
        elif code.startswith('8') or code.startswith('4'):  # 北交所30%
            limit_up_pct = 30.0
        elif code.startswith('920'):  # 北交所新股
            limit_up_pct = 30.0
        
        # 从持仓或信号获取涨跌幅
        signal_change_pct = kwargs.get('change_pct', None)
        if signal_change_pct is not None and signal_change_pct >= limit_up_pct - 0.5:
            logger.warning(f"{code} {name} 涨幅{signal_change_pct:.1f}%，接近/达到涨停{limit_up_pct}%，跳过买入")
            return False, f"涨停无法买入(涨幅{signal_change_pct:.1f}%)"
        
        # 检查是否在交易时段（A股：周一~五 09:15-11:30 / 13:00-15:05）
        now = datetime.now()
        weekday = now.weekday()  # 0=周一, 6=周日
        h, m = now.hour, now.minute
        current_minutes = h * 60 + m
        # 上午: 09:15(555) - 11:30(690), 下午: 13:00(780) - 15:05(905)
        in_session = (weekday < 5 and (
            (555 <= current_minutes <= 690) or
            (780 <= current_minutes <= 905)
        ))
        if not in_session:
            logger.warning(f"非交易时段（当前{now.strftime('%H:%M %A')}），跳过买入")
            return False, "非交易时段"
        
        # 执行买入
        self.cash -= amount
        self.positions[code] = {
            'name': name,
            'quantity': quantity,
            'buy_price': price,
            'buy_date': datetime.now().strftime("%Y-%m-%d"),
            'stop_loss': price * (1 - STOP_LOSS_PCT),
            'high_price': price,
        }
        
        # 记录到数据库
        add_position(code, name, price, quantity, price * (1 - STOP_LOSS_PCT))
        add_trade(code, name, 'buy', price, quantity, reason=reason, 
                  mistery_rule='量价时空+趋势交易', signal_type=signal_type)
        
        # 写入通知
        from database import add_notification
        add_notification(
            f"🟢 买入 {name}({code})",
            f"价格:{price} 数量:{quantity} 金额:{amount:.0f}\n剩余现金:{self.cash:.0f}",
            ntype='buy'
        )
        logger.info(f"✅ 买入成功: {code} {name} @{price} x{quantity} = {amount:.2f}, 剩余现金: {self.cash:.2f}")
        return True, f"买入{quantity}股"
    
    def execute_sell(self, code, name, price, quantity, reason, pnl, pnl_pct):
        """执行卖出"""
        from database import add_trade, close_position
        
        amount = price * quantity
        
        if code not in self.positions:
            logger.warning(f"{code} 不在持仓中")
            return False, "不在持仓"
        
        pos = self.positions[code]
        actual_qty = min(quantity, pos['quantity'])
        
        # 更新现金
        self.cash += price * actual_qty
        
        # 记录卖出
        add_trade(code, name, 'sell', price, actual_qty, amount, reason,
                  mistery_rule='趋势交易系统', pnl=pnl, pnl_pct=pnl_pct)
        
        # 更新持仓
        pos['quantity'] -= actual_qty
        if pos['quantity'] <= 0:
            close_position(code, price, actual_qty, pnl, pnl_pct, reason)
            del self.positions[code]
        
        # 写入通知
        from database import add_notification
        emoji = "🟢" if pnl >= 0 else "🔴"
        add_notification(
            f"{emoji} 卖出 {name}({code})",
            f"价格:{price} 数量:{actual_qty} 盈亏:{pnl:+.0f}({pnl_pct*100:+.1f}%)\n原因:{reason}",
            ntype='sell'
        )
        logger.info(f"✅ 卖出成功: {code} {name} @{price} x{actual_qty} = {amount:.2f}, 盈亏: {pnl:.2f}({pnl_pct*100:.2f}%)")
        return True, f"卖出{actual_qty}股，盈亏{pnl:.2f}"
    
    def monitor_and_trade(self, scan_result):
        """监控持仓并执行交易"""
        from database import add_signal
        import sqlite3
        
        if not self.positions:
            logger.info("📭 无持仓，开始选股...")
        
        # 获取持仓价格
        held_codes = list(self.positions.keys())
        prices = self.get_current_prices(held_codes)
        
        sell_actions = []
        buy_actions = []
        
        # 检查止损/止盈
        for code in held_codes:
            if code not in prices:
                continue
            
            current_price = prices[code]['price']
            name = self.positions[code]['name']
            
            # 检查止损
            triggered, reason = self.check_stop_loss(code, current_price, name)
            if triggered:
                pos = self.positions[code]
                quantity = pos['quantity']
                buy_price = pos['buy_price']
                pnl = (current_price - buy_price) * quantity
                pnl_pct = (current_price - buy_price) / buy_price
                
                sell_actions.append({
                    'code': code, 'name': name, 'price': current_price,
                    'quantity': quantity, 'reason': reason,
                    'pnl': pnl, 'pnl_pct': pnl_pct, 'type': 'stop_loss'
                })
                continue
            
            # 检查止盈
            triggered, sell_qty, reason = self.check_take_profit(code, current_price)
            if triggered:
                pos = self.positions[code]
                buy_price = pos['buy_price']
                pnl = (current_price - buy_price) * sell_qty
                pnl_pct = (current_price - buy_price) / buy_price
                
                sell_actions.append({
                    'code': code, 'name': name, 'price': current_price,
                    'quantity': sell_qty, 'reason': reason,
                    'pnl': pnl, 'pnl_pct': pnl_pct, 'type': 'take_profit'
                })
        
        # 执行止损/止盈
        for action in sell_actions:
            self.execute_sell(action['code'], action['name'], action['price'],
                           action['quantity'], action['reason'],
                           action['pnl'], action['pnl_pct'])
        
        # 选股买入
        if len(self.positions) < MAX_POSITIONS:
            signals = scan_result.get('signals', [])
            candidates = [s for s in signals if s['code'] not in held_codes][:3]
            
            available_cash = self.cash * MAX_TOTAL_POSITION / (MAX_POSITIONS - len(self.positions) + 0.1)
            
            for candidate in candidates:
                if self.cash < 10000:  # 现金不足1万，跳过
                    break
                
                buy_amount = min(available_cash, self.cash * 0.2)  # 单只最多用20%
                buy_qty = int(buy_amount / candidate['price'] / 100) * 100  # 整手
                
                if buy_qty < 100:
                    continue
                
                reason = f"Mistery信号: {candidate.get('type','')} {candidate.get('name','')} 涨幅{candidate.get('change_pct',0):.1f}%"
                ok, msg = self.execute_buy(
                    candidate['code'], candidate['name'],
                    candidate['price'], buy_qty, reason,
                    candidate.get('type', ''),
                    change_pct=candidate.get('change_pct', 0)
                )
                if ok:
                    buy_actions.append({
                        'code': candidate['code'],
                        'name': candidate['name'],
                        'price': candidate['price'],
                        'quantity': buy_qty,
                        'reason': reason
                    })
        
        return {
            'sell_actions': sell_actions,
            'buy_actions': buy_actions,
            'current_positions': self.positions,
            'cash': self.cash,
        }
    
    def get_portfolio_value(self):
        """计算当前账户价值 - 使用缓存价格，不实时拉取"""
        position_value = 0
        position_details = []
        
        for code, pos in self.positions.items():
            # 优先用数据库缓存的current_price，没有则用买入价
            current_price = pos.get('current_price', pos['buy_price'])
            # update_prices.py每10分钟会更新current_price到数据库
            
            pos_value = current_price * pos['quantity']
            buy_value = pos['buy_price'] * pos['quantity']
            pnl = pos_value - buy_value
            pnl_pct = pnl / buy_value if buy_value > 0 else 0
            
            position_value += pos_value
            position_details.append({
                'code': code,
                'name': pos['name'],
                'quantity': pos['quantity'],
                'buy_price': pos['buy_price'],
                'current_price': current_price,
                'change_pct': 0,  # 简化，不实时拉取
                'position_value': pos_value,
                'pnl': pnl,
                'pnl_pct': pnl_pct,
            })
        
        total_value = self.cash + position_value
        total_pnl = total_value - self.initial_capital
        total_pnl_pct = total_pnl / self.initial_capital
        
        return {
            'cash': self.cash,
            'position_value': position_value,
            'total_value': total_value,
            'total_pnl': total_pnl,
            'total_pnl_pct': total_pnl_pct,
            'positions': position_details,
        }
    




    def generate_trade_log(self):
        """生成交易日志（用于飞书通知）"""
        from database import get_trades, get_positions
        
        trades = get_trades(20)
        positions = self.get_portfolio_value()
        
        log = []
        log.append(f"📊 Mistery交易系统日报")
        log.append(f"时间: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
        log.append(f"")
        log.append(f"💰 账户概况:")
        log.append(f"  总资产: {positions['total_value']:,.0f}")
        log.append(f"  持仓市值: {positions['position_value']:,.0f}")
        log.append(f"  现金: {positions['cash']:,.0f}")
        log.append(f"  总盈亏: {positions['total_pnl']:+,.0f}({positions['total_pnl_pct']*100:+.2f}%)")
        log.append(f"  持仓: {positions['positions'].__len__()}只")
        log.append(f"")
        
        if self.positions:
            log.append(f"📦 持仓明细:")
            for p in positions['positions']:
                emoji = "🟢" if p['pnl'] >= 0 else "🔴"
                log.append(f"  {emoji} {p['name']}({p['code']}) x{p['quantity']}")
                log.append(f"     成本:{p['buy_price']} → 现价:{p['current_price']} | 盈亏:{p['pnl']:+,.0f}({p['pnl_pct']*100:+.1f}%)")
            log.append(f"")
        
        if trades:
            log.append(f"📋 最近交易:")
            for t in trades[:5]:
                emoji = "✅" if t['action'] in ('buy',) else "❌"
                log.append(f"  {emoji} {t['action']} {t['name']} @{t['price']} x{t['quantity']} | {t['trade_date'][:10]}")
        
        return "\n".join(log)

# 导入复盘方法
from review_methods import generate_daily_review, generate_review_text
TradingEngine.generate_daily_review = generate_daily_review
TradingEngine.generate_review_text = generate_review_text

if __name__ == "__main__":
    engine = TradingEngine()
    result = engine.get_portfolio_value()
    print(json.dumps(result, ensure_ascii=False, indent=2))
