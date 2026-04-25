"""
Mistery 模拟交易系统 - 市场扫描引擎
基于Mistery趋势交易论规则进行选股
"""
import pandas as pd
import numpy as np
import akshare as ak
import requests
import re
from datetime import datetime, timedelta
import warnings
import logging
import json

warnings.filterwarnings('ignore')
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# ============ HTTP Session（全局复用，避免重复建连）===========
_http_session = None

def get_session():
    global _http_session
    if _http_session is None:
        _http_session = requests.Session()
        _http_session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Referer': 'https://www.eastmoney.com/',
            'Accept': 'application/json, text/plain, */*',
        })
    return _http_session

# ============ Mistery 趋势交易规则配置 ============
MA_BULLISH = [5, 20, 60]  # 多头排列周期
VOLUME_MULTIPLIER = 1.8   # 放量倍数（相对20日均量）
CHANGE_PCT = 3.0          # 涨幅门槛（%）
TURNOVER_MIN = 3.0        # 最小换手率（%）
TURNOVER_MAX = 25.0       # 最大换手率（避免高位接盘）

# 均线参数
MA_PERIODS = [5, 20, 60]   # 均线周期
MA_PULLBACK_TOLERANCE = 0.05  # 回踩MA20容差5%（当前价在MA20上方0-5%以内算回踩）
ENABLE_MA_FILTER = True      # 是否启用均线过滤（网络不稳定时可关闭）

class MarketScanner:
    """市场扫描器"""

    def __init__(self):
        self.cache = {}
        self._ma_cache = {}  # 均线数据缓存 {code: {ma5, ma20, ma60, timestamp}}

    def get_index_data(self):
        """获取主要指数数据（新浪财经API，稳定可靠）"""
        codes = [
            ('上证指数', 'sh000001'),
            ('深证成指', 'sz399001'),
            ('创业板指', 'sz399006'),
            ('沪深300', 'sh000300'),
            ('科创50', 'sh000688'),
        ]
        sym = ','.join(c[1] for c in codes)
        try:
            session = get_session()
            session.headers['Referer'] = 'https://finance.sina.com.cn/'
            r = session.get(f'https://hq.sinajs.cn/list={sym}', timeout=8)
            r.encoding = 'gbk'
            result = {}
            for name, sina_code in codes:
                m = re.search(rf'hq_str_{sina_code}="([^"]+)"', r.text)
                if not m:
                    continue
                parts = m.group(1).split(',')
                # parts[3]=当前价, parts[2]=昨收, parts[8]=成交量(万)
                if len(parts) >= 9:
                    try:
                        cur = float(parts[3]) if parts[3] else 0
                        prev = float(parts[2]) if parts[2] else cur
                        pct = (cur - prev) / prev * 100 if prev else 0
                        vol = float(parts[8]) * 10000 if parts[8] and parts[8].replace('.','').isdigit() else 0
                        result[name] = {
                            '收盘': cur,
                            '涨跌幅': round(pct, 2),
                            '成交量': vol,
                        }
                    except (ValueError, IndexError):
                        continue
            if result:
                logger.info(f"✅ 指数获取成功: {list(result.keys())}")
            else:
                logger.warning("新浪返回数据为空")
            return result
        except Exception as e:
            logger.warning(f"指数获取失败: {e}")
        return {}


    def _ec_api(self, fs, fields='f2,f3,f4,f12,f14', pz=30):
        """东方财富 push2delay API 统一入口"""
        r = get_session().get(
            f'https://push2delay.eastmoney.com/api/qt/clist/get?pn=1&pz={pz}&po=1&np=1&fid=f3&fs={fs}&fields={fields}',
            headers={'User-Agent': 'Mozilla/5.0', 'Referer': 'https://quote.eastmoney.com/'}, timeout=6)
        data = r.json()
        return data.get('data', {}).get('diff', [])

    def get_hot_sectors(self):
        """获取热门板块（东财push2delay）"""
        result = []
        seen = set()
        for fs in ['m:90+t:2', 'm:90+t:3']:
            for row in self._ec_api(fs=fs):
                name = row.get('f14', '')
                if not name or name in seen:
                    continue
                pct = float(row.get('f3', 0)) / 100  # 东财f3是百分比×100
                if abs(pct) > 0.5 or len(result) < 10:
                    result.append({'板块名称': name, '涨跌幅': pct, '成交额': float(row.get('f6', 0))})
                    seen.add(name)
                if len(result) >= 15:
                    break
        result.sort(key=lambda x: abs(x['涨跌幅']), reverse=True)
        return result[:15]

    def get_limit_up_stocks(self, limit=30):
        """获取涨停股票（东财push2delay）"""
        result = []
        for row in self._ec_api(fs='m:0+f:!50', fields='f2,f3,f4,f12,f14,f5,f6', pz=50):
            name = str(row.get('f14', ''))
            change = float(row.get('f3', 0)) / 100  # 东财f3是百分比×100
            close_price = float(row.get('f2', 0)) / 100  # 东财f2是价格×100
            if 'ST' in name or '*' in name:
                continue
            if change >= 9.5:
                result.append({
                    'code': str(row.get('f12', '')),
                    'name': name,
                    'close': close_price,
                    'change_pct': change,
                    'turnover': float(row.get('f5', 0)),
                    'volume_ratio': 1,
                })
            if len(result) >= limit:
                break
        logger.info(f"✅ 涨停股获取成功: {len(result)}只")
        return result

    def get_volume_breakout_stocks(self, top_n=50):
        """量价齐升突破：放量上涨+创阶段新高"""
        try:
            # 获取A股今日行情
            df = ak.stock_zh_a_spot_em()
            if df is None or df.empty:
                return []

            results = []
            for _, row in df.head(top_n * 2).iterrows():
                try:
                    change = float(row.get('涨跌幅', 0) or 0)
                    volume = float(row.get('成交额', 0) or 0)
                    turnover = float(row.get('换手率', 0) or 0)
                    price = float(row.get('最新价', 0) or 0)
                    name = str(row.get('名称', ''))
                    code = str(row.get('代码', ''))

                    # Mistery规则过滤
                    if 'ST' in name or '*' in name:
                        continue
                    if change < CHANGE_PCT:  # 涨幅不够
                        continue
                    if TURNOVER_MIN <= turnover <= TURNOVER_MAX:
                        results.append({
                            'code': code,
                            'name': name,
                            'price': price,
                            'change_pct': change,
                            'volume': volume,
                            'turnover': turnover,
                            'signal': '量价齐升突破',
                            'score': change * 2 + min(turnover, 15),
                        })
                except:
                    continue

            # 按评分排序
            results.sort(key=lambda x: x['score'], reverse=True)
            return results[:top_n]
        except Exception as e:
            logger.error(f"量价突破扫描失败: {e}")
            return []

    def get_macd_bullish_stocks(self, limit=20):
        """MACD金叉候选股：涨幅3%+换手率3-25%的强势股"""
        results = []
        for page in range(1, 4):
            rows = self._fetch_sina_stocks(page=page, num=50, sort='changepercent', asc=0)
            if not rows:
                break
            for row in rows:
                try:
                    change = float(row.get('changepercent', 0) or 0)
                    turnover = float(row.get('turnoverratio', 0) or 0)
                    price = float(row.get('trade', 0) or 0)
                    name = str(row.get('name', ''))
                    code = str(row.get('code', ''))
                    if 'ST' in name or '*' in name or change < 3:
                        continue
                    if 3 <= turnover <= 25:
                        results.append({
                            'code': code, 'name': name, 'price': price,
                            'change_pct': change, 'turnover': turnover,
                            'signal': 'MACD强势股候选',
                            'score': change * 1.5 + turnover,
                        })
                except Exception:
                    continue
            if len(results) >= limit:
                break
        results.sort(key=lambda x: x['score'], reverse=True)
        return results[:limit]

    def scan_market(self):
        """综合市场扫描"""
        logger.info("🔍 开始市场扫描...")
        now = datetime.now()

        # 获取指数
        indices = self.get_index_data()

        # 获取热门板块
        hot_sectors = self.get_hot_sectors()

        # 获取涨停股
        limit_up = self.get_limit_up_stocks(20)

        # 获取量价突破股
        breakout = self.get_volume_breakout_stocks(30)

        # 获取MACD强势候选
        macd_candidates = self.get_macd_bullish_stocks(20)

        # 综合分析
        market_status = self._judge_market_status(indices)

        # 合并信号
        all_signals = []
        for s in limit_up[:15]:
            s['type'] = '涨停龙头'
            s['priority'] = 1
            all_signals.append(s)

        for s in breakout[:15]:
            s['type'] = '量价突破'
            s['priority'] = 2
            all_signals.append(s)

        for s in macd_candidates[:10]:
            s['type'] = 'MACD强势'
            s['priority'] = 3
            all_signals.append(s)

        # 按评分排序（预筛选）
        all_signals.sort(key=lambda x: x.get('score', 0), reverse=True)
        
        # === 均线过滤（可选，网络稳定时启用） ===
        MA_FILTER_TOP_N = 30  # 定义在这里，避免后面引用未定义
        ma_passed = 0  # 默认值
        if ENABLE_MA_FILTER and all_signals:
            logger.info(f"📊 开始均线过滤（取前{MA_FILTER_TOP_N}只候选）...")
            try:
                signals_to_filter = all_signals[:MA_FILTER_TOP_N]
                filtered_signals = self.filter_by_ma_alignment(signals_to_filter, require_bullish=True)
                # 没通过均线过滤的也保留（但降低优先级）
                if filtered_signals:
                    filtered_codes = {s['code'] for s in filtered_signals}
                    remaining_signals = [s for s in signals_to_filter if s['code'] not in filtered_codes]
                    # 重新排序
                    final_signals = filtered_signals + remaining_signals
                    final_signals.sort(key=lambda x: x.get('score', 0), reverse=True)
                    all_signals = final_signals
                    ma_passed = len(filtered_signals)
                else:
                    logger.warning("均线过滤全部失败，使用原始信号列表")
            except Exception as e:
                logger.warning(f"均线过滤异常: {e}，使用原始信号列表")

        scan_result = {
            'scan_time': now.strftime('%Y-%m-%d %H:%M:%S'),
            'market_status': market_status,
            'indices': indices,
            'hot_sectors': hot_sectors[:10],
            'limit_up_count': len(limit_up),
            'signals': all_signals[:20],
            'ma_filter_stats': {
                'total_candidates': MA_FILTER_TOP_N,
                'passed_ma_filter': ma_passed,
            }
        }

        logger.info(f"✅ 扫描完成: 市场={market_status}, 涨停={len(limit_up)}, 信号={len(all_signals)}")
        return scan_result

    def _judge_market_status(self, indices):
        """判断市场状态"""
        if not indices:
            return "未知"

        changes = [v['涨跌幅'] for v in indices.values()]
        avg_change = sum(changes) / len(changes) if changes else 0

        if avg_change > 1.5:
            return "强势上涨"
        elif avg_change > 0.5:
            return "温和上涨"
        elif avg_change > -0.5:
            return "震荡整理"
        elif avg_change > -1.5:
            return "温和下跌"
        else:
            return "大幅下跌"

    def get_stock_history(self, code, days=80, timeout=10):
        """获取股票历史数据（用于计算均线）
        
        Args:
            code: 股票代码
            days: 需要的历史天数（至少60天用于计算MA60）
            timeout: 超时秒数
        
        Returns:
            DataFrame with columns: date, close, volume 或 None
        """
        import threading
        result = [None]
        done = threading.Event()
        
        def _fetch():
            try:
                # akshare历史数据接口（带超时）
                df = ak.stock_zh_a_hist(symbol=code, period="daily", adjust="qfq")
                if df is not None and not df.empty:
                    # 取最近N天
                    df = df.tail(days).copy()
                    df['date'] = pd.to_datetime(df['日期'])
                    df['close'] = pd.to_numeric(df['收盘'], errors='coerce')
                    df['volume'] = pd.to_numeric(df['成交量'], errors='coerce')
                    result[0] = df[['date', 'close', 'volume']].dropna()
            except Exception as e:
                logger.debug(f"获取{code}历史数据失败: {e}")
            finally:
                done.set()
        
        t = threading.Thread(target=_fetch)
        t.daemon = True
        t.start()
        
        if not done.wait(timeout=timeout):
            logger.warning(f"获取{code}历史数据超时({timeout}s)")
            return None
        
        return result[0]

    def calculate_ma_status(self, code, current_price=None):
        """计算个股均线状态
        
        Returns:
            dict: {
                'ma5': 5日均线,
                'ma20': 20日均线，
                'ma60': 60日均线，
                'bullish': 是否多头排列,
                'pullback_ma20': 是否回踩MA20,
                'distance_ma20': 当前价距离MA20的百分比
            }
        """
        # 检查缓存（5分钟有效）
        cache_key = f"ma_{code}"
        if cache_key in self._ma_cache:
            cached = self._ma_cache[cache_key]
            if (datetime.now() - cached['timestamp']).total_seconds() < 300:
                return cached
        
        df = self.get_stock_history(code)
        if df is None or len(df) < 60:
            return None
        
        # 计算均线
        try:
            ma5 = df['close'].rolling(5).mean().iloc[-1]
            ma20 = df['close'].rolling(20).mean().iloc[-1]
            ma60 = df['close'].rolling(60).mean().iloc[-1]
            last_close = df['close'].iloc[-1]
            
            # 用传入的当前价或最近收盘价
            price = current_price if current_price else last_close
            
            # 判断多头排列：MA5 > MA20 > MA60
            bullish = ma5 > ma20 > ma60
            
            # 判断回踩MA20：当前价在MA20上方0-5%以内
            distance_ma20 = (price - ma20) / ma20
            pullback_ma20 = 0 <= distance_ma20 <= MA_PULLBACK_TOLERANCE
            
            result = {
                'ma5': round(ma5, 2),
                'ma20': round(ma20, 2),
                'ma60': round(ma60, 2),
                'bullish': bullish,
                'pullback_ma20': pullback_ma20,
                'distance_ma20': round(distance_ma20 * 100, 2),  # 百分比
                'last_close': round(last_close, 2),
                'timestamp': datetime.now(),
            }
            
            # 缓存
            self._ma_cache[cache_key] = result
            return result
        except Exception as e:
            logger.debug(f"计算{code}均线失败: {e}")
            return None

    def filter_by_ma_alignment(self, signals, require_bullish=True):
        """用均线判断过滤信号
        
        Args:
            signals: 候选信号列表
            require_bullish: 是否要求多头排列
        
        Returns:
            过滤后的信号列表（带均线信息）
        """
        filtered = []
        total = len(signals)
        
        for i, s in enumerate(signals):
            code = s.get('code', '')
            if not code:
                continue
            
            # 进度日志
            if (i + 1) % 10 == 0:
                logger.info(f"📊 均线过滤进度: {i+1}/{total}")
            
            # 获取均线状态
            ma_status = self.calculate_ma_status(code, s.get('price'))
            if ma_status is None:
                logger.debug(f"{code} 均线数据不足，跳过")
                continue
            
            # 复制信号并添加均线信息
            s_copy = s.copy()
            s_copy['ma5'] = ma_status['ma5']
            s_copy['ma20'] = ma_status['ma20']
            s_copy['ma60'] = ma_status['ma60']
            s_copy['ma_bullish'] = ma_status['bullish']
            s_copy['pullback_ma20'] = ma_status['pullback_ma20']
            s_copy['distance_ma20'] = ma_status['distance_ma20']
            
            # 多头排列筛选
            if require_bullish and not ma_status['bullish']:
                logger.debug(f"{code} 非多头排列，跳过")
                continue
            
            # 多头排列加分
            if ma_status['bullish']:
                s_copy['score'] = s_copy.get('score', 0) + 10  # 多头排列+10分
            
            # 回踩MA20加分（更强的信号）
            if ma_status['pullback_ma20']:
                s_copy['score'] = s_copy.get('score', 0) + 5  # 回踩+5分
                s_copy['signal'] = f"{s_copy.get('signal', '')}+回踩MA20"
            
            filtered.append(s_copy)
        
        logger.info(f"✅ 均线过滤完成: {len(filtered)}/{total} 只通过")
        return filtered

    def get_stock_info(self, code):
        """获取个股详情"""
        try:
            df = ak.stock_individual_info_em(symbol=code)
            if df is not None:
                info = {row.get('item', ''): row.get('value', '') for _, row in df.iterrows()}
                return info
            return {}
        except:
            return {}

    def select_best_candidates(self, scan_result, positions_held):
        """从扫描结果中选出最佳候选股"""
        signals = scan_result.get('signals', [])
        held_codes = [p['code'] for p in positions_held]

        candidates = []
        for s in signals:
            # 排除已持仓
            if s['code'] in held_codes:
                continue
            # 排除ST
            if 'ST' in s.get('name', ''):
                continue
            # 评分门槛
            if s.get('score', 0) < 5:
                continue
            candidates.append(s)

        # 取前5
        return candidates[:5]

    def _fetch_sina_stocks(self, page=1, num=50, sort='changepercent', asc=0):
        """新浪财经A股分页数据"""
        try:
            url = (f'https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php'
                   f'/Market_Center.getHQNodeData?page={page}&num={num}'
                   f'&sort={sort}&asc={asc}&node=hs_a')
            r = get_session().get(url, headers={
                'Referer': 'https://finance.sina.com.cn/',
                'User-Agent': 'Mozilla/5.0',
            }, timeout=6)
            return r.json()
        except Exception:
            return []

if __name__ == "__main__":
    scanner = MarketScanner()
    result = scanner.scan_market()
    print(json.dumps(result, ensure_ascii=False, indent=2))
