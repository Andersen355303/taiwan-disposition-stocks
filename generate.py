#!/usr/bin/env python3
"""Generate data.json for the Taiwan disposition-stock list page.

Sources (official, no API key):
- TWSE: https://www.twse.com.tw/announcement/punish?response=json&startDate=YYYYMMDD&endDate=YYYYMMDD
- TPEx: https://www.tpex.org.tw/www/zh-tw/bulletin/disposal?startDate=YYYY/MM/DD&endDate=YYYY/MM/DD&type=all&order=date&id=
  (the TPEx OpenAPI tpex_disposal_information lags the website endpoint and
   misses the newest announcements, so the website JSON endpoint is used)
- Attention announcements (full daily attention list + watchlist counts):
  TWSE https://www.twse.com.tw/announcement/notice?response=json&startDate=...&endDate=...
  TPEx https://www.tpex.org.tw/www/zh-tw/bulletin/attention?startDate=...&endDate=...&type=all
- Official "may reach disposition standard" warning lists (watchlist membership):
  TWSE https://www.twse.com.tw/announcement/notetrans?response=json
  TPEx https://www.tpex.org.tw/www/zh-tw/bulletin/warning
  Rules (TWSE/TPEx Directions Art. 6): disposition when (a) clause-1 attention
  on 3 consecutive trading days, or (b) clause 1-8 attention on 5 consecutive
  trading days, 6 of the last 10, or 12 of the last 30 trading days. The
  official warning list already excludes attention days during disposition
  periods, so it is authoritative for membership; counts/rules below are
  computed from attention announcements for display, and a simulation
  (adding one attention day on the target date, with window roll-off) is the
  fallback if the official list cannot be fetched.
- TWSE holiday schedule for trading-day calculation:
  https://www.twse.com.tw/holidaySchedule/holidaySchedule?response=json&date=YYYYMMDD

Standard library only. Run: python3 generate.py
Writes data.json next to this script.
"""

import html
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

TAIPEI = timezone(timedelta(hours=8))
HERE = Path(__file__).resolve().parent
HEADERS = {"User-Agent": "Mozilla/5.0 (disposition-list generator)"}


def fetch_json(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_roc_date(text):
    """Parse ROC dates like 115/12/14, 1151214, 115/12/14~115/12/18 parts."""
    text = text.strip().lstrip("*").strip()
    m = re.fullmatch(r"(\d{2,3})[/.](\d{1,2})[/.](\d{1,2})", text)
    if m:
        y, mo, d = (int(x) for x in m.groups())
        return date(y + 1911, mo, d)
    m = re.fullmatch(r"(\d{2,3})(\d{2})(\d{2})", text)
    if m:
        y, mo, d = (int(x) for x in m.groups())
        return date(y + 1911, mo, d)
    raise ValueError(f"unrecognised ROC date: {text!r}")


def parse_period(text):
    parts = re.split(r"[~～]", text.strip())
    if len(parts) != 2:
        raise ValueError(f"unrecognised disposition period: {text!r}")
    return parse_roc_date(parts[0]), parse_roc_date(parts[1])


def clean_text(text):
    if not text:
        return ""
    text = re.sub(r"<br\s*/?>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    lines = [ln.strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def classify(code, name, detail):
    if "認購權證" in detail or "認售權證" in detail or re.search(r"[購售]\d", name):
        return "權證"
    if "轉換公司債" in detail or "交換公司債" in detail:
        return "可轉債"
    if len(code) == 6:
        return "權證"
    if len(code) == 5 and not code.startswith("0"):
        return "可轉債"
    if len(code) == 4:
        return "普通股"
    return "其他"


def is_repeat(measures, detail):
    return any(k in measures for k in ("再次", "第二次", "第三次")) or (
        "最近30個營業日內曾發布處置" in detail
        or "最近三十個營業日內曾發布處置" in detail
    )


def fetch_holidays(years):
    """Return set of non-trading weekdays from the TWSE holiday schedule."""
    holidays = set()
    for year in years:
        url = (
            "https://www.twse.com.tw/holidaySchedule/holidaySchedule"
            f"?response=json&date={year}0101"
        )
        try:
            data = fetch_json(url)
        except Exception as exc:  # holiday data is best-effort
            print(f"warning: holiday fetch failed for {year}: {exc}", file=sys.stderr)
            continue
        for row in data.get("data", []):
            if len(row) < 3:
                continue
            day = date.fromisoformat(row[0])
            name, desc = row[1], row[2]
            if "開始交易" in name or "最後交易" in name:
                continue
            if "放假" in desc or "無交易" in name or "無交易" in desc:
                holidays.add(day)
    return holidays


def is_trading_day(day, holidays):
    return day.weekday() < 5 and day not in holidays


def next_trading_day(day, holidays):
    d = day + timedelta(days=1)
    while not is_trading_day(d, holidays):
        d += timedelta(days=1)
    return d


def prev_trading_day(day, holidays):
    d = day - timedelta(days=1)
    while not is_trading_day(d, holidays):
        d -= timedelta(days=1)
    return d


def fetch_twse(start, end):
    qs = urllib.parse.urlencode(
        {
            "response": "json",
            "startDate": start.strftime("%Y%m%d"),
            "endDate": end.strftime("%Y%m%d"),
        }
    )
    data = fetch_json(f"https://www.twse.com.tw/announcement/punish?{qs}")
    rows = []
    for row in data.get("data", []):
        # 編號,公布日期,證券代號,證券名稱,累計,處置條件,處置起迄時間,處置措施,處置內容,備註
        if len(row) < 9 or not str(row[2]).strip():
            continue
        begin, finish = parse_period(str(row[6]))
        detail = clean_text(str(row[8]))
        rows.append(
            {
                "market": "上市",
                "code": str(row[2]).strip(),
                "name": str(row[3]).strip(),
                "announcement_date": parse_roc_date(str(row[1])),
                "start": begin,
                "end": finish,
                "reason": str(row[5]).strip(),
                "measures": str(row[7]).strip(),
                "detail": detail,
            }
        )
    return rows


def fetch_tpex(start, end):
    qs = urllib.parse.urlencode(
        {
            "startDate": start.strftime("%Y/%m/%d"),
            "endDate": end.strftime("%Y/%m/%d"),
            "type": "all",
            "order": "date",
            "id": "",
        }
    )
    data = fetch_json(f"https://www.tpex.org.tw/www/zh-tw/bulletin/disposal?{qs}")
    rows = []
    for table in data.get("tables", []):
        for row in table.get("data", []):
            # 編號,公布日期,證券代號,證券名稱,累計,處置起訖時間,處置原因,處置措施,處置內容,收盤價,本益比
            if len(row) < 9 or not str(row[2]).strip():
                continue
            begin, finish = parse_period(str(row[5]))
            detail = clean_text(str(row[8]))
            name = re.sub(r"\(.*\)$", "", str(row[3]).strip())
            rows.append(
                {
                    "market": "上櫃",
                    "code": str(row[2]).strip(),
                    "name": name,
                    "announcement_date": parse_roc_date(str(row[1])),
                    "start": begin,
                    "end": finish,
                    "reason": str(row[6]).strip(),
                    "measures": str(row[7]).strip(),
                    "detail": detail,
                }
            )
    return rows


def public_row(row, target):
    return {
        "market": row["market"],
        "code": row["code"],
        "name": row["name"],
        "type": classify(row["code"], row["name"], row["detail"]),
        "announcement_date": row["announcement_date"].isoformat(),
        "start": row["start"].isoformat(),
        "end": row["end"].isoformat(),
        "repeat": is_repeat(row["measures"], row["detail"]),
        "starts_on_target": row["start"] == target,
        "last_day": row["end"] == target,
        "reason": row["reason"],
        "measures": row["measures"],
        "detail": row["detail"],
    }



CLAUSE_NUMBERS = {
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7,
    "八": 8, "九": 9, "十": 10, "十一": 11, "十二": 12, "十三": 13, "十四": 14,
}


def parse_clauses(text):
    return {
        CLAUSE_NUMBERS[m]
        for m in re.findall(r"第([一二三四五六七八九十]+)款", text or "")
        if m in CLAUSE_NUMBERS
    }


def trading_days_upto(end, holidays, count):
    days = []
    d = end
    while len(days) < count:
        if is_trading_day(d, holidays):
            days.append(d)
        d -= timedelta(days=1)
    return list(reversed(days))


def fetch_attention(start, end):
    """Attention announcements keyed by (market, code).

    Each entry: name, clause1/clause18 date sets, latest_date/latest_reason,
    and daily {date: {"clauses": set, "reasons": [str]}} for the full
    attention list of a single announcement day.
    """
    result = {}

    def add(market, code, name, day, reason):
        clauses = parse_clauses(reason)
        entry = result.setdefault(
            (market, code),
            {"name": name, "clause1": set(), "clause18": set(),
             "latest_date": None, "latest_reason": "", "daily": {}},
        )
        entry["name"] = name or entry["name"]
        if 1 in clauses:
            entry["clause1"].add(day)
        if clauses & set(range(1, 9)):
            entry["clause18"].add(day)
        daily = entry["daily"].setdefault(day, {"clauses": set(), "reasons": []})
        daily["clauses"] |= clauses
        cleaned = clean_text(reason)
        if cleaned and cleaned not in daily["reasons"]:
            daily["reasons"].append(cleaned)
        if entry["latest_date"] is None or day >= entry["latest_date"]:
            entry["latest_date"] = day
            entry["latest_reason"] = cleaned

    # Fetch in 14-day chunks: the TPEx attention endpoint gets very slow
    # (and can time out) on long ranges, while short ranges return quickly.
    chunk_start = start
    while chunk_start <= end:
        chunk_end = min(chunk_start + timedelta(days=13), end)
        qs = urllib.parse.urlencode(
            {"response": "json", "startDate": chunk_start.strftime("%Y%m%d"),
             "endDate": chunk_end.strftime("%Y%m%d")}
        )
        data = fetch_json(f"https://www.twse.com.tw/announcement/notice?{qs}")
        for row in data.get("data", []):
            # 編號,證券代號,證券名稱,累計次數,注意交易資訊,日期,收盤價,本益比
            if len(row) < 6 or not str(row[1]).strip():
                continue
            add("上市", str(row[1]).strip(), str(row[2]).strip(),
                parse_roc_date(str(row[5])), str(row[4]))

        qs = urllib.parse.urlencode(
            {"startDate": chunk_start.strftime("%Y/%m/%d"),
             "endDate": chunk_end.strftime("%Y/%m/%d"),
             "type": "all", "order": "date", "id": ""}
        )
        data = fetch_json(f"https://www.tpex.org.tw/www/zh-tw/bulletin/attention?{qs}")
        for table in data.get("tables", []):
            for row in table.get("data", []):
                # 編號,證券代號,證券名稱,累計,注意交易資訊,公告日期,收盤價,本益比,link
                if len(row) < 6 or not str(row[1]).strip():
                    continue
                name = re.sub(r"\(.*\)$", "", str(row[2]).strip())
                add("上櫃", str(row[1]).strip(), name,
                    parse_roc_date(str(row[5])), str(row[4]))
        chunk_start = chunk_end + timedelta(days=1)
    return result


def fetch_official_warning():
    """Official may-reach-disposition lists. Returns (rows, dates_by_market)."""
    rows = []
    dates = {}
    data = fetch_json("https://www.twse.com.tw/announcement/notetrans?response=json")
    m = re.search(r"(\d{2,3})年(\d{1,2})月(\d{1,2})日", data.get("title", ""))
    if m:
        dates["上市"] = date(int(m.group(1)) + 1911, int(m.group(2)), int(m.group(3)))
    for row in data.get("data", []):
        if len(row) >= 4 and str(row[1]).strip():
            rows.append({"market": "上市", "code": str(row[1]).strip(),
                         "name": str(row[2]).strip(), "situation": str(row[3]).strip()})
    data = fetch_json("https://www.tpex.org.tw/www/zh-tw/bulletin/warning")
    for table in data.get("tables", []):
        raw_date = str(table.get("date") or "")
        if re.fullmatch(r"\d{8}", raw_date):
            dates["上櫃"] = date(int(raw_date[:4]), int(raw_date[4:6]), int(raw_date[6:]))
        for row in table.get("data", []):
            if len(row) >= 4 and str(row[1]).strip():
                rows.append({"market": "上櫃", "code": str(row[1]).strip(),
                             "name": str(row[2]).strip(), "situation": str(row[3]).strip()})
    return rows, dates


def watchlist_type(code, name):
    if name.endswith("-DR"):
        return "存託憑證"
    if len(code) == 4:
        return "普通股"
    if len(code) == 6:
        return "權證"
    if len(code) == 5:
        return "可轉債"
    return "其他"


def attention_counts(entry, trading_days):
    """Counts as of the last trading day in trading_days (latest announcement)."""
    def consecutive(date_set):
        n = 0
        for day in reversed(trading_days):
            if day in date_set:
                n += 1
            else:
                break
        return n

    return {
        "consecutive_clause1": consecutive(entry["clause1"]),
        "consecutive_attention": consecutive(entry["clause18"]),
        "last5": sum(1 for d in trading_days[-5:] if d in entry["clause18"]),
        "last10": sum(1 for d in trading_days[-10:] if d in entry["clause18"]),
        "last30": sum(1 for d in trading_days[-30:] if d in entry["clause18"]),
    }


def simulated_rules(entry, trading_days):
    """Rules that one more attention day on the next trading day would trigger.

    trading_days ends at the latest announcement date; the simulated day is
    the next trading day, so 10/30-day windows roll off their oldest day.
    Exact thresholds only, so securities that already triggered are excluded.
    """
    rules = []
    if len(trading_days) >= 2 and all(d in entry["clause1"] for d in trading_days[-2:]):
        if len(trading_days) < 3 or trading_days[-3] not in entry["clause1"]:
            rules.append("再列注意1次（第一款）：連續3個營業日達處置標準")
    if len(trading_days) >= 4 and all(d in entry["clause18"] for d in trading_days[-4:]):
        if len(trading_days) < 5 or trading_days[-5] not in entry["clause18"]:
            rules.append("再列注意1次：連續5個營業日達處置標準")
    if sum(1 for d in trading_days[-9:] if d in entry["clause18"]) == 5:
        rules.append("再列注意1次：最近10個營業日內6次達處置標準")
    if sum(1 for d in trading_days[-29:] if d in entry["clause18"]) == 11:
        rules.append("再列注意1次：最近30個營業日內12次達處置標準")
    return rules


def build_watchlist(latest_announcement, holidays, active_keys, disposition_rows):
    trading_days = trading_days_upto(latest_announcement, holidays, 35)
    attention = {}
    for attempt in (1, 2):
        try:
            attention = fetch_attention(latest_announcement - timedelta(days=75),
                                        latest_announcement)
            break
        except Exception as exc:
            print(f"warning: attention fetch failed (attempt {attempt}): {exc}",
                  file=sys.stderr)

    official = []
    try:
        rows, warning_dates = fetch_official_warning()
        # Only trust a market's list when it is dated the latest announcement
        # day; a stale list would describe a different next trading day.
        official = [r for r in rows
                    if warning_dates.get(r["market"]) == latest_announcement]
        if rows and not official:
            print(f"warning: official warning dates {warning_dates} != "
                  f"{latest_announcement}, using simulation", file=sys.stderr)
    except Exception as exc:
        print(f"warning: official warning fetch failed: {exc}", file=sys.stderr)

    candidates = {}
    if official:
        for row in official:
            candidates[(row["market"], row["code"])] = {
                "name": row["name"], "situation": row["situation"], "official": True,
            }
    else:
        # Fallback simulation. Attention days during/before a recent
        # disposition do not count toward a new disposition, which the
        # official list handles; approximate by excluding any security with
        # a disposition period overlapping the last 30 trading days.
        window_start = trading_days[-30] if len(trading_days) >= 30 else trading_days[0]
        recently_disposed = {
            (r["market"], r["code"]) for r in disposition_rows
            if r["end"] >= window_start
        }
        for key, entry in attention.items():
            if key in recently_disposed:
                continue
            if simulated_rules(entry, trading_days):
                candidates[key] = {"name": entry["name"], "situation": "",
                                   "official": False}

    watchlist = []
    for (market, code), cand in candidates.items():
        if (market, code) in active_keys:
            continue
        entry = attention.get((market, code),
                              {"clause1": set(), "clause18": set(),
                               "latest_date": None, "latest_reason": "",
                               "daily": {}})
        rules = simulated_rules(entry, trading_days)
        if not rules and cand["situation"]:
            rules = [f"再列注意1次即達處置標準（官方：{cand['situation']}）"]
        watchlist.append({
            "market": market,
            "code": code,
            "name": cand["name"],
            "type": watchlist_type(code, cand["name"]),
            "official_situation": cand["situation"],
            "official": cand["official"],
            "rules": rules,
            "counts": attention_counts(entry, trading_days),
            "latest_attention_date": (entry["latest_date"].isoformat()
                                      if entry["latest_date"] else None),
            "latest_attention_reason": entry["latest_reason"],
        })
    watchlist.sort(key=lambda r: (r["market"], r["code"]))
    return watchlist, attention, trading_days


CLAUSE_LABELS = {v: f"第{k}款" for k, v in CLAUSE_NUMBERS.items()}


def attention_type(code, name, reason):
    if name.endswith("-DR"):
        return "存託憑證"
    return classify(code, name, reason)


def build_attention_list(latest_announcement, attention, trading_days,
                         watchlist, active_keys):
    """Full attention list announced on the latest announcement date.

    Deduped by market+code (clauses/reasons combined). Sorted by proximity
    to a disposition trigger (highest of consecutive-clause1/3,
    consecutive-attention/5, last10/6, last30/12), then last-30 count,
    then market and code, so the riskiest names come first.
    """
    watch_keys = {(r["market"], r["code"]) for r in watchlist}
    rows = []
    for (market, code), entry in attention.items():
        daily = entry.get("daily", {}).get(latest_announcement)
        if not daily:
            continue
        counts = attention_counts(entry, trading_days)
        clauses = sorted(daily["clauses"])
        reason = "\n".join(daily["reasons"])
        proximity = max(
            counts["consecutive_clause1"] / 3,
            counts["consecutive_attention"] / 5,
            counts["last10"] / 6,
            counts["last30"] / 12,
        )
        rows.append({
            "market": market,
            "code": code,
            "name": entry["name"],
            "type": attention_type(code, entry["name"], reason),
            "announcement_date": latest_announcement.isoformat(),
            "clauses": clauses,
            "clause_labels": [CLAUSE_LABELS.get(c, f"第{c}款") for c in clauses],
            "reason": reason,
            "counts": counts,
            "in_watchlist": (market, code) in watch_keys,
            "under_disposition": (market, code) in active_keys,
            "_proximity": proximity,
        })
    rows.sort(key=lambda r: (-r["_proximity"], -r["counts"]["last30"],
                             r["market"], r["code"]))
    for row in rows:
        del row["_proximity"]
    return rows


def main():
    now = datetime.now(TAIPEI)
    today = now.date()
    holidays = fetch_holidays({today.year - 1, today.year, today.year + 1})

    start = today - timedelta(days=45)
    end = today + timedelta(days=45)
    rows = fetch_twse(start, end) + fetch_tpex(start, end)
    if not rows:
        raise SystemExit("no disposition announcements returned by TWSE/TPEx")

    latest_announcement = max(r["announcement_date"] for r in rows)

    # A trading day may have no new disposition announcements at all; the
    # day's attention/warning announcements still advance the list to the
    # next session. Once the evening announcements are out (19:00 Taipei,
    # after TWSE ~17:40 and TPEx ~18:10), treat today as announced; before
    # that, the latest announced day is the previous trading day.
    if is_trading_day(today, holidays) and (now.hour, now.minute) >= (19, 0):
        expected_announcement = today
    else:
        expected_announcement = prev_trading_day(today, holidays)
    latest_announcement = max(latest_announcement, expected_announcement)

    # Target = next trading day after the latest announcement. On a trading
    # day before that day's announcements are published this is today itself,
    # which is the correct list until the evening announcements arrive.
    target = next_trading_day(latest_announcement, holidays)
    if target < today:
        # No new announcements for a while; advance to the upcoming session.
        if is_trading_day(today, holidays) and now.hour < 15:
            target = today
        else:
            target = next_trading_day(today, holidays)

    previous = prev_trading_day(target, holidays)

    active_by_key = {}
    for row in rows:
        if row["start"] <= target <= row["end"]:
            key = (row["market"], row["code"])
            current = active_by_key.get(key)
            # Overlapping repeat dispositions: keep the newest announcement.
            if current is None or (row["announcement_date"], row["end"]) >= (
                current["announcement_date"],
                current["end"],
            ):
                active_by_key[key] = row

    exited_by_key = {}
    for row in rows:
        key = (row["market"], row["code"])
        if row["end"] == previous and key not in active_by_key:
            current = exited_by_key.get(key)
            if current is None or row["announcement_date"] >= current["announcement_date"]:
                exited_by_key[key] = row

    active = sorted(
        (public_row(r, target) for r in active_by_key.values()),
        key=lambda r: (r["end"], r["market"], r["code"]),
    )
    exited = sorted(
        (public_row(r, target) for r in exited_by_key.values()),
        key=lambda r: (r["market"], r["code"]),
    )

    watchlist, attention_raw, trading_days = build_watchlist(
        latest_announcement, holidays, set(active_by_key), rows
    )
    attention = build_attention_list(
        latest_announcement, attention_raw, trading_days,
        watchlist, set(active_by_key),
    )

    payload = {
        "target_date": target.isoformat(),
        "announcement_date": latest_announcement.isoformat(),
        "generated_at": now.isoformat(timespec="seconds"),
        "sources": [
            {"name": "臺灣證券交易所", "url": "https://www.twse.com.tw/zh/announcement/punish.html"},
            {"name": "證券櫃檯買賣中心", "url": "https://www.tpex.org.tw/zh-tw/bulletin/disposal.html"},
        ],
        "counts": {
            "ordinary": sum(1 for r in active if r["type"] == "普通股"),
            "total": len(active),
            "last_day": sum(1 for r in active if r["last_day"]),
            "exited": len(exited),
            "watchlist": len(watchlist),
            "attention": len(attention),
        },
        "active": active,
        "watchlist": watchlist,
        "exited": exited,
        "attention": attention,
    }

    out = HERE / "data.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"target={target} announcement={latest_announcement} "
        f"ordinary={payload['counts']['ordinary']} total={len(active)} "
        f"watchlist={len(watchlist)} exited={len(exited)} "
        f"attention={len(attention)}"
    )


if __name__ == "__main__":
    main()
