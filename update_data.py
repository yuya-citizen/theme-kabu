"""テーマ株アプリのデータ更新スクリプト

GitHub Actions から毎営業日の夕方と、テーマ（config/themes.json）を保存したときに実行される。

作るファイル
  data/universe.json      東証プライム・スタンダードの全銘柄（コード・名前・市場・33業種）
  data/prices/<code>.json テーマに入っている銘柄とTOPIX(1306)の日足（2年分、分割・配当調整済み）
  data/fundamentals.json  テーマに入っている銘柄の割安度・成長性
  data/meta.json          更新日時

使い方
  python scripts/update_data.py            全部更新（毎晩）
  python scripts/update_data.py --missing  まだ株価ファイルがない銘柄だけ取得（テーマ保存時）
"""
from __future__ import annotations

import argparse
import io
import json
import math
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
PRICES = DATA / "prices"
THEMES = ROOT / "config" / "themes.json"
JST = timezone(timedelta(hours=9))

BENCHMARKS = {"1306": "TOPIX連動ETF(1306)"}
JPX_PAGE = "https://www.jpx.co.jp/markets/statistics-equities/misc/01.html"
JPX_FALLBACK = "https://www.jpx.co.jp/markets/statistics-equities/misc/tvdivq0000001vg2-att/data_j.xls"
MARKETS = {"プライム（内国株式）": "P", "スタンダード（内国株式）": "S"}


def log(*a):
    print(*a, flush=True)


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def clean(x, digits=4):
    """NaN/inf を None にして丸める"""
    if x is None:
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return round(f, digits)


# ---------------------------------------------------------------- 銘柄一覧
def jpx_xls_url() -> str:
    try:
        html = requests.get(JPX_PAGE, timeout=30).text
        m = re.search(r'href="([^"]+data_j\.xls)"', html)
        if m:
            href = m.group(1)
            return href if href.startswith("http") else "https://www.jpx.co.jp" + href
    except Exception as e:  # noqa: BLE001
        log("JPXページ取得失敗:", e)
    return JPX_FALLBACK


def parse_universe(df: pd.DataFrame) -> list[list[str]]:
    df = df.rename(columns=lambda c: str(c).strip())
    out = []
    for _, r in df.iterrows():
        mk = MARKETS.get(str(r.get("市場・商品区分", "")).strip())
        if not mk:
            continue
        code = str(r["コード"]).strip()
        if code.endswith(".0"):
            code = code[:-2]
        sector = str(r.get("33業種区分", "")).strip()
        out.append([code, str(r["銘柄名"]).strip(), mk, "" if sector == "-" else sector])
    out.sort(key=lambda x: x[0])
    return out


def update_universe() -> list[list[str]]:
    path = DATA / "universe.json"
    try:
        url = jpx_xls_url()
        log("銘柄一覧:", url)
        raw = requests.get(url, timeout=60).content
        uni = parse_universe(pd.read_excel(io.BytesIO(raw), dtype={"コード": str}))
        if len(uni) < 1000:
            raise RuntimeError(f"銘柄数が少なすぎる({len(uni)})")
        write_json(path, uni)
        log(f"  プライム+スタンダード {len(uni)} 銘柄")
        return uni
    except Exception as e:  # noqa: BLE001
        log("銘柄一覧の更新に失敗（前回のものを使用）:", e)
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


# ---------------------------------------------------------------- 株価
def theme_codes() -> list[str]:
    cfg = json.loads(THEMES.read_text(encoding="utf-8"))
    codes = {s["code"] for t in cfg.get("themes", []) for s in t.get("stocks", [])}
    return sorted(codes)


def frame_to_series(df: pd.DataFrame) -> dict | None:
    df = df.dropna(subset=["Close"])
    df = df[df["Close"] > 0]
    if df.empty:
        return None
    # 始値などが欠けた日は終値で埋める
    for col in ["Open", "High", "Low"]:
        df[col] = df[col].fillna(df["Close"])
    r = lambda s: [round(float(v), 2) for v in s]  # noqa: E731
    return {
        "d": [d.strftime("%Y-%m-%d") for d in df.index],
        "o": r(df["Open"]), "h": r(df["High"]), "l": r(df["Low"]), "c": r(df["Close"]),
        "v": [int(v) if not pd.isna(v) else 0 for v in df["Volume"]],
    }


def download_prices(codes: list[str]) -> dict[str, dict]:
    import yfinance as yf

    result: dict[str, dict] = {}
    for i in range(0, len(codes), 40):
        chunk = codes[i:i + 40]
        tickers = [f"{c}.T" for c in chunk]
        for attempt in range(3):
            try:
                df = yf.download(tickers, period="2y", interval="1d", auto_adjust=True,
                                 group_by="ticker", progress=False, threads=True)
                break
            except Exception as e:  # noqa: BLE001
                log("  ダウンロード再試行", attempt + 1, e)
                time.sleep(5 * (attempt + 1))
        else:
            continue
        for c, t in zip(chunk, tickers):
            try:
                sub = df[t] if isinstance(df.columns, pd.MultiIndex) else df
                s = frame_to_series(sub.copy())
                if s:
                    result[c] = s
            except KeyError:
                pass
        time.sleep(1)
    return result


# ---------------------------------------------------------------- 財務
def growth(new, old):
    try:
        new, old = float(new), float(old)
    except (TypeError, ValueError):
        return None
    if old == 0 or math.isnan(new) or math.isnan(old):
        return None
    return clean((new / abs(old) - 1) * 100, 1)


def row(stmt: pd.DataFrame, *names):
    for n in names:
        if n in stmt.index:
            return stmt.loc[n]
    return None


def fetch_fundamental(code: str) -> dict | None:
    import yfinance as yf

    t = yf.Ticker(f"{code}.T")
    info = t.info or {}
    price = info.get("currentPrice") or info.get("regularMarketPrice") or info.get("previousClose")
    div = None
    if info.get("dividendRate") and price:
        div = info["dividendRate"] / price * 100
    elif info.get("trailingAnnualDividendYield") is not None:
        div = info["trailingAnnualDividendYield"] * 100
    f = {
        "price": clean(price, 1),
        "mcap": clean(info.get("marketCap"), 0),
        "per": clean(info.get("trailingPE"), 2),
        "fper": clean(info.get("forwardPE"), 2),
        "pbr": clean(info.get("priceToBook"), 2),
        "psr": clean(info.get("priceToSalesTrailing12Months"), 2),
        "ev_ebitda": clean(info.get("enterpriseToEbitda"), 2),
        "div": clean(div, 2),
        "rev_q": clean((info.get("revenueGrowth") or 0) * 100, 1) if info.get("revenueGrowth") is not None else None,
        "eps_q": clean((info.get("earningsGrowth") or 0) * 100, 1) if info.get("earningsGrowth") is not None else None,
        "roe": clean((info.get("returnOnEquity") or 0) * 100, 1) if info.get("returnOnEquity") is not None else None,
        "opm": clean((info.get("operatingMargins") or 0) * 100, 1) if info.get("operatingMargins") is not None else None,
    }
    try:
        st = t.income_stmt  # 年次（列が新しい順）
        if st is not None and not st.empty:
            st = st.loc[:, sorted(st.columns, reverse=True)]
            rev = row(st, "Total Revenue", "Operating Revenue")
            op = row(st, "Operating Income", "EBIT")
            ni = row(st, "Net Income", "Net Income Common Stockholders")
            if rev is not None and len(rev.dropna()) >= 2:
                rv = rev.dropna()
                f["rev_y"] = growth(rv.iloc[0], rv.iloc[1])
                f["revenue"] = clean(rv.iloc[0], 0)
                if len(rv) >= 4 and rv.iloc[3] > 0 and rv.iloc[0] > 0:
                    f["rev_cagr3"] = clean(((rv.iloc[0] / rv.iloc[3]) ** (1 / 3) - 1) * 100, 1)
            if op is not None and len(op.dropna()) >= 2:
                ov = op.dropna()
                f["op_y"] = growth(ov.iloc[0], ov.iloc[1])
            if ni is not None and len(ni.dropna()) >= 2:
                nv = ni.dropna()
                f["ni_y"] = growth(nv.iloc[0], nv.iloc[1])
            f["fy"] = sorted(st.columns, reverse=True)[0].strftime("%Y-%m")
    except Exception as e:  # noqa: BLE001
        log("  決算データなし", code, e)
    if all(v is None for v in f.values()):
        return None
    return f


def update_fundamentals(codes: list[str], only: set[str] | None = None) -> None:
    path = DATA / "fundamentals.json"
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    new = {c: old[c] for c in codes if c in old}  # テーマから外れた銘柄は消す
    targets = [c for c in codes if only is None or c in only]
    for i, c in enumerate(targets):
        try:
            f = fetch_fundamental(c)
            if f:
                f["at"] = datetime.now(JST).strftime("%Y-%m-%d")
                new[c] = f
        except Exception as e:  # noqa: BLE001
            log("  財務取得失敗", c, e)
        if i % 10 == 9:
            log(f"  財務 {i + 1}/{len(targets)}")
        time.sleep(0.6)
    write_json(path, new)


# ---------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--missing", action="store_true", help="株価ファイルがない銘柄だけ取得")
    args = ap.parse_args()

    codes = theme_codes()
    all_codes = codes + [b for b in BENCHMARKS if b not in codes]

    if args.missing:
        if not (DATA / "universe.json").exists():
            update_universe()
        targets = [c for c in all_codes if not (PRICES / f"{c}.json").exists()]
        log("新しく追加された銘柄:", targets or "なし")
    else:
        update_universe()
        targets = all_codes

    if targets:
        prices = download_prices(targets)
        for c, s in prices.items():
            write_json(PRICES / f"{c}.json", s)
        failed = sorted(set(targets) - set(prices))
        log(f"株価 {len(prices)}/{len(targets)} 銘柄取得", "失敗:" if failed else "", *failed)
        update_fundamentals(codes, None if not args.missing else set(targets))
    elif not args.missing:
        update_fundamentals(codes)

    meta_path = DATA / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    meta.update({
        "updated": datetime.now(JST).strftime("%Y-%m-%d %H:%M"),
        "benchmarks": BENCHMARKS,
        "demo": False,
    })
    if not args.missing:
        meta["full_updated"] = meta["updated"]
    write_json(meta_path, meta)
    log("完了")
    return 0


if __name__ == "__main__":
    sys.exit(main())
