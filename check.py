# -*- coding: utf-8 -*-
"""
GitHub Actions 版：电脑关着（Chrome 扩展没在跑）的时候接力检查空场，通过 ntfy 推送到手机。
- 电脑上的 Chrome 扩展每 15 分钟往 HEARTBEAT 话题发一次「我还活着」。
- 本脚本先看心跳：最近 HANDOFF_MIN 分钟内有心跳 → 电脑在线，什么也不做。
- 没有心跳 → 自己查一轮，把新空场推送到手机。已通知过的空场（包括扩展通知过的）不会重复推送。
只用 Python 标准库。
"""
import datetime as dt
import http.cookiejar
import json
import os
import random
import subprocess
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
    """returns (seconds_since_last, seen_keys_from_pc, settings_from_pc)"""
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
    except Exception:
        body = {}
    return time.time() - m["time"], body.get("seen", []), body.get("cfg")


SYNC_KEYS = ("parks", "weekdays", "startFrom", "startTo", "weeksAhead")


def sync_config(pc_cfg):
    """Copy the Chrome extension's court/time selection into config.json. Returns True if changed."""
    if not isinstance(pc_cfg, dict) or not pc_cfg.get("parks"):
        return False
    cfg = load_json("config.json", {})
    new = dict(cfg)
    for k in SYNC_KEYS:
        if k in pc_cfg:
            new[k] = pc_cfg[k]
    if all(new.get(k) == cfg.get(k) for k in SYNC_KEYS):
        return False
    with open(os.path.join(HERE, "config.json"), "w", encoding="utf-8") as f:
        json.dump(new, f, ensure_ascii=False, indent=2)
    log("已同步 Chrome 扩展的设置到 config.json:", {k: new[k] for k in SYNC_KEYS})
    return True


def git_save(msg):
    """Commit & push state files (works inside GitHub Actions; harmless elsewhere)."""
    if not os.environ.get("GITHUB_ACTIONS"):
        return
    files = [f for f in ("config.json", "seen.json", "status.json") if os.path.exists(os.path.join(HERE, f))]
    run = lambda *a: subprocess.run(["git", *a], cwd=HERE, capture_output=True, text=True)
    run("config", "user.name", "tennis-bot")
    run("config", "user.email", "tennis-bot@users.noreply.github.com")
    run("add", *files)
    if run("diff", "--cached", "--quiet").returncode == 0:
        return
    run("commit", "-q", "-m", msg)
    r = run("push", "-q")
    log("已保存到仓库" if r.returncode == 0 else "保存失败: " + r.stderr.strip()[:200])


def write_status(**kw):
    kw["at"] = dt.datetime.now(JST).strftime("%Y-%m-%d %H:%M")
    with open(os.path.join(HERE, "status.json"), "w", encoding="utf-8") as f:
        json.dump(kw, f, ensure_ascii=False, indent=2)


# ---------- site ----------
class Site:
    def __init__(self):
        self.op = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.ready = False
        self.cookie = False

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
        if not text.strip() or "429 Too Many Requests" in text:   # empty body = soft block
            raise RateLimited()
        return text

    def init(self, p):
        if not self.cookie:        # top page once (session cookie)
            self.req("index.jsp")
            self.cookie = True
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
    synced = sync_config(pc_cfg)
    if age is not None and age < HANDOFF_MIN * 60 and not force:
        log(f"电脑在线（{int(age // 60)} 分钟前有心跳），云端不检查。")
        if synced:
            git_save("sync settings from Chrome")
        return
    log("电脑离线" + ("（从未收到心跳）" if age is None else f"（最后心跳 {int(age // 60)} 分钟前）") + "，云端开始检查。")

    cfg = load_json("config.json", {})
    parks = {p["id"]: p for p in load_json("parks.json", [])}
    sel = [parks[i] for i in cfg.get("parks", []) if i in parks]
    # config uses the same numbering as the Chrome extension: 0=日 1=月 … 6=土
    weekdays = {(w + 6) % 7 for w in cfg.get("weekdays", [0, 6])}   # → Python: 0=月 … 6=日
    lo, hi = cfg.get("startFrom", 700), cfg.get("startTo", 2100)
    weeks = int(cfg.get("weeksAhead", 4))

    state = load_json("seen.json", {"seen": [], "pc_seen_at": 0})
    seen = set(state.get("seen", [])) | set(pc_seen)

    site = Site()
    now = dt.datetime.now(JST)
    today, now_hm = now.date(), now.hour * 100 + now.minute
    found, errs = {}, 0
    try:
        for p in sel:
            site.ready = False     # switch the session to this park first (needed for later weeks)
            for w in range(weeks):
                start = today + dt.timedelta(days=7 * w)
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
                        if d < today or d.weekday() not in weekdays or not (lo <= c["startTime"] <= hi):
                            continue
                        if d == today and c["startTime"] <= now_hm + 15:   # already started / about to start
                            continue
                        key = f'{p["id"]}_{c["useDay"]}_{c["startTime"]}'
                        st, et = c["startTime"], c["endTime"]
                        found[key] = (f"{d.month}/{d.day}({WD[d.weekday()]}) "
                                      f"{st // 100}:{st % 100:02d}-{et // 100}:{et % 100:02d} {p['name']}")
    except RateLimited:
        log("网站限流（429），本轮中止。")
        write_status(result="ratelimited", found=len(found), errors=errs + 1,
                     message="网站暂时限流（429），下一轮再试")
        git_save("cloud check: rate limited")
        return

    new = [found[k] for k in sorted(found) if k not in seen]
    log(f"空场 {len(found)} 个，新 {len(new)} 个，失败 {errs} 次")
    for k in sorted(found):
        log("  ", found[k])
    if new:
        body = "\n".join(new[:15]) + (f"\n…另有 {len(new) - 15} 个" if len(new) > 15 else "")
        notify(f"🎾 网球场有空场 {len(new)} 个（云端）", body)
    total = len(sel) * weeks
    with open(os.path.join(HERE, "seen.json"), "w", encoding="utf-8") as f:
        json.dump({"seen": sorted(found)}, f, ensure_ascii=False)
    if total and errs >= total:
        write_status(result="blocked", found=0, errors=errs, requests=total,
                     message="所有查询都失败：网站可能拒绝了 GitHub（海外）服务器")
    else:
        write_status(result="ok", found=len(found), new=len(new), errors=errs, requests=total,
                     message=f"正常：查了 {total} 次，空场 {len(found)} 个")
    git_save("cloud check")


if __name__ == "__main__":
    main()
