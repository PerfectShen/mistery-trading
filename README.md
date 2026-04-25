# Mistery 模拟交易系统

基于《Mistery趋势交易论》的全自动A股模拟交易系统。

## 系统架构

```
mistery-trading/
├── config.py          # 配置文件
├── database.py       # 数据库管理（SQLite）
├── scanner.py        # 市场扫描引擎（AkShare）
├── engine.py         # 交易引擎（Mistery规则）
├── api.py            # FastAPI后端
├── run.py            # 主运行脚本
├── daemon.py         # 后台守护进程（含定时调度）
├── data/             # SQLite数据库
├── dashboard/         # Web看板
│   └── index.html
└── logs/             # 日志文件
```

## 启动方式

```bash
cd ~/.qclaw/workspace/mistery-trading

# 方式1: 一键启动（推荐）
bash start.sh

# 方式2: 手动启动守护进程
python3 daemon.py

# 方式3: 单独运行Dashboard
python3 api.py
```

## 访问看板

```
http://localhost:8899
```

## 定时任务

| 时间 | 任务 |
|------|------|
| 09:15 | 盘前扫描 |
| 10:00 | 早盘扫描 |
| 11:30 | 午前扫描 |
| 13:00 | 午后扫描 |
| 14:30 | 尾盘前扫描 |
| 15:05 | 收盘扫描 |
| 20:00 | 晚间复盘报告 |

## Mistery 核心规则

### 选股条件
- 5MA > 20MA > 60MA 多头排列
- 放量上涨（相对20日均量1.8倍以上）
- 换手率3%-25%（避免冷门票和超高位）
- 涨幅3%以上优先
- 排除ST股

### 买入信号
- 回踩20日线不破，重新放量上攻
- 突破前高或平台压力区
- MACD金叉 + 柱状图翻红

### 止损规则
- 硬止损：跌破买入价6%必走
- 移动止盈：从前高回撤8%自动止盈
- 时间止损：持有7个交易日涨幅不足3%

### 仓位管理
- 单只仓位：不超过25%
- 总持仓：最多5只
- 总仓位：不超过85%

### 止盈规则
- 固定止盈：涨幅18%先减仓50%
- 移动止盈：跟随10日线或ATR下轨
- MACD死叉+破20日线 → 全清

## 模拟账户

- 初始资金：50万
- 数据源：AkShare（真实A股数据）
- 记录：买卖记录、持仓、盈亏曲线、胜率统计

## 查看日志

```bash
tail -f ~/.qclaw/workspace/mistery-trading/logs/daemon.log
tail -f ~/.qclaw/workspace/mistery-trading/logs/scan_*.log
```

## 手动触发扫描

```bash
cd ~/.qclaw/workspace/mistery-trading
python3 run.py scan    # 扫描+交易
python3 run.py report  # 生成报告
```
