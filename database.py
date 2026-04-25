"""
Mistery 模拟交易系统 - 数据库模块
初始化数据库表结构
"""
import sqlite3
from datetime import datetime
import json
from config import DB_PATH

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    """初始化数据库"""
    conn = get_db()
    c = conn.cursor()
    
    # 持仓表
    c.execute("""
        CREATE TABLE IF NOT EXISTS positions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT NOT NULL,
            name TEXT NOT NULL,
            buy_price REAL NOT NULL,
            buy_date TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            stop_loss REAL,
            current_price REAL DEFAULT 0,
            status TEXT DEFAULT 'holding',
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(code, buy_date)
        )
    """)
    
    # 交易记录表
    c.execute("""
        CREATE TABLE IF NOT EXISTS trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT NOT NULL,
            name TEXT NOT NULL,
            action TEXT NOT NULL,  -- buy/sell/stop_loss
            price REAL NOT NULL,
            quantity INTEGER NOT NULL,
            amount REAL NOT NULL,
            reason TEXT,
            mistery_rule TEXT,  -- 哪条Mistery规则
            signal_type TEXT,    -- 买入信号类型
            pnl REAL,           -- 盈亏金额
            pnl_pct REAL,       -- 盈亏百分比
            trade_date TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    # 信号记录表
    c.execute("""
        CREATE TABLE IF NOT EXISTS signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            code TEXT NOT NULL,
            name TEXT NOT NULL,
            signal_type TEXT NOT NULL,  -- volume_break/macd_cross/ma_bullish/...
            strength REAL DEFAULT 0.5,
            price REAL,
            volume REAL,
            sector TEXT,
            reason TEXT,
            status TEXT DEFAULT 'watching',  -- watching/bought/skip
            scan_date TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    # 账户快照表（每日收盘后）
    c.execute("""
        CREATE TABLE IF NOT EXISTS account_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT UNIQUE NOT NULL,
            total_value REAL NOT NULL,
            cash REAL NOT NULL,
            position_value REAL NOT NULL,
            total_pnl REAL,
            total_pnl_pct REAL,
            win_count INTEGER DEFAULT 0,
            loss_count INTEGER DEFAULT 0,
            total_trades INTEGER DEFAULT 0,
            holding_count INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    # 市场扫描记录表
    c.execute("""
        CREATE TABLE IF NOT EXISTS scans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            scan_date TEXT NOT NULL,
            scan_time TEXT NOT NULL,
            market_status TEXT,
            hot_sectors TEXT,    -- JSON
            scan_result TEXT,
            signals_found INTEGER DEFAULT 0,
            trades_made INTEGER DEFAULT 0,
            notes TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    # 每日复盘记录
    c.execute("""
        CREATE TABLE IF NOT EXISTS daily_review (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            review_date TEXT UNIQUE NOT NULL,
            market_summary TEXT,
            trade_summary TEXT,
            learning TEXT,
            improvement TEXT,
            next_plan TEXT,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    conn.commit()
    conn.close()
    print(f"✅ 数据库初始化完成: {DB_PATH}")

def add_trade(code, name, action, price, quantity, reason="", mistery_rule="", signal_type="", pnl=0, pnl_pct=0):
    conn = get_db()
    c = conn.cursor()
    trade_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    amount = price * quantity
    
    c.execute("""
        INSERT INTO trades (code, name, action, price, quantity, amount, reason, mistery_rule, signal_type, pnl, pnl_pct, trade_date)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (code, name, action, price, quantity, amount, reason, mistery_rule, signal_type, pnl, pnl_pct, trade_date))
    
    trade_id = c.lastrowid
    conn.commit()
    conn.close()
    return trade_id

def add_position(code, name, buy_price, quantity, stop_loss=0):
    conn = get_db()
    c = conn.cursor()
    buy_date = datetime.now().strftime("%Y-%m-%d")
    
    c.execute("""
        INSERT OR REPLACE INTO positions (code, name, buy_price, buy_date, quantity, stop_loss, current_price, status)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'holding')
    """, (code, name, buy_price, buy_date, quantity, stop_loss, buy_price))
    
    conn.commit()
    conn.close()

def get_positions():
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM positions WHERE status='holding' ORDER BY created_at DESC")
    rows = c.fetchall()
    conn.close()
    return [dict(row) for row in rows]

def get_trades(limit=50):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM trades ORDER BY created_at DESC LIMIT ?", (limit,))
    rows = c.fetchall()
    conn.close()
    return [dict(row) for row in rows]

def close_position(code, sell_price, quantity, pnl, pnl_pct, reason=""):
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        UPDATE positions SET status='closed', current_price=? WHERE code=? AND status='holding'
    """, (sell_price, code))
    conn.commit()
    conn.close()
    # 同时记录卖出交易
    trade = get_trades(1)
    name = ""
    if trade:
        for t in get_trades(1000):
            if t['code'] == code and t['action'] == 'buy':
                name = t['name']
                break
    add_trade(code, name, 'sell', sell_price, quantity, sell_price*quantity, reason, pnl=pnl, pnl_pct=pnl_pct)

def get_account_summary():
    """计算账户汇总"""
    positions = get_positions()
    trades = get_trades(1000)
    
    # 已结算的交易
    closed_trades = [t for t in trades if t['action'] in ('sell', 'stop_loss')]
    total_pnl = sum(t.get('pnl', 0) or 0 for t in closed_trades)
    win_count = len([t for t in closed_trades if (t.get('pnl', 0) or 0) > 0])
    loss_count = len([t for t in closed_trades if (t.get('pnl', 0) or 0) <= 0])
    
    # 当前持仓价值
    position_value = sum(p.get('current_price', 0) or p.get('buy_price', 0) * p.get('quantity', 0) for p in positions)
    buy_value = sum(p.get('buy_price', 0) * p.get('quantity', 0) for p in positions)
    
    return {
        'initial_capital': 500000,
        'total_pnl': total_pnl,
        'current_value': 500000 + total_pnl + (position_value - buy_value),
        'cash': 500000 - buy_value + sum((t.get('pnl', 0) or 0) for t in closed_trades),
        'position_value': position_value,
        'win_count': win_count,
        'loss_count': loss_count,
        'total_trades': len(closed_trades),
        'holding_count': len(positions),
    }

def add_signal(code, name, signal_type, price, volume, sector, reason, strength=0.5):
    conn = get_db()
    c = conn.cursor()
    scan_date = datetime.now().strftime("%Y-%m-%d")
    c.execute("""
        INSERT INTO signals (code, name, signal_type, price, volume, sector, reason, strength, scan_date)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (code, name, signal_type, price, volume, sector, reason, strength, scan_date))
    signal_id = c.lastrowid
    conn.commit()
    conn.close()
    return signal_id

def get_signals(days=5):
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM signals ORDER BY created_at DESC LIMIT ?", (days*20,))
    rows = c.fetchall()
    conn.close()
    return [dict(row) for row in rows]

def add_scan(market_status, hot_sectors, scan_result, signals_found=0, trades_made=0, notes=""):
    conn = get_db()
    c = conn.cursor()
    now = datetime.now()
    c.execute("""
        INSERT INTO scans (scan_date, scan_time, market_status, hot_sectors, scan_result, signals_found, trades_made, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (now.strftime("%Y-%m-%d"), now.strftime("%H:%M:%S"), market_status, json.dumps(hot_sectors), scan_result, signals_found, trades_made, notes))
    scan_id = c.lastrowid
    conn.commit()
    conn.close()
    return scan_id

def save_daily_review(review_date, market_summary, trade_summary, learning, improvement, next_plan):
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        INSERT OR REPLACE INTO daily_review (review_date, market_summary, trade_summary, learning, improvement, next_plan)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (review_date, market_summary, trade_summary, learning, improvement, next_plan))
    conn.commit()
    conn.close()

def get_scans(limit=20):
    """获取扫描历史"""
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        SELECT id, scan_date, scan_time, market_status, hot_sectors, scan_result, signals_found, trades_made, notes, created_at
        FROM scans 
        ORDER BY created_at DESC 
        LIMIT ?
    """, (limit,))
    rows = c.fetchall()
    conn.close()
    return [dict(zip(['id', 'scan_date', 'scan_time', 'market_status', 'hot_sectors', 'scan_result', 'signals_found', 'trades_made', 'notes', 'created_at'], r)) for r in rows]

def save_account_snapshot(total_value, cash, position_value, total_pnl, total_pnl_pct, win_count=0, loss_count=0, total_trades=0, holding_count=0):
    """保存每日账户快照"""
    conn = get_db()
    c = conn.cursor()
    today = datetime.now().strftime("%Y-%m-%d")
    c.execute("""
        INSERT OR REPLACE INTO account_snapshots 
        (date, total_value, cash, position_value, total_pnl, total_pnl_pct, win_count, loss_count, total_trades, holding_count)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (today, total_value, cash, position_value, total_pnl, total_pnl_pct, win_count, loss_count, total_trades, holding_count))
    conn.commit()
    conn.close()

def get_account_snapshots(limit=60):
    """获取账户快照列表"""
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM account_snapshots ORDER BY date ASC LIMIT ?", (limit,))
    rows = c.fetchall()
    conn.close()
    return [dict(row) for row in rows]

def add_notification(title, content, ntype='trade'):
    """添加通知记录"""
    conn = get_db()
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            content TEXT NOT NULL,
            ntype TEXT DEFAULT 'trade',
            sent INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )
    """)
    c.execute("""
        INSERT INTO notifications (title, content, ntype)
        VALUES (?, ?, ?)
    """, (title, content, ntype))
    conn.commit()
    conn.close()

def get_unsent_notifications():
    """获取未发送的通知"""
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM notifications WHERE sent=0 ORDER BY created_at ASC")
    rows = c.fetchall()
    conn.close()
    return [dict(row) for row in rows]

def mark_notification_sent(nid):
    """标记通知已发送"""
    conn = get_db()
    c = conn.cursor()
    c.execute("UPDATE notifications SET sent=1 WHERE id=?", (nid,))
    conn.commit()
    conn.close()

if __name__ == "__main__":
    init_db()
