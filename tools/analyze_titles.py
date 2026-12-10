# Shark News 標題分析 v2：各台上傳量、資料來源分布、標題粗略分類
# 用法：python analyze_titles.py            （不需要金鑰，每台只能看到最新 15 支）
#       設定環境變數 YT_API_KEY 後再執行    （可統計近 7 天完整數量）
import csv, os, re, sys, json, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from collections import Counter

# 名稱, 頻道ID(UC開頭) 或頻道網址；空白的請自己填。填完請看輸出的「頻道名稱」確認是官方新聞頻道
CHANNELS = [
    ("TVBS", "UC5nwNW4KdC0SzrhF9BXEYOQ"),
    ("東森新聞", "UCR3asjvr_WAaxwJYEDV_Bfw"),      # @newsebc
    ("三立新聞", "UCIU8ha-NHmLjtUwU7dFiXUA"),
    ("民視新聞", "UC2VmWn8dAqkzlQqvy02E1PA"),      # @FTV_News
    ("中天新聞", "UCpu3bemTQwAU8PqM4kJdoEQ"),
    ("公視新聞", "UCexpzYDEnfmAvPSfG4xbcjA"),
    ("華視新聞", "UCDCJyLpbfgeVE9iZiEam-Kg"),      # https://www.youtube.com/c/CtsTw
    ("台視新聞", "UC8ROUUjHzEQm-ndb69CX8Ww"),      # @TTV_NEWS
    ("鏡新聞", "UC4LjkybVKXCDlneVXlKAbmw"),
    ("非凡新聞", "UCYIVkruUoN04UjV9pkBTswg"),      # @ustv（USTV 非凡電視）
    ("年代新聞", "UCHBv5vSp3pETSLq8oWTsmqA"),      # 年代新聞CH50
    ("東森財經新聞", "UCuzqko_GKcj9922M1gUo__w"),  # @57ETFN
]
API_KEY = os.environ.get("YT_API_KEY", "")
DAYS = 7
# v2.1：改成「計分」：每類數標題命中幾個關鍵字，最多者勝；同分時依下列順序（越前面越優先）
# 英文關鍵字只比對完整單字（AI 不會命中 TAIWAN）
RULES = [
    ("災害", "地震 颱風 豪雨 土石流 淹水 海嘯 暴雨 停班停課 強震 大火 火警 火災 氣爆"),
    ("半導體", "台積電 半導體 晶圓 封裝 輝達 NVIDIA 美光 聯發科 ASML 晶片 IC載板 先進製程 ASIC 黃仁勳 三星 穩懋 銅箔 CoWoS 記憶體"),
    ("財經", "台股 美股 陸股 股市 央行 利率 匯率 房價 通膨 ETF 外資 營收 財報 黃金 比特幣 關稅 經濟 投資 升息 降息 "
             "聯準會 Fed 投顧 分析師 理財 權值股 漲停 跌停 成交量 量能 除息 股價 供應鏈 台廠 出口 管制 商機 "
             "勞保 勞退 普發 現金 薪資 物價 油價 電價 房市 租金 景氣 GDP 美元 加權指數 大盤 個股 金融 金管會 國安基金 銀行 獲利 退休 職場 加薪 移工 房仲 買房"),
    ("AI科技", "AI 人工智慧 ChatGPT OpenAI Anthropic 機器人 蘋果 iPhone 特斯拉 SpaceX 馬斯克 科技 資安 手機 低軌衛星 衛星 太空 NASA 無人機 無人載具 電動車"),
    ("國際", "美國 日本 俄羅斯 烏克蘭 以色列 川普 歐洲 南韓 北韓 習近平 普丁 加薩 英國 法國 德國 印度 伊朗 聯合國 "
             "納坦雅胡 澳洲 南非 新加坡 東京 華府 白宮 紐約 歐盟 宏都拉斯 移民 CNN 外交部 菲律賓 越南 泰國 馬來西亞 中東 首爾 釜山 香港 港府 黎智英 美軍 巴基斯坦 墨西哥 加拿大 巴西 土耳其 敘利亞 委內瑞拉 柬埔寨 緬甸 印尼 南美 非洲 G7 北約"),
    ("軍事", "國防 軍演 共機 共艦 飛彈 軍售 國軍 戰機 潛艦 航展 運-20 驅逐艦 萬噸大驅 解放軍 教召 武器 飛行表演"),
    ("兩岸", "中國 大陸 中共 陸委會 北京 對岸 兩岸 台海"),
    ("政治", "立委 立法院 總統 賴清德 國民黨 民進黨 民眾黨 藍白 綠營 藍營 白營 藍委 綠委 韓國瑜 卓榮泰 卓揆 朝野 罷免 選舉 大選 2028 "
             "市長 縣長 議員 行政院 蔣萬安 盧秀燕 柯文哲 黃國昌 沈伯洋 徐巧芯 羅智強 黨團 質詢 閣揆 驗票 選票 中選會 當選 "
             "不副署 副署 翁曉玲 預算 助選 選情 民調 王鴻薇 張嘉郡 張麗善 劉建國 競總 市府 縣府 立院 新科 補選 葉元之 黃捷 入黨 鍾佳濱 陳菁徽 國安"),
    ("交通", "高鐵 台鐵 捷運 航班 機場 國道 塞車 計程車 公車"),
    ("體育", "棒球 籃球 中職 MLB 大谷 奧運 世界盃 羽球 網球 足球 12強 經典賽 NBA 亞運 國手"),
    ("娛樂", "藝人 演唱會 歌手 影后 影帝 金曲 金馬 明星 戲劇 綜藝 偶像 婚變 緋聞 新專 專輯 小S 張震嶽 網紅 吃播 開唱 男團 女團 韓星 演員 電影 影集 新劇 劇組 金球獎 奧斯卡 鏡週刊 小三 經紀人 合體 粉絲"),
    ("社會事件", "車禍 酒駕 撞 死亡 逮捕 詐騙 遭騙 詐團 仙人跳 勒索 警方 員警 遭警 命案 傷 墜 性侵 性騷 毒 搶劫 搶案 偷 毆 刺 失蹤 暴力 "
                 "逮 盜刷 竊 洩密 求刑 判刑 起訴 縱火 醉漢 大打出手 遇劫 致死 遺體 闖 落網 搜索 地檢 法院 出庭 侵權 毒品 陪酒 遭詐 凌虐 詐欺 虐死 羈押 聲押 判賠 查獲 送辦 槍擊 砸車 惡煞 冒領 斂財 貪污 監守自盜 洗錢 報案 遇害 嫌犯 送醫 不治 拖行 翻車 恐嚇 交保"),
    # v2.2：從「生活」拆出「天氣」「健康」，讓首頁分類選項更多
    ("天氣", "天氣 氣象 低溫 高溫 冷氣團 寒流 降雨 下雨 季風 濕涼 冬天 鋒面 陣雨 雷雨 大雨 濕冷 寒冷 酷熱 炎熱 體感 冷颼颼 晴朗 好天氣 東北季風 大陸冷氣團 氣象署 溫差 降溫 回暖 霸王級 寒害"),
    ("健康", "健康 醫師 醫院 疫苗 麻疹 失智 透析 健保 醫學 流感 癌 中風 心臟 糖尿病 腸病毒 新冠 確診 用藥 藥物 營養 睡眠 運動習慣 長照"),
    ("生活", "長者 美食 披薩 餐廳 市集 耶誕 聖誕 跨年 煙火 101 租屋 觀光 遊客 環保 垃圾 廢棄物 文資 教師 學生 補習 寵物 貓 狗 "
             "漲價 調漲 起跳價 運價 書店 燈會 生態 獨居 家戶 高齡 媽祖 遶境 廟 宮 活動中心 家電"),
]
_KW = [(cat, [re.compile(r"(?<![A-Za-z])%s(?![A-Za-z])" % re.escape(w), re.I) if re.fullmatch(r"[A-Za-z][\w-]*", w)
              else w for w in words.split()]) for cat, words in RULES]
# 清掉頻道名稱、@帳號、節目名，避免干擾分類（例如「非凡財經新聞」「TVBS新聞」）
NOISE = re.compile(r"@\S+|#\S+|SETN\.com|三立新聞網|TVBS新聞|民視(快)?新聞|華視新聞|公視(午間)?新聞(網)?|鏡新聞|中天新聞|非凡(財經|短財經)?新聞|"
                   r"東森(財經)?新聞|年代新聞|台視新聞|最新快訊|完整公開|\d{8}")
WANT = {"國際", "財經", "半導體", "AI科技"}
SKIP = {"政治", "社會事件"}
LIVE = re.compile(r"直播|LIVE|24\s*小時|重播|連播", re.I)

def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    return urllib.request.urlopen(req, timeout=20).read()

def resolve(ref):
    if re.fullmatch(r"UC[\w-]{22}", ref):
        return ref
    html = fetch(ref).decode("utf-8", "ignore")
    m = (re.search(r"channel_id=(UC[\w-]{22})", html) or re.search(r'"channelId":"(UC[\w-]{22})"', html)
         or re.search(r"/channel/(UC[\w-]{22})", html))
    if not m:
        raise ValueError("找不到頻道 ID")
    return m.group(1)

def from_rss(cid):
    ns = {"a": "http://www.w3.org/2005/Atom"}
    root = ET.fromstring(fetch("https://www.youtube.com/feeds/videos.xml?channel_id=" + cid))
    name = root.findtext("a:title", "", ns)
    rows = []
    for e in root.findall("a:entry", ns):
        link = e.find("a:link", ns).get("href")
        t = datetime.fromisoformat(e.findtext("a:published", "", ns).replace("Z", "+00:00"))
        rows.append((e.findtext("a:title", "", ns), t, link))
    return name, rows

def from_api(cid):
    since = datetime.now(timezone.utc) - timedelta(days=DAYS)
    pl, token, rows = "UU" + cid[2:], "", []
    while len(rows) < 5000:
        url = ("https://www.googleapis.com/youtube/v3/playlistItems?part=snippet,contentDetails&maxResults=50"
               "&playlistId=%s&key=%s&pageToken=%s" % (pl, API_KEY, token))
        d = json.loads(fetch(url))
        old = False
        for it in d.get("items", []):
            t = datetime.fromisoformat(it["contentDetails"].get("videoPublishedAt", it["snippet"]["publishedAt"]).replace("Z", "+00:00"))
            if t < since:
                old = True
                continue
            rows.append((it["snippet"]["title"], t, "https://youtu.be/" + it["contentDetails"]["videoId"]))
        token = d.get("nextPageToken", "")
        if not token or old:
            break
    return cid, rows

def category(title):
    t = NOISE.sub(" ", title)
    best, score = "其他", 0
    for cat, words in _KW:
        n = sum(1 for w in words if (w.search(t) if hasattr(w, "search") else w in t))
        if n > score:
            best, score = cat, n
    return best

def grams(title):
    s = re.sub(r"[【】\[\]｜|（）()！!？?：:，,。、「」『』\s]|TVBS|新聞|快訊|獨家|直播", "", title)
    return {s[i:i + 2] for i in range(len(s) - 1)}

def overlap(items):
    """items: [(channel,title)]；回傳 同一事件(跨台、字詞相似)的影片數"""
    groups = []
    for ch, t in items:
        g = grams(t)
        for grp in groups:
            if any(len(g & h) / max(1, len(g | h)) >= 0.3 for _, h in grp):
                grp.append((ch, g))
                break
        else:
            groups.append([(ch, g)])
    multi = [x for x in groups if len({c for c, _ in x}) >= 2]
    return sum(len(x) for x in multi), len(multi)

def pct(a, b):
    return "%.0f%%" % (a * 100 / b) if b else "-"

def table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return out

def main():
    allrows, chinfo = [], []
    for name, ref in CHANNELS:
        if not ref:
            print("略過 %s：尚未填入頻道網址" % name)
            continue
        try:
            cid = resolve(ref)
            title, rows = from_api(cid) if API_KEY else from_rss(cid)
        except Exception as ex:
            print("失敗 %s：%s" % (name, ex))
            continue
        rows.sort(key=lambda r: r[1], reverse=True)
        if API_KEY:
            days = DAYS
        elif len(rows) >= 2:
            days = max((rows[0][1] - rows[-1][1]).total_seconds() / 86400, 1 / 24)
        else:
            days = 0
        recs = [(name, t, d, l, category(t), bool(LIVE.search(t))) for t, d, l in rows]
        allrows += recs
        chinfo.append((name, title, recs, days))
    if not allrows:
        print("沒有取得任何資料")
        return
    with open("news_titles.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["新聞台", "標題", "發布時間(UTC)", "網址", "標題分類", "疑似直播"])
        for r in allrows:
            w.writerow([r[0], r[1], r[2].strftime("%Y-%m-%d %H:%M"), r[3], r[4], "是" if r[5] else ""])

    S = []
    for name, title, recs, days in chinfo:
        news = [r for r in recs if not r[5]]
        c = Counter(r[4] for r in news)
        want = sum(c[k] for k in WANT)
        skip = sum(c[k] for k in SKIP)
        S.append(dict(name=name, title=title, total=len(recs), live=len(recs) - len(news), news=len(news),
                      days=days, rate=len(news) / days if days else 0,
                      want=want, skip=skip, wrate=want / days if days else 0, cat=c))
    tot_rate = sum(x["rate"] for x in S)
    tot_wrate = sum(x["wrate"] for x in S)
    mode = "YouTube API，近 %d 天" % DAYS if API_KEY else "RSS，每台最多最新 15 支"
    out = ["# 資料來源分布（%s）" % mode, ""]

    out += ["## 1. 各台上傳量（先核對頻道名稱是否正確）", ""]
    out += table(["新聞台", "頻道名稱", "取得支數", "涵蓋天數", "直播／重播", "單則新聞／天"],
                 [(x["name"], x["title"], x["total"], "%.1f" % x["days"], x["live"], "%.1f" % x["rate"]) for x in S])

    out += ["", "## 2. 資料來源分布（占比以每天單則新聞量計算）", ""]
    rows = []
    for x in sorted(S, key=lambda x: x["wrate"], reverse=True):
        share = x["wrate"] / tot_wrate if tot_wrate else 0
        rows.append((x["name"], "%.1f" % x["rate"], pct(x["rate"], tot_rate), "%.1f" % x["wrate"],
                     pct(x["wrate"], tot_wrate), pct(x["want"], x["news"]), pct(x["skip"], x["news"]), "█" * round(share * 30)))
    out += table(["新聞台", "單則／天", "占全部", "想看／天", "占想看內容", "該台想看%", "該台不想看%", ""], rows)
    top = sorted(S, key=lambda x: x["wrate"], reverse=True)[:3]
    out += ["", "想看內容最多的前 3 台：%s，合計占 %s" % ("、".join(x["name"] for x in top), pct(sum(x["wrate"] for x in top), tot_wrate)),
            "單一來源最高占比：%s（%s）" % (top[0]["name"], pct(top[0]["wrate"], tot_wrate)) if top else ""]
    out += ["", "想看＝" + "、".join(sorted(WANT)) + "；不想看＝" + "、".join(sorted(SKIP)) + "（皆為標題關鍵字比對，有誤判）"]

    cats = ["國際", "財經", "半導體", "AI科技", "兩岸", "軍事", "政治", "社會事件", "生活", "天氣", "健康", "體育", "娛樂", "其他"]
    out += ["", "## 3. 各台類別組成（占該台單則新聞）", ""]
    out += table(["新聞台"] + cats, [[x["name"]] + [pct(x["cat"][k], x["news"]) for k in cats] for x in S])

    with open("source_by_category.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        allcats = [c for c, _ in RULES] + ["其他"]
        w.writerow(["新聞台", "涵蓋天數", "單則新聞數", "單則／天", "想看／天"] + allcats)
        for x in S:
            w.writerow([x["name"], "%.2f" % x["days"], x["news"], "%.2f" % x["rate"], "%.2f" % x["wrate"]] + [x["cat"][k] for k in allcats])

    news = [r for r in allrows if not r[5]]
    c = Counter(r[4] for r in news)
    want = sum(c[k] for k in WANT)
    skip = sum(c[k] for k in SKIP)
    ov, ng = overlap([(r[0], r[1]) for r in news])
    out += ["", "## 4. 整體", "",
            "全部 %d 支，疑似直播／重播 %d 支，單則新聞 %d 支" % (len(allrows), len(allrows) - len(news), len(news)),
            "想看：%d 支（%s）；不想看：%d 支（%s）" % (want, pct(want, len(news)), skip, pct(skip, len(news))),
            "標題相似、疑似跨台報導同一事件：%d 支，約 %d 組（粗略估計）" % (ov, ng)]
    short = [x["name"] for x in S if x["days"] < 1]
    if short:
        out += ["", "注意：%s 涵蓋不到 1 天，只代表某幾小時，占比會偏差。建議設定 YT_API_KEY 看近 7 天。" % "、".join(short)]
    print("\n".join(out))
    open("report.txt", "w", encoding="utf-8").write("\n".join(out))
    print("\n已輸出 report.txt、news_titles.csv、source_by_category.csv")

if __name__ == "__main__":
    main()
