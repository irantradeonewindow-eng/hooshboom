"""
Merge daily snapshots into ML-ready historical tables.

Outputs (data/history/):
  day_log.csv          one row per snapshot day + how it was classified
  observations.csv     panel: one row per (token, date)           -> time-series / hazard models
  listings_master.csv  one row per token: first/last seen, DOM, status, price path summary
  latest_snapshot.csv  active listings on the newest day + age/price-history features
  market_index.csv     daily market price-per-m2 index used to deflate prices

Key ideas
---------
* A day is only used to infer REMOVALS if its snapshot is "complete". Failed (0 / tiny) days are
  ignored entirely; partial days (scroll limit hit, or far fewer rows than usual) still prove that
  the listings they contain were alive, but they never prove that another listing disappeared.
* days_on_market is an OBSERVED age. Listings already present on the first snapshot are
  left-censored (their real age is unknown) and listings still active are right-censored.
* "Removed" = disappeared from the public list (sold, rented out, expired or deleted).
  Divar does not tell us which.
* Inflation: a daily market index (rolling median of price per m2) is computed so you can train
  on `ppsqm_rel` (price relative to the market that day) or `price_real` (deflated to day 0).
  Or pass a fixed daily inflation rate. The median index mixes inflation with changes in listing
  composition - treat it as noisy until you have several weeks of data.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

STATIC_COLS = [
    "title", "url", "district", "city", "phase", "neighborhood_or_complex", "area_sqm",
    "terrace_sqm", "bedrooms", "floor", "construction_status", "is_newly_built",
    "is_renovated", "is_shakhsi_saz", "is_maskan_mehr", "is_villaei", "has_sanad",
    "is_luxury", "is_takmil", "is_kham", "is_kam_vahed", "has_view", "is_southern",
    "is_furnished", "has_terrace", "is_non_apartment_ad", "area_missing", "bedrooms_missing",
]
OBS_COLS = ["token", "target", "date", "price", "price_per_sqm_million", "is_ladder", "sort_date"] + STATIC_COLS


# ----------------------------------------------------------------------------- loading
def load_observations(processed_dir: Path, metrics_dir: Path) -> pd.DataFrame:
    """Read every data/processed/listings_<date>.json into one long table."""
    frames: list[pd.DataFrame] = []
    for path in sorted(processed_dir.glob("listings_????-??-??.json")):
        date = path.stem.replace("listings_", "")
        rows = json.loads(path.read_text(encoding="utf-8"))
        if not rows:          # failed scrape day: contributes nothing
            continue
        df = pd.DataFrame(rows)
        df["date"] = date
        frames.append(df)
    if not frames:
        return pd.DataFrame(columns=OBS_COLS)
    obs = pd.concat(frames, ignore_index=True)
    obs = obs[obs["token"].notna()].copy()
    obs["date"] = pd.to_datetime(obs["date"])
    for c in OBS_COLS:
        if c not in obs.columns:
            obs[c] = np.nan
    obs["target"] = obs["target"].fillna("sadra")      # old captures had a single target
    obs["is_ladder"] = obs["is_ladder"].fillna(False).astype(int)
    obs["price"] = pd.to_numeric(obs["price"], errors="coerce")
    obs = obs.sort_values(["token", "date"]).drop_duplicates(["token", "date"], keep="last")
    return obs[OBS_COLS].reset_index(drop=True)


def read_complete_flags(metrics_dir: Path) -> dict[str, dict[str, bool | None]]:
    """{target or "*": {date: complete_flag}}"""
    flags: dict[str, dict[str, bool | None]] = {}
    for p in metrics_dir.glob("summary_*.json"):
        try:
            s = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        date = s.get("date", p.stem.replace("summary_", ""))
        flags.setdefault("*", {})[date] = s.get("complete")
        for t, v in (s.get("complete_by_target") or {}).items():
            flags.setdefault(t, {})[date] = v
    return flags


def classify_days(
    obs: pd.DataFrame,
    flags: dict[str, bool | None],
    min_listings: int = 10,
    min_ratio: float = 0.6,
) -> pd.DataFrame:
    """status: failed | partial | complete."""
    counts = obs.groupby("date")["token"].nunique().sort_index()
    rows, recent_complete = [], []
    for date, n in counts.items():
        flag = flags.get(date.strftime("%Y-%m-%d"))
        ref = float(np.median(recent_complete[-7:])) if recent_complete else None
        if n < min_listings:
            status = "failed"
        elif flag is False:
            status = "partial"
        elif flag is None and ref is not None and n < min_ratio * ref:
            status = "partial"
        else:
            status = "complete"
        if status == "complete":
            recent_complete.append(n)
        rows.append({"date": date, "n_listings": int(n), "reported_complete": flag, "status": status})
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------- market index
def build_market_index(obs: pd.DataFrame, daily_inflation: float | None = None) -> pd.DataFrame:
    dates = pd.Index(sorted(obs["date"].unique()), name="date")
    med = obs.groupby("date")["price_per_sqm_million"].median().reindex(dates)
    smooth = med.rolling(7, min_periods=1, center=False).median().ffill().bfill()
    idx = pd.DataFrame({"date": dates, "median_ppsqm_million": med.values, "smooth_ppsqm_million": smooth.values})
    day_n = (idx["date"] - idx["date"].min()).dt.days
    if daily_inflation is not None:
        idx["index"] = 100.0 * (1.0 + daily_inflation) ** day_n
    else:
        base = idx["smooth_ppsqm_million"].iloc[0] if len(idx) else np.nan
        idx["index"] = 100.0 * idx["smooth_ppsqm_million"] / base if base and not np.isnan(base) else np.nan
    return idx


# ----------------------------------------------------------------------------- main build
def _build_target(
    obs: pd.DataFrame,
    flags: dict[str, bool | None],
    min_listings: int,
    horizon_days: int,
    daily_inflation: float | None,
) -> dict[str, pd.DataFrame] | None:
    """History tables for ONE target (city / neighborhood): its own days, index, removals."""
    days = classify_days(obs, flags, min_listings=min_listings)
    usable = set(days.loc[days["status"] != "failed", "date"])
    complete_days = sorted(days.loc[days["status"] == "complete", "date"])
    obs = obs[obs["date"].isin(usable)].copy()           # failed days never count
    if obs.empty:
        return None

    first_day, last_day = obs["date"].min(), obs["date"].max()
    # Left-censoring is relative to the first COMPLETE snapshot: before it we have no full
    # picture of the market, so anything first seen on or before it has an unknown true age.
    baseline_day = complete_days[0] if complete_days else first_day
    last_complete = complete_days[-1] if complete_days else None

    # ---- market index + inflation-adjusted columns
    mkt = build_market_index(obs, daily_inflation)
    obs = obs.merge(mkt[["date", "smooth_ppsqm_million", "index"]], on="date", how="left")
    obs = obs.rename(columns={"smooth_ppsqm_million": "market_ppsqm_million", "index": "market_index"})
    obs["ppsqm_rel"] = obs["price_per_sqm_million"] / obs["market_ppsqm_million"]
    obs["price_real"] = obs["price"] / (obs["market_index"] / 100.0)          # in day-0 Toman
    obs["log_price_real"] = np.log(obs["price_real"])

    # ---- per-observation history features
    obs = obs.sort_values(["token", "date"]).reset_index(drop=True)
    g = obs.groupby("token", sort=False)
    obs["first_seen_date"] = g["date"].transform("min")
    obs["age_days"] = (obs["date"] - obs["first_seen_date"]).dt.days
    obs["days_on_market_so_far"] = obs["age_days"] + 1
    obs["is_left_censored"] = (obs["first_seen_date"] <= baseline_day).astype(int)

    first_price = g["price"].transform("first")
    obs["price_change_since_first_pct"] = (obs["price"] / first_price - 1.0) * 100
    prev_price = obs.groupby("token")["price"].shift()
    changed = prev_price.notna() & obs["price"].notna() & (obs["price"] != prev_price)
    obs["price_changed_today"] = changed.astype(int)
    obs["price_change_vs_prev_pct"] = np.where(changed, (obs["price"] / prev_price - 1) * 100, 0.0)
    obs["n_price_changes_so_far"] = obs.groupby("token")["price_changed_today"].cumsum()
    change_date = obs["date"].where(obs["price_changed_today"] == 1)
    last_change = change_date.groupby(obs["token"]).ffill()
    obs["days_since_price_change"] = (obs["date"] - last_change.fillna(obs["first_seen_date"])).dt.days
    obs["ladder_days_so_far"] = obs.groupby("token")["is_ladder"].cumsum()

    # ---- listing master
    g = obs.groupby("token", sort=False)
    master = g.agg(
        first_seen_date=("date", "min"),
        last_seen_date=("date", "max"),
        n_obs=("date", "size"),
        first_price=("price", "first"),
        last_price=("price", "last"),
        min_price=("price", "min"),
        max_price=("price", "max"),
        n_price_changes=("price_changed_today", "sum"),
        ladder_days=("is_ladder", "sum"),
        first_price_real=("price_real", "first"),
        last_price_real=("price_real", "last"),
    )
    master["days_on_market"] = (master["last_seen_date"] - master["first_seen_date"]).dt.days + 1
    master["price_change_abs"] = master["last_price"] - master["first_price"]
    master["price_change_pct"] = (master["last_price"] / master["first_price"] - 1) * 100
    master["real_price_change_pct"] = (master["last_price_real"] / master["first_price_real"] - 1) * 100
    master["ever_ladder"] = (master["ladder_days"] > 0).astype(int)
    master["left_censored"] = (master["first_seen_date"] <= baseline_day).astype(int)

    # gaps: complete days between first and last sighting where the token was absent
    cd = np.array(complete_days, dtype="datetime64[ns]")
    in_range = (np.searchsorted(cd, master["last_seen_date"].values, side="right")
                - np.searchsorted(cd, master["first_seen_date"].values, side="left"))
    seen_on_complete = (obs[obs["date"].isin(complete_days)].groupby("token").size()
                        .reindex(master.index).fillna(0).astype(int))
    master["n_missing_complete_days"] = np.maximum(in_range - seen_on_complete.values, 0)

    # status / removal event
    def removal_date(last_seen: pd.Timestamp):
        nxt = [d for d in complete_days if d > last_seen]
        return nxt[0] if nxt else pd.NaT

    is_active = master["last_seen_date"] == last_day
    master["removed_date_est"] = pd.NaT
    not_active = ~is_active
    master.loc[not_active, "removed_date_est"] = master.loc[not_active, "last_seen_date"].map(removal_date)
    master["status"] = np.where(is_active, "active",
                                np.where(master["removed_date_est"].notna(), "removed", "unknown"))
    master["is_active"] = is_active.astype(int)
    master["event_removed"] = (master["status"] == "removed").astype(int)   # 0 = censored
    # survival duration: days from first sighting to removal (or to last day if still alive)
    end = master["removed_date_est"].fillna(last_day)
    master["duration_days"] = (end - master["first_seen_date"]).dt.days.clip(lower=1)

    last_rows = g.last()[[c for c in STATIC_COLS if c in obs.columns]]
    master = master.join(last_rows).reset_index()

    # ---- supervised label on the panel: removed within N days (only when observable)
    removal = master.set_index("token")["removed_date_est"]
    rem = obs["token"].map(removal)
    horizon_end = obs["date"] + pd.Timedelta(days=horizon_days)
    observable = pd.Series(
        (horizon_end <= last_complete) if last_complete is not None else False, index=obs.index
    )
    label = ((rem.notna()) & (rem <= horizon_end)).astype(float)
    obs[f"removed_within_{horizon_days}d"] = label.where(observable)

    # ---- latest snapshot (active listings only)
    snap = obs[obs["date"] == last_day].merge(
        master[["token", "first_seen_date", "days_on_market", "n_price_changes",
                "price_change_pct", "ever_ladder", "left_censored"]],
        on="token", how="left", suffixes=("", "_m"),
    )

    day_log = days.copy()
    day_log["used_for_removals"] = day_log["status"].eq("complete")

    return {"day_log": day_log, "observations": obs, "master": master, "latest": snap, "market": mkt}


def build_history(
    processed_dir: Path,
    metrics_dir: Path,
    out_dir: Path,
    min_listings: int = 10,
    horizon_days: int = 7,
    daily_inflation: float | None = None,
) -> dict[str, pd.DataFrame]:
    out_dir.mkdir(parents=True, exist_ok=True)
    obs_all = load_observations(processed_dir, metrics_dir)
    if obs_all.empty:
        raise SystemExit("No processed snapshots found; nothing to merge.")
    flags = read_complete_flags(metrics_dir)

    parts: dict[str, list[pd.DataFrame]] = {k: [] for k in ("day_log", "observations", "master", "latest", "market")}
    for target, o in obs_all.groupby("target"):
        flags_t = {**flags.get("*", {}), **flags.get(target, {})}
        res = _build_target(o.copy(), flags_t, min_listings, horizon_days, daily_inflation)
        if res is None:
            continue
        for k, v in res.items():
            parts[k].append(v.assign(target=target))
    if not parts["master"]:
        raise SystemExit("All snapshot days were classified as failed; nothing to merge.")
    out = {k: pd.concat(v, ignore_index=True) for k, v in parts.items()}

    # new / removed listings on each target's newest usable day
    dl = out["day_log"]
    last_day = dl[dl["status"] != "failed"].groupby("target")["date"].max()
    m = out["master"]
    ld = m["target"].map(last_day)
    out["new_latest"] = m[(m["first_seen_date"] == ld) & (m["left_censored"] == 0) & (m["is_active"] == 1)]
    out["removed_latest"] = m[m["removed_date_est"] == ld]

    def w(df: pd.DataFrame, name: str) -> None:
        df.to_csv(out_dir / name, index=False, encoding="utf-8-sig", date_format="%Y-%m-%d")

    w(out["day_log"], "day_log.csv")
    w(out["observations"], "observations.csv")
    w(out["master"], "listings_master.csv")
    w(out["latest"], "latest_snapshot.csv")
    w(out["market"], "market_index.csv")
    w(out["new_latest"], "new_listings_latest.csv")
    w(out["removed_latest"], "removed_listings_latest.csv")
    return out
