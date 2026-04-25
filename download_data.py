#!/usr/bin/env python3
"""
下载股票历史K线数据到数据库 - 使用东方财富接口
"""
import sqlite3
import time
from datetime import datetime, timedelta
import akshare as ak

DB_PATH = 'trading.db'

def init_table():
    """初始化K线数据表"""
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS stock_daily (
            ts_code TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            open REAL, high REAL, low REAL, close REAL,
            vol REAL, amount REAL,
            PRIMARY KEY (ts_code, trade_date)
        )
    ''')
    c.execute('''
        CREATE TABLE IF NOT EXISTS index_daily (
            ts_code TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            open REAL, high REAL, low REAL, close REAL,
            vol REAL, amount REAL,
            PRIMARY KEY (ts_code, trade_date)
        )
    ''')
    conn.commit()
    return conn

def download_stock_daily(conn, ts_code, start_date, end_date):
    """下载单只股票K线 - 东方财富接口"""
    try:
        symbol = ts_code.split('.')[0]
        df = ak.stock_zh_a_hist_em(symbol=symbol, period="daily", start_date=start_date, end_date=end_date, adjust="qfq")
        if df is not None and len(df) > 0:
            records = []
            for _, row in df.iterrows():
                date_str = str(row['日期'])[:10]
                amount = float(row['成交额']) if '成交额' in row and row['成交额'] is not None else 0
                records.append((
                    ts_code, date_str,
                    float(row['开盘']), float(row['最高']), float(row['最低']), float(row['收盘']),
                    float(row['成交量']), amount
                ))
            conn.executemany('INSERT OR REPLACE INTO stock_daily VALUES (?, ?, ?, ?, ?, ?, ?, ?)', records)
            conn.commit()
            return len(records)
    except Exception as e:
        print(f"错误: {e}")
    return 0

def download_index_daily(conn, ts_code, start_date, end_date):
    """下载指数K线"""
    try:
        symbol_map = {
            '000001.SH': 'sh000001',
            '399001.SZ': 'sz399001',
            '399006.SZ': 'sz399006',
            '000688.SH': 'sh000688',
            '000300.SH': 'sh000300',
            '000905.SH': 'sh000905',
        }
        symbol = symbol_map.get(ts_code, ts_code)
        df = ak.stock_zh_index_daily(symbol=symbol)
        if df is not None and len(df) > 0:
            df = df.reset_index()
            df['index'] = df['index'].astype(str).str[:10]
            df = df[(df['index'] >= start_date) & (df['index'] <= end_date)]
            records = []
            for _, row in df.iterrows():
                records.append((
                    ts_code, row['index'],
                    float(row['open']), float(row['high']), float(row['low']), float(row['close']),
                    float(row['volume']), 0
                ))
            conn.executemany('INSERT OR REPLACE INTO index_daily VALUES (?, ?, ?, ?, ?, ?, ?, ?)', records)
            conn.commit()
            return len(records)
    except Exception as e:
        print(f"错误: {e}")
    return 0

def main():
    print("📥 股票历史数据下载器")
    print("=" * 40)
    
    conn = init_table()
    
    # 时间范围
    end_date = datetime.now().strftime('%Y%m%d')
    start_date = (datetime.now() - timedelta(days=730)).strftime('%Y%m%d')
    print(f"时间范围: {start_date} ~ {end_date}\n")
    
    # 1. 下载指数数据
    print("📊 下载指数数据...")
    indices = ['000001.SH', '399001.SZ', '399006.SZ', '000688.SH', '000300.SH', '000905.SH']
    for idx in indices:
        print(f"  {idx}...", end=' ', flush=True)
        count = download_index_daily(conn, idx, start_date, end_date)
        print(f"✓ {count}条")
        time.sleep(0.5)
    
    # 2. 分批下载股票 - 每次间隔3秒防限流
    print("\n📈 下载股票数据（每批间隔3秒防限流）...")
    default_stocks = [
        '000001.SZ', '600519.SH', '000858.SZ', '601318.SH', '300961.SZ',
        '002475.SZ', '600036.SH', '000333.SZ', '300750.SZ', '688981.SH',
        '002594.SZ', '601012.SH', '300059.SZ', '002415.SZ', '600276.SH',
        '000568.SZ', '600887.SH', '601888.SH', '300122.SZ', '600030.SH',
        '601166.SH', '600009.SH', '601328.SH', '601088.SH', '601398.SH',
    ]
    
    for i, stock in enumerate(default_stocks):
        print(f"  [{i+1}/{len(default_stocks)}] {stock}...", end=' ', flush=True)
        count = download_stock_daily(conn, stock, start_date, end_date)
        print(f"✓ {count}条")
        time.sleep(3)
    
    conn.close()
    
    # 统计
    conn2 = sqlite3.connect(DB_PATH)
    stock_cnt = conn2.execute("SELECT COUNT(*) FROM stock_daily").fetchone()[0]
    index_cnt = conn2.execute("SELECT COUNT(*) FROM index_daily").fetchone()[0]
    conn2.close()
    
    print(f"\n✅ 完成！")
    print(f"   指数数据: {index_cnt} 条")
    print(f"   股票数据: {stock_cnt} 条")
    print(f"   数据库: {DB_PATH}")

if __name__ == '__main__':
    main()
