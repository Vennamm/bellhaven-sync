"""Match website locations to CRM accounts and write review proposals.

Reads:  data/website.json (from scrape.py) + live CRM accounts (via pull.get_all)
Writes: data/proposals.json  (nothing is written to the CRM here)
Skips:  proposals already approved/rejected in decisions.db (safe re-runs)
"""
import json, re, hashlib, html, sqlite3
from collections import Counter
from datetime import date
from difflib import SequenceMatcher
from pull import get_all

BELLHAVEN_ID = "0015QAPLGS3FVYEEEM"
MATCH_MIN = 0.35   # below this: no CRM account -> propose CREATE
CONFIDENT = 0.60   # at/above this: confident match (also used to spot duplicates)

# Website care offering -> CRM care_type. Check printed CRM values and adjust.
CARE_MAP = {
    "Short-Term Rehabilitation & Nursing": "Skilled Nursing",
    "Assisted Living": "Assisted Living",
    "Memory Support": "Memory Care",
}

# ---------- normalising ----------
ABBR = {"street": "st", "road": "rd", "avenue": "ave", "drive": "dr", "lane": "ln",
        "boulevard": "blvd", "court": "ct", "place": "pl", "north": "n", "south": "s",
        "east": "e", "west": "w", "northwest": "nw", "northeast": "ne",
        "southwest": "sw", "southeast": "se"}

def norm_street(s):
    words = re.sub(r"[^a-z0-9 ]", " ", (s or "").lower()).split()
    return " ".join(ABBR.get(w, w) for w in words)

def norm_name(s):
    s = html.unescape(s or "").lower().replace("&", " and ")
    for a, b in [("centre", "center"), ("healthcare", "health care"),
                 ("rehabilitation", "rehab")]:
        s = s.replace(a, b)
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return " ".join(w for w in s.split() if w not in {"the", "of", "at", "bellhaven"})

def digits(s):
    return re.sub(r"\D", "", s or "")[-10:]

# ---------- scoring ----------
def score(loc, acct):
    ev = {
        "street_zip": norm_street(loc["street"]) == norm_street(acct.get("billing_street"))
                      and loc["zip"] == (acct.get("billing_zip") or "")[:5],
        "phone": bool(digits(loc["phone"])) and digits(loc["phone"]) == digits(acct.get("phone")),
        "city_state": loc["city"].lower() == (acct.get("billing_city") or "").lower()
                      and loc["state"] == acct.get("billing_state"),
        "name_sim": round(SequenceMatcher(None, norm_name(loc["name"]),
                                          norm_name(acct.get("name"))).ratio(), 2),
    }
    total = 0.5 * ev["street_zip"] + 0.3 * ev["phone"] + 0.1 * ev["city_state"] + 0.3 * ev["name_sim"]
    return round(total, 2), ev

# ---------- helpers ----------
def is_resolved(a):
    """Accounts already handled: duplicates and CHOW'd old accounts."""
    return bool(a.get("duplicate_of_account")) or bool(a.get("chow_current_account"))

def has_billing_lock(a):
    """SOP: revenue history AND outstanding AR > 0 -> never re-parent, do CHOW."""
    return (a.get("lifetime_revenue") or 0) > 0 and (a.get("outstanding_ar") or 0) > 0

def field_diffs(loc, a):
    """Fields where the website disagrees with the CRM (website wins)."""
    d = {}
    if loc["name"].strip() != html.unescape(a.get("name") or "").strip():
        d["name"] = loc["name"]
    if norm_street(loc["street"]) != norm_street(a.get("billing_street")):
        d["billing_street"] = loc["street"]
    if loc["city"].lower() != (a.get("billing_city") or "").lower():
        d["billing_city"] = loc["city"]
    if loc["state"] != a.get("billing_state"):
        d["billing_state"] = loc["state"]
    if loc["zip"] != (a.get("billing_zip") or "")[:5]:
        d["billing_zip"] = loc["zip"]
    if digits(loc["phone"]) and digits(loc["phone"]) != digits(a.get("phone")):
        d["phone"] = loc["phone"]
    if a.get("status") == "Inactive":
        d["status"] = "Active"
    return d

def new_account_payload(loc):
    offers = loc.get("care_offerings") or []
    return {"name": loc["name"], "parent_id": BELLHAVEN_ID,
            "billing_street": loc["street"], "billing_city": loc["city"],
            "billing_state": loc["state"], "billing_zip": loc["zip"],
            "phone": loc["phone"],
            "care_type": CARE_MAP.get(offers[0], offers[0]) if offers else "",
            "status": "Active"}

def make_key(kind, target, changes):
    changes = {k: v for k, v in changes.items() if k != "note"}   # note text may vary
    raw = json.dumps({"kind": kind, "target": target, "changes": changes}, sort_keys=True)
    return hashlib.sha1(raw.encode()).hexdigest()[:12]

def decided_keys(db="decisions.db"):
    con = sqlite3.connect(db)
    con.execute("""CREATE TABLE IF NOT EXISTS decisions(
        key TEXT PRIMARY KEY, decision TEXT, decided_at TEXT, proposal TEXT, result TEXT)""")
    keys = {r[0] for r in con.execute("SELECT key FROM decisions")}
    con.close()
    return keys

def snap(a):
    keep = ["account_id", "name", "parent_name", "billing_street", "billing_city",
            "billing_state", "billing_zip", "phone", "care_type", "status",
            "lifetime_revenue", "outstanding_ar"]
    return {k: a.get(k) for k in keep}

# ---------- main ----------
def build():
    locs = json.load(open("data/website.json", encoding="utf-8"))
    accts = get_all("accounts")
    print("CRM care_type values:", Counter(a.get("care_type") for a in accts))

    parent_ids = {a.get("parent_id") for a in accts if a.get("parent_id")}
    pool = [a for a in accts if a["account_id"] not in parent_ids and not is_resolved(a)]

    proposals, confirmed, matched_ids = [], [], set()
    today = date.today().isoformat()

    for loc in locs:
        scored = sorted(((score(loc, a), a) for a in pool if a["account_id"] not in matched_ids),
                        key=lambda x: -x[0][0])
        best = scored[0] if scored else None
        ev_site = {"website": loc}

        if not best or best[0][0] < MATCH_MIN:                       # ---- no account
            ch = new_account_payload(loc)
            proposals.append({"kind": "CREATE", "target": loc["url"], "account_id": None,
                              "title": f"Create account: {loc['name']}",
                              "changes": ch, "confidence": "n/a",
                              "evidence": {**ev_site, "best_crm_candidate":
                                           snap(best[1]) if best else None,
                                           "best_score": best[0][0] if best else None}})
            continue

        # all strong matches -> duplicates if more than one
        strong = [(s, a) for s, a in scored if s[0] >= CONFIDENT] or [best]
        # survivor: billing history first, then Active, then already under Bellhaven, then score
        strong.sort(key=lambda x: ((x[1].get("lifetime_revenue") or 0) > 0,
                                   x[1].get("status") == "Active",
                                   x[1].get("parent_id") == BELLHAVEN_ID,
                                   x[0][0]), reverse=True)
        (s_score, s_ev), surv = strong[0]
        for _, a in strong:
            matched_ids.add(a["account_id"])
        conf = "high" if s_score >= CONFIDENT else "low"

        for (d_score, d_ev), dup in strong[1:]:                      # ---- duplicates
            ch = {"duplicate_of_account": surv["account_id"], "status": "Inactive",
                  "note": f"Duplicate of {surv['account_id']} ({surv['name']}); "
                          f"same location as {loc['url']} ({today})."}
            proposals.append({"kind": "DUPLICATE", "target": dup["account_id"],
                              "account_id": dup["account_id"],
                              "title": f"Mark duplicate: {dup['name']} -> {surv['name']}",
                              "changes": ch, "confidence": "high",
                              "evidence": {**ev_site, "duplicate": snap(dup), "survivor": snap(surv),
                                           "dup_match": d_ev, "survivor_match": s_ev}})

        diffs = field_diffs(loc, surv)
        wrong_parent = surv.get("parent_id") != BELLHAVEN_ID
        base_ev = {**ev_site, "crm": snap(surv), "match": s_ev, "score": s_score}

        if wrong_parent and has_billing_lock(surv):                   # ---- CHOW (SOP)
            ch = new_account_payload(loc)
            proposals.append({"kind": "CHOW", "target": surv["account_id"],
                              "account_id": surv["account_id"],
                              "title": f"CHOW: new Bellhaven account for {loc['name']} "
                                       f"(old under {surv.get('parent_name') or 'no parent'} kept)",
                              "changes": ch, "confidence": conf,
                              "evidence": {**base_ev, "sop": "revenue > 0 AND AR > 0: keep old "
                                           "account as-is, create new, link via chow_current_account"}})
        elif wrong_parent:                                            # ---- re-parent
            ch = {"parent_id": BELLHAVEN_ID, **diffs}
            proposals.append({"kind": "REPARENT", "target": surv["account_id"],
                              "account_id": surv["account_id"],
                              "title": f"Re-parent {surv['name']}: "
                                       f"{surv.get('parent_name') or 'no parent'} -> Bellhaven",
                              "changes": ch, "confidence": conf,
                              "evidence": {**base_ev, "sop": "no revenue history or no AR: "
                                           "re-parent existing account"}})
        elif diffs:                                                   # ---- field fix
            proposals.append({"kind": "UPDATE", "target": surv["account_id"],
                              "account_id": surv["account_id"],
                              "title": f"Update {surv['name']}: {', '.join(diffs)}",
                              "changes": diffs, "confidence": conf, "evidence": base_ev})
        else:
            confirmed.append({"website": loc["name"], "account_id": surv["account_id"],
                              "score": s_score})

    # ---- Bellhaven accounts not on the website
    for a in pool:
        if a.get("parent_id") == BELLHAVEN_ID and a["account_id"] not in matched_ids \
                and a.get("status") != "Needs Review":
            ch = {"status": "Needs Review",
                  "note": f"Not listed on Bellhaven website ({today}); ownership unconfirmed."}
            proposals.append({"kind": "NOT_ON_WEBSITE", "target": a["account_id"],
                              "account_id": a["account_id"],
                              "title": f"Flag {a['name']}: under Bellhaven but not on website",
                              "changes": ch, "confidence": "high",
                              "evidence": {"crm": snap(a)}})

    done = decided_keys()
    for p in proposals:
        p["key"] = make_key(p["kind"], p["target"], p["changes"])
    fresh = [p for p in proposals if p["key"] not in done]

    json.dump(fresh, open("data/proposals.json", "w", encoding="utf-8"), indent=2)
    json.dump(confirmed, open("data/confirmed.json", "w", encoding="utf-8"), indent=2)
    print(f"\nconfirmed (no change): {len(confirmed)}")
    print(f"proposals: {len(proposals)} total, {len(proposals)-len(fresh)} already decided, "
          f"{len(fresh)} new")
    print(Counter(p["kind"] for p in fresh))
    for p in fresh:
        print(f" [{p['kind']}] ({p['confidence']}) {p['title']}")

if __name__ == "__main__":
    build()
