"""The downloader against a small pretend archive. No network."""
import hashlib
import io
import urllib.parse
import zipfile

import polars as pl
import pytest

import fetch

DAY = 86_400_000


def packed(first, days):
    """Hourly candles in a zip, as the archive stores them."""
    lines = [f"{first * DAY + h * 3_600_000},1.5,2,1,1.6,10,0,{100 + h},1,1,1,0" for h in range(days * 24)]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("x.csv", "open_time,open,high,low,close,volume,close_time,quote_volume,count,a,b,ignore\n" + "\n".join(lines))
    return buffer.getvalue()


@pytest.fixture
def archive(tmp_path, monkeypatch):
    root = "data/futures/um/{}/klines/AUSDT/1h/AUSDT-1h-{}.zip"
    start = 18_993                                               # 2022-01-01
    files = {root.format("monthly", "2022-01"): packed(start, 28),       # three days short
             root.format("monthly", "2022-02"): packed(start + 31, 28)}
    files |= {root.format("daily", f"2022-01-{d}"): packed(start + d - 1, 1) for d in (29, 30, 31)}
    files |= {k + ".CHECKSUM": f"{hashlib.sha256(v).hexdigest()}  x.zip".encode() for k, v in list(files.items())}
    monkeypatch.setattr(fetch, "DATA", tmp_path)
    monkeypatch.setattr(fetch, "get", lambda url: files.get(urllib.parse.unquote(url.removeprefix(fetch.FILES))))
    monkeypatch.setattr(fetch, "listing", lambda prefix: [k for k in files if k.startswith(prefix)])
    return files


def test_days_missing_from_a_monthly_file_come_from_daily_files(archive, tmp_path):
    fetch.save("perp", "perp_1h", "AUSDT", "1h")
    time = pl.read_parquet(tmp_path / "perp_1h/AUSDT.parquet")["time"].to_numpy()
    assert len(time) == 59 * 24 and set(time[1:] - time[:-1]) == {3_600_000}


def test_a_wrong_checksum_stops_the_download(archive):
    key = next(k for k in archive if k.endswith("02.zip"))
    archive[key] += b"x"
    with pytest.raises(RuntimeError, match="Checksum"):
        fetch.save("perp", "perp_1h", "AUSDT", "1h")
