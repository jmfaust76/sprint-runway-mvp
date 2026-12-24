"""Private client pages: who may sign in, where each client's uploads live, and processing an upload.

A client signs in with their work email, uploads the filled-in workbook, and gets their own dashboard,
brief and Claude summary within about a minute. Each client only ever sees their own folder.

Storage is behind the `Store` interface so it can move to a hosted service without touching the app.
`LocalStore` keeps everything in one folder (default ~/sprintrunway-portal, never inside the repo):

    clients.json                     access list: client id -> name, allowed emails
    <client_id>/uploads/<stamp>.xlsx  every upload, kept for history
    <client_id>/uploads.json          upload log (who, when, file, outcome, what changed)
    <client_id>/output/               brief, forecast CSV, snapshot, Claude summary (per engine/ai rules)
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol

import ai_summary as ai
import forecast_engine as fe

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
TRIAL_MAX_UPLOADS = 3
TRIAL_MAX_EXAMPLE_UPLOADS = 3     # uploading the example doesn't use a trial upload, but isn't unlimited either
DEFAULT_PORTAL_DIR = Path("~/sprintrunway-portal").expanduser()


@dataclass
class Client:
    client_id: str
    name: str
    emails: list[str] = field(default_factory=list)
    created_at_utc: str = ""
    trial: bool = False               # started by the person themselves; capped uploads
    trial_uploads_used: int = 0       # successful uploads; deleting data doesn't reset it
    trial_example_uploads_used: int = 0   # uploads of the example file: free, but capped separately


@dataclass
class Upload:
    upload_id: str
    filename: str
    uploaded_by: str
    uploaded_at_utc: str
    path: str
    products: int = 0
    at_risk: int = 0
    changes: list[str] = field(default_factory=list)
    summary_status: str = ""          # "written", "rejected", "skipped: <reason>", "failed: <reason>"
    is_example: bool = False          # the template's example data (product IDs starting EX-)


class PortalError(Exception):
    """A problem to show the person as-is (bad file, unknown client, …)."""


def slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    if not s:
        raise PortalError("Give the client a name with at least one letter or number.")
    return s[:40]


def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def parse_emails(text: str) -> list[str]:
    emails = [normalize_email(e) for e in re.split(r"[,\s;]+", text or "") if e.strip()]
    bad = [e for e in emails if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", e)]
    if bad:
        raise PortalError(f"These don't look like email addresses: {', '.join(bad)}")
    return sorted(set(emails))


class Store(Protocol):
    def clients(self) -> list[Client]: ...
    def save_client(self, client: Client) -> None: ...
    def remove_client(self, client_id: str) -> None: ...
    def uploads(self, client_id: str) -> list[Upload]: ...
    def add_upload(self, client_id: str, filename: str, data: bytes, uploaded_by: str) -> Upload: ...
    def update_upload(self, client_id: str, upload: Upload) -> None: ...
    def remove_upload(self, client_id: str, upload: Upload) -> None: ...
    def output_dir(self, client_id: str) -> Path: ...
    def save_outputs(self, client_id: str) -> None: ...
    def local_file(self, client_id: str, upload: Upload) -> Path: ...
    def delete_client_data(self, client_id: str) -> None: ...


class LocalStore:
    def __init__(self, root: str | Path = DEFAULT_PORTAL_DIR):
        self.root = Path(root).expanduser()
        if self.root.resolve().is_relative_to(fe.PROJECT_ROOT.resolve()):
            raise PortalError(f"The portal folder ({self.root}) is inside the project repo. Put it outside the "
                              "repo so client data can never be committed or pushed.")

    # -- access list
    def _clients_file(self) -> Path:
        return self.root / "clients.json"

    def clients(self) -> list[Client]:
        try:
            data = json.loads(self._clients_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [Client(**c) for c in data]

    def _write_clients(self, clients: list[Client]) -> None:
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self._clients_file().with_suffix(".tmp")
        tmp.write_text(json.dumps([asdict(c) for c in clients], indent=2), encoding="utf-8")
        tmp.replace(self._clients_file())

    def save_client(self, client: Client) -> None:
        others = [c for c in self.clients() if c.client_id != client.client_id]
        _check_email_clash(client, others)
        if not client.created_at_utc:
            client.created_at_utc = _now()
        self._write_clients(sorted(others + [client], key=lambda c: c.name.lower()))

    def remove_client(self, client_id: str) -> None:
        self._write_clients([c for c in self.clients() if c.client_id != client_id])

    # -- uploads
    def _dir(self, client_id: str) -> Path:
        d = self.root / slug(client_id)
        (d / "uploads").mkdir(parents=True, exist_ok=True, mode=0o700)
        return d

    def uploads(self, client_id: str) -> list[Upload]:
        try:
            data = json.loads((self._dir(client_id) / "uploads.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [Upload(**u) for u in data]

    def _write_uploads(self, client_id: str, uploads: list[Upload]) -> None:
        f = self._dir(client_id) / "uploads.json"
        f.write_text(json.dumps([asdict(u) for u in uploads], indent=2), encoding="utf-8")

    def add_upload(self, client_id: str, filename: str, data: bytes, uploaded_by: str) -> Upload:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
        path = self._dir(client_id) / "uploads" / f"{stamp}.xlsx"
        path.write_bytes(data)
        os.chmod(path, 0o600)
        up = Upload(upload_id=stamp, filename=Path(filename).name, uploaded_by=uploaded_by,
                    uploaded_at_utc=_now(), path=str(path))
        self._write_uploads(client_id, self.uploads(client_id) + [up])
        return up

    def update_upload(self, client_id: str, upload: Upload) -> None:
        self._write_uploads(client_id, [upload if u.upload_id == upload.upload_id else u
                                        for u in self.uploads(client_id)])

    def remove_upload(self, client_id: str, upload: Upload) -> None:
        Path(upload.path).unlink(missing_ok=True)
        self._write_uploads(client_id, [u for u in self.uploads(client_id) if u.upload_id != upload.upload_id])

    def output_dir(self, client_id: str) -> Path:
        d = self._dir(client_id) / "output"
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        return d

    def save_outputs(self, client_id: str) -> None:
        pass                                            # already on disk

    def local_file(self, client_id: str, upload: Upload) -> Path:
        return Path(upload.path)

    def delete_client_data(self, client_id: str) -> None:
        d = self.root / slug(client_id)
        if d.is_dir():
            shutil.rmtree(d)


def _check_email_clash(client: Client, others: list[Client]) -> None:
    trials = sorted(e for c in others if c.trial for e in set(client.emails) & set(c.emails))
    if trials:
        raise PortalError(f"These emails already have a free trial: {', '.join(trials)}. "
                          "Use \"Convert a trial\" below to make it a full client and keep their uploads.")
    clash = sorted(e for c in others for e in set(client.emails) & set(c.emails))
    if clash:
        raise PortalError(f"Already set up for another client: {', '.join(clash)}")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------------------------------
# Who is this person?
# --------------------------------------------------------------------------------------
def admin_emails() -> set[str]:
    return set(parse_emails(os.environ.get("SPRINTRUNWAY_ADMINS", "")))


def client_for(store: Store, email: str) -> Client | None:
    email = normalize_email(email)
    return next((c for c in store.clients() if email in c.emails), None)


def trials_enabled() -> bool:
    """Anyone who signs in and isn't on the access list gets their own private trial page (default on)."""
    return os.environ.get("SPRINTRUNWAY_TRIALS", "1").strip().lower() not in {"0", "false", "no", "off"}


def start_trial(store: Store, email: str) -> Client:
    """A private trial page for exactly this email (never shared by company domain)."""
    email = normalize_email(email)
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise PortalError("We couldn't read your email address from the sign-in.")
    existing = client_for(store, email)
    if existing:
        return existing
    tag = hashlib.sha256(email.encode()).hexdigest()[:8]
    client = Client(client_id=f"trial-{tag}", name=email, emails=[email], trial=True)
    store.save_client(client)
    return client


def trial_uploads_left(client: Client) -> int | None:
    """None for full clients (no cap)."""
    return max(0, TRIAL_MAX_UPLOADS - client.trial_uploads_used) if client.trial else None


def convert_trial(store: Store, client_id: str, name: str, emails: list[str]) -> Client:
    """Turn a trial into a full client, keeping its uploads and history."""
    client = next((c for c in store.clients() if c.client_id == client_id), None)
    if client is None or not client.trial:
        raise PortalError("That trial no longer exists.")
    if not name.strip():
        raise PortalError("Give the client a company name.")
    if any(c.name.lower() == name.strip().lower() and c.client_id != client_id for c in store.clients()):
        raise PortalError(f"There's already a client called {name.strip()}.")
    client.name, client.trial = name.strip(), False
    client.emails = sorted(set(client.emails) | set(emails))
    store.save_client(client)
    return client


def latest_upload(store: Store, client_id: str) -> Upload | None:
    ups = store.uploads(client_id)
    return ups[-1] if ups else None


# --------------------------------------------------------------------------------------
# Processing an upload: check it, keep it, forecast it, write the brief and the Claude summary
# --------------------------------------------------------------------------------------
def process_upload(store: Store, client: Client, filename: str, data: bytes, uploaded_by: str,
                   cfg: fe.ForecastConfig, write_summary: bool = True, claude_client=None) -> Upload:
    """Raises PortalError (nothing saved) when the file can't be used."""
    if not filename.lower().endswith(".xlsx"):
        raise PortalError("Please upload the Meskhenet AI template as an .xlsx file.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise PortalError("That file is over 10 MB. The template should be much smaller; check it's the right file.")
    if not data:
        raise PortalError("That file is empty.")

    up = store.add_upload(client.client_id, filename, data, uploaded_by)
    try:
        source = fe.ExcelSource(store.local_file(client.client_id, up))
        bundle = fe.load_all(source, cfg)
        if bundle.as_of:                                 # forecast from the day the numbers are from
            if bundle.as_of > date.today() + timedelta(days=1):
                raise fe.InputSourceError(f"Today's date on the Settings tab is {bundle.as_of}, which is in the future.")
            cfg = replace(cfg, as_of_date=bundle.as_of)
    except fe.InputSourceError as exc:
        store.remove_upload(client.client_id, up)
        raise PortalError(f"We couldn't use this file: {exc}") from exc
    up.is_example = fe.is_example_data(bundle.budgets, every=True)
    if client.trial:                                     # caps are checked once we know what the file is
        if up.is_example and client.trial_example_uploads_used >= TRIAL_MAX_EXAMPLE_UPLOADS:
            store.remove_upload(client.client_id, up)
            raise PortalError(f"You've uploaded the example {TRIAL_MAX_EXAMPLE_UPLOADS} times. "
                              "Fill in the blank template with your own numbers to see your real forecast.")
        if not up.is_example and trial_uploads_left(client) == 0:
            store.remove_upload(client.client_id, up)
            raise PortalError(f"Your free trial includes {TRIAL_MAX_UPLOADS} uploads, and you've used them all. "
                              "Reply to us to keep going with a full Meskhenet AI page.")

    out = store.output_dir(client.client_id)
    result = fe.run_forecast(bundle, cfg, out)          # compares with the previous upload's snapshot
    up.products = int(result.kpis["product_count"])
    up.at_risk = int(result.kpis["products_at_cliff_risk"])
    up.changes = list(result.delta_summary)

    summary_text = None
    if not write_summary:
        up.summary_status = "skipped: turned off"
    elif claude_client is None and not ai.api_key_available():
        up.summary_status = "skipped: no API key"
    else:
        try:
            s = ai.write_summary(result, client=claude_client)
            if s.ok:
                ai.save_summary(s, out / ai.SUMMARY_FILENAME)
                summary_text = s.text
                up.summary_status = "written"
            else:
                up.summary_status = "rejected"
        except ai.SummaryError as exc:
            up.summary_status = f"failed: {exc}"
    fe.write_outputs(result, bundle, out, summary_text)  # brief + CSV + snapshot for next time
    store.save_outputs(client.client_id)
    store.update_upload(client.client_id, up)
    if client.trial:                                     # count only uploads that worked
        fresh = next((c for c in store.clients() if c.client_id == client.client_id), client)
        if up.is_example:
            fresh.trial_example_uploads_used += 1
        else:
            fresh.trial_uploads_used += 1
        store.save_client(fresh)
        client.trial_uploads_used = fresh.trial_uploads_used
        client.trial_example_uploads_used = fresh.trial_example_uploads_used
    return up



# --------------------------------------------------------------------------------------
# Supabase Storage: the hosted store (private bucket, server-side secret key)
# --------------------------------------------------------------------------------------
class SupabaseStore:
    """Same layout as LocalStore, kept as objects in a private Supabase Storage bucket.

    The forecast engine reads and writes files, so each client's files are mirrored into a local cache
    (a temporary folder on the server) and outputs are copied back after every upload.
    """

    def __init__(self, url: str, key: str, bucket: str = "client-portal", cache_dir: str | Path | None = None):
        import requests
        from urllib.parse import urlsplit
        import tempfile

        parts = urlsplit(url.strip())
        if parts.scheme != "https" or not parts.netloc:
            raise PortalError("SUPABASE_URL should look like https://<project>.supabase.co")
        self.base = f"https://{parts.netloc}/storage/v1"
        self.bucket = bucket
        self.http = requests.Session()
        self.http.headers.update({"apikey": key, "Authorization": f"Bearer {key}"})
        self.cache = Path(cache_dir or tempfile.mkdtemp(prefix="sprintrunway-cache-"))

    # -- low-level object calls
    def _get(self, key: str) -> bytes | None:
        r = self.http.get(f"{self.base}/object/{self.bucket}/{key}", timeout=30)
        if r.status_code in (400, 404):
            return None
        self._ok(r, f"read {key}")
        return r.content

    def _put(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> None:
        r = self.http.post(f"{self.base}/object/{self.bucket}/{key}", data=data, timeout=60,
                           headers={"Content-Type": content_type, "x-upsert": "true"})
        self._ok(r, f"save {key}")

    def _list(self, prefix: str) -> list[str]:
        r = self.http.post(f"{self.base}/object/list/{self.bucket}", timeout=30,
                           json={"prefix": prefix, "limit": 1000, "offset": 0})
        self._ok(r, f"list {prefix}")
        return [f"{prefix}{o['name']}" for o in r.json() if o.get("id")]     # files only, not folders

    def _delete(self, keys: list[str]) -> None:
        for i in range(0, len(keys), 100):
            r = self.http.delete(f"{self.base}/object/{self.bucket}", json={"prefixes": keys[i:i + 100]}, timeout=30)
            self._ok(r, "delete files")

    @staticmethod
    def _ok(r, what: str) -> None:
        if r.status_code >= 300:
            raise PortalError(f"Storage couldn't {what} (HTTP {r.status_code}). Try again in a minute.")

    def _json(self, key: str, default):
        raw = self._get(key)
        try:
            return json.loads(raw) if raw else default
        except ValueError:
            return default

    # -- access list
    def clients(self) -> list[Client]:
        return [Client(**c) for c in self._json("clients.json", [])]

    def _write_clients(self, clients: list[Client]) -> None:
        self._put("clients.json", json.dumps([asdict(c) for c in clients], indent=2).encode(), "application/json")

    def save_client(self, client: Client) -> None:
        others = [c for c in self.clients() if c.client_id != client.client_id]
        _check_email_clash(client, others)
        if not client.created_at_utc:
            client.created_at_utc = _now()
        self._write_clients(sorted(others + [client], key=lambda c: c.name.lower()))

    def remove_client(self, client_id: str) -> None:
        self._write_clients([c for c in self.clients() if c.client_id != client_id])

    # -- uploads
    def uploads(self, client_id: str) -> list[Upload]:
        return [Upload(**u) for u in self._json(f"{slug(client_id)}/uploads.json", [])]

    def _write_uploads(self, client_id: str, uploads: list[Upload]) -> None:
        self._put(f"{slug(client_id)}/uploads.json", json.dumps([asdict(u) for u in uploads], indent=2).encode(),
                  "application/json")

    def add_upload(self, client_id: str, filename: str, data: bytes, uploaded_by: str) -> Upload:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
        key = f"{slug(client_id)}/uploads/{stamp}.xlsx"
        self._put(key, data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        up = Upload(upload_id=stamp, filename=Path(filename).name, uploaded_by=uploaded_by,
                    uploaded_at_utc=_now(), path=key)
        self._write_uploads(client_id, self.uploads(client_id) + [up])
        return up

    def update_upload(self, client_id: str, upload: Upload) -> None:
        self._write_uploads(client_id, [upload if u.upload_id == upload.upload_id else u
                                        for u in self.uploads(client_id)])

    def remove_upload(self, client_id: str, upload: Upload) -> None:
        self._delete([upload.path])
        self._write_uploads(client_id, [u for u in self.uploads(client_id) if u.upload_id != upload.upload_id])

    def local_file(self, client_id: str, upload: Upload) -> Path:
        local = self.cache / upload.path
        if not local.exists():
            data = self._get(upload.path)
            if data is None:
                raise PortalError("That upload is no longer in storage. Please upload your spreadsheet again.")
            local.parent.mkdir(parents=True, exist_ok=True)
            local.write_bytes(data)
        return local

    def output_dir(self, client_id: str) -> Path:
        prefix = f"{slug(client_id)}/output/"
        local = self.cache / prefix
        local.mkdir(parents=True, exist_ok=True)
        for key in self._list(prefix):
            data = self._get(key)
            if data is not None:
                (self.cache / key).write_bytes(data)
        return local

    def save_outputs(self, client_id: str) -> None:
        prefix = f"{slug(client_id)}/output/"
        for f in (self.cache / prefix).iterdir():
            if f.is_file():
                self._put(prefix + f.name, f.read_bytes())

    def delete_client_data(self, client_id: str) -> None:
        cid = slug(client_id)
        keys = self._list(f"{cid}/uploads/") + self._list(f"{cid}/output/") + [f"{cid}/uploads.json"]
        self._delete(keys)
        shutil.rmtree(self.cache / cid, ignore_errors=True)


def make_store() -> "Store":
    """Supabase when SUPABASE_URL and SUPABASE_SERVICE_KEY are set (env, .env, or Streamlit secrets), else local."""
    ai.load_env()
    url, key = os.environ.get("SUPABASE_URL", "").strip(), os.environ.get("SUPABASE_SERVICE_KEY", "").strip()
    if url and key:
        return SupabaseStore(url, key, os.environ.get("SUPABASE_BUCKET", "client-portal"))
    return LocalStore(os.environ.get("SPRINTRUNWAY_PORTAL_DIR", DEFAULT_PORTAL_DIR))
