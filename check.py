# -*- coding: utf-8 -*-
"""
GitHub Actions 版：电脑关着（Chrome 扩展没在跑）的时候接力检查空场，通过 ntfy 推送到手机。
- 电脑上的 Chrome 扩展每 15 分钟往 HEARTBEAT 话题发一次「我还活着」。
- 本脚本先看心跳：最近 HANDOFF_MIN 分钟内有心跳 → 电脑在线，什么也不做。
- 没有心跳 → 自己查一轮，把新空场推送到手机。已通知过的空场（包括扩展通知过的）不会重复推送。
- 心跳里带着扩展的公园/日期/时间设置，本脚本每次都会把它同步写进 config.json（不用手动改）。
- config.json 里有 dates（具体日期）就只查这些日期；没有就按旧的 weekdays × weeksAhead。
只用 Python 标准库。
"""
import datetime as dt
import http.cookiejar
import json
import os
import random
import sys
import time
import urllib.parse
import urllib.request

BASE = "https://kouen.sports.metro.tokyo.lg.jp/web/"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
JST = dt.timezone(dt.timedelta(hours=9))
HERE = os.path.dirname(os.path.abspath(__file__))
WD = "月火水木金土日"
HANDOFF_MIN = 25          # 心跳超过这么久没来，就认为电脑关了

NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "").strip()
HEARTBEAT = os.environ.get("HEARTBEAT_TOPIC", "").strip()


def log(*a):
    print(dt.datetime.now(JST).strftime("%m/%d %H:%M:%S"), *a, flush=True)


def load_json(name, default):
    try:
        with open(os.path.join(HERE, name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


# ---------- heartbeat from the PC ----------
def last_heartbeat():
    """returns (seconds_since_last, seen_keys_from_pc, cfg_from_pc)"""
    if not HEARTBEAT:
        return None, [], None
    url = f"https://ntfy.sh/{urllib.parse.quote(HEARTBEAT)}/json?poll=1&since=12h"
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            lines = r.read().decode("utf-8").splitlines()
    except Exception as e:
        log("心跳读取失败:", e)
        return None, [], None
    msgs = [json.loads(l) for l in lines if l.strip()]
    msgs = [m for m in msgs if m.get("event") == "message"]
    if not msgs:
        return None, [], None
    m = max(msgs, key=lambda x: x["time"])
    try:
        body = json.loads(m.get("message", "{}"))
        seen, pc_cfg = body.get("seen", []), body.get("cfg")
    except Exception:
        seen, pc_cfg = [], None
    return time.time() - m["time"], seen, pc_cfg


SYNC_KEYS = ("parks", "dates", "weekdays", "startFrom", "startTo", "weeksAhead")


def sync_config(pc_cfg):
    """Copy the extension's selection into config.json (the workflow commits it)."""
    if not isinstance(pc_cfg, dict) or not pc_cfg.get("parks"):
        return
    cfg = load_json("config.json", {})
    new = dict(cfg)
    for k in SYNC_KEYS:
        if k in pc_cfg:
            new[k] = pc_cfg[k]
    if new != cfg:
        with open(os.path.join(HERE, "config.json"), "w", encoding="utf-8") as f:
            json.dump(new, f, ensure_ascii=False, indent=2)
            f.write("\n")
        log("已从电脑同步设置到 config.json")


def target_dates(cfg, today):
    """dates to watch (today or later, sorted)"""
    if isinstance(cfg.get("dates"), list):
        out = set()
        for s in cfg["dates"]:
            try:
                d = dt.datetime.strptime(str(s), "%Y%m%d").date()
            except ValueError:
                continue
            if d >= today:
                out.add(d)
        return sorted(out)
    # old style: weekdays (0=日 … 6=土) × weeksAhead
    wd = {(w + 6) % 7 for w in cfg.get("weekdays", [0, 6])}   # → Python: 0=月 … 6=日
    days = [today + dt.timedelta(days=i) for i in range(int(cfg.get("weeksAhead", 4)) * 7)]
    return [d for d in days if d.weekday() in wd]


def week_starts(dates):
    """the site returns 7 days per query: as few starts as possible covering all dates"""
    out, end = [], None
    for d in dates:
        if end is None or d > end:
            out.append(d)
            end = d + dt.timedelta(days=6)
    return out


# ---------- site ----------
class Site:
    def __init__(self):
        self.op = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.ready = False

    def req(self, path, data=None, referer=None):
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        r = urllib.request.Request(BASE + path, data=body, headers={
            "User-Agent": UA, "Accept-Language": "ja,en;q=0.8", "Referer": referer or BASE})
        try:
            with self.op.open(r, timeout=30) as resp:
                text = resp.read().decode("cp932", errors="replace")
        except urllib.error.HTTPError as e:
            if e.code in (429, 503):
                raise RateLimited()
            raise
        if "429 Too Many Requests" in text:
            raise RateLimited()
        return text

    def init(self, p):
        self.req("index.jsp")
        gap()
        today = dt.datetime.now(JST).date().isoformat()
        self.req("rsvWOpeInstSrchVacantAction.do", {
            "daystarthome": today, "daystart": today, "selectPpsClPpscd": p["pps"],
            "selectAreaBcd": p["bld"], "selectBldCd": "", "selectIcd": "0", "selectPpsClsCd": "0",
            "selectPpsCd": "0", "dayofweekClearFlg": "1", "timezoneClearFlg": "1", "penaltyday": "",
            "displayNo": "pawab2000", "displayNoFrm": "pawab2000"}, BASE + "index.jsp")
        self.ready = True

    def week(self, p, day):
        for _ in range(2):
            if not self.ready:
                self.init(p)
            gap()
            t = self.req("rsvWOpeInstSrchVacantAjaxAction.do", {
                "displayNo": "prwrc2000", "useDay": day.strftime("%Y%m%d"), "bldCd": p["bld"],
                "instCd": p["id"], "transVacantMode": "0", "clearFlag": "0"},
                BASE + "rsvWOpeInstSrchVacantAction.do")
            try:
                j = json.loads(t)
                if "result" in j:
                    return j
            except ValueError:
                pass
            self.ready = False
        raise RuntimeError("取得失败")


class RateLimited(Exception):
    pass


def gap():
    time.sleep(random.uniform(2.5, 4.5))


def notify(title, body):
    if not NTFY_TOPIC:
        log("（未设置 NTFY_TOPIC，不推送）", title, body)
        return
    data = json.dumps({"topic": NTFY_TOPIC, "title": title, "message": body,
                       "tags": ["tennis", "cloud"], "click": BASE, "priority": 4}).encode()
    urllib.request.urlopen(urllib.request.Request(
        "https://ntfy.sh/", data=data, headers={"Content-Type": "application/json"}), timeout=20).read()


def main():
    force = "--force" in sys.argv
    age, pc_seen, pc_cfg = last_heartbeat()
    sync_config(pc_cfg)
    if age is not None and age < HANDOFF_MIN * 60 and not force:
        log(f"电脑在线（{int(age // 60)} 分钟前有心跳），云端不检查。")
        return
    log("电脑离线" + ("（从未收到心跳）" if age is None else f"（最后心跳 {int(age // 60)} 分钟前）") + "，云端开始检查。")

    cfg = load_json("config.json", {})
    parks = {p["id"]: p for p in load_json("parks.json", [])}
    sel = [parks[i] for i in cfg.get("parks", []) if i in parks]
    lo, hi = cfg.get("startFrom", 700), cfg.get("startTo", 2100)
    now = dt.datetime.now(JST)
    today = now.date()
    dates = target_dates(cfg, today)
    if not dates:
        log("选的日期都已经过去了，不检查。请在 Chrome 扩展里重新选日期。")
        return
    date_set = set(dates)
    starts = week_starts(dates)
    log("检查日期:", " ".join(f"{d.month}/{d.day}" for d in dates), f"（{len(starts)} 周 × {len(sel)} 个公园）")

    state = load_json("seen.json", {"seen": [], "pc_seen_at": 0})
    seen = set(state.get("seen", [])) | set(pc_seen)

    site = Site()
    found, errs = {}, 0
    try:
        for p in sel:
            site.ready = False   # switch the session to this park
            for start in starts:
                try:
                    j = site.week(p, start)
                except RateLimited:
                    raise
                except Exception as e:
                    errs += 1
                    log(p["name"], start, e)
                    continue
                for tz in j["result"]:
                    for c in tz["timeResult"]:
                        if c.get("status") != 0:
                            continue
                        try:
                            d = dt.datetime.strptime(str(c["useDay"]), "%Y%m%d").date()
                        except ValueError:
                            continue
                        if d not in date_set or not (lo <= c["startTime"] <= hi):
                            continue
                        if d == today and c["startTime"] <= now.hour * 100 + now.minute + 15:
                            continue   # already started / about to start
                        key = f'{p["id"]}_{c["useDay"]}_{c["startTime"]}'
                        st, et = c["startTime"], c["endTime"]
                        found[key] = (f"{d.month}/{d.day}({WD[d.weekday()]}) "
                                      f"{st // 100}:{st % 100:02d}-{et // 100}:{et % 100:02d} {p['name']}")
    except RateLimited:
        log("网站限流（429），本轮中止。")
        return

    new = [found[k] for k in sorted(found) if k not in seen]
    log(f"空场 {len(found)} 个，新 {len(new)} 个，失败 {errs} 次")
    for k in sorted(found):
        log("  ", found[k])
    if new:
        body = "\n".join(new[:15]) + (f"\n…另有 {len(new) - 15} 个" if len(new) > 15 else "")
        notify(f"🎾 网球场有空场 {len(new)} 个（云端）", body)
    with open(os.path.join(HERE, "seen.json"), "w", encoding="utf-8") as f:
        json.dump({"seen": sorted(found)}, f, ensure_ascii=False)


if __name__ == "__main__":
    main()
