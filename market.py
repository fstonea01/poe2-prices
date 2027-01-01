"""Adds `game` to prices.json: what things were traded for on the game's own currency exchange in the last days.

Source: the public Currency Exchange history of Grinding Gear Games, one file for every full hour. Hours that were
read before are kept in state/market.json (a cache of the job, not part of the repository).
Values are in the `unit` of prices.json, by the game's item id without "Metadata/Items/".
"""
import gzip
import json
import os
import time
import urllib.request

BASE = os.environ.get("MARKET_BASE", "https://web.poecdn.com") + "/api/currency-exchange/poe2/"
PAUSE = float(os.environ.get("MARKET_PAUSE", "1"))
HOURS = 72
LIMIT = 300  # seconds; what is missing then comes with the next run
ROOT = "Metadata/Items/"
CURRENCY = {"Currency/CurrencyAddModToRare": "ex", "Currency/CurrencyRerollRare": "chaos", "Currency/CurrencyModValues": "div"}
REPO = os.environ.get("GITHUB_REPOSITORY", "local-test")
STATE = "state/market.json"


def get(stamp):
    q = urllib.request.Request(BASE + str(stamp), headers={
        "User-Agent": f"poe2-price-mirror/1.1 (+https://github.com/{REPO})", "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(q, timeout=60) as r:
        b = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            b = gzip.decompress(b)
    return json.loads(b), len(b)


def trades(markets, league):
    """item -> currency -> [how many of the item, how much of the currency]"""
    out = {}
    for m in markets:
        if m.get("league") != league:
            continue
        pair = m.get("market_pair") or m["market_id"].split("|")
        volume = m.get("volume_traded") or {}
        for item, other in (pair, pair[::-1]):
            cur, name = CURRENCY.get(other.removeprefix(ROOT)), item.removeprefix(ROOT)
            a, b = volume.get(item) or 0, volume.get(other) or 0
            if cur and a > 0 and b > 0:
                out.setdefault(name, {})[cur] = [a, b]
    return out


def totals(hours):
    total = {}
    for h in hours.values():
        for item, l in h.items():
            for cur, (a, b) in l.items():
                t = total.setdefault(item, {}).setdefault(cur, [0, 0])
                t[0] += a
                t[1] += b
    return total


def values(hours, per_unit):
    """The price in the currency that most of a thing were traded for, the dearer one where that is even.
    Against poe.ninja 94 % of 687 things came out within a factor of two; rare trades in the other currencies are often absurd."""
    return {i: max((a, b / a / per_unit[c]) for c, (a, b) in l.items())[1] for i, l in totals(hours).items()}


def main():
    with open("prices.json", encoding="utf-8") as f:
        prices = json.load(f)
    try:
        with open(STATE, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    if state.get("league") != prices["league"]:
        state = {"league": prices["league"], "hours": {}}
    start, hour = time.time(), int(time.time()) // 3600 * 3600
    oldest = hour - HOURS * 3600
    hours = {h: v for h, v in state["hours"].items() if int(h) >= oldest}
    want = [h for h in range(hour - 3600, oldest - 1, -3600) if str(h) not in hours]  # the newest first
    size = bad = 0
    for h in want:
        if time.time() - start > LIMIT or bad >= 3:
            break
        try:
            j, n = get(h)
            size += n
            if j["markets"]:
                hours[str(h)] = trades(j["markets"], prices["league"])
                if size == n:
                    print("sample:", json.dumps(next((m for m in j["markets"] if m.get("league") == prices["league"]), j["markets"][0]))[:700])
            bad = 0
        except Exception as e:
            bad += 1
            print(h, "failed:", repr(e))
        time.sleep(PAUSE)
    os.makedirs("state", exist_ok=True)
    state["hours"] = hours
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(state, f)
    if hours:
        prices["game"] = {i: float(f"{v:.6g}") for i, v in values(hours, prices["per_unit"]).items()}
        prices["game_hours"] = len(hours)
    with open("prices.json.tmp", "w", encoding="utf-8") as f:
        json.dump(prices, f, ensure_ascii=False, sort_keys=True, indent=0)
    os.replace("prices.json.tmp", "prices.json")
    print(f"{len(want)} hours wanted, {len(hours)} known, {size >> 10} KiB read, {len(prices.get('game', {}))} things")


if __name__ == "__main__":
    main()
