# 沪深300成分股量化研究

本项目用于围绕沪深300成分股构建 A 股量化研究流程。当前版本先完成数据层：成分股名单、行情数据、复权价格、交易日历和基础股票池。

## 目录结构

```text
hs300-quant-research/
├─ README.md
├─ requirements.txt
├─ data/
│  ├─ raw/
│  └─ processed/
├─ scripts/
│  └─ fetch_hs300_data.py
├─ factors/
├─ backtest/
├─ strategies/
└─ reports/
```

## 当前脚本

```powershell
python scripts/fetch_hs300_data.py --date 2026-07-10 --output-dir "C:\Users\hyf\Desktop\work\沪深300成分股"
```

输出文件：

- `hs300_constituents.csv`：当前沪深300成分股名单。
- `trade_calendar.csv`：A股交易日历。
- `hs300_quotes_YYYY-MM-DD.csv`：最新可得交易日的成分股行情和复权开收盘价。
- `hs300_stock_pool_YYYY-MM-DD.csv`：基础可买/可卖股票池。

## 数据源

- 成分股名单：中证指数官网成分股文件。
- 行情数据：东方财富历史 K 线接口，缺失时使用东方财富实时行情接口兜底。
- 前复权/后复权价格：东方财富历史 K 线接口。
- 交易日历：新浪财经交易日历。

脚本当前使用公开网站数据源为主。后续如果某个网站接口不可用，可以再按需要补 AKShare 兜底，但应在输出字段或 README 中注明。

## 当前股票池口径

当前 `stock_pool` 是最基础版本：

- 有当日行情：`is_tradeable=True`
- 涨停：`is_buyable=False`
- 跌停：`is_sellable=False`

正式回测前还需要继续补：

- ST/退市风险过滤
- 停牌过滤
- 上市天数过滤
- 历史成分股变更，避免幸存者偏差
- 涨跌停真实价格判断
- 交易成本和冲击成本

## 下一步

建议后续按这个顺序扩展：

1. 获取沪深300历史成分股。
2. 拉取更长周期的日行情。
3. 建立因子计算模块，例如动量、波动率、成交额、换手率。
4. 建立月度或周度调仓回测引擎。
5. 加入宏观因子仓位控制。
