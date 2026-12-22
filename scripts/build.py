"""プロフィール用SVGを生成する。

  python scripts/build.py            # 集計してSVGを作り直す

- 日別コントリビューション: GitHub GraphQL（GITHUB_TOKENがあるとき）。失敗時は data/calendar.json
- コミット数 / 言語 / 時間帯: config.json の公開リポジトリを一時cloneして git log から集計
- 文字はすべてパスに変換するので、どの環境でも同じ書体で表示される
"""
import datetime as dt
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from collections import Counter
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "scripts/config.json").read_text("utf-8"))
JST = dt.timezone(dt.timedelta(hours=9))
W = 840

THEMES = {
    "light": dict(bg="#f1f1f0", ink="#161616", sub="#6e6e6c", line="#cfcfcc", faint="#e3e3e0",
                  accent="#0b8793", ramp=["#ecece9", "#c9c9c5", "#97978f", "#5c5c57", "#0b8793"]),
    "dark": dict(bg="#161a1f", ink="#eeeeec", sub="#9a9c9f", line="#3a4047", faint="#262b31",
                 accent="#4cc3cc", ramp=["#22272d", "#454b52", "#737a81", "#b1b6ba", "#4cc3cc"]),
}

LANG = {
    "C++": "cpp cc cxx hpp hh h ino", "C": "c", "Python": "py", "TypeScript": "ts tsx",
    "JavaScript": "js jsx mjs", "Kotlin": "kt kts", "HTML / CSS": "html css scss", "Shell": "sh ps1",
}
EXT = {e: n for n, es in LANG.items() for e in es.split()}


# ---------- 文字 → パス ----------
class Face:
    def __init__(self, file):
        self.f = TTFont(ROOT / "fonts" / file)
        self.cmap, self.gs = self.f.getBestCmap(), self.f.getGlyphSet()
        self.upm = self.f["head"].unitsPerEm

    def has(self, ch):
        return ord(ch) in self.cmap


REG, BOLD, JP = Face("SpaceMono-Regular.ttf"), Face("SpaceMono-Bold.ttf"), Face("NotoSansJP-Subset.otf")


def text(x, y, s, size, fill, face=REG, anchor="start", sp=0.0):
    """sp は字間（px）。"""
    run, w = [], 0.0
    for ch in str(s):
        f = face if face.has(ch) else JP
        if not f.has(ch):
            print(f"warning: フォントに無い文字を飛ばしました: {ch}", file=sys.stderr)
            continue
        g = f.gs[f.cmap[ord(ch)]]
        k = size / f.upm
        run.append((g, k, w))
        w += g.width * k + sp
    w -= sp if run else 0
    x0 = x - (w if anchor == "end" else w / 2 if anchor == "middle" else 0)
    d = []
    for g, k, dx in run:
        pen = SVGPathPen(None, ntos=lambda v: f"{v:.1f}".rstrip("0").rstrip("."))
        g.draw(TransformPen(pen, (k, 0, 0, -k, x0 + dx, y)))
        d.append(pen.getCommands())
    return f'<path fill="{fill}" d="{"".join(d)}"/>'


def width(s, size, face=REG, sp=0.0):
    return sum((f := face if face.has(c) else JP).gs[f.cmap[ord(c)]].width * size / f.upm + sp for c in s) - sp


def rule(x1, y1, x2, y2, c, w=1, extra=""):
    return f'<line x1="{x1:g}" y1="{y1:g}" x2="{x2:g}" y2="{y2:g}" stroke="{c}" stroke-width="{w}" {extra}/>'


def save(name, h, title, draw):
    for theme, t in THEMES.items():
        body = "\n".join(draw(t))
        (ROOT / "assets" / f"{name}-{theme}.svg").write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {h}" width="{W}" height="{h}" role="img">'
            f"<title>{title}</title>\n{body}\n</svg>\n", "utf-8")


# ---------- 集計 ----------
def calendar():
    cache = ROOT / "data/calendar.json"
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        q = ("query($u:String!){user(login:$u){contributionsCollection{contributionCalendar{"
             "totalContributions weeks{contributionDays{date contributionCount}}}}}}")
        req = urllib.request.Request(
            "https://api.github.com/graphql",
            json.dumps({"query": q, "variables": {"u": CFG["user"]}}).encode(),
            {"Authorization": f"bearer {token}", "Content-Type": "application/json", "User-Agent": CFG["user"]})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                c = json.load(r)["data"]["user"]["contributionsCollection"]["contributionCalendar"]
            data = {"total": c["totalContributions"],
                    "days": {d["date"]: d["contributionCount"] for w in c["weeks"] for d in w["contributionDays"]}}
            cache.write_text(json.dumps(data, indent=0), "utf-8")
        except Exception as e:  # 取れない日は前回の値で描く
            print(f"warning: GraphQL失敗、前回の値を使います: {e}", file=sys.stderr)
    data = json.loads(cache.read_text("utf-8"))
    return data["total"], {dt.date.fromisoformat(k): v for k, v in sorted(data["days"].items())}


def commits():
    """(コミット数, 言語Counter, 時間帯Counter)。1件も取れなければ前回の値。"""
    cache = ROOT / "data/commits.json"
    seen, langs, hours, failed = set(), Counter(), Counter(), 0
    me = re.compile(CFG["author_match"], re.I)
    with tempfile.TemporaryDirectory() as tmp:
        for i, repo in enumerate(CFG["repos"]):
            path = f"{tmp}/{i}"
            c = subprocess.run(["git", "clone", "-q", "--bare", "--filter=blob:none",
                                f"https://github.com/{repo}.git", path],
                               env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
            if c.returncode:
                failed += 1
                continue
            log = subprocess.run(["git", "-C", path, "log", "--branches", "--no-renames", "--name-only",
                                  "--format=%x01%H%x02%an %ae%x02%at"],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
            for block in log.split("\x01")[1:]:
                head, _, files = block.partition("\n")
                sha, who, at = head.split("\x02")
                if sha in seen or not me.search(who):
                    continue
                seen.add(sha)
                hours[dt.datetime.fromtimestamp(int(at), JST).hour] += 1
                # 1コミットにつき、触った言語を1回ずつ数える
                langs.update({EXT[e] for f in files.split("\n") if (e := f.rsplit(".", 1)[-1].lower()) in EXT})
    if failed and cache.exists():
        print(f"warning: {failed}件cloneできず、前回の値を使います", file=sys.stderr)
    elif seen:
        cache.write_text(json.dumps({"commits": len(seen), "langs": dict(langs.most_common()),
                                     "hours": [hours[h] for h in range(24)]}, indent=0), "utf-8")
    d = json.loads(cache.read_text("utf-8"))
    return d["commits"], d["langs"], d["hours"]


def streaks(days):
    best = cur = 0
    for v in days.values():
        cur = cur + 1 if v else 0
        best = max(best, cur)
    vals = list(days.values())
    if vals and vals[-1] == 0:  # 今日がまだ0でも、昨日までの連続は切らない
        vals.pop()
    now = 0
    for v in reversed(vals):
        if not v:
            break
        now += 1
    return best, now


# ---------- 描画 ----------
def header(t):
    """二次遅れ系のステップ応答。目標値を行きすぎて、揺れて、落ち着く。"""
    h, z, wn = 440, 0.16, 1.0
    x0, x1, base, ref = 44, W - 44, 392, 292
    wd = wn * math.sqrt(1 - z * z)

    def y(s):
        r = 1 - math.exp(-z * wn * s) * (math.cos(wd * s) + z / math.sqrt(1 - z * z) * math.sin(wd * s))
        return base - (base - ref) * r

    n, T, lead = 260, 30.0, 40
    pts = [(x0, base), (x0 + lead, base)] + [
        (x0 + lead + (x1 - x0 - lead) * i / n, y(T * i / n)) for i in range(1, n + 1)]
    path = "M" + "L".join(f"{a:.1f} {b:.1f}" for a, b in pts)
    px = x0 + lead + (x1 - x0 - lead) * (math.pi / wd) / T
    py = y(math.pi / wd)
    mp = math.exp(-math.pi * z / math.sqrt(1 - z * z)) * 100
    yield f"""<style>
.draw{{stroke-dasharray:1;stroke-dashoffset:0;animation:d 4.5s cubic-bezier(.3,.1,.3,1) both}}
.dot{{offset-path:path("{path}");animation:m 9s cubic-bezier(.35,.1,.4,1) infinite}}
.late{{animation:f .8s 2s both}}
@keyframes d{{from{{stroke-dashoffset:1}}}}
@keyframes m{{0%{{offset-distance:0%}}70%,100%{{offset-distance:100%}}}}
@keyframes f{{from{{opacity:0}}}}
@media (prefers-reduced-motion:reduce){{.draw,.late{{animation:none}}.dot{{display:none}}}}
</style>"""
    yield f'<rect width="{W}" height="{h}" fill="{t["bg"]}"/>'
    yield text(44, 56, "00 —", 18, t["sub"], sp=2)
    for i, s in enumerate(CFG["corner"]):
        yield text(W - 44, 56 + i * 24, s, 14, t["sub"], anchor="end", sp=2)
    size = min(68, 68 * (W - 88) / width(CFG["name"], 68, sp=7))
    yield text(41, 130, CFG["name"], size, t["ink"], sp=7)
    yield text(44, 168, CFG["tagline"], 19, t["ink"], face=JP, sp=1.5)
    for i in range(13):
        gx = x0 + (x1 - x0) * i / 12
        yield rule(gx, base, gx, base + (9 if i % 3 == 0 else 5), t["line"])
    yield rule(x0, base, x1, base, t["line"])
    yield rule(x0 + lead, ref, x1, ref, t["sub"], 1, 'stroke-dasharray="2 6"')
    yield f'<path d="{path}" fill="none" stroke="{t["line"]}" stroke-width="1"/>'
    yield (f'<path class="draw" pathLength="1" d="{path}" fill="none" stroke="{t["ink"]}" '
           f'stroke-width="2.5" stroke-linejoin="round"/>')
    yield f'<g class="late"><circle cx="{px:.1f}" cy="{py:.1f}" r="4" fill="{t["bg"]}" stroke="{t["accent"]}" stroke-width="2"/>'
    yield text(px + 14, py + 5, f"OVERSHOOT {mp:.0f}%", 14, t["accent"], sp=1) + "</g>"
    yield text(x1, base - 14, "STEP RESPONSE / DAMPING 0.16", 14, t["sub"], anchor="end", sp=1)
    yield f'<circle class="dot" r="6" fill="{t["accent"]}"/>'


def section(i, name):
    def draw(t):
        yield rule(0, 1, W, 1, t["line"])
        yield text(0, 44, f"{i:02d} —", 18, t["sub"], sp=2)
        yield text(78, 45, name, 27, t["ink"], sp=6)
    return draw


def tools_layout():
    x, y, out = 0, 0, []
    for s in CFG["tools"]:
        w = width(s, 17, sp=.5) + 36
        if x + w > W - 1:
            x, y = 0, y + 52
        out.append((x, y, w, s))
        x += w + 11
    return out, y + 41


def tools(t):
    for x, y, w, s in tools_layout()[0]:
        yield f'<rect x="{x + .5:.1f}" y="{y + .5}" width="{w:.1f}" height="39" fill="none" stroke="{t["line"]}"/>'
        yield text(x + 18, y + 26, s, 17, t["ink"], sp=.5)


def terrain(total, days):
    def draw(t):
        ax, ay, top = 13.0, 5.4, 118
        first = min(days)
        start = first - dt.timedelta((first.weekday() + 1) % 7)
        peak = max(max(days.values()), 1)
        ox = 7 * ax + (W - 60 * ax) / 2
        cells = []
        for d, v in days.items():
            wk, wd = divmod((d - start).days, 7)
            cells.append((wk + wd, wk, wd, d, v))
        nz = sorted(v for v in days.values() if v) or [1]
        q = [nz[int(len(nz) * p)] for p in (.45, .75, .92)]

        def shade(hexc, k):
            c = [int(hexc[i:i + 2], 16) for i in (1, 3, 5)]
            return "#" + "".join(f"{max(0, min(255, round(a * k))):02x}" for a in c)

        for _, wk, wd, d, v in sorted(cells):
            bx, by = ox + (wk - wd) * ax, top + (wk + wd) * ay
            z = 2 if not v else 5 + 100 * math.sqrt(v / peak)
            c = t["ramp"][0 if not v else 1 + sum(v > e for e in q)]
            g = 1.0
            a, b = ax - g, ay - g * ay / ax
            yy = by - z
            P = lambda *p: " ".join(f"{m:.1f},{n:.1f}" for m, n in p)
            yield (f'<polygon fill="{shade(c, .86)}" points="{P((bx - a, yy), (bx, yy + b), (bx, by + b), (bx - a, by))}"/>'
                   f'<polygon fill="{shade(c, .7)}" points="{P((bx + a, yy), (bx, yy + b), (bx, by + b), (bx + a, by))}"/>'
                   f'<polygon fill="{c}" points="{P((bx, yy - b), (bx + a, yy), (bx, yy + b), (bx - a, yy))}"/>')
        # 手前の辺に月名
        seen = None
        for wk in range((max(days) - start).days // 7 + 1):
            d = start + dt.timedelta(wk * 7 + 6)
            if d.month != seen and (seen is not None or d.day <= 14):
                if d.month % 2 == 1 and wk < 51:
                    yield text(ox + (wk - 7) * ax - 4, top + (wk + 7) * ay + 16, d.strftime("%b").upper(), 14,
                               t["sub"], anchor="middle", sp=1)
            seen = d.month
        yield text(W, 60, f"{total:,}", 62, t["ink"], anchor="end", sp=1)
        yield text(W, 88, "CONTRIBUTIONS / LAST 12 MONTHS", 14, t["sub"], anchor="end", sp=1.2)
    return draw


def tiles(n_commits, days):
    best, now = streaks(days)
    bd = max(days, key=days.get)
    items = [("COMMITS", f"{n_commits:,}", "public repos"),
             ("STREAK", f"{best}", f"best, now {now}"),
             ("ACTIVE DAYS", f"{sum(v > 0 for v in days.values())}", f"of {len(days)} days"),
             ("BEST DAY", f"{days[bd]}", bd.strftime("%Y.%m.%d"))]

    def draw(t):
        w = W / 4
        yield rule(0, .5, W, .5, t["line"]) + rule(0, 139.5, W, 139.5, t["line"])
        for i, (k, v, s) in enumerate(items):
            x = i * w + (20 if i else 0)
            if i:
                yield rule(i * w, 0, i * w, 140, t["line"])
            yield text(x, 34, k, 15, t["sub"], sp=1.5)
            yield text(x - 2, 86, v, 46, t["ink"])
            yield text(x, 118, s, 15, t["sub"])
    return draw


def detail(langs, hours):
    def draw(t):
        tot = sum(langs.values()) or 1
        top = list(langs.items())[:6]
        yield text(0, 24, "LANGUAGES BY COMMIT", 15, t["sub"], sp=1.5)
        for i, (n, v) in enumerate(top):
            y = 62 + i * 32
            yield text(0, y, n, 17, t["ink"])
            yield f'<rect x="130" y="{y - 11}" width="190" height="9" fill="{t["faint"]}"/>'
            yield (f'<rect x="130" y="{y - 11}" width="{190 * v / top[0][1]:.1f}" height="9" '
                   f'fill="{t["accent"] if i == 0 else t["ink"]}"/>')
            yield text(386, y, f"{100 * v / tot:.0f}%", 17, t["sub"], anchor="end")
        x0, bw, base, m = 450, 16.25, 214, max(hours) or 1
        pk = hours.index(max(hours))
        yield text(x0, 24, "COMMIT CLOCK (JST)", 15, t["sub"], sp=1.5)
        yield text(W, 24, f"PEAK {pk:02d}:00", 15, t["accent"], anchor="end", sp=1)
        for h, v in enumerate(hours):
            bh = max(2, 158 * v / m)
            yield (f'<rect x="{x0 + h * bw:.1f}" y="{base - bh:.1f}" width="{bw - 4:.1f}" height="{bh:.1f}" '
                   f'fill="{t["accent"] if h == pk else t["ink"]}"/>')
        yield rule(x0, base + .5, W, base + .5, t["line"])
        for h in (0, 6, 12, 18):
            yield text(x0 + h * bw, base + 24, f"{h:02d}", 15, t["sub"])
        yield text(W - 4, base + 24, "24", 15, t["sub"], anchor="end")
    return draw


def badge(name, label, msg):
    (ROOT / "data" / f"badge-{name}.json").write_text(json.dumps(
        {"schemaVersion": 1, "label": label, "message": msg, "color": "0b8793", "labelColor": "161616"}), "utf-8")


def main():
    (ROOT / "assets").mkdir(exist_ok=True)
    total, days = calendar()
    n, langs, hours = commits()
    save("header", 440, "KAZUMA1112", header)
    for i, s in enumerate(CFG["sections"], 1):
        save(f"section-{s.lower()}", 62, s, section(i, s))
    save("tools", tools_layout()[1], ", ".join(CFG["tools"]), tools)
    save("terrain", 470, f"{total:,} contributions in the last 12 months", terrain(total, days))
    save("tiles", 140, "Commit stats", tiles(n, days))
    save("detail", 244, "Languages and commit hours", detail(langs, hours))
    best, now = streaks(days)
    badge("contributions", "contributions", f"{total:,} / year")
    badge("streak", "commit streak", f"{now} days")
    print(f"total={total} commits={n} streak={best}/{now} langs={langs}\nhours={hours}")


if __name__ == "__main__":
    main()
