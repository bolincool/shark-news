# 用 Claude（Haiku，最便宜的型號）看新聞標題：分類、重要度、標記；沒有金鑰或出錯時，保留關鍵字分類
# 需要環境變數 ANTHROPIC_API_KEY，和套件：pip install anthropic==2.20.0（版本跟 .github/workflows/update.yml 一致）
# 分過的影片記在 tools/output/ai_tags.json，下次只分新的，所以每天花費很少
import json, os, re, sys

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
輸出格式（精簡以省錢）：每則一個字串「編號:分類第一個字＋重要度數字＋標記第一個字（可無或多個）」，
例如：0:社3意、1:財4、2:生2溫、3:政3爭。每則都要有，不可漏。
分類第一個字：國政兩財科社生健氣體娛地；標記第一個字：爭意溫。只回傳 JSON。"""
CODE = {c[0]: c for c in CATS}
TCODE = {t[0]: t for t in TAGS}
LINE = re.compile(r"^\s*(\d+)\s*[:：]\s*(\S)([1-5])(.*)$")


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
    schema = {"type": "object", "additionalProperties": False, "required": ["r"],
              "properties": {"r": {"type": "array", "items": {"type": "string"}}}}
    done = tok_in = tok_out = 0
    # 第一輪全部分；偶爾 AI 漏回幾則，第二輪只補分漏掉的
    batches = [todo[i:i + BATCH] for i in range(0, len(todo), BATCH)]
    for rnd in range(2):
      if rnd == 1:
        miss = [v for v in todo if v["id"] not in cache]
        batches = [miss[i:i + BATCH] for i in range(0, len(miss), BATCH)]
      for part in batches:
        lines = "\n".join("%d. %s" % (k, v["clean"]) for k, v in enumerate(part))
        try:
            # 分類是簡單工作：關掉思考、用精簡格式回答，花費約為原本的四分之一（2026-12-10 用 200 則實測）
            r = client.messages.create(
                model=MODEL, max_tokens=4000,
                system=GUIDE,
                thinking={"type": "disabled"},
                output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
                messages=[{"role": "user", "content": "依序整理以下 %d 則標題，r 陣列每則一個字串：\n%s" % (len(part), lines)}],
            )
            tok_in += r.usage.input_tokens
            tok_out += r.usage.output_tokens
            if r.stop_reason != "end_turn":
                raise RuntimeError("stop_reason=%s" % r.stop_reason)
            text = next(b.text for b in r.content if b.type == "text")
            for s in json.loads(text)["r"]:
                m = LINE.match(s)
                if not m or int(m.group(1)) >= len(part) or m.group(2) not in CODE:
                    continue
                n = int(m.group(1))
                d = dict(cat=CODE[m.group(2)], imp=int(m.group(3)),
                         tags=[TCODE[c] for c in dict.fromkeys(m.group(4)) if c in TCODE])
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
