# Moscow Parking Occupancy Dataset

> Open dataset of 30-minute parking occupancy snapshots for 213 municipal parking lots in Moscow, Russia.
> Полностью открытый датасет занятости 213 муниципальных парковок Москвы с шагом 30 минут.

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.24405339.svg)](https://doi.org/10.5281/zenodo.24405339)
[![License: CC BY 4.0](https://img.shields.io/badge/Data%20License-CC%20BY%204.0-lightgrey.svg)](./LICENSE)
[![License: MIT](https://img.shields.io/badge/Code%20License-MIT-yellow.svg)](./LICENSE-CODE)
[![Kaggle](https://img.shields.io/badge/Kaggle-dataset-20BEFF.svg)](https://www.kaggle.com/datasets/danilmatrosov/moscow-parking-occupancy)
[![Hugging Face](https://img.shields.io/badge/%F0%9F%A4%97%20Hugging%20Face-dataset-FFD21E.svg)](https://huggingface.co/datasets/matrosovdani/moscow-parking-occupancy)

---

## TL;DR

- **5.29 million** occupancy records
- **213 parking lots** with 28,474 total spaces
- **30-minute granularity**, continuous from **2025-03-31** onwards
- **Parquet** format, sharded by month (~3–5 MB / file)
- Source: Moscow Department of Transport public parking data
- Maintained by [ParkOut](https://parkout.ru) — updated weekly

---

## Why this dataset

Long, dense, public occupancy series are rare. Most published work on parking
occupancy prediction still leans on the UCI *Parking Birmingham* set, which
covers **October–December 2016** only.

This one is:

- **continuous since 31 March 2025** and still growing — refreshed every Monday;
- **30-minute granularity**, not hourly;
- **213 lots in one city**, with capacity, coordinates and accessible-space
  counts attached, so spatial and capacity effects can actually be modelled;
- **reproducible** — the exact export script that produced these files is in
  `scripts/`, and the upstream collector is open-sourced too.

A companion dataset for **Melbourne** (536 on-street sensor zones, 1.41 million
rows) is collected by the same pipeline and published separately:
[GitHub](https://github.com/matrosovcmtn/melbourne-parking-occupancy),
[`10.5281/zenodo.24405345`](https://doi.org/10.5281/zenodo.24405345). The schema
is close but not identical: Moscow publishes car parks with a declared capacity,
Melbourne publishes individual kerbside bay sensors aggregated into zones.

---

## Contents

| File | Description | Rows | Size |
|---|---|---|---|
| `data/parking_spots.parquet` | Static metadata: name, address, coordinates, capacity per parking | 213 | ~25 KB |
| `data/occupancy_YYYY-MM.parquet` | Time-series occupancy snapshots, one file per month | ~256 k | ~3–5 MB |
| `schema/parking_spots.schema.json` | JSON Schema for parking_spots | — | — |
| `schema/occupancy.schema.json` | JSON Schema for occupancy | — | — |
| `scripts/export_from_db.py` | The exact pipeline used to produce these files | — | — |
| `scripts/refresh.sh` | Server-side cron wrapper: export → commit → push | — | — |
| `examples/load_pandas.py` | Minimal example: load one month into pandas | — | — |
| `examples/load_duckdb.py` | Query all months as a single table via DuckDB | — | — |

Notebooks with deeper analysis (typical-patterns heatmap, ML baseline) are
planned for v1.1 — see [`CHANGELOG.md`](./CHANGELOG.md).

---

## Schema

### `parking_spots`

| Column | Type | Description |
|---|---|---|
| `id` | int32 | Internal stable id |
| `external_id` | int32 | Original id from the upstream Moscow source |
| `name_ru` | string | Russian name |
| `name_en` | string | English name |
| `address_street_ru` | string | Street address (RU) |
| `address_street_en` | string | Street address (EN) |
| `subway_ru` | string | Nearest metro station (RU) |
| `subway_en` | string | Nearest metro station (EN) |
| `latitude` | float64 | WGS-84 latitude |
| `longitude` | float64 | WGS-84 longitude |
| `total_spaces` | int32 | Total capacity |
| `common_spaces` | int32 | Standard spaces |
| `handicapped_spaces` | int32 | Accessible spaces |
| `last_free_at` | timestamp\[ns, UTC\] | Last moment this lot reported a free space. Null = never did |
| `feed_silent` | bool | True when the lot has not reported a single free space in 30 days — read the warning below |

### `parking_occupancy`

| Column | Type | Description |
|---|---|---|
| `time` | timestamp\[ns, UTC\] | Snapshot timestamp (UTC) |
| `parking_id` | int32 | Foreign key → `parking_spots.id` |
| `free_spaces` | int32 | Free spaces in the *common* (non-accessible) pool |
| `free_handicapped_spaces` | int32 | Free accessible (handicapped) spaces. Least reliable column — see quirks |
| `occupancy_rate` | float64 | Percent of *common* spaces occupied, normally 0–100. See note below. |

> **Important — `occupancy_rate` semantics.** The collector computes this as
> `(common_total - common_free) / common_total * 100` using the **declared
> `common_spaces` capacity only** (i.e. excluding handicapped spots), where
> `common_total` is the capacity declared *at the time of the snapshot* — not
> necessarily today's. It is *not* the same as `1 - free_spaces / total_spaces`,
> which would mix common and handicapped spaces together. If you want the
> all-inclusive ratio, compute it yourself:
>
> ```python
> df["overall_occupancy"] = 1 - df["free_spaces"] / spots["total_spaces"]
> ```
>
> `free_spaces` and `free_handicapped_spaces` are two independent upstream
> counters, not a total and one of its parts: `free_spaces` is smaller than
> `free_handicapped_spaces` in 6.6% of rows. Read *Known quirks in the numbers
> themselves* before using either as a bounded count.

Primary key: `(time, parking_id)`. Source poll interval: 30 minutes ± 1 min jitter.

---

## Quick start

```python
import pandas as pd

spots = pd.read_parquet("data/parking_spots.parquet")
may = pd.read_parquet("data/occupancy_2026-05.parquet")

print(spots.head())
print(may.head())

# Join to enrich occupancy with parking name
df = may.merge(spots[["id", "name_ru", "latitude", "longitude"]],
               left_on="parking_id", right_on="id", how="left")
```

Or query everything at once with DuckDB:

```python
import duckdb
con = duckdb.connect()
df = con.execute("""
    SELECT s.name_ru, o.time, o.occupancy_rate
    FROM   'data/occupancy_*.parquet' o
    JOIN   'data/parking_spots.parquet' s ON s.id = o.parking_id
    WHERE  o.time >= TIMESTAMP '2026-05-01'
    ORDER  BY o.time DESC
    LIMIT  20
""").df()
```

---

## Mirrors

The canonical source is this repository. The same data is mirrored for
discoverability:

- **Kaggle** — https://www.kaggle.com/datasets/danilmatrosov/moscow-parking-occupancy
  (monthly files merged into one `occupancy.parquet`)
- **Hugging Face** — https://huggingface.co/datasets/matrosovdani/moscow-parking-occupancy
  (same monthly layout, loadable with `datasets`)

Mirrors are refreshed manually via `publish/publish.sh`; only this repository
updates weekly.

---

## Updates

This dataset is refreshed **every Monday at 04:00 UTC**. The most recent month file is
always partial and overwritten on each refresh; older months are append-only.

See [`CHANGELOG.md`](./CHANGELOG.md) for the history of releases.

---

## Read this before modelling: 42 lots are not what they look like

**20% of the Moscow lots report a constant zero free spaces.** That looks like
"completely full". It is not — the city registered these lots but does not
publish their occupancy, or their sensor died.

Measured on 2026-11-28: 42 of 213 lots reported no free space at all in the
previous 30 days. Twenty-one of them never reported one in the entire
history. The other twenty-seven did once and then went quiet — a 606-space lot
last showed a free space in April 2026, a 312-space lot at Vykhino in August
2025, a 257-space lot near Sportivnaya in May 2026. A 606-space lot does not
stay full for seven months.

Left in the data on purpose — this is an observational archive, and knowing
which feeds are dead is itself useful. But `occupancy_rate` for these lots is
a constant 100 that never happened, so training on it teaches a model nothing
except how to predict a constant.

```python
spots = pd.read_parquet("data/parking_spots.parquet")
live  = spots.loc[~spots.feed_silent, "id"]
occ   = occ[occ.parking_id.isin(live)]          # drops 14.5% of rows
```

`last_free_at` lets you rebuild the flag for any as-of date rather than
trusting ours: a lot is silent from the moment it stops appearing there.

**Separately — the data is censored at the boundaries.** 25.8% of all rows are
exactly 100 and 7.4% are exactly 0, and most of that is genuine: lots really
do fill up. A plain regression will be biased at the edges; treat the target
as bounded.

---

## Known quirks in the numbers themselves

Three things will mislead you if you take the columns at face value. Every
figure below is measured on the current release (5,293,072 rows).

**1. `occupancy_rate` goes below zero in 19,785 rows (0.37%).** The minimum is
−1000. They sit in 27 lots between 18 May and 9 December 2025 and nowhere else.
Before January 2026 the collector computed the percentage without clamping the
free-space count to the declared capacity, so whenever the city reported more
free spaces than a lot officially has, the percentage went negative. The clamp
was added in January 2026 and no later row is affected. The underlying
`free_spaces` values are untouched, so nothing is lost:

```python
occ = occ[occ.occupancy_rate >= 0]           # drops 0.37% of rows
```

**2. You cannot recompute `occupancy_rate` from `parking_spots`.** Its
denominator is the capacity the city declared *at the moment of the snapshot*,
while `parking_spots.common_spaces` carries only today's value. 74 of the 190
lots that ever report a partial occupancy re-declared their capacity at least
once over the 21 months — one moved between 26 and 300 spaces. Recomputing the
history against today's capacity reproduces between 73% and 98% of the rows
depending on the month, and the stored value is the correct one. If you need
the denominator for a given row, recover it from the row itself:

```python
# exact for every row with 0 < occupancy_rate < 100
declared = free_spaces / (1 - occupancy_rate / 100)
```

**3. The accessible-space counter emits garbage.** `free_handicapped_spaces`
exceeds the lot's declared accessible capacity in 133,952 rows (2.5%, 38 lots)
and peaks at 9,979 free accessible spaces in a lot that declares 2 — lot 71, on
17 June 2026. `free_spaces` likewise exceeds the declared common capacity in
178,403 rows (3.4%, 58 lots). This is what the upstream API published; we keep
it rather than silently repairing it, but neither column is bounded by the
capacity columns in `parking_spots`.

---

## Limitations & caveats

- **Only municipal parkings.** Shopping malls, private lots, and curbside non-paid
  spaces are not part of the Moscow public API and are not in this dataset.
- **Occupancy is the API's reported value**, not directly observed. Occasional
  zero-spike or stale-value artefacts exist; we do not clean them — raw data preserved.
- **No predictions.** This is observational data only. The ML predictions used by
  parkout.ru live in a separate component and are not redistributed.
- **No PII.** Parking lots are aggregate counts; no individual vehicle, plate, or
  driver information is collected or shared.
- **Gaps may exist** during source-API outages or our collector downtime
  (April 2026 had a 55-day backup gap — collection itself was fine).
- **There is a seven-day hole in November 2026.** No data between 2026-11-05
  10:00 and 2026-11-12 06:30 UTC: 330 consecutive half-hour slots. A database
  constraint requiring half-hour-aligned timestamps was deployed ahead of the
  collector that produces them, every write was rejected for a week, and the
  collector logged success throughout. The source publishes current state only,
  so the week cannot be recovered. The same hole, to the slot, is in the
  [Melbourne dataset](https://github.com/matrosovcmtn/melbourne-parking-occupancy):
  one collector serves both.
- **Shorter gaps.** Polling was irregular from 4 to 9 September 2026, with 123
  of 289 expected slots present. Two further multi-day gaps sit in 2025, around
  31 August to 4 September and 16 to 20 October. In total 1,243 half-hour slots
  of an expected 29,860 carry no report.

---

## How this dataset was produced

```
Moscow Department of Transport public parking data
        │ (polled every 30 min)
        ▼
parking-data-collector  (FastAPI + APScheduler, Python)
        │ bulk insert
        ▼
TimescaleDB hypertable  parking_occupancy (chunks per ~7 days)
        │ pg_dump-style export, monthly partitioning
        ▼
data/occupancy_YYYY-MM.parquet
```

The export script `scripts/export_from_db.py` is included so the pipeline is
fully reproducible. The companion `parking-data-collector` service is open-sourced
separately (see *Related repositories* below).

---

## Citation

If you use this dataset in academic work, please cite the Zenodo record. The DOI
below is the concept DOI: it always resolves to the newest version.

```
Matrosov, D. (2026). Moscow Parking Occupancy Dataset [Data set]. Zenodo.
https://doi.org/10.5281/zenodo.24405339
```

BibTeX:

```bibtex
@dataset{matrosov2026moscowparking,
  author    = {Matrosov, Danil},
  title     = {Moscow Parking Occupancy Dataset},
  year      = {2026},
  publisher = {Zenodo},
  doi       = {10.5281/zenodo.24405339},
  url       = {https://doi.org/10.5281/zenodo.24405339}
}
```

The dataset grows every week, so results are only reproducible against a fixed
snapshot. To pin one, cite its version DOI instead: the release of 20 November
2026 is [`10.5281/zenodo.24635688`](https://doi.org/10.5281/zenodo.24635688), and every later
version gets its own, listed on the Zenodo page.

---

## Licensing

- **Data files** (`data/*.parquet`) — [Creative Commons Attribution 4.0](./LICENSE),
  with dataset-specific attribution terms in [`DATA_LICENSE`](./DATA_LICENSE).
- **Code** in this repository (export scripts, notebooks, examples) — [MIT](./LICENSE-CODE).
- **Source attribution:** the original occupancy values are obtained from public
  Moscow Department of Transport parking data. This dataset is a derivative work
  that aggregates, normalises, and republishes those values. Users redistributing
  this data must keep attribution to both this dataset and the original Moscow
  source. See [`DATA_LICENSE`](./DATA_LICENSE) for full text.

If your use case is commercial and you need stronger licensing guarantees about
the original source, you should independently verify the upstream terms of
service before redistribution.

---

## Related repositories

- [`parking-data-collector`](#) — the FastAPI collector service that polls the
  Moscow API and writes to TimescaleDB. *(repo link added once published.)*
- [`parking-ml`](https://github.com/matrosovcmtn/parking-ml) — the ML service
  that runs occupancy predictions on top of this data. Used by parkout.ru.

---

## Contributing

Issues and PRs welcome:

- Found a bug in the exported data? Open an issue with the affected file and rows.
- Want to add a notebook (visualisation, benchmark, model)? PR to `notebooks/`.
- Want to add bindings (R, Julia)? PR to `examples/`.

For larger contributions (extra cities, new schemas) please open an issue first.

---

## Acknowledgements

- Government of Moscow Department of Transport — for providing the public parking
  occupancy API that makes this dataset possible.
- TimescaleDB — for handling 3.5 M+ rows at insert-time efficiently.
- The Parquet/Arrow ecosystem — for making 408 MB of data fit in a 50 MB GitHub repo.

## Share how you use this dataset

[**Расскажите, как используете данные**](https://github.com/matrosovcmtn/moscow-parking-occupancy/issues/new?template=dataset-usage.yml) · [Share how you use the data](https://github.com/matrosovcmtn/moscow-parking-occupancy/issues/new?template=dataset-usage.yml)

Sharing is voluntary. You can describe a project or give feedback in a public
GitHub issue. Please omit private information.
