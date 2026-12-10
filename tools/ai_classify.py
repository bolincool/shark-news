# 用 Claude（Haiku，最便宜的型號）看新聞標題分類；沒有金鑰或出錯時，保留原本的關鍵字分類
# 需要環境變數 ANTHROPIC_API_KEY，和套件：pip install anthropic
# 分過的影片記在 tools/output/ai_cats.json，下次只分新的，所以每天花費很少
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "output", "ai_cats.json")
MODEL = "claude-haiku-5-5"
BATCH = 100
CATS = ["國際", "財經", "半導體", "AI科技", "兩岸", "軍事", "政治", "社會事件",
        "生活", "天氣", "健康", "交通", "災害", "體育", "娛樂", "其他"]

GUIDE = """你是台灣電視新聞的分類員。每則是 YouTube 新聞影片標題，請只依新聞「主題」選一個分類：
國際：外國的政治、外交、戰爭、社會事件（美國、日本、俄烏、中東等），但外國的財經放財經、外國的科技放 AI科技
財經：股市、匯率、利率、物價、企業營收、房市、產業、關稅與貿易
半導體：台積電、晶片、半導體供應鏈
AI科技：人工智慧、科技公司與產品、手機、電動車技術、太空科技
兩岸：中國大陸與台灣之間的事、中國內政
軍事：國防、軍演、武器、軍購、軍人
政治：台灣的政黨、立法院、選舉、政府官員與政策爭議
社會事件：犯罪、詐騙、車禍、糾紛、司法案件、意外
生活：消費、美食、旅遊、教育、交通以外的民生話題、寵物、溫馨故事
天氣：天氣預報、冷氣團、颱風動態、空氣品質
健康：醫療、疾病、藥物、食安、長照
交通：鐵路、捷運、航空、道路、交通政策（不含車禍，車禍放社會事件）
災害：地震、火災、水災、重大災難的災情
體育：各種運動賽事與運動員
娛樂：藝人、影劇、音樂、綜藝
其他：真的無法歸類
只回傳 JSON。"""


def _load():
    try:
        with open(CACHE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save(cache):
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    # 只留最近 6000 支，檔案不會無限變大
    keep = dict(list(cache.items())[-6000:])
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(keep, f, ensure_ascii=False)


def classify(vids, log):
    """vids: 有 id、clean（標題）、cat（關鍵字分類）的清單；會直接改 cat。"""
    cache = _load()
    for v in vids:
        if v["id"] in cache:
            v["cat"] = cache[v["id"]]
    todo = [v for v in vids if v["id"] not in cache]
    if not os.environ.get("ANTHROPIC_API_KEY"):
        log.append("AI 分類：沒有 ANTHROPIC_API_KEY，%d 則用關鍵字分類" % len(todo))
        return
    try:
        import anthropic
    except ImportError:
        log.append("AI 分類：沒有安裝 anthropic 套件，用關鍵字分類")
        return
    client = anthropic.Anthropic()
    schema = {"type": "object", "additionalProperties": False, "required": ["items"],
              "properties": {"items": {"type": "array", "items": {
                  "type": "object", "additionalProperties": False, "required": ["n", "cat"],
                  "properties": {"n": {"type": "integer"}, "cat": {"type": "string", "enum": CATS}}}}}}
    done = tok_in = tok_out = 0
    for i in range(0, len(todo), BATCH):
        part = todo[i:i + BATCH]
        lines = "\n".join("%d. %s" % (k, v["clean"]) for k, v in enumerate(part))
        try:
            r = client.messages.create(
                model=MODEL, max_tokens=8000,
                system=GUIDE,
                output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
                messages=[{"role": "user", "content": "請分類以下 %d 則標題，每則回傳編號 n 和分類 cat：\n%s" % (len(part), lines)}],
            )
            if r.stop_reason != "end_turn":
                raise RuntimeError("stop_reason=%s" % r.stop_reason)
            text = next(b.text for b in r.content if b.type == "text")
            for it in json.loads(text)["items"]:
                n = it["n"]
                if 0 <= n < len(part) and it["cat"] in CATS:
                    part[n]["cat"] = it["cat"]
                    cache[part[n]["id"]] = it["cat"]
                    done += 1
            tok_in += r.usage.input_tokens
            tok_out += r.usage.output_tokens
        except Exception as ex:  # 這一批失敗就保留關鍵字分類，下次再試
            log.append("AI 分類一批失敗（保留關鍵字分類）：%s" % str(ex)[:200])
    _save(cache)
    cost = tok_in / 1e6 * 0.10 + tok_out / 1e6 * 0.50
    log.append("AI 分類：新分 %d 則（快取 %d 則），用 %d／%d tokens，約 US$%.4f" %
               (done, len(vids) - len(todo), tok_in, tok_out, cost))


if __name__ == "__main__":
    # 測試：python tools/ai_classify.py 標題1 標題2 ...
    vs = [dict(id="t%d" % i, clean=t, cat="其他") for i, t in enumerate(sys.argv[1:])]
    lg = []
    classify(vs, lg)
    print("\n".join(lg))
    for v in vs:
        print(v["cat"], v["clean"])
