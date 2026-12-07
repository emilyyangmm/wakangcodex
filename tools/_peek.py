import json
d = json.load(open("20_batches/ra_tune_015.json", encoding="utf-8"))
for c in d["cases"]:
    print("##", c["tag"])
    print(c["expr"])
    print()
