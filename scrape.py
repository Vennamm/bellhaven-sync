"""Scrape every Bellhaven community (directory pages + home page links)."""
import json, re, requests, html
from bs4 import BeautifulSoup
from urllib.parse import urljoin

SITE = "https://analyst-assessment-production.up.railway.app"
LABELS = ["address", "care offerings", "administrator", "phone"]

def soup(url):
    r = requests.get(url, timeout=30); r.raise_for_status()
    return BeautifulSoup(r.text, "html.parser")

def community_links(page):
    """All /communities/<slug> links on a page (not the ?page= ones)."""
    out = set()
    for a in page.find_all("a", href=True):
        href = urljoin(SITE, a["href"]).split("#")[0]
        if re.search(r"/communities/[^/?]+$", href):
            out.add(href)
    return out

def all_links():
    links = community_links(soup(SITE))            # home page (catches Findlay)
    n = 1
    while True:                                    # directory pages until none new
        found = community_links(soup(f"{SITE}/communities?page={n}"))
        if not found - links and n > 1:
            break
        links |= found; n += 1
        if n > 20: break                           # safety stop
    return sorted(links)

def parse_detail(url):
    page = soup(url)
    lines = [html.unescape(l.strip()) for l in page.get_text("\n").split("\n") if l.strip()]
    rec = {"url": url, "name": page.find("h1").get_text(strip=True)}
    for i, l in enumerate(lines):
        if l.lower() in LABELS:
            vals = []
            for nxt in lines[i+1:]:
                if nxt.lower() in LABELS or nxt.startswith("←"): break
                vals.append(nxt)
            rec[l.lower()] = vals
    street, cityline = (rec.get("address") or ["", ""])[:2]
    m = re.match(r"(.+),\s*([A-Z]{2})\s+(\d{5})", cityline)
    rec.update(street=street,
               city=m.group(1) if m else "", state=m.group(2) if m else "",
               zip=m.group(3) if m else "",
               care_offerings=rec.pop("care offerings", []),
               administrator=" ".join(rec.pop("administrator", [])),
               phone=" ".join(rec.pop("phone", [])))
    rec.pop("address", None)
    return rec

if __name__ == "__main__":
    links = all_links()
    print("community pages found:", len(links))
    locs = [parse_detail(u) for u in links]
    json.dump(locs, open("data/website.json", "w", encoding="utf-8"), indent=2)
    for l in locs:
        print(f"{l['name']} | {l['street']}, {l['city']}, {l['state']} {l['zip']} | "
              f"{l['phone']} | {', '.join(l['care_offerings'])}")