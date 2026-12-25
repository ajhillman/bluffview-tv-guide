#!/usr/bin/env python3
"""Write an iptv-org/epg channels file for playlist channels that no guide source covers.

Usage: build_iptvorg_channels.py <epg repo sites dir> <uncovered ids file> <output channels.xml>

Each uncovered playlist channel is looked up by its iptv-org id in the grabber's site
channel lists. One English-language site is picked per channel, and the playlist id is
written as the xmltv_id so the grabbed guide lines up with the playlist with no renaming.
"""

import glob
import os
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from xml.sax.saxutils import escape, quoteattr

# Sites tried first, best first. Any other English-language site comes after these.
# i.mjh.nz is left out: build_epg.py already reads those guides directly.
PREFERRED = [
    "plex.tv",
    "xumo.tv",
    "distro.tv",
    "watchyour.tv",
    "watch.whaletvplus.com",
    "tvtv.us",
    "tvguide.com",
    "directv.com",
]
SKIP = {"i.mjh.nz"}


def main():
    sites_dir, uncovered_file, out = sys.argv[1:4]
    uncovered = [l.strip() for l in open(uncovered_file, encoding="utf-8") if l.strip()]
    by_id = defaultdict(list)
    by_base = defaultdict(list)
    for f in sorted(glob.glob(os.path.join(sites_dir, "*", "*.channels.xml"))):
        try:
            root = ET.parse(f).getroot()
        except ET.ParseError:
            continue
        for ch in root.iter("channel"):
            x, site = ch.get("xmltv_id"), ch.get("site")
            if not x or not site or site in SKIP or ch.get("lang") != "en":
                continue
            entry = (site, ch.get("site_id") or "", (ch.text or "").strip())
            by_id[x].append(entry)
            by_base[x.split("@")[0]].append(entry)

    def rank(e):
        return (PREFERRED.index(e[0]) if e[0] in PREFERRED else len(PREFERRED), e[0])

    lines, used = [], defaultdict(int)
    for pid in uncovered:
        base = pid.split("@")[0]
        if "." not in base:
            continue  # not an iptv-org id (Pluto, Roku and similar keep their own ids)
        cands = by_id.get(pid) or by_id.get(base) or by_base.get(base)
        if not cands:
            continue
        site, site_id, name = min(cands, key=rank)
        used[site] += 1
        lines.append(
            f"  <channel site={quoteattr(site)} lang=\"en\" xmltv_id={quoteattr(pid)} "
            f"site_id={quoteattr(site_id)}>{escape(name or pid)}</channel>"
        )
    with open(out, "w", encoding="utf-8") as fh:
        fh.write('<?xml version="1.0" encoding="UTF-8"?>\n<channels>\n')
        fh.write("\n".join(lines))
        fh.write("\n</channels>\n")
    print(f"iptv-org/epg: {len(lines)} of {len(uncovered)} uncovered channels listed, by site {dict(used)}",
          file=sys.stderr)


if __name__ == "__main__":
    main()
