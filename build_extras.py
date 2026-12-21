#!/usr/bin/env python3
"""Build extras.m3u: free US ad-supported channels from the big FAST services.

Sources are the services' own public streams (Samsung TV Plus, Roku Channel, Plex, Pluto,
Tubi, Xumo, Vizio WatchFree+, LG Channels, Distro, and Free-TV's US list). This step only
normalizes and pre-filters them. The Cloudflare Worker applies Andrew's full lineup rules
(NAME_BLOCK, kids, religious, liberal news, shopping, non-English) and removes channels the
main iptv-org lineup already has.

Priority decides which copy of a channel survives when several services carry it.
"""

import os
import re
import sys
import urllib.request

B = "https://raw.githubusercontent.com/BuddyChewChew/app-m3u-generator/main/playlists"
SOURCES = [  # (service, url) in priority order
    ("samsung", f"{B}/samsungtvplus_us.m3u"),
    ("roku", f"{B}/roku_all.m3u"),
    ("pluto", f"{B}/plutotv_us.m3u"),
    ("plex", f"{B}/plex_us.m3u"),
    ("xumo", "https://www.apsattv.com/xumo.m3u"),
    ("vizio", "https://www.apsattv.com/vizio.m3u"),
    ("lg", "https://www.apsattv.com/uslg.m3u"),
    ("tubi", f"{B}/tubi_all.m3u"),
    ("distro", "https://www.apsattv.com/distro.m3u"),
    ("freetv", "https://raw.githubusercontent.com/Free-TV/IPTV/master/playlist.m3u8"),
]

# Source groups that never fit the lineup.
BAD_GROUP = re.compile(
    r"kid|famil|latin|espa[nñ]ol|spanish|en espa|religio|faith|inspir|shop|anime|cartoon|"
    r"animation|bollywood|hindi|k-?drama|korean|asian|arabic|french|german|italian|portug|"
    r"holiday|christmas|vod",
    re.I,
)
# Free-TV is worldwide: keep only its USA group.
FREETV_KEEP = {"USA"}

# Channel names that break the lineup rules before the Worker even sees them:
# non-English, kids and cartoons, and other countries' feeds.
BAD_NAME = re.compile(
    r"[áéíóúñçãõü¿¡]|\b(en espa\w*|espanol|deportes|novelas?|telenovelas?|cine|accion|"
    r"misterios?|terror|comedia|latino|latina|azteca|teve|rebelde|galanes|lucha|morbido|"
    r"peliculas?|mera mera|afro\w*|viki|k-?drama|korean|bollywood|desi|tamil|telugu|"
    r"moonbug|blippi|cocomelon|pink panther|looney|scooby|paw patrol|bluey|teletubbies|"
    r"care bears|strawberry shortcake|power rangers|pokemon|sonic|transformers|"
    r"spongebob|garfield|smurfs?|cartoons?|toons?|kids?|kidz|junior|baby|"
    r"australia|canada|uk|india|philippines?|africa|nigeria|ghana|caribbean)\b",
    re.I,
)
# Local stations: keep Dallas/Fort Worth, drop every other market.
LOCAL_SRC = re.compile(r"local", re.I)
CALLSIGN = re.compile(
    r"\b[KW][A-Z]{2,3}(-(TV|DT|LD|CD))?\b"
)  # case-sensitive on purpose
LOCAL_NAME = re.compile(
    r"fox local|\b(abc|nbc|cbs|fox|cw)\s?\d{1,2}\b|"
    r"\bnews ?\d{1,2}\b|\b(orlando|austin|houston|san antonio|phoenix|arizona|"
    r"atlanta|chicago|boston|denver|seattle|detroit|tampa|philadelphia|cleveland|"
    r"minneapolis|portland|sacramento|san diego|las vegas|charlotte|nashville|memphis|"
    r"kansas city|st\.? louis|pittsburgh|baltimore|milwaukee|indianapolis|columbus|"
    r"cincinnati|raleigh|new orleans|oklahoma|tulsa|albuquerque|salt lake|honolulu|"
    r"new york|los angeles|miami|bay area|san francisco|washington)",
    re.I,
)
DALLAS = re.compile(
    r"dallas|\bdfw\b|fort worth|north texas|\bKDFW|\bKXAS|\bWFAA|\bKTVT|\bKDAF|\bKERA",
    re.I,
)

# Map source categories and channel names onto Andrew's 17 Jellyfin groups.
GROUPS = [
    ("Weather", r"weather|accuweather|fox weather|weathernation|storm"),
    (
        "Fox & Conservative News",
        r"\bfox news|livenow from fox|newsmax|\boan\b|one america|real america|"
        r"\bfox nation|blaze|daily wire|gb news|talktv|salem|right side|lindell|first post",
    ),
    (
        "Dallas & Broadcast",
        r"dallas|\bdfw\b|fort worth|\bkdfw|\bkxas|\bwfaa|\bktvt|\bkdaf|\bkera|nbc 5|fox 4|wfaa",
    ),
    (
        "World & Business News",
        r"\bnews\b|bloomberg|cnbc|business|financ|\bbbc|reuters|sky news|"
        r"\bi24|euronews|scripps|cheddar|yahoo|newsnation|cbs news|court|politic|local now",
    ),
    (
        "Sports",
        r"sport|nfl|\bnba\b|nhl|\bmlb|golf|racing|motor|nascar|fight|boxing|\bmma|ufc|wwe|"
        r"wrestl|tennis|soccer|football|hockey|baseball|basketball|poker|fubo|stadium|outdoor sport|surf|"
        r"bowling|billiard|pickleball|olympic|strongman|ski",
    ),
    ("Weather", r"weather"),
    (
        "Computers & Tech",
        r"tech|gadget|gaming|\bgame|esport|science|space|nasa|cnet|engadget|computer",
    ),
    (
        "Music",
        r"music|\bmtv|vevo|stingray|country|jazz|rock|hits|\bpop\b|hip.?hop|\br&b|concert|"
        r"spa\b|relax|frequenc|lofi|lo-fi|ambient|classical|radio",
    ),
    (
        "Court & Crime",
        r"crime|court|cops|\bcsi|forensic|murder|mystery|detective|unsolved|police|"
        r"law & order|justice|investigat|dateline|48 hours|true crime|\bion\b",
    ),
    (
        "Reality TV",
        r"reality|real housew|survivor|big brother|bachelor|love island|kardashian|"
        r"pawn|storage wars|deadliest|hell'?s kitchen|kitchen nightmares|dance moms|top model|"
        r"million dollar|tiny house|swamp|gold rush|ink master|bar rescue|catfish|jersey shore|"
        r"\btlc\b|\ba&e\b|lifetime|bravo|e! |paternity|dr\.? phil|judge",
    ),
    (
        "Food, Home & Travel",
        r"food|cook|chef|kitchen|bake|tastemade|home|house|garden|diy|renov|"
        r"travel|tour|destination|hgtv|design|real estate|property|craft",
    ),
    (
        "Outdoors, Autos & Pets",
        r"outdoor|hunt|fish|wild|nature|animal|pet\b|pets|dog|cat|car\b|cars|"
        r"auto|motor trend|garage|truck|boat|wilderness|earth|ocean",
    ),
    (
        "Documentary & History",
        r"document|docu|history|histor|biograph|curiosity|smithsonian|pbs|"
        r"national geographic|nat geo|war\b|military|ancient|unexplained|paranormal|alien",
    ),
    (
        "Comedy & Classic TV",
        r"comedy|sitcom|classic|retro|laugh|funny|stand.?up|\b(70|80|90)s\b|"
        r"three's company|cheers|happy days|carol burnett|andy griffith|i love lucy|mash|m\*a\*s\*h|"
        r"family ties|columbo|matlock|murder she|perry mason|antenna|metv|decades|buzzr",
    ),
    ("Movies", r"movie|film|cinema|cine\b|flix|screen|hallmark|western"),
    (
        "Drama & Sci-Fi",
        r"drama|sci.?fi|fantasy|thriller|action|horror|supernatural|star trek|"
        r"doctor who|stargate|soap|telenovela",
    ),
    (
        "Entertainment & Games",
        r"game show|gameshow|\bgames?\b|entertain|celebrit|talk|variety|"
        r"tv land|hollywood|award|fashion|lifestyle|wedding",
    ),
]
GROUP_RE = [(g, re.compile(p, re.I)) for g, p in GROUPS]


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "bluffview-extras/1.0"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read().decode("utf-8", "replace")


def attr(inf, k):
    m = re.search(k + r'="([^"]*)"', inf)
    return m.group(1) if m else ""


def norm(s):
    s = s.lower()
    s = re.sub(
        r"\((united states|us|usa|uk|canada|australia|\d{3,4}p|[^)]*geo[^)]*)\)", "", s
    )
    s = re.sub(r"\[[^\]]*\]", "", s)
    s = re.sub(
        r"\b(hd|sd|uhd|4k|east|west|tv channel|channel|network|the|tv|pluto tv|by pluto tv|"
        r"us|usa|on plex|plex|xumo|samsung|roku|tubi|lg|fast|live|24/7)\b",
        "",
        s,
    )
    s = s.replace("&", "and").replace("Ⓢ", "").replace("Ⓖ", "").replace("Ⓨ", "")
    return re.sub(r"[^a-z0-9+]", "", s)


def pick_group(src_group, name):
    for text in (name, src_group):
        for g, rx in GROUP_RE:
            if text and rx.search(text):
                return g
    return "Entertainment & Games"


def parse(text):
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        if not lines[i].startswith("#EXTINF"):
            i += 1
            continue
        inf, extra, j = lines[i], [], i + 1
        while j < len(lines) and (not lines[j].strip() or lines[j].startswith("#")):
            if lines[j].startswith(("#EXTVLCOPT:", "#KODIPROP:", "#EXTHTTP:")):
                extra.append(lines[j])
            j += 1
        url = lines[j].strip() if j < len(lines) else ""
        i = j + 1
        if url.startswith("http"):
            yield inf, extra, url


def main():
    seen, rows, stats = set(), [], {}
    for svc, url in SOURCES:
        try:
            text = fetch(url)
        except Exception as e:
            log(svc, "fetch failed", e)
            stats[svc] = "fetch failed"
            continue
        kept = total = 0
        for inf, extra, link in parse(text):
            total += 1
            name = inf.rsplit(",", 1)[1].strip()
            if svc == "lg":
                name = re.sub(r"^\d+\s+", "", name)
            name = re.sub(r"\s*[ⓈⒼⓎ]\s*", " ", name).strip().replace('"', "'")
            grp = attr(inf, "group-title")
            if svc == "freetv" and grp not in FREETV_KEEP:
                continue
            if grp and BAD_GROUP.search(grp):
                continue
            if "Geo-blocked" in name or "Not 24/7" in name:
                continue
            if BAD_NAME.search(name):
                continue
            is_local = (
                LOCAL_SRC.search(grp)
                or LOCAL_NAME.search(name)
                or CALLSIGN.search(name)
            )
            if is_local and not DALLAS.search(name):
                continue
            key = norm(name)
            if not key or key in seen:
                continue
            seen.add(key)
            tid = attr(inf, "tvg-id") or f"{svc}.{key}"
            logo = attr(inf, "tvg-logo")
            ua = attr(inf, "http-user-agent")
            head = f'#EXTINF:-1 tvg-id="{tid}" tvg-name="{name}"'
            if logo:
                head += f' tvg-logo="{logo}"'
            if ua:
                head += f' http-user-agent="{ua}"'
            head += f' group-title="{pick_group(grp, name)}" x-source="{svc}",{name}'
            rows.append((name.lower(), [head, *extra, link]))
            kept += 1
        stats[svc] = f"{kept}/{total}"
    rows.sort()
    out = ["#EXTM3U"]
    for _, block in rows:
        out.extend(block)
    open(os.environ.get("OUT", "extras.m3u"), "w").write("\n".join(out) + "\n")
    log("extras:", len(rows), "channels", stats)


if __name__ == "__main__":
    main()
