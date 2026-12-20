import sys, json
sys.path.insert(0, "/tmp/work/apps/web/harness/fixtures")
from _api import client
api = client()
status, out = api.call("POST", "/medications", {
    "trade_name": "Amoxicillin Trihydrate 500mg Capsules Extra Strength Pack",
    "trade_name_ar": "أموكسيسيلين تريهيدرات ٥٠٠ ملغ كبسولات للاستخدام الفموي للبالغين والأطفال",
    "scientific_name": "Amoxicillin trihydrate",
    "manufacturer": "SmithKline Beecham Pharmaceuticals Egypt for Manufacturing",
})
print("long med:", status, json.dumps(out)[:160])
