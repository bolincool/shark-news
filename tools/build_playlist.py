# Shark News 每日新聞清單產生器
# 用法：設定環境變數 YT_API_KEY 後執行   python tools/build_playlist.py
# 做的事：
#   1. 用 YouTube Data API 抓 12 台近 HOURS 小時上傳的影片
#   2. 排除 Shorts、直播／直播存檔、15 分鐘以上的節目、不能嵌入或台灣看不到的影片
#   3. 用標題關鍵字分類（analyze_titles.py 的規則）
#   4. 同一事件多台都有報導時只留一支，報導台數越多越重要
#   5. 依重要度排序，寫成 site/videos.js 給首頁使用
# API 額度：每次約 50～150 點（每天免費 10,000 點），一天跑好幾次也沒問題。

import json, math, os, re, sys, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from analyze_titles import CHANNELS, NOISE, LIVE, category, grams, resolve  # noqa: E402
from check_videos import reason  # noqa: E402

API_KEY = os.environ.get("YT_API_KEY", "")
HOURS = 36            # 抓多久以內的影片
MIN_SEC = 60          # 60 秒以下視為 Shorts
MAX_SEC = 6 * 60      # 超過 6 分鐘多半是談話節目片段，不是單則新聞
KEEP = 400           # 清單最多保留幾則（首頁會依使用者喜好再挑）；2026-12-14 從 800 減半，網頁載入快一倍
MAX_MAJOR = 4         # 最多標幾則「重大」
OUT = os.path.join(HERE, "..", "site", "videos.js")
LOG = os.path.join(HERE, "output", "build_log.txt")
CACHE = os.path.join(HERE, "output", "videos_cache.json")  # 最近一次抓到的影片，調整排序時可用 --cached 重跑、不花額度
TW = timezone(timedelta(hours=8))
SAME_SOURCE = {"東森財經新聞": "東森新聞"}  # 東森財經會轉貼東森新聞，計算報導台數時算同一台
MAJOR_WORDS = re.compile(r"強震|大地震|海嘯|颱風|停班停課|空難|墜機|戒嚴|開戰|宣戰|爆炸|大停電")
SHORTS = re.compile(r"#shorts?\b", re.I)
# 關鍵字分類（16 類）對應到大眾分類（12 類），AI 沒跑時的備案
OLD2NEW = {"國際": "國際", "財經": "財經", "半導體": "科技", "AI科技": "科技", "兩岸": "兩岸", "軍事": "政治",
           "政治": "政治", "社會事件": "社會", "生活": "生活", "天氣": "氣象災害", "災害": "氣象災害",
           "健康": "健康", "交通": "生活", "體育": "體育", "娛樂": "娛樂", "其他": "生活"}
TAG_WORDS = {"爭議衝突": re.compile(r"嗆|轟|罵|槓|互批|開戰|抗議|衝突|口水|翻臉|怒批|痛批"),
             "意外事件": re.compile(r"車禍|撞|火警|火災|墜|溺|翻覆|身亡|死亡|釀\d*[死傷]|爆炸|輾"),
             "溫馨正向": re.compile(r"暖心|感人|溫馨|助人|善心|捐|奪金|奪冠|好消息|暖男|暖舉")}


def api(path, **params):
    params["key"] = API_KEY
    url = "https://www.googleapis.com/youtube/v3/%s?%s" % (path, urllib.parse.urlencode(params))
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def parse_time(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def parse_dur(s):
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", s or "")
    if not m:
        return 0
    d, h, mi, se = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + se


def recent_ids(cid, since):
    """頻道上傳清單裡 since 之後的影片 ID（新到舊）"""
    ids, token = [], ""
    while True:
        d = api("playlistItems", part="contentDetails", maxResults=50, playlistId="UU" + cid[2:], pageToken=token)
        old = False
        for it in d.get("items", []):
            cd = it["contentDetails"]
            t = cd.get("videoPublishedAt")
            if t and parse_time(t) < since:
                old = True
                continue
            ids.append(cd["videoId"])
        token = d.get("nextPageToken", "")
        if not token or old or len(ids) > 1500:
            return ids


def details(ids):
    out = []
    for i in range(0, len(ids), 50):
        # part=player 加上 maxWidth 會回傳影片的寬高比例（embedWidth／embedHeight），用來找出直式影片；不多花額度
        d = api("videos", part="snippet,contentDetails,status,statistics,liveStreamingDetails,player",
                id=",".join(ids[i:i + 50]), maxResults=50, maxWidth=640)
        out += d.get("items", [])
    return out


def is_vertical(it):
    # 高比寬大（含正方形以上偏直的）就算直式；舊快取沒有這個欄位時當作橫式
    p = it.get("player", {})
    try:
        return int(p["embedHeight"]) > int(p["embedWidth"]) * 0.9
    except (KeyError, ValueError, TypeError):
        return False


def clean_title(t):
    t = NOISE.sub(" ", t)
    t = re.sub(r"[｜|]\s*\S{0,6}(新聞|新聞網|NEWS|News)\s*$|公視\S{0,4}新聞", " ", t)
    t = re.sub(r"【\s*】|\[\s*\]|（\s*）|\(\s*\)", " ", t)
    t = re.sub(r"\s+", " ", t)
    t = re.sub(r"^[\s｜|/／\-－]+|[\s｜|/／\-－]+$", "", t)
    t = t.replace("`", "'").replace("\\", "/").replace("$", "＄").replace("|", "｜")
    return t[:80] or "未命名"


def main():
    if not API_KEY:
        sys.exit("找不到 YT_API_KEY，請先設定 YouTube API 金鑰。")
    now = datetime.now(timezone.utc)
    since = now - timedelta(hours=HOURS)
    log, vids = [], []
    for name, ref in CHANNELS:
        try:
            cid = resolve(ref)
            ids = recent_ids(cid, since)
            items = details(ids)
        except Exception as ex:
            log.append("失敗 %s：%s" % (name, ex))
            continue
        kept, why = [], {}
        for it in items:
            sn, cd = it["snippet"], it["contentDetails"]
            title, sec = sn["title"], parse_dur(cd.get("duration"))
            r = reason(it)
            if r:
                pass
            elif "liveStreamingDetails" in it or sn.get("liveBroadcastContent") != "none" or LIVE.search(title):
                r = "直播"
            elif sec < MIN_SEC or SHORTS.search(title + " " + sn.get("description", "")[:300]):
                r = "Shorts"
            elif is_vertical(it):
                r = "直式影片"
            elif sec > MAX_SEC:
                r = "節目（超過 6 分鐘）"
            elif parse_time(sn["publishedAt"]) < since:
                r = "太舊"
            if r:
                why[r] = why.get(r, 0) + 1
                continue
            age = max((now - parse_time(sn["publishedAt"])).total_seconds() / 3600, 1)
            views = int(it.get("statistics", {}).get("viewCount", 0))
            kept.append(dict(id=it["id"], ch=name, title=title, clean=clean_title(title), sec=sec, age=age,
                             speed=views / age ** 0.8, cat=category(title)))
        # 各台觀看速度換成 0～1 的排名，避免大台永遠排前面
        kept.sort(key=lambda v: v["speed"])
        for i, v in enumerate(kept):
            v["pop"] = (i + 1) / len(kept)
        vids += kept
        log.append("%s：抓到 %d 支，可用 %d 支（排除：%s）" % (name, len(items), len(kept),
                   "、".join("%s %d" % kv for kv in why.items()) or "無"))

    return finish(vids, log, now)


def finish(vids, log, now):
    if len(vids) < 30:
        log.append("可用影片太少（%d 支），保留原本的 videos.js 不覆蓋" % len(vids))
        write_log(log, now)
        sys.exit(1)

    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(vids, f, ensure_ascii=False)
    groups = group_events(vids)
    # 先用關鍵字給大眾分類與標記當備案，再用 AI 看標題重新判斷（沒有金鑰就維持關鍵字結果）
    from ai_classify import classify
    leaders = [g[0] for g in groups]
    for v in leaders:
        v["cat"] = OLD2NEW.get(v["cat"], "生活")
        v["imp"] = 3
        v["tags"] = [t for t, rx in TAG_WORDS.items() if rx.search(v["title"])]
    classify(leaders, log)

    news = []
    morning = 4 <= now.astimezone(TW).hour < 10
    for grp in groups:
        best = grp[0]  # 組內最熱門的那支
        cover = len({SAME_SOURCE.get(w["ch"], w["ch"]) for w in grp})
        fresh = max(0.0, 1 - best["age"] / HOURS)
        score = 1.2 * math.log2(cover) + 1.5 * best["pop"] + 0.6 * fresh + 0.35 * (best["imp"] - 3)
        if "爭議衝突" in best["tags"] or best["cat"] == "娛樂":
            score -= 0.3  # 產品定位：少一點口水（使用者仍可在設定裡選）
        newest = min(w["age"] for w in grp)  # 同一事件最新那支的時間，有新進展就不算舊
        if newest > 24:
            score -= 0.8  # 超過 24 小時的往後排
        if morning and best["cat"] in ("國際", "財經") and newest <= 12:
            score += 0.4  # 早上那次：多放隔夜的國際、財經
        news.append(dict(best, cover=cover, score=score, major=False, same=[w["id"] for w in grp[1:9]]))
    news.sort(key=lambda n: -n["score"])

    majors = [n for n in news if (n["cover"] >= 8 or (n["cover"] >= 3 and MAJOR_WORDS.search(n["title"]))
                                  or (n["imp"] == 5 and n["cover"] >= 4))]
    for n in majors[:MAX_MAJOR]:
        n["major"] = True
    news = news[:KEEP]

    write_js(news, now)
    log.append("合併同事件後 %d 則，寫入 %d 則（重大 %d 則）" % (len(groups), len(news), sum(n["major"] for n in news)))
    cats = {}
    for n in news:
        cats[n["cat"]] = cats.get(n["cat"], 0) + 1
    log.append("分類：" + "、".join("%s %d" % kv for kv in sorted(cats.items(), key=lambda kv: -kv[1])))
    log.append("前 10 則：")
    log += ["  %s%s｜%s｜%d台報導｜%s" % ("【重大】" if n["major"] else "", n["cat"], n["ch"], n["cover"], n["clean"]) for n in news[:10]]
    write_log(log, now)


def write_js(news, now):
    stamp = now.astimezone(TW).strftime("%Y-%m-%d %H:%M")
    lines = ["// 由 tools/build_playlist.py 自動產生，請不要手動編輯（下次執行會被覆蓋）",
             "// 每支影片一行：影片網址 | 分類 | 長度(分:秒) | 標題 | 新聞台 | 重大 | 同一事件的其他影片ID | 重要度1～5 | 標記；順序＝重要度",
             'const VIDEOS_UPDATED = "%s";' % stamp,
             "const VIDEOS = `"]
    for n in news:
        lines.append("https://youtu.be/%s | %s | %d:%02d | %s | %s | %s | %s | %d | %s" % (
            n["id"], n["cat"], n["sec"] // 60, n["sec"] % 60, n["clean"], n["ch"], "重大" if n["major"] else "",
            ",".join(n["same"]), n["imp"], ",".join(n["tags"])))
    lines.append("`;")
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, OUT)  # 一次換掉，避免手機剛好讀到寫一半的檔案


def write_log(log, now):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    text = "執行時間：%s（台灣時間）\n" % now.astimezone(TW).strftime("%Y-%m-%d %H:%M") + "\n".join(log)
    with open(LOG, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    print(text)


STOP = set("影片 新聞 快訊 獨家 直播 最新 今天 今日 曝光 網友 網曝 現場 民眾 全程 字幕 精選 每日 必看 頭條 一起 這樣 什麼 怎麼 為何 為什 不是 可能 竟然 原來".split())


def tokens(title):
    """標題切成「詞塊」：中文取相鄰兩字、英文與數字取整個字"""
    t = re.sub(r"[【】\[\]（）()「」『』《》〈〉]", " ", title)
    out = {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9.+-]*|\d+(?:\.\d+)?", t) if len(w) >= 2}
    for run in re.findall(r"[一-鿿]+", t):
        out |= {run[i:i + 2] for i in range(len(run) - 1)}
    return out - STOP


def group_events(vids):
    """同一事件分組。用「少見的詞」加權：兩則標題共有的少見詞越多，越可能是同一件事。
    相似度＝共有詞的權重 ÷ 較短標題的總權重；>= SAME_EVENT 視為同一則新聞。"""
    toks = [tokens(v["clean"]) for v in vids]
    df = {}
    for ts in toks:
        for w in ts:
            df[w] = df.get(w, 0) + 1
    n = len(vids)
    idf = {w: math.log(n / c) for w, c in df.items()}
    for v, ts in zip(vids, toks):
        v["tk"] = ts
        v["tw"] = sum(idf[w] for w in ts) or 1
    order = sorted(range(n), key=lambda i: -vids[i]["pop"])
    groups = []
    for i in order:
        v = vids[i]
        best, best_s = None, 0
        for grp in groups:
            for w in grp:
                common = v["tk"] & w["tk"]
                if len(common) < 2:
                    continue
                s = sum(idf[x] for x in common) / min(v["tw"], w["tw"])
                if s > best_s:
                    best, best_s = grp, s
        if best is not None and best_s >= SAME_EVENT:
            best.append(v)
        else:
            groups.append([v])
    return groups


SAME_EVENT = 0.3  # 2026-12-09 用 1,300 支影片調過：0.3 能合併「特斯拉與SpaceX合併破局」4 台不同寫法，誤併很少

if __name__ == "__main__":
    if "--cached" in sys.argv:
        with open(CACHE, encoding="utf-8") as f:
            cached = json.load(f)
        finish(cached, ["（使用快取資料）"], datetime.now(timezone.utc))
    else:
        main()
