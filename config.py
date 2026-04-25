"""
Mistery 模拟交易系统配置
"""
import os

# 路径配置
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
LOG_DIR = os.path.join(BASE_DIR, "logs")
DB_PATH = os.path.join(DATA_DIR, "mistery_trading.db")

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(LOG_DIR, exist_ok=True)

# 交易账户配置
INITIAL_CAPITAL = 500000  # 50万初始资金
MAX_POSITIONS = 5         # 最多持仓5只
MAX_POSITION_PCT = 0.25   # 单只仓位不超过25%
MAX_TOTAL_POSITION = 0.85 # 总仓位不超过85%

# 止损配置
STOP_LOSS_PCT = 0.06      # 跌破6%硬止损
TIME止损_DAYS = 7          # 7个交易日无明显上涨

# 止盈配置
TAKE_PROFIT_PCT = 0.18    # 18%先减仓
TRAILING_STOP_PCT = 0.08  # 移动止盈回撤8%

# 飞书通知配置（从环境变量读取）
FEISHU_WEBHOOK = os.environ.get("FEISHU_WEBHOOK", "")

# AkShare配置
AKSHARE_NOTIFY = True

# 扫描时间配置（交易日）
SCAN_TIMES = [
    "09:15",  # 盘前扫描
    "10:00",  # 早盘第一波
    "11:30",  # 午前收盘
    "13:00",  # 午后开盘
    "14:30",  # 尾盘前
    "15:05",  # 收盘扫描
    "20:00",  # 晚间复盘
]

# 排除的板块（冷门票）
EXCLUDED_SECTORS = ["ST", "*ST", "退市"]

# Dashboard端口
DASHBOARD_PORT = 8899
DASHBOARD_HOST = "0.0.0.0"

# 登录认证
AUTH_USERNAME = "huoge"
AUTH_PASSWORD = "mistery2026"
AUTH_SECRET_KEY = "mistery-trending-secret-key-2026"
