"""Download Binance public archive files, check every published SHA-256 and store tidy parquet files.

  python fetch.py daily     1d candles for every coin that ever had both a spot and a perpetual market
  python fetch.py hourly    1h spot, perpetual and mark candles plus funding for coins that ever qualified

Nothing here needs an account. Files are read in memory and only parquet is written, under data/.
"""
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date, timedelta
import hashlib
import http.client
import io
import json
from pathlib import Path
import re
import sys
import threading
import time
import urllib.parse
import zipfile

import polars as pl

DATA = Path(__file__).parent / "data"
LISTING = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision?delimiter=/&prefix={}&marker={}"
FILES = "https://data.binance.vision/"
FIRST, LAST = "2021-10", "2026-11"   # months; the first quarter only fills trailing windows
ROOT = {"spot": "data/spot/monthly/klines/", "perp": "data/futures/um/monthly/klines/",
        "mark": "data/futures/um/monthly/markPriceKlines/", "funding": "data/futures/um/monthly/fundingRate/"}

# Perpetual contracts quoted per 1,000 (or 1,000,000) coins whose spot market uses the plain name.
MULTIPLIER = re.compile(r"^(1000000|1000)(?=[A-Z])")
# Perpetuals whose ticker differs from the spot ticker of the same coin.
OTHER_NAME = {"LUNA2USDT": "LUNAUSDT", "DODOXUSDT": "DODOUSDT", "RAYSOLUSDT": "RAYUSDT"}
# Dollar tokens, gold tokens and wrapped coins. None of them is a crypto price exposure of its own.
EXCLUDED = {"USDCUSDT", "USTCUSDT", "FDUSDUSDT", "TUSDUSDT", "BUSDUSDT", "USDPUSDT", "DAIUSDT", "EURUSDT", "GBPUSDT",
            "AUDUSDT", "PAXGUSDT", "XAUTUSDT", "WBTCUSDT", "WBETHUSDT", "BNSOLUSDT", "FRAXUSDT", "USDEUSDT", "USD1USDT"}


LOCAL = threading.local()


def get(url, tries=7):
    """Read a public URL over a connection that each thread keeps open."""
    host, path = url.removeprefix("https://").split("/", 1)
    open_connections = LOCAL.__dict__.setdefault("open", {})
    for attempt in range(tries):
        try:
            if host not in open_connections:
                open_connections[host] = http.client.HTTPSConnection(host, timeout=60)
            open_connections[host].request("GET", "/" + path, headers={"User-Agent": "Mozilla/5.0"})
            response = open_connections[host].getresponse()
            body = response.read()
            if response.status == 200:
                return body
            if response.status == 404:
                return None
            time.sleep(2 ** attempt * (5 if response.status in (418, 429) else 1))
        except (OSError, http.client.HTTPException):
            broken = open_connections.pop(host, None)
            if broken:
                broken.close()
            time.sleep(attempt)
    raise RuntimeError(f"Gave up on {url}")


def listing(prefix):
    marker, found = "", []
    while True:
        text = get(LISTING.format(urllib.parse.quote(prefix), urllib.parse.quote(marker))).decode()
        found += re.findall(r"<CommonPrefixes><Prefix>(.*?)</Prefix>", text) + re.findall(r"<Key>(.*?)</Key>", text)
        if "<IsTruncated>true" not in text:
            return found
        marker = re.findall(r"<NextMarker>(.*?)</NextMarker>", text)[0]


def spot_name(perp):
    """Spot symbol and coins per contract unit for a perpetual symbol."""
    match = MULTIPLIER.match(perp)
    return (perp[match.end():], int(match[1])) if match else (perp, 1)


def pairs():
    """Every perpetual, live or delisted, that has a spot market in the archive."""
    spot = {p.split("/")[-2] for p in listing(ROOT["spot"])}
    perp = {p.split("/")[-2] for p in listing(ROOT["perp"]) if p.endswith("USDT/")}
    found = {}
    for symbol in sorted(perp):
        for name, multiple in ((symbol, 1), spot_name(symbol), (OTHER_NAME.get(symbol), 1)):   # 1000SATS and 1000CAT keep the prefix on both sides
            if name in spot and symbol not in EXCLUDED and name not in EXCLUDED:
                found[symbol] = [name, multiple]
                break
    return found


def rows(blob):
    archive = zipfile.ZipFile(io.BytesIO(blob))
    lines = csv.reader(io.TextIOWrapper(archive.open(archive.namelist()[0]), "utf-8"))
    return [r for r in lines if r and r[0].isdigit()]


def milliseconds(text):
    value = int(text)
    return value // 1000 if value > 10 ** 14 else value   # spot files switch to microseconds in 2025


def months_available(prefix):
    keys = [k for k in listing(prefix) if k.endswith(".zip")]
    return [k for k in keys if FIRST <= k[-11:-4] <= LAST], min((k[-11:-4] for k in keys), default=None)


def verified(key):
    url = FILES + urllib.parse.quote(key)
    blob, check = get(url), get(url + ".CHECKSUM")
    if blob is None or check is None:
        raise RuntimeError(f"Missing file or checksum for {key}")
    digest = hashlib.sha256(blob).hexdigest()
    if digest != check.split()[0].decode():
        raise RuntimeError(f"Checksum mismatch for {key}")
    return blob, digest


def save(kind, folder, symbol, interval):
    """One symbol, one market: all months into one parquet file, with a list of file digests beside it."""
    target = DATA / folder / f"{symbol}.parquet"
    if target.exists():
        return 0
    prefix = f"{ROOT[kind]}{symbol}/" + (f"{interval}/" if kind != "funding" else "")
    keys, first = months_available(prefix)
    table, digests = [], {}

    def add(key):
        blob, digests[key] = verified(key)
        for r in rows(blob):
            if kind == "funding":
                table.append((milliseconds(r[0]), r[2], int(r[1])))
            elif kind == "mark":
                table.append((milliseconds(r[0]), r[1], r[2], r[4]))
            else:
                table.append((milliseconds(r[0]), r[1], r[4], float(r[7])))

    for key in keys:
        add(key)
    if kind != "funding" and table:
        # A few monthly files lack up to three days that the daily files have. Longer gaps are real halts.
        have = sorted({r[0] // 86_400_000 for r in table})
        for d in [d for a, b in zip(have, have[1:]) if b - a <= 6 for d in range(a + 1, b)]:
            text = (date(1970, 1, 1) + timedelta(days=d)).isoformat()
            key = f"{prefix.replace('/monthly/', '/daily/')}{symbol}-{interval}-{text}.zip"
            if get(FILES + urllib.parse.quote(key) + ".CHECKSUM"):
                add(key)
    # Prices stay as text so the ledger can use the exact published decimals.
    names = {"funding": ["time", "rate", "hours"], "mark": ["time", "open", "high", "close"]}.get(
        kind, ["time", "open", "close", "quote_volume"])
    kinds = {"time": pl.Int64, "hours": pl.Int32, "quote_volume": pl.Float64}
    frame = pl.DataFrame(table, schema={n: kinds.get(n, pl.String) for n in names}, orient="row")
    target.parent.mkdir(parents=True, exist_ok=True)
    frame.unique("time", keep="first").sort("time").write_parquet(target.with_suffix(".part"))
    target.with_suffix(".json").write_text(json.dumps({"first_month": first, "files": digests}), encoding="utf-8")
    target.with_suffix(".part").replace(target)          # an interrupted run never leaves half a file
    return len(keys)


def run(jobs):
    done = files = 0
    with ThreadPoolExecutor(24) as pool:
        for count in pool.map(lambda job: save(*job), jobs):
            done, files = done + 1, files + count
            if done % 50 == 0:
                print(f"{done}/{len(jobs)} series, {files} files", flush=True)
    print(f"finished {done} series, {files} new files", flush=True)


def main(stage):
    DATA.mkdir(exist_ok=True)
    catalog = DATA / "pairs.json"
    if stage == "daily":
        if not catalog.exists():
            catalog.write_text(json.dumps(pairs(), indent=1, ensure_ascii=False), encoding="utf-8")
        found = json.loads(catalog.read_text(encoding="utf-8"))
        run([("perp", "perp_1d", s, "1d") for s in found] + [("spot", "spot_1d", s, "1d") for s in sorted({v[0] for v in found.values()})])
    else:
        found = json.loads(catalog.read_text(encoding="utf-8"))
        chosen = json.loads((DATA / "ever_eligible.json").read_text(encoding="utf-8"))
        run([job for s in chosen for job in (("perp", "perp_1h", s, "1h"), ("spot", "spot_1h", found[s][0], "1h"),
                                             ("mark", "mark_1h", s, "1h"), ("funding", "funding", s, ""))])


if __name__ == "__main__":
    main(sys.argv[1])
