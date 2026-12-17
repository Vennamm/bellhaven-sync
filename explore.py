import json
from collections import Counter

accts = json.load(open("data/accounts.json", encoding="utf-8"))
print("FIELDS:", list(accts[0].keys()), "\n")
print("SAMPLE RECORD:\n", json.dumps(accts[0], indent=2), "\n")

ID = "account_id" if "account_id" in accts[0] else "id"
by_id = {a[ID]: a for a in accts}

print("FIELDS:", list(accts[0].keys()), "\n")
print("SAMPLE RECORD:\n", json.dumps(accts[0], indent=2), "\n")

parents = Counter(a.get("parent_id") for a in accts if a.get("parent_id"))
print("PARENTS (id, name, #children):")
for pid, n in parents.most_common():
    print(" ", pid, "|", by_id.get(pid, {}).get("name", "?? not in CRM"), "|", n)

print("\nSTATUS:", Counter(a.get("status") for a in accts))
print("\nNAMES CONTAINING 'bell':")
for a in accts:
    if "bell" in (a.get("name") or "").lower():
        print(" ", a[ID], "|", a["name"], "| parent:", a.get("parent_id"))