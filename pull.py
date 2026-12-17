import os, json, requests
from datetime import datetime

BASE = "https://analyst-assessment-production.up.railway.app/api/v1"
HEADERS = {"Authorization": f"Bearer {os.environ['CRM_KEY']}"}
PAGE_SIZE = 50

def get_all(endpoint):
    rows, page = [], 1
    while True:
        r = requests.get(f"{BASE}/{endpoint}", headers=HEADERS,
                         params={"page": page, "page_size": PAGE_SIZE}, timeout=30)
        r.raise_for_status()
        data = r.json()
        if page == 1:
            print(f"{endpoint} response shape:",
                  list(data.keys()) if isinstance(data, dict) else "plain list")
        items = data if isinstance(data, list) else (
            data.get("items") or data.get("results") or data.get("data") or [])
        rows += items
        if len(items) < PAGE_SIZE:
            break
        page += 1
    return rows

if __name__ == "__main__":
    os.makedirs("data", exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    for ep in ["accounts", "contacts"]:
        rows = get_all(ep)
        for path in (f"data/{ep}.json", f"data/{ep}_{stamp}.json"):
            with open(path, "w", encoding="utf-8") as f:
                json.dump(rows, f, indent=2)
        print(f"{ep}: saved {len(rows)} records")

    me = requests.get(f"{BASE}/me", headers=HEADERS, timeout=30).json()
    print("me:", json.dumps(me, indent=2))