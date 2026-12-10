# 用 Claude（Haiku，最便宜的型號）看新聞標題：分類、重要度、標記；沒有金鑰或出錯時，保留關鍵字分類
# 需要環境變數 ANTHROPIC_API_KEY，和套件：pip install anthropic
# 分過的影片記在 tools/output/ai_tags.json，下次只分新的，所以每天花費很少
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "output", "ai_tags.json")
MODEL = "claude-haiku-5-5"
BATCH = 100
# 一般新聞網站常見的分類，以大眾的角度
CATS = ["國際", "政治", "兩岸", "財經", "科技", "社會", "生活", "健康", "氣象災害", "體育", "娛樂", "地方"]
# 中性的內容標記，讓使用者自己決定要不要避開
TAGS = ["爭議衝突", "意外事件", "溫馨正向"]

GUIDE = """你是台灣新聞網站的編輯，用一般大眾的角度整理 YouTube 新聞影片標題。每則給：
1. cat：主分類，只能選一個
   國際：外國發生的事、國際關係、外國戰爭
   政治：台灣的政黨、立法院、選舉、政府施政、國防軍事
   兩岸：台灣與中國大陸之間的事、中國大陸內部的事
   財經：股市、匯率、物價、房市、企業與產業、貿易關稅
   科技：AI、半導體、科技公司與產品、太空與科學
   社會：犯罪、詐騙、司法案件、車禍與意外、社會糾紛
   生活：消費、美食、旅遊、交通運輸、教育、寵物、民生話題
   健康：醫療、疾病、藥物、食品安全、長照
   氣象災害：天氣、颱風、寒流、空氣品質、地震與天災災情
   體育：運動賽事與運動員
   娛樂：藝人、影視、音樂、綜藝
   地方：以某個縣市的地方事務為主，例如地方建設、地方活動、地方首長
2. imp：對一般大眾的重要度 1～5
   5＝影響很多人、大家都該知道（重大災害、重大政策、國際大事）
   4＝重要、值得一看  3＝一般新聞  2＝影響範圍小  1＝瑣碎、八卦、純話題
3. tags：可以多個或空陣列
   爭議衝突：吵架、互罵、政治攻防、抗議衝突
   意外事件：車禍、火災、墜落、溺水、傷亡事故
   溫馨正向：善行、感人、好消息、成就
只回傳 JSON。"""


def _load():
    try:
        with open(CACHE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save(cache):
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    keep = dict(list(cache.items())[-6000:])  # 只留最近 6000 支，檔案不會無限變大
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(keep, f, ensure_ascii=False)


def _apply(v, d):
    v["cat"], v["imp"], v["tags"] = d["cat"], d["imp"], d["tags"]


def classify(vids, log):
    """vids: 有 id、clean（標題）、cat 的清單；會直接改 cat，並加上 imp（1～5）、tags。"""
    cache = _load()
    for v in vids:
        v.setdefault("imp", 3)
        v.setdefault("tags", [])
        if v["id"] in cache:
            _apply(v, cache[v["id"]])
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
                  "type": "object", "additionalProperties": False, "required": ["n", "cat", "imp", "tags"],
                  "properties": {"n": {"type": "integer"},
                                 "cat": {"type": "string", "enum": CATS},
                                 "imp": {"type": "integer", "enum": [1, 2, 3, 4, 5]},
                                 "tags": {"type": "array", "items": {"type": "string", "enum": TAGS}}}}}}}
    done = tok_in = tok_out = 0
    for i in range(0, len(todo), BATCH):
        part = todo[i:i + BATCH]
        lines = "\n".join("%d. %s" % (k, v["clean"]) for k, v in enumerate(part))
        try:
            r = client.messages.create(
                model=MODEL, max_tokens=12000,
                system=GUIDE,
                output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
                messages=[{"role": "user", "content": "請整理以下 %d 則標題，每則回傳編號 n、cat、imp、tags：\n%s" % (len(part), lines)}],
            )
            tok_in += r.usage.input_tokens
            tok_out += r.usage.output_tokens
            if r.stop_reason != "end_turn":
                raise RuntimeError("stop_reason=%s" % r.stop_reason)
            text = next(b.text for b in r.content if b.type == "text")
            for it in json.loads(text)["items"]:
                n = it["n"]
                if 0 <= n < len(part) and it["cat"] in CATS:
                    d = dict(cat=it["cat"], imp=int(it["imp"]), tags=[t for t in it["tags"] if t in TAGS])
                    _apply(part[n], d)
                    cache[part[n]["id"]] = d
                    done += 1
        except Exception as ex:  # 這一批失敗就保留關鍵字分類，下次再試
            log.append("AI 分類一批失敗（保留關鍵字分類）：%s" % str(ex)[:200])
    _save(cache)
    cost = tok_in / 1e6 * 0.10 + tok_out / 1e6 * 0.50
    log.append("AI 分類：新分 %d 則（沿用快取 %d 則），用 %d／%d tokens，約 US$%.4f（NT$%.1f）" %
               (done, len(vids) - len(todo), tok_in, tok_out, cost, cost * 32))


if __name__ == "__main__":
    # 測試：python tools/ai_classify.py 標題1 標題2 ...
    vs = [dict(id="t%d" % i, clean=t, cat="生活") for i, t in enumerate(sys.argv[1:])]
    lg = []
    classify(vs, lg)
    print("\n".join(lg))
    for v in vs:
        print(v["cat"], v["imp"], v["tags"], v["clean"])
