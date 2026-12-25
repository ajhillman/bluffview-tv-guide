#!/usr/bin/env python3
"""Build the Bluffview TV guide: one XMLTV file where every program has an image.

For each channel in the curated playlist, pick the guide source with the most program
images, rename its programs to the playlist's channel id, and fall back to the channel
logo when a program has no image. Channels no guide covers get 1-hour placeholder
blocks with the channel logo, so the guide is never blank.
"""

import datetime as dt
import gzip
import io
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from xml.sax.saxutils import escape, quoteattr

PLAYLIST = os.environ.get(
    "PLAYLIST_URL", "https://bluffview-tv-playlist.ajhillman.workers.dev/"
)
FALLBACK = "https://raw.githubusercontent.com/ajhillman/bluffview-tv-guide/main/fallback.png"
CACHE = os.environ.get("EPG_CACHE", "/tmp/epgsrc")
SOURCES = {
    "pluto": "https://i.mjh.nz/PlutoTV/all.xml.gz",
    "roku": "https://i.mjh.nz/Roku/all.xml.gz",
    "samsung": "https://i.mjh.nz/SamsungTVPlus/us.xml.gz",
    "us2": "https://epgshare01.online/epgshare01/epg_ripper_US2.xml.gz",
    "locals": "https://epgshare01.online/epgshare01/epg_ripper_US_LOCALS1.xml.gz",
    "ca2": "https://epgshare01.online/epgshare01/epg_ripper_CA2.xml.gz",
    "uk1": "https://epgshare01.online/epgshare01/epg_ripper_UK1.xml.gz",
    "au1": "https://epgshare01.online/epgshare01/epg_ripper_AU1.xml.gz",
    "kanya": "https://epg.kanya.io/us/guide.xml.gz",
    "tubi": "https://raw.githubusercontent.com/BuddyChewChew/app-m3u-generator/main/playlists/tubi_epg.xml",
}
# Channels whose stream is a network affiliate map to that station's local guide.
CALLSIGN = re.compile(r"\b([KW][A-Z]{2,3})(?:-(?:TV|DT|CD|LD))?\b")
# Hand-checked matches for channels whose names differ between playlist and guides.
MANUAL = {
    "ABC": ("us2", "ABC.National.Feed.us2"),
    "PBS": ("locals", "KERA-DT.us_locals1"),
    "TCM": ("us2", "Turner.Classic.Movies.HD.us2"),
    "TNT (United States) West": ("us2", "TNT.HD.(Pacific).us2"),
    "Reelz": ("us2", "ReelzChannel.HD.us2"),
    "Lifetime Movies": ("us2", "LMN.HD.us2"),
    "ION TV": ("us2", "ION.Television.HD.us2"),
    "Sony Movies (United States)": ("us2", "Sony.Movie.Channel.HD.us2"),
    "Story Television WCIU-TV": ("us2", "Story.us2"),
    "Retro TV": ("us2", "RETRO.us2"),
    "Fox News Radio": ("us2", "Fox.News.Channel.HD.us2"),
}


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def fetch(name, url):
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, name + ".xml.gz")
    if not os.path.exists(path) or os.environ.get("REFRESH"):
        req = urllib.request.Request(url, headers={"User-Agent": "bluffview-epg/1.0"})
        with urllib.request.urlopen(req, timeout=300) as r, open(path, "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
    return path


def open_xml(path):
    raw = open(path, "rb").read(2)
    return gzip.open(path, "rb") if raw == b"\x1f\x8b" else open(path, "rb")


def norm(s):
    s = s.lower()
    s = re.sub(r"\((united states|us|usa|uk|canada|australia)\)", "", s)
    s = re.sub(
        r"\b(hd|sd|uhd|4k|east|tv channel|channel|network|the|pluto tv|by pluto tv|us|usa)\b",
        "",
        s,
    )
    s = s.replace("&", "and")
    return re.sub(r"[^a-z0-9+]", "", s)


def read_playlist():
    req = urllib.request.Request(PLAYLIST, headers={"User-Agent": "bluffview-epg/1.0"})
    text = urllib.request.urlopen(req, timeout=120).read().decode("utf-8", "replace")
    chans = []
    for line in text.splitlines():
        if not line.startswith("#EXTINF"):
            continue
        tid = (re.search(r'tvg-id="([^"]*)"', line) or [None, ""])[1]
        logo = (re.search(r'tvg-logo="([^"]*)"', line) or [None, ""])[1]
        name = line.rsplit(",", 1)[1].strip()
        if tid:
            chans.append({"id": tid, "name": name, "logo": logo})
    return chans


def scan(name, path):
    """Return {channel_id: [display names, programmes, programmes with image]}."""
    stats = defaultdict(lambda: [[], 0, 0])
    for _, el in ET.iterparse(open_xml(path), events=("end",)):
        if el.tag == "channel":
            stats[el.get("id")][0] = [d.text or "" for d in el.findall("display-name")]
            el.clear()
        elif el.tag == "programme":
            s = stats[el.get("channel")]
            s[1] += 1
            if el.find("icon") is not None:
                s[2] += 1
            el.clear()
    return stats


def main():
    chans = read_playlist()
    log("playlist channels", len(chans))
    paths = {k: fetch(k, u) for k, u in SOURCES.items()}
    # Optional: a guide grabbed with iptv-org/epg for channels no other source covers.
    # Its channel ids are already the playlist ids (see build_iptvorg_channels.py).
    extra = os.environ.get("IPTVORG")
    if extra and os.path.exists(extra) and os.path.getsize(extra) > 0:
        paths["iptvorg"] = extra
    stats = {k: scan(k, p) for k, p in paths.items()}
    log("scanned", {k: len(v) for k, v in stats.items()})

    by_name = defaultdict(list)
    for src, st in stats.items():
        for cid, (names, p, i) in st.items():
            if p == 0:
                continue
            for n in names + [cid]:
                if norm(n):
                    by_name[norm(n)].append((i / p, p, src, cid))

    chosen = {}  # (src, src_channel) -> list of playlist ids
    plan = {}
    for c in chans:
        cands = []
        if c["name"] in MANUAL:
            src, cid = MANUAL[c["name"]]
            v = stats[src].get(cid)
            if v and v[1]:
                cands.append((v[2] / v[1] + 1, v[1], src, cid))
        # Channels from extras.m3u keep their service's own ID, which matches that service's guide.
        for src in ("pluto", "kanya", "samsung", "roku", "tubi", "iptvorg"):
            v = stats.get(src, {}).get(c["id"])
            if v and v[1]:
                cands.append((v[2] / v[1], v[1], src, c["id"]))
        feed = c["id"].split("@")[1] if "@" in c["id"] else ""
        for call in set(CALLSIGN.findall(feed + " " + c["name"])):
            for suffix in ("-DT.us_locals1", "-TV.us_locals1", ".us_locals1"):
                v = stats["locals"].get(call + suffix)
                if v and v[1]:
                    cands.append((v[2] / v[1] + 0.5, v[1], "locals", call + suffix))
                    break
        cands += by_name.get(norm(c["name"]), [])
        if cands:
            best = max(cands, key=lambda x: (x[0], x[1]))
            plan[c["id"]] = best
            chosen.setdefault((best[2], best[3]), []).append(c["id"])

    # List the channels no guide covers, so the iptv-org/epg grab can target only those.
    if os.environ.get("UNCOVERED_OUT"):
        with open(os.environ["UNCOVERED_OUT"], "w", encoding="utf-8") as f:
            f.write("".join(c["id"] + "\n" for c in chans if c["id"] not in plan))

    # Fill missing channel logos from iptv-org's logo database (largest image per channel).
    import json
    try:
        lj = json.load(urllib.request.urlopen(urllib.request.Request(
            "https://iptv-org.github.io/api/logos.json", headers={"User-Agent": "bluffview-epg/1.0"}), timeout=120))
        best_logo = {}
        for L in lj:
            k = L.get("channel")
            if k and (k not in best_logo or (L.get("width") or 0) > best_logo[k][0]):
                best_logo[k] = ((L.get("width") or 0), L["url"])
        for c in chans:
            if not c["logo"]:
                b = best_logo.get(c["id"].split("@")[0])
                if b:
                    c["logo"] = b[1]
    except Exception as e:
        log("logo lookup failed", e)
    for c in chans:
        if not c["logo"]:
            c["logo"] = FALLBACK
    logos = {c["id"]: c["logo"] for c in chans}
    names = {c["id"]: c["name"] for c in chans}
    covered = set()
    out = io.BytesIO()
    gz = gzip.GzipFile(fileobj=out, mode="wb", compresslevel=6)
    w = lambda s: gz.write(s.encode("utf-8"))
    w(
        '<?xml version="1.0" encoding="UTF-8"?>\n<tv generator-info-name="bluffview-epg">\n'
    )
    for c in chans:
        w(
            f'<channel id={quoteattr(c["id"])}><display-name>{escape(c["name"])}</display-name>'
        )
        if c["logo"]:
            w(f'<icon src={quoteattr(c["logo"])}/>')
        w("</channel>\n")

    total = with_img = 0
    want = defaultdict(dict)
    for (src, cid), ids in chosen.items():
        want[src][cid] = ids
    for src, m in want.items():
        for _, el in ET.iterparse(open_xml(paths[src]), events=("end",)):
            if el.tag != "programme":
                if el.tag == "channel":
                    el.clear()
                continue
            ids = m.get(el.get("channel"))
            if ids:
                for pid in ids:
                    el.set("channel", pid)
                    icon = el.find("icon")
                    added = None
                    if icon is None and logos.get(pid):
                        added = ET.SubElement(el, "icon", {"src": logos[pid]})
                    if el.find("icon") is not None:
                        with_img += 1
                    total += 1
                    covered.add(pid)
                    w(ET.tostring(el, encoding="unicode") + "\n")
                    if added is not None:
                        el.remove(added)
            el.clear()

    # Placeholder blocks for channels with no guide, so every slot shows a title and image.
    now = dt.datetime.now(dt.timezone.utc).replace(minute=0, second=0, microsecond=0)
    fmt = lambda t: t.strftime("%Y%m%d%H%M%S +0000")
    for c in chans:
        if c["id"] in covered:
            continue
        for h in range(-2, 72):
            a, b = now + dt.timedelta(hours=h), now + dt.timedelta(hours=h + 1)
            w(
                f'<programme start="{fmt(a)}" stop="{fmt(b)}" channel={quoteattr(c["id"])}>'
                f'<title>{escape(c["name"])}</title><desc>Live programming on {escape(c["name"])}.</desc>'
            )
            if c["logo"]:
                w(f'<icon src={quoteattr(c["logo"])}/>')
            w("</programme>\n")
            total += 1
            with_img += 1 if c["logo"] else 0
    w("</tv>\n")
    gz.close()
    data = out.getvalue()
    no_logo = [c["name"] for c in chans if not c["logo"]]
    log(
        f"guide: {len(covered)} channels from guides, {len(chans) - len(covered)} placeholders, "
        f"{with_img}/{total} programs with image, {len(data) // 1024} KB, channels without logo: {no_logo}"
    )
    open(os.environ.get("OUT", "epg.xml.gz"), "wb").write(data)


if __name__ == "__main__":
    main()
