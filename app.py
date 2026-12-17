"""Review app: approve/reject proposals; approved ones write to the CRM.

Run:  streamlit run app.py
Nothing touches the CRM until a reviewer clicks Approve.
"""
import os, json, sqlite3, requests
from datetime import datetime
import streamlit as st

BASE = "https://analyst-assessment-production.up.railway.app/api/v1"
HEADERS = {"Authorization": f"Bearer {os.environ['CRM_KEY']}"}
DB = "decisions.db"

# ---------- storage ----------
def db():
    con = sqlite3.connect(DB)
    con.execute("""CREATE TABLE IF NOT EXISTS decisions(
        key TEXT PRIMARY KEY, decision TEXT, decided_at TEXT, proposal TEXT, result TEXT)""")
    return con

def record(p, decision, result=""):
    con = db()
    con.execute("INSERT OR REPLACE INTO decisions VALUES (?,?,?,?,?)",
                (p["key"], decision, datetime.now().isoformat(timespec="seconds"),
                 json.dumps(p), json.dumps(result)))
    con.commit(); con.close()

def decided():
    con = db()
    rows = {k: d for k, d in con.execute("SELECT key, decision FROM decisions")}
    con.close()
    return rows

# ---------- CRM writes ----------
def get_account(aid):
    r = requests.get(f"{BASE}/accounts/{aid}", headers=HEADERS, timeout=30)
    r.raise_for_status()
    d = r.json()
    return d.get("data", d)

def patch(aid, changes):
    r = requests.patch(f"{BASE}/accounts/{aid}", headers=HEADERS, json=changes, timeout=30)
    r.raise_for_status()
    return r.json()

def create(payload):
    r = requests.post(f"{BASE}/accounts", headers=HEADERS, json=payload, timeout=30)
    r.raise_for_status()
    d = r.json()
    d = d.get("data", d)
    return d["account_id"], d

def billing_lock(a):
    return (a.get("lifetime_revenue") or 0) > 0 and (a.get("outstanding_ar") or 0) > 0

def apply(p):
    kind, ch = p["kind"], p["changes"]
    if kind == "CREATE":
        new_id, _ = create(ch)
        return {"created": new_id}
    if kind == "CHOW":
        old = get_account(p["account_id"])                 # re-check SOP on live data
        if not billing_lock(old):
            raise RuntimeError("SOP check failed: account no longer has revenue AND AR; "
                               "re-run match.py (it should be a REPARENT now).")
        new_id, _ = create({**ch, "note": f"CHOW successor of {p['account_id']}"})
        patch(p["account_id"], {"chow_current_account": new_id})   # old account otherwise untouched
        return {"created": new_id, "old_linked": p["account_id"]}
    if kind == "REPARENT":
        live = get_account(p["account_id"])                # never re-parent a billing-locked account
        if billing_lock(live):
            raise RuntimeError("SOP: account has revenue AND AR; must be CHOW, not re-parent.")
    return {"patched": p["account_id"], "response": patch(p["account_id"], ch)}

# ---------- UI ----------
st.set_page_config(page_title="Bellhaven CRM review", layout="wide")
st.title("Bellhaven CRM review queue")

props = json.load(open("data/proposals.json", encoding="utf-8"))
done = decided()
queue = [p for p in props if p["key"] not in done]

c1, c2, c3 = st.columns(3)
c1.metric("Pending", len(queue))
c2.metric("Approved", sum(v == "approved" for v in done.values()))
c3.metric("Rejected", sum(v == "rejected" for v in done.values()))

kinds = sorted({p["kind"] for p in queue})
pick = st.multiselect("Show kinds", kinds, default=kinds)

for p in [q for q in queue if q["kind"] in pick]:
    with st.expander(f"[{p['kind']}] {p['title']}  ·  confidence: {p['confidence']}"):
        left, right = st.columns(2)
        left.markdown("**Proposed change**")
        left.json(p["changes"])
        right.markdown("**Evidence**")
        right.json(p["evidence"], expanded=False)
        b1, b2, _ = st.columns([1, 1, 4])
        if b1.button("Approve", key="a" + p["key"], type="primary"):
            try:
                res = apply(p)
                record(p, "approved", res)
                st.success(f"Written to CRM: {res}")
                st.rerun()
            except Exception as e:
                st.error(f"Not written: {e}")
        if b2.button("Reject", key="r" + p["key"]):
            record(p, "rejected")
            st.rerun()

with st.expander("Decision log"):
    con = db()
    for row in con.execute("SELECT decided_at, decision, key, result FROM decisions ORDER BY decided_at DESC"):
        st.write(row)
    con.close()
