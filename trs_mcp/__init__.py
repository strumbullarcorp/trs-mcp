"""TRS (Token Reducer Software) Python client: a thin, typed-dict client over the TRS REST API, and folder sync."""

from __future__ import annotations

import base64
import hashlib
import threading
import time
from pathlib import Path
from typing import Any

import httpx

__all__ = ["TRSAPIError", "TRSClient", "index_folder"]
__version__ = "0.4.2"


class TRSAPIError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict, request_id: str | None):
        super().__init__(f"[{status} {code}] {message}")
        self.status, self.code, self.message, self.details, self.request_id = status, code, message, details, request_id


class TRSClient:
    def __init__(self, base_url: str, api_key: str, timeout: float = 60.0, transport: httpx.BaseTransport | None = None,
                 client: Any | None = None, user_agent: str | None = None):
        """``client`` may be any object with httpx-style ``request()`` (e.g. FastAPI's TestClient)."""
        self._c = client or httpx.Client(base_url=base_url, timeout=timeout, transport=transport)
        self._h = {"Authorization": f"Bearer {api_key}", "User-Agent": user_agent or f"trs-sdk/{__version__}"}

    def _req(self, method: str, path: str, **kw) -> Any:
        r = self._c.request(method, path, headers=self._h, **kw)
        if r.status_code >= 400:
            try:
                e = r.json()["error"]
            except Exception:
                raise TRSAPIError(r.status_code, "http_error", r.text[:200], {}, None) from None
            raise TRSAPIError(r.status_code, e["code"], e["message"], e.get("details", {}), e.get("request_id"))
        return r.text if r.headers.get("content-type", "").startswith("text/plain") else r.json()

    # sources & ingestion
    def create_source(self, workspace_id: str, name: str, acl: list[str] | None = None, reliability: float = 0.7, **kw) -> dict:
        return self._req("POST", "/v1/sources", json={"workspace_id": workspace_id, "name": name, "acl": acl or [], "reliability": reliability, **kw})

    def list_sources(self, workspace_id: str) -> list[dict]:
        return self._req("GET", "/v1/sources", params={"workspace_id": workspace_id})["sources"]

    def find_or_create_source(self, workspace_id: str, name: str, kind: str = "upload", **kw) -> dict:
        for src in self.list_sources(workspace_id):
            if src["name"] == name:
                return src
        return self.create_source(workspace_id, name, kind=kind, **kw)

    def list_documents(self, source_id: str, prefix: str | None = None) -> list[dict]:
        """Current documents of a source (id, location, content_hash, version, title), all pages."""
        out, offset = [], 0
        while True:
            params = {"offset": offset, "limit": 1000, **({"prefix": prefix} if prefix else {})}
            page = self._req("GET", f"/v1/sources/{source_id}/documents", params=params)["documents"]
            out += page
            if len(page) < 1000:
                return out
            offset += 1000

    def ingest_text(self, source_id: str, location: str, content: str, source_type: str | None = None, **kw) -> dict:
        return self._req("POST", "/v1/ingest", json={"source_id": source_id, "location": location, "content": content, "source_type": source_type, **kw})

    def ingest_file(self, source_id: str, path: str | Path, location: str | None = None, source_type: str | None = None) -> dict:
        return self.ingest_bytes(source_id, location or str(path), Path(path).read_bytes(), source_type)

    def ingest_bytes(self, source_id: str, location: str, data: bytes, source_type: str | None = None, title: str | None = None,
                     metadata: dict | None = None) -> dict:
        return self._req("POST", "/v1/ingest", json={"source_id": source_id, "location": location, "content_base64": base64.b64encode(data).decode(),
                                                      "source_type": source_type, "title": title, "metadata": metadata or {}})

    def ingest_async(self, source_id: str, location: str, content: str, source_type: str | None = None) -> dict:
        """Queue the ingestion; poll ``job()`` for the result."""
        return self._req("POST", "/v1/ingest", json={"source_id": source_id, "location": location, "content": content,
                                                      "source_type": source_type, "async_job": True})

    def job(self, job_id: str) -> dict:
        return self._req("GET", f"/v1/jobs/{job_id}")

    # reads
    def document(self, document_id: str) -> dict:
        return self._req("GET", f"/v1/documents/{document_id}")

    def delete_document(self, document_id: str) -> dict:
        """Deletes the document's whole lineage and everything derived from it."""
        return self._req("DELETE", f"/v1/documents/{document_id}")

    def knowledge(self, ku_id: str) -> dict:
        return self._req("GET", f"/v1/knowledge/{ku_id}")

    def evidence(self, source_id: str, document_id: str | None = None, segment_id: str | None = None, offset: int = 0, limit: int = 20) -> dict:
        params = {k: v for k, v in {"document_id": document_id, "segment_id": segment_id, "offset": offset, "limit": limit}.items() if v is not None}
        return self._req("GET", f"/v1/sources/{source_id}/evidence", params=params)

    # retrieval & context
    def search(self, workspace_id: str, query: str, k: int = 10, channels: list[str] | None = None, depth: int | None = None) -> dict:
        body = {"workspace_id": workspace_id, "query": query, "k": k, "channels": channels, **({"depth": depth} if depth is not None else {})}
        return self._req("POST", "/v1/search", json=body)

    def passages(self, workspace_id: str, query: str, k: int = 3) -> dict:
        """Best whole sections with their source, or status "not_found"; no language model involved."""
        return self._req("POST", "/v1/passages", json={"workspace_id": workspace_id, "query": query, "k": k})

    def retrieve(self, workspace_id: str, query: str, budget: dict | None = None, k: int = 10) -> dict:
        return self._req("POST", "/v1/retrieve", json={"workspace_id": workspace_id, "query": query, "k": k, "budget": budget or {}})

    def assemble_context(self, workspace_id: str, query: str, budget: dict | None = None, k: int = 10, auto_recover: bool = False, **kw) -> dict:
        return self._req("POST", "/v1/context/assemble", json={"workspace_id": workspace_id, "query": query, "k": k, "budget": budget or {},
                                                                "auto_recover": auto_recover, **kw})

    def evaluate_context(self, package_id: str) -> dict:
        return self._req("POST", "/v1/context/evaluate", json={"package_id": package_id})

    def recover_context(self, package_id: str, budget: dict | None = None, **kw) -> dict:
        return self._req("POST", "/v1/context/recover", json={"package_id": package_id, "budget": budget or {}, **kw})

    def context(self, package_id: str) -> dict:
        return self._req("GET", f"/v1/context/{package_id}")

    def compress(self, document_id: str) -> dict:
        return self._req("POST", "/v1/memory/compress", json={"document_id": document_id})

    def reason(self, workspace_id: str, query: str, mode: str = "hybrid", max_depth: int = 3) -> dict:
        return self._req("POST", "/v1/reason", json={"workspace_id": workspace_id, "query": query, "mode": mode, "max_depth": max_depth})

    # integrity & administration
    def conflicts(self, workspace_id: str, status: str | None = None) -> dict:
        params = {"workspace_id": workspace_id, **({"status": status} if status else {})}
        return self._req("GET", "/v1/conflicts", params=params)

    def resolve_conflict(self, conflict_id: str, resolution: str, note: str | None = None) -> dict:
        """resolution: prefer_a | prefer_b | both_valid_different_context | annotated"""
        return self._req("POST", f"/v1/conflicts/{conflict_id}/resolve", json={"resolution": resolution, "note": note})

    def set_retention(self, workspace_id: str, days: int | None) -> dict:
        return self._req("PUT", f"/v1/workspaces/{workspace_id}/retention", json={"retention_days": days})

    def create_key(self, workspace_ids: list[str], role: str = "reader", groups: list[str] | None = None, name: str | None = None) -> dict:
        body = {"workspace_ids": workspace_ids, "role": role, **({"groups": groups} if groups else {}), **({"name": name} if name else {})}
        return self._req("POST", "/v1/keys", json=body)

    def list_keys(self) -> list[dict]:
        return self._req("GET", "/v1/keys")["keys"]

    def revoke_key(self, key_id: str) -> dict:
        return self._req("DELETE", f"/v1/keys/{key_id}")

    def feedback(self, kind: str, reason: str | None = None, package_id: str | None = None) -> dict:
        """Rate a context package on a hosted TRS: kind miss | helpful | unhelpful (a miss needs a reason)."""
        return self._req("POST", "/v1/feedback", json={"kind": kind, "reason": reason, "package_id": package_id})

    def metrics(self) -> str:
        return self._req("GET", "/v1/metrics")




def _send(client: TRSClient, source_id: str, loc: str, data: bytes, metadata: dict, tries: int = 4) -> None:
    for attempt in range(tries):
        try:
            client.ingest_bytes(source_id, loc, data, metadata=metadata)
            return
        except TRSAPIError as exc:
            # too many requests at once, or a proxy's 502/503/504 while the server is busy: wait and send it again
            if attempt == tries - 1 or not (exc.code == "rate_limited" or exc.status in (502, 503, 504)):
                raise
            time.sleep(1.5 * 2 ** attempt)


def index_folder(client: TRSClient, workspace_id: str, root: str | Path, name: str | None = None, prune: bool = True,
                 max_file_bytes: int = 1_000_000, progress=None, exclude: list[str] | None = None, workers: int = 4) -> dict:
    """Keep a folder on this machine in TRS, over the HTTP API.

    New and changed files are sent, unchanged ones are not (compared by content hash), files that are gone are deleted
    (``prune``), and a structure manifest is refreshed. Files that look like they hold secrets are never sent
    (``trs_mcp.repo``); ``exclude`` adds patterns to leave out. ``workers`` files are sent at a time: the server reads
    them side by side, which makes a first index of a large project several times faster on a server with several cores
    (1 sends them one after another). ``progress(done, total, path)`` is called after each file.
    """
    from concurrent.futures import ThreadPoolExecutor

    from trs_mcp.repo import scan, structure_manifest

    sc = scan(root, name, max_file_bytes, exclude)
    src = client.find_or_create_source(workspace_id, f"folder:{sc.name}", kind="repository", metadata={"root_name": sc.name})
    known = {d["location"]: d for d in client.list_documents(src["id"], prefix=f"repo://{sc.name}/")}
    summary = {"folder": str(sc.root), "name": sc.name, "source_id": src["id"], "commit": sc.commit, "files": len(sc.files), "sent": 0,
               "unchanged": 0, "deleted": 0, "skipped": sc.skipped, "secrets_skipped": sc.secrets, "errors": [], "not_sent": 0,
               "limit": None}
    seen = {sc.location(f.rel) for f in sc.files}
    lock, done = threading.Lock(), [0]

    def one(f) -> None:
        loc = sc.location(f.rel)
        if known.get(loc, {}).get("content_hash") == f.sha256:
            outcome = "unchanged"
        elif summary["limit"]:  # the server's file limit is reached: the rest isn't sent (see "limit")
            outcome = "not_sent"
        else:
            try:
                _send(client, src["id"], loc, f.data, {"repository": sc.name, "path": f.rel, "commit": sc.commit})
                outcome = "sent"
            except TRSAPIError as exc:
                if exc.code == "licence_needed":
                    summary["limit"] = exc.message
                    outcome = "not_sent"
                else:
                    outcome = {"path": f.rel, "error": exc.code}
        with lock:
            if isinstance(outcome, dict):
                summary["errors"].append(outcome)
            else:
                summary[outcome] += 1
            done[0] += 1
            if progress:
                progress(done[0], len(sc.files), f.rel)

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for fut in [pool.submit(one, f) for f in sc.files]:
            fut.result()
    summary["errors"].sort(key=lambda e: e["path"])
    manifest, _ = structure_manifest(sc)
    seen.add(sc.manifest_location)
    if known.get(sc.manifest_location, {}).get("content_hash") != hashlib.sha256(manifest.encode()).hexdigest() and not summary["limit"]:
        try:
            client.ingest_bytes(src["id"], sc.manifest_location, manifest.encode(), source_type="markdown", title=f"{sc.name} structure",
                                metadata={"repository": sc.name, "generated": "structure-manifest", "commit": sc.commit})
        except TRSAPIError as exc:
            if exc.code != "licence_needed":
                raise
            summary["limit"] = exc.message
    if prune:
        for loc, doc in known.items():
            if loc not in seen:
                client.delete_document(doc["id"])
                summary["deleted"] += 1
    return summary


# the names before the rename (D-050), for code that still uses them
NexusClient = TRSClient
NexusAPIError = TRSAPIError
