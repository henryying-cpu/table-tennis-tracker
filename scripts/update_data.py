#!/usr/bin/env python3
"""Daily updater for the table-tennis tracker GitHub Pages site.

What it does (run by .github/workflows/daily-update.yml every day):
  1. Loads data.json (current published data) and config.json.
  2. Checks WTT's public official-results feed
     (wtt-web-frontdoor.../websitearchivedresults/<eventId>/officialresult/officialresult.json)
     for configured event ids plus a scan range, skipping events already
     cached as finished long ago.
  3. Keeps matches involving CHN / HKG players, plus finals, from the
     last 48 hours; merges them with still-relevant existing entries
     (scheduled fixtures and recent results already in data.json).
  4. Writes data.json back with a fresh "last checked" timestamp.
     If every source fetch fails, the old matches are kept and the
     status is marked "failed" so the page shows 未能更新 instead of
     presenting stale scores as live.

No third-party packages: uses curl --compressed when available because
the WTT feed is served brotli-compressed, with a urllib fallback.
"""

import concurrent.futures
import json
import subprocess
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_PATH = ROOT / "data.json"
CONFIG_PATH = ROOT / "config.json"
FEED = ("https://wtt-web-frontdoor-cthahjeqhbh6aqe3.a01.azurefd.net/"
        "websitearchivedresults/{event_id}/officialresult/officialresult.json")
EVENT_PAGE = "https://www.worldtabletennis.com/eventInfo?eventId={event_id}"
H48 = timedelta(hours=48)

# English (WTT) -> Chinese display names for well-known players.
NAMES = {
    "MA Long": "馬龍", "FAN Zhendong": "樊振東", "SUN Yingsha": "孫穎莎",
    "WANG Manyu": "王曼昱", "WANG Chuqin": "王楚欽", "LIN Shidong": "林詩棟",
    "LIANG Jingkun": "梁靖崑", "LIN Gaoyuan": "林高遠", "WANG Yidi": "王藝迪",
    "CHEN Xingtong": "陳幸同", "CHEN Yi": "陳熠", "KUAI Man": "蒯曼",
    "SHI Xunyao": "石洵瑤", "WEN Ruibo": "溫瑞博", "XIANG Peng": "向鵬",
    "CHEN Yuanyu": "陳垣宇", "HUANG Youzheng": "黃友政", "QIAN Tianyi": "錢天一",
    "HE Zhuojia": "何卓佳", "WONG Chun Ting": "黃鎮廷", "DOO Hoi Kem": "杜凱琹",
    "LAM Siu Hang": "林兆恒", "NG Wing Lam": "吳詠琳", "ZHU Chengzhu": "朱成竹",
    "LEE Ho Ching": "李皓晴", "HARIMOTO Tomokazu": "張本智和",
    "HARIMOTO Miwa": "張本美和", "HAYATA Hina": "早田希娜",
    "HASHIMOTO Honoka": "橋本帆乃香", "MATSUSHIMA Sora": "松島輝空",
    "TOGAMI Shunsuke": "戶上隼輔", "ITO Mima": "伊藤美誠",
    "HIRANO Miu": "平野美宇", "MOREGARD Truls": "莫雷加",
    "LEBRUN Felix": "費利克斯·勒布倫", "LEBRUN Alexis": "阿歷斯·勒布倫",
    "CALDERANO Hugo": "雨果·卡爾德拉諾", "QIU Dang": "邱黨",
    "JANG Woojin": "張禹珍", "SHIN Yubin": "申裕斌", "AN Jaehyun": "安宰賢",
    "CHO Daeseong": "趙大成", "JOO Cheonhui": "朱芊曦", "ZHU Yuling": "朱雨玲",
    "LIN Yun-Ju": "林昀儒", "CHENG I-Ching": "鄭怡靜",
}
DISCIPLINES = {
    "Men Singles": "男單", "Women Singles": "女單", "Men Doubles": "男雙",
    "Women Doubles": "女雙", "Mixed Doubles": "混雙",
    "Men Team": "男團", "Women Team": "女團", "Mixed Team": "混團",
}
ROUNDS = {
    "FNL": "決賽", "SFNL": "四強", "QFNL": "八強", "R16": "十六強",
    "R32": "三十二強", "R64": "六十四強", "R128": "一百二十八強",
}


def fetch_json(url):
    """Fetch JSON, preferring curl (handles brotli), else urllib."""
    try:
        out = subprocess.run(
            ["curl", "-s", "--compressed", "--fail", "--max-time", "25", url],
            capture_output=True, timeout=35)
        if out.returncode == 0 and out.stdout:
            return json.loads(out.stdout.decode("utf-8"))
    except Exception:
        pass
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=25) as resp:
        raw = resp.read()
    try:
        import brotli  # optional, only if present
        raw = brotli.decompress(raw)
    except Exception:
        pass
    return json.loads(raw.decode("utf-8"))


def parse_dt(value):
    if not value:
        return None
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%m/%d/%Y %H:%M:%S"):
        try:
            return datetime.strptime(value.strip(), fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def side_name(competitor):
    players = competitor.get("players") or []
    names = [NAMES.get(p.get("playerName", ""), p.get("playerName", ""))
             for p in players if p.get("playerName")]
    if names:
        return "／".join(names)
    raw = competitor.get("competitiorName", "")
    return NAMES.get(raw, raw)


def round_name(description, document_code):
    desc = (description or "").lower()
    if "final" in desc and "semi" not in desc and "quarter" not in desc:
        return "決賽"
    if "semi" in desc:
        return "四強"
    if "quarter" in desc:
        return "八強"
    for code, label in ROUNDS.items():
        if code in (document_code or ""):
            return label
    if "round of 16" in desc:
        return "十六強"
    if "round of 32" in desc:
        return "三十二強"
    return "正賽"


def convert(event_id, item):
    card = item.get("match_card") or {}
    comps = card.get("competitiors") or []
    if len(comps) < 2:
        return None
    a, b = comps[0], comps[1]
    assoc_a, assoc_b = a.get("competitiorOrg"), b.get("competitiorOrg")
    rnd = round_name(card.get("subEventDescription"), item.get("documentCode"))
    if assoc_a not in ("CHN", "HKG") and assoc_b not in ("CHN", "HKG") and rnd != "決賽":
        return None
    start = parse_dt((card.get("matchDateTime") or {}).get("startDateUTC")) \
        or parse_dt(item.get("startDateLocal"))
    overall = (card.get("resultOverallScores") or card.get("overallScores") or "")
    score_a = score_b = None
    if "-" in overall:
        try:
            score_a, score_b = (int(x) for x in overall.split("-", 1))
        except ValueError:
            pass
    games = [g for g in (card.get("resultsGameScores") or card.get("gameScores") or "").split(",")
             if g and g != "0-0"]
    winner = None
    if score_a is not None and score_b is not None and score_a != score_b:
        winner = 0 if score_a > score_b else 1
    venue = card.get("venueName") or ""
    return {
        "id": f"wtt-{event_id}-{item.get('documentCode')}",
        "eventName": f"WTT 賽事（{venue}）" if venue else "WTT 賽事",
        "discipline": DISCIPLINES.get(item.get("subEventType"), item.get("subEventType") or ""),
        "round": rnd,
        "sideA": side_name(a), "assocA": assoc_a,
        "sideB": side_name(b), "assocB": assoc_b,
        "status": "finished",
        "scoreA": score_a, "scoreB": score_b,
        "gameScores": games,
        "advancement": None, "nextOpponent": None, "note": None,
        "startAt": start.isoformat().replace("+00:00", "Z") if start else None,
        "startLabel": None,
        "sourceName": "WTT 官方賽果",
        "sourceUrl": EVENT_PAGE.format(event_id=event_id),
        "streamUrl": "https://www.worldtabletennis.com/livevideo",
        "winnerSide": winner,
        "_start": start,
    }


def check_event(event_id):
    """Return (event_id, matches, max_start, ok)."""
    try:
        payload = fetch_json(FEED.format(event_id=event_id))
    except Exception:
        return event_id, [], None, False
    if not isinstance(payload, list):
        return event_id, [], None, False
    matches, starts = [], []
    for item in payload:
        start = parse_dt((item.get("match_card") or {}).get("matchDateTime", {}).get("startDateUTC")) \
            or parse_dt(item.get("startDateLocal"))
        if start:
            starts.append(start)
        converted = convert(event_id, item)
        if converted:
            matches.append(converted)
    return event_id, matches, (max(starts) if starts else None), True


def main():
    now = datetime.now(timezone.utc)
    data = json.loads(DATA_PATH.read_text(encoding="utf-8")) if DATA_PATH.exists() else {}
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8")) if CONFIG_PATH.exists() else {}
    meta = data.get("meta") or {}
    cache = meta.get("eventCache") or {}

    ids = set(config.get("wttEventIds") or [])
    scan_from = int(config.get("wttScanFrom", 3350))
    scan_to = int(config.get("wttScanTo", 3500))
    for event_id in range(scan_from, scan_to + 1):
        cached = cache.get(str(event_id)) or {}
        max_date = parse_dt(cached.get("maxDate"))
        # Skip events already known to have ended more than 48h ago.
        if max_date and now - max_date > H48 and event_id not in ids:
            continue
        ids.add(event_id)

    fresh, successes = [], 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        for event_id, matches, max_start, ok in pool.map(check_event, sorted(ids)):
            if ok:
                successes += 1
                if max_start:
                    cache[str(event_id)] = {"maxDate": max_start.isoformat()}
                fresh.extend(matches)

    recent_fresh = [m for m in fresh
                    if m["_start"] is None or now - m["_start"] <= H48]
    for m in recent_fresh:
        m.pop("_start", None)

    # Keep existing entries that are still relevant: scheduled fixtures
    # (not yet played) and finished matches inside the 48h window.
    kept = []
    for m in data.get("matches") or []:
        start = parse_dt(m.get("startAt"))
        if m.get("status") == "scheduled":
            if start is None or start >= now - H48:
                kept.append(m)
        elif m.get("status") == "live":
            kept.append(m)
        elif start is None or now - start <= H48:
            kept.append(m)

    merged = {m["id"]: m for m in kept}
    for m in recent_fresh:  # official results win over seed entries
        merged[m["id"]] = m
    matches = sorted(merged.values(),
                     key=lambda m: (m.get("startAt") or "9999", m["id"]))

    if successes == 0:
        meta["status"] = "failed"
        meta["lastAttemptAt"] = now.isoformat().replace("+00:00", "Z")
        print("All WTT fetches failed; keeping previous data, marked failed.",
              file=sys.stderr)
    else:
        meta["status"] = "ok"
        meta["updatedAt"] = now.isoformat().replace("+00:00", "Z")
        meta.pop("lastAttemptAt", None)
    meta["eventCache"] = cache
    meta["source"] = "GitHub Actions daily check of WTT official results feed"

    out = {
        "meta": meta,
        "players": config.get("trackedPlayers") or data.get("players") or [],
        "matches": matches,
    }
    DATA_PATH.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
    print(f"Checked {len(ids)} event ids ({successes} ok); "
          f"{len(recent_fresh)} fresh official matches; "
          f"{len(matches)} matches published.")


if __name__ == "__main__":
    main()
