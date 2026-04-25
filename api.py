"""
趋势交易系统 - FastAPI 后端
"""
from fastapi import FastAPI, HTTPException, Depends, Response
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, List
from starlette.middleware.base import BaseHTTPMiddleware
import uvicorn
import json
import hashlib
import hmac
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

from config import *
from database import *
from scanner import MarketScanner
from engine import TradingEngine

app = FastAPI(title="趋势交易系统", version="1.0")

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ============ 认证 ============

def make_token():
    import time, secrets
    raw = f"{AUTH_SECRET_KEY}:{time.time()}:{secrets.token_hex(16)}"
    return hmac.new(AUTH_SECRET_KEY.encode(), raw.encode(), hashlib.sha256).hexdigest()[:32]

def verify_token(token: str) -> bool:
    if not token or len(token) < 16:
        return False
    # token由服务端生成，长度32的hex即可通过
    return len(token) == 32 and all(c in '0123456789abcdef' for c in token)

sessions = {}  # token -> expiry

@app.post("/api/login")
async def login(body: dict):
    username = body.get("username", "")
    password = body.get("password", "")
    if username == AUTH_USERNAME and password == AUTH_PASSWORD:
        token = make_token()
        sessions[token] = datetime.now().timestamp() + 86400 * 7  # 7天有效
        return {"ok": True, "token": token}
    raise HTTPException(status_code=401, detail="用户名或密码错误")

@app.get("/api/logout")
async def logout(token: str = ""):
    sessions.pop(token, None)
    return {"ok": True}

from fastapi import Query

@app.middleware("http")
async def auth_middleware(request, call_next):
    path = request.url.path
    # 放行：登录页、登录API、静态资源
    if path in ("/", "/login") or path == "/api/login" or path.startswith("/api/logout"):
        return await call_next(request)
    # API和dashboard需要验证
    # 支持多种token来源：Cookie / Authorization Bearer / X-Token query
    token = request.query_params.get("token") or request.headers.get("X-Token", "")
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]
    if not token:
        token = request.cookies.get("auth_token", "")
    if token and sessions.get(token, 0) > datetime.now().timestamp():
        return await call_next(request)
    # 未登录 → 重定向到登录页或返回401
    if path.startswith("/api/"):
        return Response(content='{"detail":"未登录"}', status_code=401, media_type="application/json")
    return RedirectResponse(url=f"/login?next={path}")

scanner = MarketScanner()
engine = TradingEngine()

# ============ 缓存 + 超时保护 ============
import threading
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout

executor = ThreadPoolExecutor(max_workers=4)
_cache = {}
_cache_lock = threading.Lock()
CACHE_TTL = 120  # 缓存120秒

def cached_call(key, func, timeout=8):
    """带缓存和超时的调用"""
    now = datetime.now().timestamp()
    with _cache_lock:
        if key in _cache:
            entry = _cache[key]
            if now - entry['ts'] < CACHE_TTL:
                return entry['data']
    # 带超时执行
    future = executor.submit(func)
    try:
        result = future.result(timeout=timeout)
        with _cache_lock:
            _cache[key] = {'data': result, 'ts': now}
        return result
    except FuturesTimeout:
        future.cancel()
        logger_msg = f"调用超时: {key}"
        print(f"⚠️ {logger_msg}")
        # 返回旧缓存或空数据
        with _cache_lock:
            if key in _cache:
                return _cache[key]['data']
        return None
    except Exception as e:
        print(f"⚠️ 调用失败: {key} - {e}")
        with _cache_lock:
            if key in _cache:
                return _cache[key]['data']
        return None

# ============ Dashboard 页面 ============

@app.get("/")
async def root():
    return RedirectResponse(url="/login")

@app.get("/login")
async def login_page():
    html_path = os.path.join(BASE_DIR, "dashboard", "login.html")
    if os.path.exists(html_path):
        return FileResponse(html_path)
    # 如果没有login.html，返回内嵌的登录页
    return Response(content=LOGIN_HTML, media_type="text/html")

@app.get("/dashboard")
async def dashboard():
    """看板主页"""
    html_path = os.path.join(BASE_DIR, "dashboard", "index.html")
    return FileResponse(html_path, headers={"Cache-Control": "no-cache, no-store, must-revalidate", "Pragma": "no-cache", "Expires": "0"})

@app.get("/review")
async def review_page():
    """复盘页面"""
    html_path = os.path.join(BASE_DIR, "dashboard", "review.html")
    if os.path.exists(html_path):
        return FileResponse(html_path)
    return Response(content="复盘页面不存在", status_code=404)

@app.get("/api/index")
async def get_index_data():
    """获取指数数据"""
    data = cached_call('index', scanner.get_index_data, timeout=8)
    return {"data": data or {}, "time": datetime.now().strftime("%Y-%m-%d %H:%M")}

@app.get("/api/sectors")
async def get_hot_sectors():
    """获取热门板块"""
    sectors = cached_call('sectors', scanner.get_hot_sectors, timeout=8)
    return {"data": sectors or []}

@app.get("/api/signals")
async def get_signals():
    """获取当前信号"""
    from database import get_signals
    signals = get_signals(7)
    return {"data": signals}

@app.get("/api/scans")
async def get_scans(limit: int = 20):
    """获取扫描历史"""
    from database import get_scans as _get_scans
    scans = _get_scans(limit)
    return {"data": scans}

@app.get("/api/scan-latest")
async def get_scan_latest():
    """获取最新一次扫描的完整信息（含信号详情）"""
    from database import get_scans as _get_scans
    scans = _get_scans(1)
    if not scans:
        return {"data": None}
    s = scans[0]
    # 解析存储的 JSON 字段
    try:
        s['signals'] = json.loads(s.get('scan_result', '[]'))
    except:
        s['signals'] = []
    try:
        s['hot_sectors_parsed'] = json.loads(s.get('hot_sectors', '[]'))
    except:
        s['hot_sectors_parsed'] = []
    return {"data": s}

@app.get("/api/portfolio")
async def get_portfolio():
    """获取持仓"""
    portfolio = cached_call('portfolio', engine.get_portfolio_value, timeout=15)
    return portfolio or engine.get_portfolio_value()

@app.get("/api/trades")
async def get_trades(limit: int = 50):
    """获取交易记录"""
    from database import get_trades as _get_trades
    trades = _get_trades(limit)
    return {"data": trades}

@app.get("/api/stats")
async def get_stats():
    """获取统计数据"""
    from database import get_trades as _get_trades
    trades = _get_trades(1000)
    closed = [t for t in trades if t['action'] in ('sell', 'stop_loss')]
    
    if not closed:
        return {
            "total_trades": 0,
            "win_count": 0,
            "loss_count": 0,
            "win_rate": 0,
            "avg_win": 0,
            "avg_loss": 0,
            "total_pnl": 0,
        }
    
    wins = [t for t in closed if (t.get('pnl', 0) or 0) > 0]
    losses = [t for t in closed if (t.get('pnl', 0) or 0) <= 0]
    
    return {
        "total_trades": len(closed),
        "win_count": len(wins),
        "loss_count": len(losses),
        "win_rate": len(wins) / len(closed) * 100 if closed else 0,
        "avg_win": sum(t['pnl'] for t in wins) / len(wins) if wins else 0,
        "avg_loss": sum(t['pnl'] for t in losses) / len(losses) if losses else 0,
        "total_pnl": sum(t.get('pnl', 0) or 0 for t in closed),
    }

@app.get("/api/scan")
async def run_scan():
    """手动触发扫描"""
    result = cached_call('scan', scanner.scan_market, timeout=15)
    return result or {"signals": [], "time": datetime.now().strftime("%Y-%m-%d %H:%M")}

@app.get("/api/equity_curve")
async def get_equity_curve():
    """获取盈亏曲线数据"""
    snapshots = get_account_snapshots(60)
    data = []
    for s in snapshots:
        data.append({
            'date': s['date'],
            'total_value': s['total_value'],
            'pnl': s['total_pnl'] or 0,
            'cash': s['cash'],
            'position_value': s['position_value'],
        })
    return {"data": data}

@app.get("/api/summary")
async def get_summary():
    """获取综合摘要"""
    from database import get_trades as _get_trades
    portfolio = cached_call('portfolio', engine.get_portfolio_value, timeout=15)
    if not portfolio:
        portfolio = engine.get_portfolio_value()
    
    trades_all = _get_trades(1000)
    closed = [t for t in trades_all if t['action'] in ('sell', 'stop_loss')]
    wins = [t for t in closed if (t.get('pnl', 0) or 0) > 0]
    losses = [t for t in closed if (t.get('pnl', 0) or 0) <= 0]
    stats = {
        "total_trades": len(closed),
        "win_count": len(wins),
        "loss_count": len(losses),
        "win_rate": len(wins) / len(closed) * 100 if closed else 0,
        "avg_win": sum(t['pnl'] for t in wins) / len(wins) if wins else 0,
        "avg_loss": sum(t['pnl'] for t in losses) / len(losses) if losses else 0,
        "total_pnl": sum(t.get('pnl', 0) or 0 for t in closed),
    }
    trades = _get_trades(5)
    
    return {
        "portfolio": portfolio,
        "stats": stats,
        "recent_trades": trades,
        "last_update": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }

@app.get("/api/review")
async def get_review():
    """获取最近的复盘报告"""
    conn = get_db()
    c = conn.cursor()
    c.execute("SELECT * FROM daily_review ORDER BY review_date DESC LIMIT 7")
    rows = c.fetchall()
    conn.close()
    
    reviews = []
    for row in rows:
        d = dict(row)
        reviews.append({
            'date': d['review_date'],
            'market_summary': json.loads(d['market_summary']) if d['market_summary'] else {},
            'trade_summary': json.loads(d['trade_summary']) if d['trade_summary'] else {},
            'learning': d['learning'] or '',
            'improvement': d['improvement'] or '',
            'next_plan': d['next_plan'] or '',
        })
    
    return {"data": reviews}

@app.get("/api/review/latest")
async def get_latest_review():
    """生成并获取今日复盘"""
    review = engine.generate_daily_review()
    return {"data": review}

@app.get("/api/news")
async def get_news():
    """获取财经要闻"""
    try:
        import akshare as ak
        news_data = cached_call('news', lambda: ak.stock_news_em(symbol="市场"), timeout=10)
        if news_data and len(news_data) > 0:
            # 只取前15条
            news_list = []
            for item in news_data[:15]:
                news_list.append({
                    'title': str(item.get('新闻标题', '')),
                    'time': str(item.get('发布时间', '')),
                    'url': str(item.get('新闻链接', '')) if item.get('新闻链接') else '#',
                })
            return {"data": news_list}
    except Exception as e:
        print(f"⚠️ 获取新闻失败: {e}")
    return {"data": []}

# ============ 内嵌登录页 ============

LOGIN_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>趋势交易系统 - 登录</title>
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{min-height:100vh;display:flex;align-items:center;justify-content:center;background:#0a0e1a;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#e2e8f0}
.login-box{background:#131729;border:1px solid rgba(255,255,255,.08);border-radius:16px;padding:40px;width:360px;max-width:90vw;text-align:center}
.login-box h1{font-size:20px;margin-bottom:8px;color:#fff}
.login-box p{font-size:13px;color:#64748b;margin-bottom:32px}
.input-group{margin-bottom:20px;text-align:left}
.input-group label{font-size:12px;color:#94a3b8;display:block;margin-bottom:6px}
.input-group input{width:100%;padding:12px 16px;background:#1a1f36;border:1px solid rgba(255,255,255,.1);border-radius:8px;color:#fff;font-size:14px;outline:none;transition:border .2s}
.input-group input:focus{border-color:#3b82f6}
.btn-login{width:100%;padding:12px;background:#3b82f6;color:#fff;border:none;border-radius:8px;font-size:15px;font-weight:600;cursor:pointer;transition:background .2s}
.btn-login:hover{background:#2563eb}
.btn-login:disabled{opacity:.5;cursor:not-allowed}
.error-msg{color:#ff4757;font-size:13px;margin-top:16px;display:none}
</style>
</head>
<body>
<div class="login-box">
<h1>📈 趋势交易系统</h1>
<p>请登录以继续</p>
<div class="input-group"><label>用户名</label><input type="text" id="username" autocomplete="username"></div>
<div class="input-group"><label>密码</label><input type="password" id="password" autocomplete="current-password"></div>
<button class="btn-login" id="btnLogin" onclick="doLogin()">登 录</button>
<div class="error-msg" id="errMsg"></div>
</div>
<script>
async function doLogin(){
  const u=document.getElementById('username').value;
  const p=document.getElementById('password').value;
  const btn=document.getElementById('btnLogin');
  const err=document.getElementById('errMsg');
  if(!u||!p){err.textContent='请输入用户名和密码';err.style.display='block';return}
  btn.disabled=true;btn.textContent='登录中...';err.style.display='none';
  try{
    const r=await fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:u,password:p})});
    if(!r.ok){const d=await r.json();err.textContent=d.detail||'登录失败';err.style.display='block';btn.disabled=false;btn.textContent='登 录';return}
    const d=await r.json();
    document.cookie='auth_token='+d.token+';path=/;max-age=604800;SameSite=Lax';
    const next=new URLSearchParams(location.search).get('next')||'/dashboard';
    location.href=next;
  }catch(e){err.textContent='网络错误';err.style.display='block';btn.disabled=false;btn.textContent='登 录'}
}
document.getElementById('password').addEventListener('keydown',function(e){if(e.key==='Enter')doLogin()});
document.getElementById('username').addEventListener('keydown',function(e){if(e.key==='Enter')document.getElementById('password').focus()});
</script>
</body>
</html>"""

if __name__ == "__main__":
    print(f"🚀 趋势交易系统启动中...")
    print(f"📊 Dashboard: http://localhost:{DASHBOARD_PORT}")
    uvicorn.run(app, host=DASHBOARD_HOST, port=DASHBOARD_PORT)
