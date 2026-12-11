#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""确定性数据抓取层：不依赖任何 LLM 或网关搜索能力。
最时效敏感的两项（现货价、市场定价锚）由正则直接解析，失败即报错，不猜。"""
import datetime as dt
import re
from html.parser import HTMLParser
from urllib.request import Request, urlopen

UA = {"User-Agent": "Mozilla/5.0 (compatible; MemoryCycleThermometer/1.0)"}
SRC_SPOT = "https://capitalandcompute.net/memory-prices/"

def _get(url, timeout=45):
    req = Request(url, headers=UA)
    with urlopen(req, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="replace")


class QuoteTables(HTMLParser):
    """Collect only table cells; article prose and rounded chart tables are ignored."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self.table, self.row, self.cell = [], None, None, None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            if self.table is not None:
                raise ValueError("Nested quote table; review source layout")
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag in ("th", "td") and self.row is not None:
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("th", "td") and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            if self.row:
                self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None:
            self.tables.append(self.table)
            self.table = None


def parse_ddr4(html):
    parser = QuoteTables()
    parser.feed(html)
    parser.close()
    heading = ["week", "ddr4 1gx8 spot", "vs. first reading"]
    tables = [t for t in parser.tables if t and [c.lower() for c in t[0]] == heading]
    if len(tables) != 1:
        raise ValueError(f"Expected exactly one precise DDR4 table: {SRC_SPOT}")
    quotes = {}
    for row in tables[0][1:]:
        if len(row) != 3 or not re.fullmatch(r"[$][0-9]{1,4}[.][0-9]{2,3}", row[1]):
            raise ValueError(f"Unrecognized DDR4 table row: {row!r}")
        date = dt.datetime.strptime(row[0], "%b %d, %Y").date()
        price = float(row[1][1:])
        if price <= 0 or (date in quotes and quotes[date] != price):
            raise ValueError(f"Invalid or conflicting DDR4 quote: {date}")
        quotes[date] = price
    return sorted(quotes.items())


def week_start(date):
    return date - dt.timedelta(days=date.weekday())


def weekly_spot(quotes, as_of):
    # Use the first published observation in each completed ISO week. A later
    # daily quote in the same week does not add a second weekly observation.
    by_week = {}
    for date, price in quotes:
        if date < week_start(as_of):
            by_week.setdefault(week_start(date), (date.isoformat(), price))
    series = list(by_week.values())
    if len(series) < 2:
        raise ValueError(f"Expected two distinct weeks of DDR4 quotes: {SRC_SPOT}")
    wd = 0
    for i in range(len(series) - 1, 0, -1):
        if series[i][1] < series[i-1][1]:
            wd += 1
        else:
            break
    latest, prev = series[-1], series[-2]
    return {"latest_date": latest[0], "latest": latest[1],
            "prev_date": prev[0], "prev": prev[1],
            "weeks_down": wd, "at_record": latest[1] >= max(p for _, p in series),
            "series_len": len(series), "source": SRC_SPOT,
            "series": [{"d": d, "p": p} for d, p in series]}


def fetch_spot(as_of=None):
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()
    return weekly_spot(parse_ddr4(_get(SRC_SPOT)), as_of or today)


def fetch_equity():
    """Roundhill Memory ETF (DRAM) 现价与高点。同页披露，避免再引一个源。"""
    txt = re.sub(r"<[^>]+>", " ", _get(SRC_SPOT))
    m = re.search(r"\$\s*(\d+\.\d{2})\s*,?\s*down\s+\d+%\s+from\s+(?:its\s+)?\$\s*(\d+\.\d{2})\s+high", txt)
    if not m:
        m = re.search(r"ETF\s*\(DRAM\)[^$]{0,80}\$\s*(\d+\.\d{2})[^$]{0,120}\$\s*(\d+\.\d{2})", txt)
    if not m:
        return None
    return {"price": float(m.group(1)), "high_52w": float(m.group(2)), "source": SRC_SPOT}


if __name__ == "__main__":
    s = fetch_spot()
    print("现货:", s)
    print("市场定价锚:", fetch_equity())
