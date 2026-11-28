#!/usr/bin/env python3
"""Снимок счётчиков по всем площадкам, одной строкой в publish/stats.csv.

    python3 publish/stats_log.py            # дописать замер за сегодня
    python3 publish/stats_log.py --dry-run  # только показать

Зачем файл, а не разовый запрос: ни Kaggle, ни Zenodo, ни GitHub не отдают
историю, только текущее число. Hugging Face отдаёт всего два числа — всё время
и последние 30 дней. Поэтому «на сколько выросли скачивания» без собственного
журнала ответить нельзя: это видно только из разницы двух замеров. CSV лежит в
git, то есть история держится в коммитах и её не потерять.

Токены: Kaggle из ~/.kaggle/access_token (без него колонки Kaggle пустые),
остальным площадкам токен для чтения не нужен.
"""
from __future__ import annotations

import csv
import datetime
import json
import os
import pathlib
import sys
import urllib.error
import urllib.request

KAGGLE = "danilmatrosov/moscow-parking-occupancy"
HF = "matrosovdani/moscow-parking-occupancy"
ZENODO_RECORD = "24405339"
GITHUB = "matrosovcmtn/moscow-parking-occupancy"

REPO = pathlib.Path(__file__).resolve().parent.parent
OUT = REPO / "publish" / "stats.csv"
FIELDS = [
    "date",
    "kaggle_views", "kaggle_downloads", "kaggle_votes",
    "hf_downloads_all", "hf_downloads_30d", "hf_likes",
    "zenodo_views", "zenodo_downloads",
    "github_stars", "github_forks",
]


def get(url: str, token: str | None = None) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "parkout-stats"})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read() or b"{}")
    except (urllib.error.URLError, json.JSONDecodeError) as e:
        print(f"  {url} не ответил: {e}", file=sys.stderr)
        return {}


def kaggle_token() -> str | None:
    p = pathlib.Path.home() / ".kaggle" / "access_token"
    return p.read_text().strip() if p.exists() else None


def collect() -> dict:
    row = {f: "" for f in FIELDS}
    row["date"] = datetime.date.today().isoformat()

    token = kaggle_token()
    if token:
        owner, slug = KAGGLE.split("/")
        for d in get(f"https://www.kaggle.com/api/v1/datasets/list?user={owner}", token) or []:
            if d.get("ref", "").endswith(slug):
                row["kaggle_views"] = d.get("viewCount")
                row["kaggle_downloads"] = d.get("downloadCount")
                row["kaggle_votes"] = d.get("voteCount")
    else:
        print("  токена Kaggle нет, его колонки останутся пустыми")

    d = get(f"https://huggingface.co/api/datasets/{HF}?expand[]=downloadsAllTime&expand[]=downloads&expand[]=likes")
    row["hf_downloads_all"] = d.get("downloadsAllTime")
    row["hf_downloads_30d"] = d.get("downloads")
    row["hf_likes"] = d.get("likes")

    d = get(f"https://zenodo.org/api/records/{ZENODO_RECORD}")
    s = d.get("stats", {})
    row["zenodo_views"] = s.get("views")
    row["zenodo_downloads"] = s.get("downloads")

    d = get(f"https://api.github.com/repos/{GITHUB}")
    row["github_stars"] = d.get("stargazers_count")
    row["github_forks"] = d.get("forks_count")
    return row


def previous() -> dict | None:
    if not OUT.exists():
        return None
    rows = list(csv.DictReader(OUT.open()))
    return rows[-1] if rows else None


def main() -> int:
    row = collect()
    prev = previous()

    print(f"\nзамер за {row['date']}:")
    for f in FIELDS[1:]:
        now = row[f]
        if now in ("", None):
            continue
        line = f"  {f:22} {now}"
        if prev and prev.get(f) not in ("", None):
            try:
                delta = int(now) - int(prev[f])
                days = (datetime.date.fromisoformat(row["date"])
                        - datetime.date.fromisoformat(prev["date"])).days
                if delta or days:
                    line += f"   ({delta:+d} за {days} дн.)"
            except ValueError:
                pass
        print(line)

    if "--dry-run" in sys.argv:
        print("\n--dry-run: в файл не писал")
        return 0

    if prev and prev.get("date") == row["date"]:
        print("\nзамер за сегодня уже есть, второй не пишу")
        return 0

    new = not OUT.exists()
    with OUT.open("a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)
    print(f"\nдописано в {OUT.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
