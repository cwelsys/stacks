import datetime, json, os, pathlib, sys, time, urllib.error, urllib.parse, urllib.request

TENANT = os.environ["TENANT_ID"]
CLIENT = os.environ["CLIENT_ID"]
SECRET = os.environ["CLIENT_SECRET"]
MAILBOXES = os.environ["MAILBOXES"].split(",")
OUT = pathlib.Path("/out")
GRAPH = "https://graph.microsoft.com/v1.0"
_tok = {"v": None, "exp": 0}


def token():
    if time.time() < _tok["exp"] - 300:
        return _tok["v"]
    body = urllib.parse.urlencode({"client_id": CLIENT, "client_secret": SECRET, "grant_type": "client_credentials",
                                   "scope": "https://graph.microsoft.com/.default"}).encode()
    d = json.load(urllib.request.urlopen(f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/token", body, timeout=60))
    _tok.update(v=d["access_token"], exp=time.time() + d["expires_in"])
    return _tok["v"]


def get(url):
    for attempt in range(8):
        req = urllib.request.Request(url if url.startswith("http") else GRAPH + url,
                                     headers={"Authorization": f"Bearer {token()}", "Prefer": 'IdType="ImmutableId"'})
        try:
            return json.load(urllib.request.urlopen(req, timeout=120))
        except urllib.error.HTTPError as e:
            if e.code in (429, 503, 504):
                time.sleep(int(e.headers.get("Retry-After") or 2 ** attempt))
                continue
            raise RuntimeError(f"{e.code} {url}: {e.read()[:300]!r}")
    raise RuntimeError(f"gave up after retries: {url}")


def pages(url):
    while url:
        d = get(url)
        yield from d.get("value", [])
        url = d.get("@odata.nextLink")


def contact_folders(m, parent=None):
    base = f"/users/{m}/contactFolders" + (f"/{parent}/childFolders" if parent else "")
    for f in pages(base + "?$top=100"):
        yield f
        yield from contact_folders(m, f["id"])


def export(m):
    q = urllib.parse.quote(m)
    data = {"mailbox": m, "calendars": [], "contactFolders": []}
    for c in pages(f"/users/{q}/calendars?$top=100"):
        c["events"] = list(pages(f"/users/{q}/calendars/{c['id']}/events?$top=50&$expand=attachments"))
        data["calendars"].append(c)
    data["contacts"] = list(pages(f"/users/{q}/contacts?$top=100"))
    for f in contact_folders(q):
        f["contacts"] = list(pages(f"/users/{q}/contactFolders/{f['id']}/contacts?$top=100"))
        data["contactFolders"].append(f)
    return data


def main():
    failed = []
    for m in MAILBOXES:
        try:
            d = export(m)
        except Exception as e:
            print(f"{m}: FAILED {e}", flush=True)
            failed.append(m)
            continue
        tmp = OUT / f".{m}.json.tmp"
        tmp.write_text(json.dumps(d, ensure_ascii=False))
        tmp.replace(OUT / f"{m}.json")
        ev = sum(len(c["events"]) for c in d["calendars"])
        ct = len(d["contacts"]) + sum(len(f["contacts"]) for f in d["contactFolders"])
        print(f"{m}: {len(d['calendars'])} calendars, {ev} events, {ct} contacts", flush=True)
    stamp = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    if failed:
        print(f"{stamp} FAILED: {','.join(failed)}", flush=True)
        sys.exit(1)
    (OUT / "last-ok").write_text(stamp + "\n")
    print(f"{stamp} ok", flush=True)


def daemon():
    main_safe()
    while True:
        now = datetime.datetime.now(datetime.timezone.utc)
        nxt = now.replace(hour=5, minute=15, second=0, microsecond=0)
        if nxt <= now:
            nxt += datetime.timedelta(days=1)
        time.sleep((nxt - now).total_seconds())
        main_safe()


def main_safe():
    try:
        main()
    except SystemExit:
        pass
    except Exception as e:
        print(f"run failed: {e}", flush=True)


daemon() if "--daemon" in sys.argv else main()
