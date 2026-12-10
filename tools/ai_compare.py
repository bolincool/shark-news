# 一次性測試：精簡回答 vs 目前寫法，比較花費與分類一致度（用線上清單裡已由 AI 分好的 200 則當對照）
import json, os, random, re, sys, urllib.request
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import anthropic
from ai_classify import CATS, TAGS, GUIDE, MODEL

raw = urllib.request.urlopen("https://bolincool.github.io/shark-news/videos.js", timeout=30).read().decode("utf-8")
rows = []
for l in raw.split("\n"):
    p = [s.strip() for s in l.split("|")]
    if len(p) >= 9 and p[0].startswith("https://youtu.be/"):
        rows.append(dict(title=p[3], cat=p[1], imp=int(p[7] or 3), tags=set(filter(None, p[8].split(",")))))
random.seed(1)
sample = random.sample(rows, 200)
client = anthropic.Anthropic()
CODE = {c[0]: c for c in CATS}           # 國政兩財科社生健氣體娛地
TCODE = {t[0]: t for t in TAGS}          # 爭意溫
SHORT = GUIDE.replace("只回傳 JSON。", "") + """
輸出格式：每則一個字串「編號:分類第一個字＋重要度數字＋標記第一個字（可無或多個）」，例如：0:社3意、1:財4、2:生2溫、3:政3爭。每則都要有，不可漏。
分類第一個字：國政兩財科社生健氣體娛地；標記第一個字：爭意溫。只回傳 JSON。"""


def run(mode, part):
    lines = "\n".join("%d. %s" % (k, v["title"]) for k, v in enumerate(part))
    schema = {"type": "object", "additionalProperties": False, "required": ["r"],
              "properties": {"r": {"type": "array", "items": {"type": "string"}}}}
    kw = dict(model=MODEL, max_tokens=8000, system=SHORT,
              output_config={"effort": "low", "format": {"type": "json_schema", "schema": schema}},
              messages=[{"role": "user", "content": "依序整理以下 %d 則標題，r 陣列每則一個字串：\n%s" % (len(part), lines)}])
    if mode == "nothink":
        kw["thinking"] = {"type": "disabled"}
    r = client.messages.create(**kw)
    out = json.loads(next(b.text for b in r.content if b.type == "text"))["r"]
    res = [dict(cat=None, imp=0, tags=set()) for _ in part]
    for s in out:
        m = re.match(r"^\s*(\d+)\s*[:：]\s*(\S)(\d)(.*)$", s)
        if m and int(m.group(1)) < len(part):
            res[int(m.group(1))] = dict(cat=CODE.get(m.group(2)), imp=int(m.group(3)),
                                        tags={TCODE[c] for c in m.group(4) if c in TCODE})
    return res, r.usage.input_tokens, r.usage.output_tokens


for mode in ("short", "nothink"):
    got, ti, to = [], 0, 0
    for i in range(0, 200, 100):
        res, a, b = run(mode, sample[i:i + 100])
        got += res[:100] + [dict(cat=None, imp=0, tags=set())] * max(0, 100 - len(res))
        ti += a; to += b
    same_cat = sum(g["cat"] == s["cat"] for g, s in zip(got, sample))
    imp_near = sum(abs(g["imp"] - s["imp"]) <= 1 for g, s in zip(got, sample))
    same_tag = sum(g["tags"] == s["tags"] for g, s in zip(got, sample))
    cost = ti / 1e6 * 0.10 + to / 1e6 * 0.50
    print("%s：分類相同 %d/200，重要度差≤1 %d/200，標記相同 %d/200，tokens %d／%d，US$%.4f（換算每則 US$%.6f）" %
          (mode, same_cat, imp_near, same_tag, ti, to, cost, cost / 200))
    diffs = [(s["title"][:30], s["cat"], g["cat"]) for g, s in zip(got, sample) if g["cat"] != s["cat"]][:8]
    for d in diffs:
        print("   不同：%s｜原本 %s → 這次 %s" % d)
print("對照（目前寫法）：783 則 41513／41072 tokens，US$0.0247，每則 US$%.6f" % (0.0247 / 783))
