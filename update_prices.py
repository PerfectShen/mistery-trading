#!/usr/bin/env python3
"""
更新持仓股实时价格到数据库
由 daemon 每10分钟调用一次
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import requests
import time
import sqlite3
from database import get_positions

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "mistery_trading.db")

def get_realtime_price(code):
    """用腾讯接口获取单股实时价格"""
    sym = f"sh{code}" if code.startswith(("6", "9")) else f"sz{code}"
    try:
        r = requests.get(f"https://qt.gtimg.cn/q={sym}", timeout=8, headers={
            "Referer": "https://finance.qq.com",
            "User-Agent": "Mozilla/5.0"
        })
        r.encoding = 'gbk'
        parts = r.text.split('~')
        if len(parts) > 10:
            return float(parts[3])  # 当前价
    except Exception:
        pass
    return None

def main():
    positions = get_positions()
    if not positions:
        print("无持仓，跳过价格更新")
        return

    updated = 0
    for pos in positions:
        if pos.get('status') != 'holding':
            continue
        code = pos['code']
        price = get_realtime_price(code)
        if price:
            conn = sqlite3.connect(DB_PATH)
            c = conn.cursor()
            c.execute("UPDATE positions SET current_price = ? WHERE code = ? AND status = 'holding'", (price, code))
            conn.commit()
            if c.rowcount > 0:
                updated += 1
                print(f"✅ {pos['name']}({code}): {price}")
            conn.close()
        else:
            print(f"❌ {pos['name']}({code}): 获取失败，保持原价{pos.get('current_price', pos['buy_price'])}")
        time.sleep(0.3)

    print(f"价格更新完成: {updated}/{len(positions)}只")

if __name__ == "__main__":
    main()
