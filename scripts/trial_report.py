import json

import pandas as pd

payload = json.load(open("web/public/data/us/historical_validation.json"))["point_in_time_experiment"]
print({key: value for key, value in payload.items() if key not in ("tracks", "universe_audit")})
print(payload.get("universe_audit"))
for track in payload.get("tracks", []):
    print(track["id"], {key: round(value, 4) for key, value in track["metrics"].items()}, "turnover", round(track["turnover"], 1))
print(json.dumps(payload.get("filing_experiment"), indent=1))
curves = {t["id"]: pd.Series({pd.Timestamp(r["date"]): r["portfolio_value"] for r in t["equity_curve"]}) for t in payload.get("tracks", [])}
yearly = pd.DataFrame(curves).ffill().resample("YE").last()
print((yearly / yearly.shift(1).fillna(1.0) - 1).round(3).to_string())
for track in payload.get("tracks", [])[2:]:
    for row in track["selection_history"][-6:]:
        print(track["id"], row["date"], [pick["ticker"] for pick in row["selected"]], row["cash_weight"])
