"""Fusionne les versions « ours » (:2) et « theirs » (:3) de docs/portal/glossary.json lors d'un conflit Git (union par terme)."""
import json, subprocess
def load(stage):
    return json.loads(subprocess.run(["git", "show", f":{stage}:docs/portal/glossary.json"], capture_output=True, text=True, check=True).stdout)
a, b = load(2), load(3)
seen = {g["term"].lower() for g in a}
a += [g for g in b if g["term"].lower() not in seen]
a.sort(key=lambda g: g["term"].lower())
open("docs/portal/glossary.json", "w", encoding="utf-8").write(json.dumps(a, ensure_ascii=False, indent=2) + "\n")
print(len(a), "termes")
