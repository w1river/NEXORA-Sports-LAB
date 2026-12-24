"""Coming UFC and boxing cards: our own list (fights.csv) joined with what Wikipedia has scheduled.
Pictures are only free ones of Wikimedia Commons, with their author and license, and only of a page about a fighter."""
import csv, datetime as dt, html, json, os, re, time, unicodedata, urllib.parse, urllib.request
from html.parser import HTMLParser

API = "https://en.wikipedia.org/w/api.php?format=json&formatversion=2&"
HERE = os.path.dirname(os.path.abspath(__file__))
FIGHTER = re.compile(r"box|mixed martial|martial art|kickbox|fighter|mma", re.I)
MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}


def ask(**query):
    request = urllib.request.Request(API + urllib.parse.urlencode(query), headers={"User-Agent": "NEXORA-calendars/1.0 (https://github.com/w1river/NEXORA-Sports-LAB)"})
    with urllib.request.urlopen(request, timeout=60) as answer:
        time.sleep(.3)
        return json.loads(answer.read(20_000_000))


def page(title):
    return ask(action="parse", page=title, prop="text", redirects=1)["parse"]["text"]


def day_of(text):
    m = re.search(r"\b([A-Z][a-z]{2})[a-z]*\.? (\d{1,2}), (20\d\d)\b", text)
    if m and m[1].lower() in MONTHS:
        return dt.date(int(m[3]), MONTHS[m[1].lower()], int(m[2]))
    m = re.search(r"\b(\d{1,2}) ([A-Z][a-z]{2})[a-z]* (20\d\d)\b", text)
    return dt.date(int(m[3]), MONTHS[m[2].lower()], int(m[1])) if m and m[2].lower() in MONTHS else None


class Parts(HTMLParser):
    """Rows of the tables as cells of (text, first link), and the items of the lists."""
    def __init__(self, text):
        super().__init__()
        self.rows, self.items, self.row, self.cell, self.item, self.skip = [], [], None, None, None, 0
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("style", "script", "sup"):
            self.skip += 1
        elif tag == "tr":
            self.row = []
            self.rows.append(self.row)
        elif tag in ("td", "th") and self.row is not None:
            self.cell = ["", ""]
            self.row.append(self.cell)
        elif tag == "li":
            self.item = [""]
            self.items.append(self.item)
        elif tag == "a" and self.cell is not None and not self.cell[1] and attrs.get("href", "").startswith("/wiki/"):
            self.cell[1] = attrs.get("title", "")

    def handle_endtag(self, tag):
        if tag in ("style", "script", "sup"):
            self.skip = max(0, self.skip - 1)
        elif tag in ("td", "th"):
            self.cell = None
        elif tag == "li":
            self.item = None

    def handle_data(self, data):
        if self.skip:
            return
        if self.cell is not None:
            self.cell[0] += data
        elif self.item is not None:
            self.item[0] += data


def clean(text):
    text = re.sub(r"\([^)]*\)|\[[^\]]*]", " ", html.unescape(text)).replace("|", " ")
    return re.sub(r"\s+", " ", text).strip(" .,")


def main_event(text):
    """The first bout of the card, or of the bouts announced when there is no card yet."""
    parts = Parts(text)
    for row in parts.rows:
        cells = [c[0].strip() for c in row]
        for i, c in enumerate(cells):
            if c in ("vs.", "vs") and 0 < i < len(cells) - 1:
                return clean(cells[i - 1]), clean(cells[i + 1])
    for (text,) in parts.items:
        m = re.search(r"bout:\s*(.+?)\s+vs\.?\s+(.+)", text)
        if m:
            return clean(m[1]), clean(m[2])
    return None


def ufc(today):
    out = []
    for row in Parts(page("List of UFC events")).rows:
        if len(row) < 3 or "UFC" not in row[0][0]:
            continue
        day = day_of(row[1][0])
        if not day or day < today:
            continue
        name = clean(row[0][0])
        two = re.search(r":\s*(.+?) vs\.? (.+?)(?: \d)?$", name)
        a, b = (two[1], two[2]) if two else ("", "")
        try:
            a, b = main_event(page(row[0][1] or name)) or (a, b)
        except Exception as problem:
            print("  no page for", name, problem)
        place = clean(row[3][0]).split(",")[0] if len(row) > 3 else ""
        out.append([day.isoformat(), "ufc", name.split(":")[0], a, b, place])
    return out


def boxing(today):
    out = []
    for year in {today.year, today.year + 1}:
        members = ask(action="query", list="categorymembers", cmtitle=f"Category:{year} boxing matches", cmlimit=100, cmnamespace=0)["query"]["categorymembers"]
        # This year's are nearly all past: only the newest pages are worth reading.
        for m in members if year > today.year else []:
            two = re.match(r"(.+?) vs\.? (.+?)(?: [IVX]+)?$", re.sub(r"\s*\([^)]*\)$", "", m["title"]))
            if not two:
                continue
            for row in Parts(page(m["title"])).rows:
                if row and row[0][0].strip() == "Date" and len(row) > 1:
                    day = day_of(row[1][0])
                    if day and day >= today:
                        out.append([day.isoformat(), "boxing", "Boxing", clean(two[1]), clean(two[2]), ""])
                    break
    return out


def last(name):
    plain = "".join(c for c in unicodedata.normalize("NFD", name) if not unicodedata.combining(c)).lower()
    words = [w for w in re.findall(r"[a-z]+", plain) if w not in ("jr", "sr", "ii", "iii")]
    return words[-1] if words else ""


def join(own, found):
    """Ours first. Wikipedia adds what is missing, and corrects the main event of a UFC card."""
    out = [list(f) for f in own]
    for f in found:
        day = dt.date.fromisoformat(f[0])
        same = None
        for o in out:
            if o[1] != f[1] or abs((dt.date.fromisoformat(o[0]) - day).days) > 1:
                continue
            if f[1] == "ufc" or {last(o[3]), last(o[4])} == {last(f[3]), last(f[4])}:
                same = o
                break
        if same is None:
            out.append(list(f))
        elif f[1] == "ufc" and f[3] and f[4]:
            if {last(same[3]), last(same[4])} != {last(f[3]), last(f[4])}:
                same[3], same[4] = f[3], f[4]
            if re.search(r"\d", f[2]) and "Night" not in f[2]:
                same[2] = f[2]
    return sorted(out)


def portrait(name, kind, memory={}):
    """Address, author and license of a free picture, or three blanks."""
    if not name:
        return ["", ""]
    if name not in memory:
        memory[name] = ["", ""]
        for title in (name, name + (" (fighter)" if kind == "ufc" else " (boxer)")):
            pages = ask(action="query", titles=title, redirects=1, prop="pageimages|description", piprop="thumbnail|name", pithumbsize=330, pilicense="free")["query"]["pages"]
            p = pages[0] if pages else {}
            if not p.get("thumbnail") or not FIGHTER.search(p.get("description", "")):
                continue
            file = ask(action="query", titles="File:" + p["pageimage"], prop="imageinfo", iiprop="extmetadata")["query"]["pages"][0]
            meta = (file.get("imageinfo") or [{}])[0].get("extmetadata", {})
            author = clean(re.sub(r"<[^>]+>", "", meta.get("Artist", {}).get("value", "")))[:60]
            license_ = clean(meta.get("LicenseShortName", {}).get("value", ""))
            url = p["thumbnail"]["source"]
            if license_ and re.match(r"https://(?:upload|thumb)\.wikimedia\.org/", url) and "|" not in url:
                memory[name] = [url, f"{author or 'Wikimedia Commons'}, {license_}"]
                break
    return memory[name]


def collect(today, online=True):
    with open(os.path.join(HERE, "fights.csv"), encoding="utf-8") as own:
        rows = [[r[k].strip().replace("|", " ") for k in ("day", "kind", "event", "a", "b", "place")] for r in csv.DictReader(own)]
    if online:
        for source in (ufc, boxing):
            try:
                found = source(today)
                print(" ", source.__name__, len(found))
                rows = join(rows, found)
            except Exception as problem:
                print(" ", source.__name__, "not read:", problem)
    lines = []
    for r in sorted(rows):
        if r[0] < (today - dt.timedelta(days=1)).isoformat():
            continue
        faces = []
        for name in r[3:5]:
            try:
                faces.append(portrait(name, r[1]) if online else ["", ""])
            except Exception as problem:
                print("  no picture for", name, problem)
                faces.append(["", ""])
        lines.append("|".join(r + [faces[0][0], faces[1][0], faces[0][1], faces[1][1]]))
    if not lines or any(l.count("|") != 9 for l in lines):
        raise ValueError("no fights")
    return lines
