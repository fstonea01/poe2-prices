"""Reads PoE2 prices from poe.ninja once and writes prices.json. Runs on GitHub Actions, standard library only.

Values are in `unit` (usually divine). Exalted = value * ex_per_unit.
A category that fails keeps its last known prices; its time in `at` shows how old they are.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ.get("NINJA_BASE", "https://poe.ninja") + "/poe2/api/economy/"
PAUSE = float(os.environ.get("NINJA_PAUSE", "1"))
LEAGUE = os.environ.get("LEAGUE", "").strip()  # empty = the current challenge league
REPO = os.environ.get("GITHUB_REPOSITORY", "local-test")
UA = f"poe2-price-mirror/1.0 (+https://github.com/{REPO})"
EXCHANGE = ["Currency", "Fragments", "Abyss", "UncutGems", "LineageSupportGems", "Essences", "SoulCores", "Idols", "Runes",
            "Ritual", "Expedition", "Delirium", "Breach", "Verisium", "Forgemarks"]  # Currency first: it sets the unit
STASH = ["UniqueWeapons", "UniqueArmours", "UniqueAccessories", "UniqueFlasks", "UniqueCharms", "UniqueJewels",
         "UniqueSanctumRelics", "UniqueTablets", "PrecursorTablets"]


def get(path, etag=None):
    """Returns (data, etag); data is None when nothing changed since etag."""
    h = {"User-Agent": UA, "Accept": "application/json"}
    if etag:
        h["If-None-Match"] = etag
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE + path, headers=h), timeout=30) as r:
            return json.load(r), r.headers.get("ETag")
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return None, etag
        raise


def exchange(j):
    value = {x["id"]: x.get("primaryValue") for x in j["lines"]}
    items = j.get("items") or j.get("core", {}).get("items") or []
    return {i["name"]: value[i["id"]] for i in items if value.get(i["id"]) is not None}


def stash(j):
    return [{"name": x["name"], "base": x.get("baseType") or "", "variant": x.get("variant") or "",
             "corrupted": bool(x.get("corrupted")), "value": x["primaryValue"], "listings": x.get("listingCount") or 0, "icon": x.get("icon") or ""}
            for x in j["lines"] if x.get("name") and x.get("primaryValue") is not None]


def load(name):
    try:
        with open(name, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write(name, data):
    with open(name + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, sort_keys=True, indent=0)
    os.replace(name + ".tmp", name)


def main():
    old, tags = load("prices.json"), load("etags.json")
    league = LEAGUE
    if not league:
        try:
            league = get("leagues")[0][0]["id"]
        except Exception as e:
            print("leagues failed:", e)
            league = old.get("league")
    if not league:
        sys.exit("no league known")
    if old.get("league") != league:  # never mix leagues
        old, tags = {}, {}
    out = {"league": league, "unit": old.get("unit"), "ex_per_unit": old.get("ex_per_unit"),
           "per_unit": old.get("per_unit") or {},
           "game": old.get("game", {}), "game_hours": old.get("game_hours", 0),  # replaced by market.py
           "exchange": old.get("exchange", {}), "stash": old.get("stash", {}), "at": old.get("at", {})}
    now, failed = int(time.time()), []
    for kind, types, url, read in (("exchange", EXCHANGE, "exchange/current/overview", exchange),
                                   ("stash", STASH, "stash/current/item/overview", stash)):
        for t in types:
            q = urllib.parse.urlencode({"league": league, "type": t})
            try:
                known = t in out[kind]
                j, tag = get(f"{url}?{q}", tags.get(t) if known else None)
                if j is not None:
                    got = read(j)
                    if not got and known:
                        raise ValueError("empty answer, keeping the old prices")
                    if t == "Currency":
                        unit = j["core"]["primary"]
                        ex = 1.0 if unit == "exalted" else 1 / got["Exalted Orb"]
                        if out["unit"] not in (None, unit):  # old values would mean something else
                            out["exchange"], out["stash"], out["at"], out["per_unit"], out["game"], tags = {}, {}, {}, {}, {}, {}
                        out["unit"], out["ex_per_unit"] = unit, ex
                    out[kind][t] = got
                    tags.pop(t, None)
                    if tag:
                        tags[t] = tag
                out["at"][t] = now
            except Exception as e:
                failed.append(t)
                print(f"{t} failed: {e!r}")
            if t == "Currency" and not out["unit"]:
                sys.exit("the unit of the prices is unknown")
            time.sleep(PAUSE)
    if len(failed) == len(EXCHANGE) + len(STASH):
        sys.exit("nothing could be read")
    for key, orb in (("ex", "Exalted Orb"), ("chaos", "Chaos Orb"), ("div", "Divine Orb")):
        value = out["exchange"]["Currency"].get(orb)
        if value:  # otherwise the last known rate stays
            out["per_unit"][key] = 1 / value
    out["checked"], out["failed"] = now, failed
    write("prices.json", out)
    write("etags.json", tags)
    print(f"{league}: 1 {out['unit']} = {out['ex_per_unit']:.1f} exalted, failed: {failed or 'none'}")
    for kind in ("exchange", "stash"):
        for t, v in out[kind].items():
            print(f"  {t}: {len(v)}")


if __name__ == "__main__":
    main()
