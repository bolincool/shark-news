# 檢查 site/videos.js 裡的影片能不能在我們網站上播放（嵌入播放）。
# 用法：設定環境變數 YT_API_KEY 後執行   python tools/check_videos.py
# 不能播的影片會在 videos.js 裡被改成註解（行首加 #），網站就不會排進清單。
# 每 50 支影片只花 1 點 API 額度（每天免費 10,000 點）。
#
# 其他程式也可以 import 這個檔案，用 check(ids) 取得每支影片的問題：
#   from check_videos import check
#   problems = check(["16rn6RJy0h4", ...])   # {影片ID: "原因"}，能播的不會出現

import json, os, re, shutil, sys, urllib.parse, urllib.request

REGION = "TW"
HERE = os.path.dirname(os.path.abspath(__file__))
VIDEOS_JS = os.path.join(HERE, "..", "site", "videos.js")
ID_RE = re.compile(r"(?:v=|youtu\.be/|shorts/|live/|embed/)([\w-]{11})")


def reason(item):
    """回傳不能播的原因；能播回傳空字串。"""
    st = item.get("status", {})
    cd = item.get("contentDetails", {})
    if st.get("privacyStatus") not in ("public", "unlisted"):
        return "影片不公開"
    if st.get("uploadStatus") != "processed":
        return "影片還沒處理完成"
    if st.get("embeddable") is False:
        return "頻道禁止嵌入，只能在 YouTube 上看"
    rr = cd.get("regionRestriction", {})
    if REGION in rr.get("blocked", []) or ("allowed" in rr and REGION not in rr["allowed"]):
        return "台灣看不到（地區限制）"
    if cd.get("contentRating", {}).get("ytRating") == "ytAgeRestricted":
        return "年齡限制，嵌入播放器不能播"
    if item.get("snippet", {}).get("liveBroadcastContent") == "upcoming":
        return "直播還沒開始"
    return ""


def check(ids, key=None):
    key = key or os.environ.get("YT_API_KEY", "")
    if not key:
        sys.exit("找不到 YT_API_KEY，請先設定 YouTube API 金鑰。")
    ids = list(dict.fromkeys(ids))
    problems = {}
    for i in range(0, len(ids), 50):
        batch = ids[i:i + 50]
        url = "https://www.googleapis.com/youtube/v3/videos?" + urllib.parse.urlencode(
            {"part": "status,contentDetails,snippet", "id": ",".join(batch), "key": key,
             "fields": "items(id,status,contentDetails(regionRestriction,contentRating),snippet(liveBroadcastContent))"})
        with urllib.request.urlopen(url, timeout=30) as r:
            items = json.load(r).get("items", [])
        found = {it["id"]: it for it in items}
        for vid in batch:
            why = reason(found[vid]) if vid in found else "影片已刪除或不存在"
            if why:
                problems[vid] = why
    return problems


def main():
    with open(VIDEOS_JS, encoding="utf-8") as f:
        lines = f.read().split("\n")
    rows = []  # (行號, 影片ID)
    inside = False
    for n, line in enumerate(lines):
        s = line.strip()
        if s.startswith("const VIDEOS"):
            inside = True
            continue
        if inside and s.startswith("`"):
            break
        if inside and s and not s.startswith("#"):
            m = ID_RE.search(s)
            if m:
                rows.append((n, m.group(1)))
    if not rows:
        sys.exit("videos.js 裡沒有找到影片。")

    problems = check([vid for _, vid in rows])
    for n, vid in rows:
        if vid in problems:
            lines[n] = "# [略過：%s] %s" % (problems[vid], lines[n].strip())

    print("檢查 %d 支影片，能播 %d 支，略過 %d 支。" % (len(rows), len(rows) - len(problems), len(problems)))
    for n, vid in rows:
        if vid in problems:
            title = lines[n].split("|")[3].strip() if lines[n].count("|") >= 3 else vid
            print("  略過：%s（%s）" % (title, problems[vid]))
    if problems:
        shutil.copyfile(VIDEOS_JS, VIDEOS_JS + ".bak")
        with open(VIDEOS_JS, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        print("已更新 site/videos.js（原檔備份為 videos.js.bak）。")


if __name__ == "__main__":
    main()
