"""Append shadow-signal observations and mature forward-return outcomes.

This is an observation log, not a backtest: outcomes use subsequent scheduled
scan snapshots, so the sample is sparse and timing is approximate. No score
or trading decision is changed.
"""
from __future__ import annotations
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HORIZONS = {"4h": 4 * 3600, "24h": 24 * 3600, "72h": 72 * 3600}
TOLERANCE = 1.75

def _time(value: Any) -> datetime:
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)

def _direction(family: str, signal: dict[str, Any]) -> str | None:
    direction = str(signal.get("direction") or "").lower()
    if family == "squeeze":
        if "long-liquidation risk elevated" in direction:
            return "bearish"
        if "short-squeeze risk elevated" in direction:
            return "bullish"
    if direction in ("bullish divergence watch", "bullish"):
        return "bullish"
    if direction in ("bearish divergence watch", "bearish"):
        return "bearish"
    return None

def _read(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows=[]
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            row=json.loads(line)
            if isinstance(row,dict) and row.get("timestamp"):
                rows.append(row)
        except json.JSONDecodeError:
            continue
    return rows

def update_history(scan_path: str | Path, history_path: str | Path) -> dict[str, Any]:
    scan=json.loads(Path(scan_path).read_text(encoding="utf-8"))
    stamp=_time(scan["generated_at"])
    history_file=Path(history_path)
    rows=_read(history_file)
    timestamp=stamp.isoformat()
    if any(row.get("timestamp")==timestamp for row in rows):
        return build_summary(rows)
    assets={row.get("asset"):row for row in scan.get("assets",[]) if isinstance(row,dict)}
    shadow=(scan.get("shadow_signals") or {}).get("assets") or {}
    snapshot={"timestamp":timestamp,"assets":{}}
    for asset in ("BTC","ETH","SOL"):
        tech=assets.get(asset,{})
        price=tech.get("price_usd")
        if not isinstance(price,(int,float)) or price<=0:
            continue
        signals=shadow.get(asset,{})
        snapshot["assets"][asset]={"price_usd":float(price),"score":tech.get("score"),
            "signals":{family:{"status":(signals.get(family) or {}).get("status"),
                "direction":_direction(family,signals.get(family) or {}),
                "coverage":(signals.get(family) or {}).get("coverage")}
                for family in ("accumulation","squeeze","reversal")},
            "outcomes":{}}
    rows.append(snapshot)
    rows.sort(key=lambda row: row["timestamp"])
    # Mature each prior observation using the first later sample at/after target.
    for origin in rows:
        try: origin_time=_time(origin["timestamp"])
        except (ValueError,TypeError): continue
        for asset, record in (origin.get("assets") or {}).items():
            for horizon,seconds in HORIZONS.items():
                if horizon in record.get("outcomes",{}):
                    continue
                target=origin_time.timestamp()+seconds
                candidates=[]
                for later in rows:
                    later_time=_time(later["timestamp"]).timestamp()
                    if later_time < target: continue
                    elapsed=later_time-origin_time.timestamp()
                    if elapsed > seconds*TOLERANCE: continue
                    later_asset=(later.get("assets") or {}).get(asset,{})
                    future=later_asset.get("price_usd")
                    if isinstance(future,(int,float)) and future>0:
                        candidates.append((later_time,float(future)))
                if candidates:
                    observed_at,future=min(candidates,key=lambda item:item[0])
                    ret=(future/record["price_usd"]-1)*100
                    outcome={"forward_return_pct":round(ret,5),
                        "observed_at":datetime.fromtimestamp(observed_at,timezone.utc).isoformat(),
                        "elapsed_hours":round((observed_at-origin_time.timestamp())/3600,2)}
                    for family,signal in record["signals"].items():
                        direction=signal.get("direction")
                        if direction:
                            outcome.setdefault("directional",{})[family]={
                                "direction":direction,"hit":bool((ret>0) if direction=="bullish" else (ret<0))}
                    record.setdefault("outcomes",{})[horizon]=outcome
    history_file.parent.mkdir(parents=True,exist_ok=True)
    history_file.write_text("".join(json.dumps(row,separators=(",",":"))+"\n" for row in rows),encoding="utf-8")
    return build_summary(rows)

def build_summary(rows: list[dict[str,Any]]) -> dict[str,Any]:
    summary={"observations":len(rows),"assets":{},"horizons":list(HORIZONS),
        "method":"Forward returns use the first subsequent scheduled scan at/after each horizon (within 1.75× target). Sparse sampled observations, not intrabar paths or a backtest."}
    for asset in ("BTC","ETH","SOL"):
        items=[(row["timestamp"],(row.get("assets") or {}).get(asset,{})) for row in rows]
        result={"observations":len([1 for _,x in items if x.get("price_usd")]),"horizons":{}}
        for horizon in HORIZONS:
            returns=[]
            directional={}
            for _,item in items:
                outcome=(item.get("outcomes") or {}).get(horizon)
                if not outcome: continue
                returns.append(outcome["forward_return_pct"])
                for family,hit in (outcome.get("directional") or {}).items():
                    directional.setdefault(family,[]).append(bool(hit["hit"]))
            result["horizons"][horizon]={
                "matured":len(returns),
                "mean_forward_return_pct":round(sum(returns)/len(returns),4) if returns else None,
                "positive_return_pct":round(sum(x>0 for x in returns)/len(returns)*100,1) if returns else None,
                "directional":{family:{"samples":len(values),"hit_rate_pct":round(sum(values)/len(values)*100,1)}
                    for family,values in directional.items()}}
        summary["assets"][asset]=result
    return summary

if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument("--scan",default="data/scan.json")
    parser.add_argument("--history",default="data/signal_history.jsonl")
    parser.add_argument("--summary",default="data/signal_history_summary.json")
    args=parser.parse_args()
    summary=update_history(args.scan,args.history)
    Path(args.summary).write_text(json.dumps(summary,indent=2)+chr(10),encoding="utf-8")
    print(json.dumps(summary,indent=2))
