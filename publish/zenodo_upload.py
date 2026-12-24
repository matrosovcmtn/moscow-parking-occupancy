#!/usr/bin/env python3
"""Выкладка датасета на Zenodo: запись, файлы, публикация, DOI.

Запуск:
    ZENODO_TOKEN=... python3 publish/zenodo_upload.py            # сразу с публикацией
    ZENODO_TOKEN=... ZENODO_DRAFT=1 python3 ...                  # только черновик
    ZENODO_TOKEN=... ZENODO_PUBLISH_DRAFT=1 python3 ...          # опубликовать черновик
    ZENODO_TOKEN=... ZENODO_HOST=sandbox.zenodo.org python3 ...  # песочница
    ZENODO_TOKEN=... ZENODO_VERSION=2026-12-07 python3 ...        # подписать версию

Опубликованную запись на Zenodo нельзя удалить, поэтому по умолчанию стоит
сначала собрать черновик (ZENODO_DRAFT=1), открыть его ссылку глазами и только
потом публиковать (ZENODO_PUBLISH_DRAFT=1). Черновик удаляется без следа.

Токен делается на https://zenodo.org/account/settings/applications/tokens/new/
и должен иметь ОБА права:
  deposit:write    создание записи и загрузка файлов
  deposit:actions  публикация и создание новой версии
Одного deposit:write не хватает: опубликовать им нельзя.

Метаданные берутся из .zenodo.json в корне репозитория. Обязательные поля для
upload_type=dataset: title, creators, description, access_right, license.

Повторный запуск при уже существующей записи создаёт НОВУЮ ВЕРСИЮ: у неё свой
DOI, а общий DOI записи остаётся прежним, и ссылка на него всегда ведёт на
последнюю версию. Идентификатор прошлой записи кладётся в .zenodo-deposition.
"""
import glob
import json
import os
import pathlib
import re
import sys
import time

import requests

REPO = pathlib.Path(__file__).resolve().parent.parent
HOST = os.environ.get("ZENODO_HOST", "zenodo.org")
API = f"https://{HOST}/api"
# Повторы загрузки: Zenodo отдаёт 5xx под нагрузкой, см. цикл ниже.
# Ждать ответа дольше нескольких минут бессмысленно: файлы здесь меньше мегабайта
# и на исправном сервере уходят за секунды. Прежние 1800 с означали, что один
# повисший запрос молча держал выкладку полчаса, а шесть попыток, три часа.
UPLOAD_READ_TIMEOUT = 120
UPLOAD_TRIES = 6
BACKOFF = 5
RETRY_CODES = (429, 500, 502, 503, 504)
STATE = REPO / ".zenodo-deposition"
DRAFT = REPO / ".zenodo-draft"


def die(msg: str) -> None:
    print(msg, file=sys.stderr)
    raise SystemExit(1)


def check(resp, what: str, ok=(200, 201, 202)):
    if resp.status_code not in ok:
        die(f"{what}: HTTP {resp.status_code}\n{resp.text[:600]}")
    return resp.json() if resp.content else {}


def call(method: str, url: str, what: str, ok=(200, 201, 202), **kw):
    """Запрос к Zenodo с повторами: их сервер отдаёт 5xx и рвёт соединение.

    Повторяется всё, а не только загрузка файлов: выкладка уже падала на
    ReadTimeout в обычном GET черновика, и толку от стойкой загрузки нет, если
    запрос перед ней роняет весь запуск.
    """
    kw.setdefault("timeout", 120)
    for attempt in range(1, UPLOAD_TRIES + 1):
        try:
            resp = getattr(requests, method)(url, **kw)
        except requests.RequestException as exc:
            reason = type(exc).__name__
        else:
            if resp.status_code in ok:
                return resp.json() if resp.content else {}
            reason = f"HTTP {resp.status_code}"
            if resp.status_code not in RETRY_CODES:
                check(resp, what, ok)
        if attempt == UPLOAD_TRIES:
            die(f"{what}: {reason} после {UPLOAD_TRIES} попыток")
        delay = BACKOFF * 2 ** (attempt - 1)
        print(f"  {what}: {reason}, повтор через {delay} с", flush=True)
        time.sleep(delay)
    return {}


def describe_data() -> dict:
    """Числа для описания, посчитанные по тем же файлам, что уходят в эту версию.

    Архив обновляется еженедельно, и каждое из них плывёт: между срезами 7 и 14
    декабря 2026 года feed_silent сменился с 40 на 38, а превышений заявленной
    вместимости стало 134 299 против 135 328, потому что город пересмотрел
    вместимость у части объектов. Держать такие числа в тексте описания руками
    значит публиковать неправду через неделю после правки.
    """
    try:
        import pandas as pd
    except ImportError:
        die("для описания нужен pandas: pip install pandas")
    files = sorted(glob.glob(str(REPO / "data" / "occupancy_*.parquet")))
    meta = REPO / "data" / "parking_spots.parquet"
    if not files or not meta.exists():
        die("не из чего считать описание: нет data/occupancy_*.parquet "
            "или data/parking_spots.parquet")
    occ = pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)
    spots = pd.read_parquet(meta)

    free = occ.groupby("parking_id").free_spaces
    constant_zero = int(((free.max() == 0) & (free.min() == 0)).sum())
    negative = int((occ.occupancy_rate < 0).sum())
    capacity = spots.set_index("id").handicapped_spaces
    joined = occ.join(capacity, on="parking_id")
    over = int((joined.free_handicapped_spaces > joined.handicapped_spaces).sum())
    return {
        "OCCUPANCY_ROWS": f"{len(occ) / 1e6:.2f} million",
        "LOT_COUNT": f"{len(spots):,}",
        "NEGATIVE_ROWS": f"{negative:,}",
        "NEGATIVE_PCT": f"{100 * negative / len(occ):.2f}%",
        "CONSTANT_ZERO_LOTS": f"{constant_zero:,}",
        "FEED_SILENT_LOTS": f"{int(spots.feed_silent.sum()):,}",
        "OVER_CAPACITY_ROWS": f"{over:,}",
    }


def md5(path: str) -> str:
    """Контрольная сумма в том же виде, в каком её держит Zenodo."""
    import hashlib
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def find_draft(auth: dict, concept) -> dict:
    """Неопубликованный черновик этой же записи, если он остался от прошлого запуска."""
    if not concept:
        return {}
    r = call("get", f"{API}/deposit/depositions", "список записей",
             headers=auth, params={"size": 100, "sort": "mostrecent"})
    for d in r:
        if str(d.get("conceptrecid")) == str(concept) and not d.get("submitted"):
            return d
    return {}


def publish_deposition(auth: dict, dep_id: str) -> int:
    """Публикует запись и печатает DOI. С этого момента её нельзя удалить."""
    published = call("post", f"{API}/deposit/depositions/{dep_id}/actions/publish",
                     "публикация", headers=auth, timeout=300)
    STATE.write_text(str(dep_id) + "\n")
    DRAFT.unlink(missing_ok=True)

    doi = published.get("doi") or published.get("metadata", {}).get("doi", "")
    concept = published.get("conceptdoi", "")
    print(f"\nопубликовано: {published['links'].get('record_html', '')}")
    print(f"DOI этой версии: {doi}")
    if concept:
        print(f"общий DOI записи (всегда последняя версия): {concept}")
    return 0


def main() -> int:
    token = os.environ.get("ZENODO_TOKEN")
    if not token:
        die("не задан ZENODO_TOKEN")
    auth = {"Authorization": f"Bearer {token}"}
    meta = json.loads((REPO / ".zenodo.json").read_text())
    # Zenodo shows this label beside the version DOI. Two versions published the
    # same day are otherwise told apart only by their DOI, so set it when a run
    # deposits a particular snapshot rather than simply the newest data.
    if os.environ.get("ZENODO_VERSION"):
        meta["version"] = os.environ["ZENODO_VERSION"]
    # Подстановки в описании заполняются из самих данных, см. describe_data.
    if re.search(r"\{[A-Z_]+\}", meta.get("description", "")):
        for key, value in describe_data().items():
            meta["description"] = meta["description"].replace("{" + key + "}", value)
        left = re.findall(r"\{[A-Z_]+\}", meta["description"])
        if left:
            die(f"в описании остались нераскрытые подстановки: {sorted(set(left))}")

    # Публикация черновика, собранного прошлым запуском с ZENODO_DRAFT=1.
    if os.environ.get("ZENODO_PUBLISH_DRAFT") == "1":
        if not DRAFT.exists():
            die("нет .zenodo-draft: сначала запуск с ZENODO_DRAFT=1")
        return publish_deposition(auth, DRAFT.read_text().strip())

    files = sorted(glob.glob(str(REPO / "data" / "*.parquet")))
    if not files:
        die("в data/ нет parquet-файлов")
    size = sum(os.path.getsize(f) for f in files)
    print(f"файлов к выкладке: {len(files)}, объём {size/1e6:.1f} МБ")
    if size > 50e9 or len(files) > 100:
        die("превышен предел Zenodo: 50 ГБ и 100 файлов на запись")

    previous = STATE.read_text().strip() if STATE.exists() else ""
    if previous:
        prev = call("get", f"{API}/deposit/depositions/{previous}",
                    "чтение прошлой записи", headers=auth)
        concept = prev.get("conceptrecid")
        # Прерванный прошлый запуск оставляет неопубликованный черновик, и
        # actions/newversion поверх него отвечает 400 "Please remove all files
        # first". Такой черновик надо переиспользовать, а не создавать ещё один:
        # он ничего не публикует и существует ровно для этого.
        existing = find_draft(auth, concept)
        if existing:
            dep_id = str(existing["id"])
            print(f"нашёлся незавершённый черновик {dep_id}, продолжаю в нём")
            # Список записей отдаёт урезанное представление без links.bucket,
            # поэтому черновик надо дочитать по идентификатору.
            dep = call("get", f"{API}/deposit/depositions/{dep_id}",
                       "чтение черновика", headers=auth)
        else:
            print(f"запись уже есть ({previous}), создаю новую версию")
            r = call("post", f"{API}/deposit/depositions/{previous}/actions/newversion",
                     "newversion", headers=auth)
            dep_id = r["links"]["latest_draft"].rstrip("/").split("/")[-1]
            dep = call("get", f"{API}/deposit/depositions/{dep_id}",
                       "чтение черновика", headers=auth)
            # Файлы прошлой версии переносятся в новый черновик автоматически,
            # и старые надо убрать, иначе в версии окажутся оба набора. Только
            # на этой ветке: в найденном черновике лежит уже то, что мы сами
            # туда положили прошлым запуском, и удалять его нечего.
            for f in dep.get("files", []):
                call("delete", f"{API}/deposit/depositions/{dep_id}/files/{f['id']}",
                     "удаление перенесённого файла", ok=(200, 204), headers=auth)
            dep = call("get", f"{API}/deposit/depositions/{dep_id}",
                       "перечитывание черновика", headers=auth)
    else:
        dep = call("post", f"{API}/deposit/depositions", "создание записи",
                   headers=auth, json={})
        dep_id = dep["id"]
        print(f"создана запись {dep_id}")

    bucket = dep["links"]["bucket"]
    # Что уже лежит в черновике. Повторный запуск после обрыва или ради
    # исправленных метаданных не должен гонять те же байты заново.
    present = {f["filename"]: f.get("checksum", "").split(":")[-1]
               for f in dep.get("files", [])}
    for path in files:
        name = os.path.basename(path)
        if present.get(name) == md5(path):
            print(f"  уже загружен {name}", flush=True)
            continue
        # Хранилище Zenodo периодически отдаёт 502/503/504 от своего nginx на
        # совершенно обычных файлах. Это не отказ, а перегрузка, и повтор того
        # же PUT проходит: загрузка идемпотентна, PUT в bucket перезаписывает
        # объект целиком. Без повторов выкладка из двух десятков файлов почти
        # наверняка упадёт на середине и оставит недособранный черновик.
        for attempt in range(1, UPLOAD_TRIES + 1):
            try:
                with open(path, "rb") as fh:
                    resp = requests.put(f"{bucket}/{name}", data=fh, headers=auth,
                                        timeout=(10, UPLOAD_READ_TIMEOUT))
            except requests.RequestException as exc:
                resp = None
                reason = type(exc).__name__
            else:
                if resp.status_code in (200, 201):
                    break
                reason = f"HTTP {resp.status_code}"
                if resp.status_code not in RETRY_CODES:
                    check(resp, f"загрузка {name}")
            if attempt == UPLOAD_TRIES:
                die(f"загрузка {name}: {reason} после {UPLOAD_TRIES} попыток"
                    + (f"\n{resp.text[:400]}" if resp is not None else ""))
            delay = BACKOFF * 2 ** (attempt - 1)
            print(f"  {name}: {reason}, повтор через {delay} с "
                  f"({attempt} из {UPLOAD_TRIES - 1})", flush=True)
            time.sleep(delay)
        print(f"  загружен {name}", flush=True)

    call("put", f"{API}/deposit/depositions/{dep_id}", "метаданные",
         headers={**auth, "Content-Type": "application/json"},
         data=json.dumps({"metadata": meta}))

    if os.environ.get("ZENODO_DRAFT") == "1":
        DRAFT.write_text(str(dep_id) + "\n")
        print(f"\nчерновик собран, не опубликован: {dep['links'].get('html', '')}")
        print("проверить глазами, затем: ZENODO_PUBLISH_DRAFT=1")
        return 0

    return publish_deposition(auth, dep_id)


if __name__ == "__main__":
    sys.exit(main())
