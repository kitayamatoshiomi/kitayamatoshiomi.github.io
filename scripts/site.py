"""ニュースサイト用のデータを作る。update.py のあとに動かす。標準ライブラリのみ。

読む : data/news.json（変えない）、data/site-sums.json（注目の紹介文。なくてもよい）
書く : data/site-marks.json（記事ごとの調べた結果の控え）、data/site.json（画面が読む）

記事のページは1本につき1回だけ見て、無料か会員・有料か、日付、写真だけのページかを調べる。
本文と写真は保存しない。"""
import json, os, re, sys, time, urllib.error, urllib.parse, urllib.request, urllib.robotparser
from datetime import datetime, timedelta, timezone

DATA = os.environ.get("SITE_DATA") or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
JST = timezone(timedelta(hours=9))
NOW = datetime.now(JST)
UA = "Mozilla/5.0 (WorkBase updater)"
MAX_NEW, WAIT, TRIES, OLD_DAYS = 25, 1.5, 3, 7   # 1回に調べる本数、間隔(秒)、あきらめる回数、古いとみなす日数

LOCK = re.compile(r"会員限定です。|会員専用です|有料会員限定です|この記事を読むには.{0,40}会員登録|会員登録（有料）することで|会員登録をして続きを読む|page--is-members")
FREE = {"www.kyobun.co.jp", "www.kyoiku-press.com", "resemom.jp", "reseed.resemom.jp", "www.mext.go.jp", "project.nikkeibp.co.jp",
        "edu.watch.impress.co.jp", "www.kknews.co.jp", "www.bunkanews.jp", "hon.jp", "www.shinbunka.co.jp", "hon-hikidashi.jp",
        "news.yahoo.co.jp", "news.mynavi.jp", "www.nikkei.com", "www.sanyonews.jp"}
SPECIAL = re.compile(r"教育新聞|リセマム|リシード|日経BP|こどもとIT|EdTechZine|文化通信|新文化|HON\.jp|ほんのひきだし")
NAMES = [("日本教育新聞電子版 NIKKYOWEB", "日本教育新聞"), ("Brand New Creativity", "Branc"), ("The Bunka News デジタル", "文化通信")]
PHOTO_URL = re.compile(r"/img/|/gallery/|/photo/|/photos/|photo_id=")
PHOTO_TITLE = re.compile(r"写真・画像|^画像|\d+枚目|フォトギャラリー")
PR_URL = re.compile(r"/pressrelease/|/prtimes/|DGXZRSP|/event/")
PR_TITLE = re.compile(r"登壇|キャンペーン|発売記念|参加無料|セミナー|プレスリリース|開催のお知らせ|^【[^】]*大学】")
VIDEO_URL = re.compile(r"//(t\.co|(www\.)?youtube\.com|youtu\.be)/")
OFF_TOPIC = re.compile(r"サッカー|野球|駅伝|ラグビー|甲子園|病薬|薬剤師|グッズ情報|冒険家")
TOPIC = {"edu": re.compile(r"教育|学校|教員|教師|教職|先生|文科|文部|中教審|学習|指導要領|授業|児童|生徒|大学|高校|中学|小学|入試|受験|学費|部活|子ども|こども"),
         "pub": re.compile(r"出版|書店|本屋|書籍|雑誌|新刊|読書|作家|編集|絵本|漫画|マンガ|文庫|図書|取次|ISBN|本の|の本|「本」")}
THEMES = {
    "edu": [("学習指導要領", r"指導要領|教育課程"), ("先生・働き方", r"教員|教職|先生|教師|クレーム"),
            ("予算・制度", r"予算|会見|法施行|防止法|振興|中教審"), ("大学・入試", r"大学|入試|受験|合格|学部|試験"), ("学校・子ども", r"")],
    "pub": [("書店", r"書店|金文堂|有隣堂"), ("賞・作品", r"大賞|刊行|絵本"), ("出版社・業界", r"出版|JPO|ISBN|取締役"), ("本の話題", r"")]}
WEIGHT = [(r"指導要領|答申", 5), (r"予算", 4), (r"教員|先生", 3), (r"書店", 3), (r"出版", 2), (r"抑制|過去最", 2)]


def load(name, default):
    try:
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save(name, obj):
    p = os.path.join(DATA, name)
    with open(p + ".tmp", "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(p + ".tmp", p)


def get(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.geturl(), r.read(3_000_000)


# ------------------------------------------------ 記事を調べる
def real_url(gurl):
    """Googleニュースのリンクから、元の記事の住所を得る"""
    if "news.google.com" not in gurl:
        return gurl
    i = re.search(r"articles/([^?]+)", gurl).group(1)
    b = get("https://news.google.com/rss/articles/" + i)[1].decode("utf-8", "replace")
    sg, ts = re.search(r'data-n-a-sg="([^"]+)"', b).group(1), re.search(r'data-n-a-ts="([^"]+)"', b).group(1)
    inner = json.dumps(["garturlreq", [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None, None, None, None, None, 0, 1],
                                       "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0], i, int(ts), sg])
    body = urllib.parse.urlencode({"f.req": json.dumps([[["Fbv4je", inner]]])}).encode()
    r = get("https://news.google.com/_/DotsSplashUi/data/batchexecute", body,
            {"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"})[1]
    url = json.loads(json.loads(r.decode().split("\n\n")[1])[0][2])[1]
    if urllib.parse.urlparse(url).scheme not in ("http", "https"):
        raise ValueError("住所の形がおかしい")
    return url


_robots = {}
def allowed(url):
    """媒体が機械での読み取りを断っていないか（robots.txt）"""
    p = urllib.parse.urlparse(url)
    if p.netloc not in _robots:
        rp = urllib.robotparser.RobotFileParser()
        try:
            rp.parse(get(f"{p.scheme}://{p.netloc}/robots.txt")[1].decode("utf-8", "replace").splitlines())
        except urllib.error.HTTPError as e:
            rp.parse(["User-agent: *", "Disallow: /"] if e.code in (401, 403) else [])
        except Exception:
            rp.parse([])
        _robots[p.netloc] = rp
    return _robots[p.netloc].can_fetch("WorkBase", url)


def decode(b):
    m = re.search(rb'charset=["\']?([\w-]+)', b[:4000])
    try:
        return b.decode(m.group(1).decode() if m else "utf-8", "replace")
    except LookupError:
        return b.decode("utf-8", "replace")


def judge(url, page):
    host = urllib.parse.urlparse(url).netloc
    if LOCK.search(re.sub(r"(?s)<script.*?</script>", "", page)):
        return "member"
    # 教育新聞は「無料でない」と書いてあっても全文読めるので除く
    if re.search(r'isAccessibleForFree"?\s*:\s*"?false', page, re.I) and host != "www.kyobun.co.jp":
        return "member"
    return "free" if host in FREE else "unknown"


def published(url, page):
    m = re.search(r'(?:datePublished"\s*:\s*"|published_time"\s+content=")(20\d\d-\d\d-\d\dT\d\d:\d\d(?::\d\d)?(?:\.\d+)?(?:Z|[+-]\d\d:?\d\d))', page)
    if m:
        try:
            return datetime.fromisoformat(m.group(1).replace("Z", "+00:00")).astimezone(JST).isoformat(timespec="seconds")
        except ValueError:
            pass
    if "sanyonews.jp" in url:  # 日付の目印がなく、古い記事が混じる媒体
        m = re.search(r"(20\d\d)年\s?(\d{1,2})月\s?(\d{1,2})日", re.sub(r"(?s)<script.*?</script>", "", page))
        if m:
            return datetime(*map(int, m.groups()), tzinfo=JST).isoformat()
    return None


def inspect(a):
    """1本調べて結果を返す。混み合い(429)は呼び出し元へ投げる"""
    url = real_url(a["url"])
    out = {"real": url, "access": "unknown", "published": None, "gone": False}
    if PHOTO_URL.search(url) or not allowed(url):
        return out
    time.sleep(WAIT / 3)
    try:
        page = decode(get(url)[1])
    except urllib.error.HTTPError as e:
        out["gone"] = e.code in (404, 410)
        return out
    except Exception:
        return out
    out.update(access=judge(url, page), published=published(url, page))
    return out


def update_marks(news, marks):
    items = {a["url"]: a for k in ("edu", "pub") for a in news.get(k, [])}
    for u, m in marks.items():
        if u in items:
            m["last"] = NOW.isoformat(timespec="seconds")
    for u in [u for u, m in marks.items() if m.get("last", "") < (NOW - timedelta(days=30)).isoformat()]:
        del marks[u]
    todo = [a for u, a in items.items() if "access" not in marks.get(u, {}) and not PHOTO_TITLE.search(a["title"])]
    todo.sort(key=lambda a: a["time"] or "", reverse=True)
    todo.sort(key=lambda a: (marks.get(a["url"], {}).get("fail", 0), not SPECIAL.search(name(a["source"], ""))))
    done = 0
    for a in todo[:MAX_NEW]:
        m = marks.setdefault(a["url"], {"last": NOW.isoformat(timespec="seconds")})
        try:
            m.update(inspect(a)); m.pop("fail", None); done += 1
        except urllib.error.HTTPError as e:
            if e.code == 429:
                print("混み合っているので、残りは次の回に回す", file=sys.stderr); break
            m["fail"] = m.get("fail", 0) + 1
        except Exception as e:
            m["fail"] = m.get("fail", 0) + 1
            print("調べられず:", a["title"][:30], repr(e)[:100], file=sys.stderr)
        if m.get("fail", 0) >= TRIES:
            m.update(access="unknown", real=None, published=None, gone=False)
        time.sleep(WAIT)
    print("調べた", done, "本／残り", max(0, len(todo) - done), "本")
    return marks


# ------------------------------------------------ 選んで並べる
def name(source, url):
    if "reseed.resemom.jp" in (url or ""):
        return "リシード"
    for a, b in NAMES:
        source = source.replace(a, b)
    return source


def clean(t):
    t = re.sub(r"\s*[-|｜]\s*(The Bunka News デジタル|KKS Web.*)$", "", t)
    return re.sub(r"：教育とICT Online$", "", t).strip()


def grams(t):
    t = re.sub(r"\W", "", t)
    return {t[i:i + 2] for i in range(len(t) - 1)}


def quoted(t):
    """見出しの「」『』の中の長めの言葉。同じ媒体で同じ言葉なら同じ話題とみなす"""
    return {q for q in re.findall(r"[「『]([^」』]{8,})[」』]", t)}


def why_skip(sec, a, m, date):
    url = m.get("real") or ""
    if PHOTO_TITLE.search(a["title"]) or PHOTO_URL.search(url):
        return "写真だけのページ"
    if "/post-date/" in url:
        return "日付だけの一覧ページ"
    if VIDEO_URL.search(url):
        return "動画"
    if m.get("gone"):
        return "記事が消えている"
    if date < (NOW - timedelta(days=OLD_DAYS)).isoformat() and m.get("published") and a["time"] and \
            datetime.fromisoformat(a["time"]) - datetime.fromisoformat(date) > timedelta(days=OLD_DAYS):
        return "古い記事（%d月%d日）" % (int(date[5:7]), int(date[8:10]))
    if OFF_TOPIC.search(a["title"]):
        return "話題ちがい"
    if not SPECIAL.search(name(a["source"], url)) and not TOPIC[sec].search(a["title"]):
        return "話題ちがい"
    return None


def score(x):
    return bool(SPECIAL.search(x["s"])) * 3 + sum(w for p, w in WEIGHT if re.search(p, x["t"]))


def picks(rows, n):
    """注目：無料・広報でない・新しい・話題が重ならない。足りなければ条件をゆるめる"""
    got = []
    ok = [x for x in rows if x["a"] == "free" and not x["pr"]]
    for days, repeat in ((2, False), (4, False), (4, True), (30, True)):
        since = (NOW - timedelta(days=days)).isoformat()
        for x in sorted(ok, key=lambda x: (score(x), x["d"]), reverse=True):
            if len(got) < n and x not in got and x["d"] >= since and (repeat or x["th"] not in {g["th"] for g in got}):
                got.append(x)
    # 無料とわかった記事が足りない日は、未確認の記事、会員・有料の記事の順で埋める
    rest = sorted((x for x in rows if not x["pr"] and x not in got), key=lambda x: (x["a"] != "member", score(x), x["d"]), reverse=True)
    return (got + rest)[:n]


def build(news, marks, sums):
    out, dropped, kept = {}, [], []
    for sec in ("edu", "pub"):
        rows = []
        for a in news.get(sec, []):
            m = marks.get(a["url"], {}); t = clean(a["title"])
            date = m.get("published") or a["time"] or NOW.isoformat(timespec="seconds")
            why = why_skip(sec, a, m, date)
            if why:
                dropped.append({"title": t, "why": why}); continue
            url = m.get("real") or a["url"]
            rows.append({"t": t, "u": url, "s": name(a["source"], url), "d": date, "a": m.get("access", "unknown"), "n": None,
                         "pr": bool(PR_URL.search(url) or PR_TITLE.search(t)), "th": next(n for n, p in THEMES[sec] if re.search(p, t)), "k": sec})
        # 同じ話題は1本に。専門の媒体、無料、新しい順に残す
        good = []
        for x in sorted(rows, key=lambda x: (bool(SPECIAL.search(x["s"])), x["a"] == "free", x["d"]), reverse=True):
            g = grams(x["t"])
            if any(x["u"] == u or (g and len(g & h) / min(len(g), len(h) or 1) > .6) or (x["s"] == s and quoted(x["t"]) & q)
                   for u, h, s, q in kept):
                dropped.append({"title": x["t"], "why": "同じ話題の重なり"}); continue
            kept.append((x["u"], g, x["s"], quoted(x["t"]))); good.append(x)
        out[sec] = sorted(good, key=lambda x: x["d"], reverse=True)
    e, p = picks(out["edu"], 3), picks(out["pub"], 2)
    hi = [x for x in (e[:1] + p[:1] + e[1:] + p[1:])]
    hi = [dict(x, sum=sums.get(x["u"])) for x in hi]
    return {"updated": news.get("updated"), "edu": out["edu"], "pub": out["pub"], "hi": hi, "dropped": dropped}


if __name__ == "__main__":
    news = load("news.json", None)
    if not news:
        sys.exit("news.json がない")
    marks = load("site-marks.json", {})
    if "--offline" not in sys.argv:
        marks = update_marks(news, marks); save("site-marks.json", marks)
    site = build(news, marks, load("site-sums.json", {}))
    if site["edu"] or site["pub"]:
        save("site.json", site)
    print({k: len(site[k]) for k in ("edu", "pub", "hi", "dropped")})
