from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import requests


DEFAULT_OUTPUT_DIR = Path(r"C:\Users\hyf\Desktop\work\沪深300成分股")
HS300_INDEX_CODE = "000300"


@dataclass(frozen=True)
class StockQuote:
    trade_date: str
    stock_code: str
    stock_name: str
    open: float | None
    close: float | None
    high: float | None
    low: float | None
    volume: float | None
    amount: float | None
    pct_change: float | None
    qfq_open: float | None
    qfq_close: float | None
    hfq_open: float | None
    hfq_close: float | None
    is_tradeable: bool
    is_limit_up: bool
    is_limit_down: bool
    source: str
    source_url: str


def parse_number(value: object) -> float | None:
    if value is None:
        return None
    text = str(value).replace(",", "").strip()
    if text in {"", "-", "nan", "None"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def eastmoney_market_code(symbol: str) -> str:
    return "1" if symbol.startswith("6") else "0"


def fetch_trade_calendar() -> pd.DataFrame:
    # Sina public trading calendar, also used by AKShare's tool_trade_date_hist_sina.
    url = "https://finance.sina.com.cn/realstock/company/klc_td_sh.txt"
    response = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
    response.raise_for_status()
    text = response.text
    # The file is a compact JavaScript encoded list. For a small data layer, AKShare's parser is the safest fallback.
    import akshare as ak

    frame = ak.tool_trade_date_hist_sina().rename(columns={"trade_date": "date"})
    frame["date"] = pd.to_datetime(frame["date"]).dt.strftime("%Y-%m-%d")
    frame["is_trading_day"] = True
    frame["source"] = "Sina Finance trading calendar"
    frame["source_url"] = url
    return frame


def get_latest_trade_date(calendar: pd.DataFrame, target_date: str) -> str:
    target = pd.Timestamp(target_date)
    dates = pd.to_datetime(calendar["date"])
    available = dates[dates <= target]
    if available.empty:
        raise RuntimeError(f"No trading day found before {target_date}.")
    return available.max().strftime("%Y-%m-%d")


def fetch_hs300_constituents() -> pd.DataFrame:
    # CSIndex official component file; 000300 is CSI 300 / HS300.
    import akshare as ak

    raw = ak.index_stock_cons_csindex(symbol=HS300_INDEX_CODE)
    frame = raw.rename(
        columns={
            "日期": "constituent_date",
            "指数代码": "index_code",
            "指数名称": "index_name",
            "成分券代码": "stock_code",
            "成分券名称": "stock_name",
            "交易所": "exchange_name",
        }
    )
    frame["stock_code"] = frame["stock_code"].astype(str).str.zfill(6)
    frame = frame.drop_duplicates("stock_code", keep="last")
    frame["market"] = frame["exchange_name"].map(lambda name: "SSE" if "上海" in str(name) else "SZSE")
    frame["source"] = "CSIndex official constituent file"
    frame["source_url"] = "https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/autofile/cons/000300cons.xls"
    return frame[
        [
            "index_code",
            "index_name",
            "constituent_date",
            "stock_code",
            "stock_name",
            "market",
            "exchange_name",
            "source",
            "source_url",
        ]
    ]


def fetch_eastmoney_daily(symbol: str, trade_date: str, adjust: str = "") -> pd.DataFrame:
    secid = f"{eastmoney_market_code(symbol)}.{symbol}"
    date_text = trade_date.replace("-", "")
    adjust_code = {"": "0", "qfq": "1", "hfq": "2"}[adjust]
    url = "https://push2his.eastmoney.com/api/qt/stock/kline/get"
    params = {
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f116",
        "ut": "7eea3edcaed734bea9cbfc24409ed989",
        "klt": "101",
        "fqt": adjust_code,
        "secid": secid,
        "beg": date_text,
        "end": date_text,
    }
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            response = requests.get(url, params=params, headers={"User-Agent": "Mozilla/5.0"}, timeout=8)
            response.raise_for_status()
            break
        except Exception as exc:
            last_error = exc
            time.sleep(0.2 * (attempt + 1))
    else:
        return pd.DataFrame()
    payload = response.json()
    klines = (payload.get("data") or {}).get("klines") or []
    if not klines:
        return pd.DataFrame()
    rows = [item.split(",") for item in klines]
    columns = [
        "date",
        "open",
        "close",
        "high",
        "low",
        "volume",
        "amount",
        "amplitude",
        "pct_change",
        "change",
        "turnover",
    ]
    frame = pd.DataFrame(rows)
    frame = frame.iloc[:, : len(columns)]
    frame.columns = columns[: frame.shape[1]]
    numeric = ["open", "close", "high", "low", "volume", "amount", "pct_change"]
    for column in numeric:
        frame[column] = frame[column].map(parse_number)
    return frame


def fetch_eastmoney_spot(symbol: str, trade_date: str) -> pd.DataFrame:
    secid = f"{eastmoney_market_code(symbol)}.{symbol}"
    url = "https://push2.eastmoney.com/api/qt/stock/get"
    params = {
        "ut": "fa5fd1943c7b386f172d6893dbfba10b",
        "fltt": "2",
        "invt": "2",
        "secid": secid,
        "fields": "f43,f44,f45,f46,f47,f48,f57,f58,f60,f169,f170",
    }
    try:
        response = requests.get(url, params=params, headers={"User-Agent": "Mozilla/5.0"}, timeout=8)
        response.raise_for_status()
        data = response.json().get("data") or {}
    except Exception:
        return pd.DataFrame()
    close = parse_number(data.get("f43"))
    if close is None:
        return pd.DataFrame()
    return pd.DataFrame(
        [
            {
                "date": trade_date,
                "open": parse_number(data.get("f46")),
                "close": close,
                "high": parse_number(data.get("f44")),
                "low": parse_number(data.get("f45")),
                "volume": parse_number(data.get("f47")),
                "amount": parse_number(data.get("f48")),
                "pct_change": parse_number(data.get("f170")),
            }
        ]
    )


def fetch_quote_for_stock(row: pd.Series, trade_date: str) -> StockQuote:
    symbol = row["stock_code"]
    normal = fetch_eastmoney_daily(symbol, trade_date, "")
    if normal.empty:
        normal = fetch_eastmoney_spot(symbol, trade_date)
    qfq = fetch_eastmoney_daily(symbol, trade_date, "qfq")
    hfq = fetch_eastmoney_daily(symbol, trade_date, "hfq")
    if normal.empty:
        return StockQuote(
            trade_date=trade_date,
            stock_code=symbol,
            stock_name=row["stock_name"],
            open=None,
            close=None,
            high=None,
            low=None,
            volume=None,
            amount=None,
            pct_change=None,
            qfq_open=None,
            qfq_close=None,
            hfq_open=None,
            hfq_close=None,
            is_tradeable=False,
            is_limit_up=False,
            is_limit_down=False,
            source="Eastmoney historical kline",
            source_url="https://push2his.eastmoney.com/api/qt/stock/kline/get",
        )
    n = normal.iloc[0]
    q = qfq.iloc[0] if not qfq.empty else pd.Series(dtype=object)
    h = hfq.iloc[0] if not hfq.empty else pd.Series(dtype=object)
    pct_change = parse_number(n.get("pct_change"))
    return StockQuote(
        trade_date=trade_date,
        stock_code=symbol,
        stock_name=row["stock_name"],
        open=parse_number(n.get("open")),
        close=parse_number(n.get("close")),
        high=parse_number(n.get("high")),
        low=parse_number(n.get("low")),
        volume=parse_number(n.get("volume")),
        amount=parse_number(n.get("amount")),
        pct_change=pct_change,
        qfq_open=parse_number(q.get("open")),
        qfq_close=parse_number(q.get("close")),
        hfq_open=parse_number(h.get("open")),
        hfq_close=parse_number(h.get("close")),
        is_tradeable=True,
        is_limit_up=pct_change is not None and pct_change >= 9.8,
        is_limit_down=pct_change is not None and pct_change <= -9.8,
        source="Eastmoney historical kline",
        source_url="https://push2his.eastmoney.com/api/qt/stock/kline/get",
    )


def build_stock_pool(quotes: pd.DataFrame) -> pd.DataFrame:
    frame = quotes.copy()
    frame["is_buyable"] = frame["is_tradeable"] & ~frame["is_limit_up"]
    frame["is_sellable"] = frame["is_tradeable"] & ~frame["is_limit_down"]
    frame["pool_note"] = frame.apply(
        lambda row: "tradable_and_not_limit_up"
        if row["is_buyable"]
        else ("limit_up_not_buyable" if row["is_tradeable"] and row["is_limit_up"] else "not_tradeable"),
        axis=1,
    )
    return frame[
        [
            "trade_date",
            "stock_code",
            "stock_name",
            "is_tradeable",
            "is_buyable",
            "is_sellable",
            "is_limit_up",
            "is_limit_down",
            "pool_note",
        ]
    ]


def fetch_quotes_parallel(constituents: pd.DataFrame, trade_date: str, max_workers: int) -> pd.DataFrame:
    rows: list[dict] = []
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(fetch_quote_for_stock, row, trade_date): row["stock_code"]
            for _, row in constituents.iterrows()
        }
        for future in as_completed(futures):
            try:
                rows.append(future.result().__dict__)
            except Exception:
                code = futures[future]
                name = constituents.loc[constituents["stock_code"] == code, "stock_name"].iloc[0]
                rows.append(
                    StockQuote(
                        trade_date=trade_date,
                        stock_code=code,
                        stock_name=name,
                        open=None,
                        close=None,
                        high=None,
                        low=None,
                        volume=None,
                        amount=None,
                        pct_change=None,
                        qfq_open=None,
                        qfq_close=None,
                        hfq_open=None,
                        hfq_close=None,
                        is_tradeable=False,
                        is_limit_up=False,
                        is_limit_down=False,
                        source="Eastmoney historical kline",
                        source_url="https://push2his.eastmoney.com/api/qt/stock/kline/get",
                    ).__dict__
                )
    return pd.DataFrame(rows).sort_values("stock_code", ignore_index=True)


def write_readme(output_dir: Path, target_date: str, latest_trade_date: str) -> None:
    readme = f"""# 沪深300成分股数据

本目录保存沪深300成分股量化研究的数据层输出。

## 本次运行

- 目标日期：`{target_date}`
- 最新可得交易日：`{latest_trade_date}`
- 指数对象：沪深300，指数代码 `000300`

## 文件说明

- `hs300_constituents.csv`：当前沪深300成分股名单。
- `trade_calendar.csv`：A股交易日历。
- `hs300_quotes_{latest_trade_date}.csv`：沪深300成分股最新交易日行情，包含开盘价、收盘价、成交量、成交额、涨跌幅、前复权/后复权开收盘价。
- `hs300_stock_pool_{latest_trade_date}.csv`：该交易日可买/可卖股票池。

## 数据源

- 成分股名单：新浪财经指数成分股页面。
- 行情与复权价格：东方财富历史 K 线接口。
- 交易日历：新浪财经交易日历。

## 股票池口径

当前股票池只做基础可交易过滤：

- 有当日行情则 `is_tradeable=True`。
- 涨停股票标记为不可买：`is_buyable=False`。
- 跌停股票标记为不可卖：`is_sellable=False`。

后续正式回测还应继续补充：

- ST/退市风险过滤。
- 停牌过滤。
- 上市天数过滤，例如上市不足 60 天剔除。
- 历史成分股变更，避免幸存者偏差。
- 真实涨跌停价格，而不是仅用涨跌幅近似判断。
"""
    (output_dir / "README.md").write_text(readme, encoding="utf-8-sig")


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch HS300 constituents, quotes, adjusted prices and stock pool.")
    parser.add_argument("--date", default=date.today().strftime("%Y-%m-%d"), help="Target date, default today.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--max-workers", type=int, default=16, help="Concurrent workers for stock quote requests.")
    args = parser.parse_args()

    args.output_dir.mkdir(parents=True, exist_ok=True)
    calendar = fetch_trade_calendar()
    latest_trade_date = get_latest_trade_date(calendar, args.date)
    constituents = fetch_hs300_constituents()

    quotes = fetch_quotes_parallel(constituents, latest_trade_date, args.max_workers)
    stock_pool = build_stock_pool(quotes)

    calendar.to_csv(args.output_dir / "trade_calendar.csv", index=False, encoding="utf-8-sig")
    constituents.to_csv(args.output_dir / "hs300_constituents.csv", index=False, encoding="utf-8-sig")
    quotes.to_csv(args.output_dir / f"hs300_quotes_{latest_trade_date}.csv", index=False, encoding="utf-8-sig")
    stock_pool.to_csv(args.output_dir / f"hs300_stock_pool_{latest_trade_date}.csv", index=False, encoding="utf-8-sig")
    write_readme(args.output_dir, args.date, latest_trade_date)

    print(json.dumps(
        {
            "target_date": args.date,
            "latest_trade_date": latest_trade_date,
            "constituents": int(len(constituents)),
            "quotes": int(len(quotes)),
            "tradeable": int(quotes["is_tradeable"].sum()),
            "buyable": int(stock_pool["is_buyable"].sum()),
            "output_dir": str(args.output_dir),
        },
        ensure_ascii=False,
        indent=2,
    ))


if __name__ == "__main__":
    main()
