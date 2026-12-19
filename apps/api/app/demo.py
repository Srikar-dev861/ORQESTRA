"""Built-in demo receiver: the one allowlisted outbound destination. Records what it receives so the
demo can show a real HTTP call arriving. In-memory, last 50 requests, no tenant data beyond what was sent."""
import collections
import datetime as dt

from fastapi import APIRouter, Request

router = APIRouter(prefix="/demo", tags=["demo receiver"])
_received: collections.deque = collections.deque(maxlen=50)


@router.api_route("/receiver", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@router.api_route("/receiver/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def receive(request: Request, rest: str = ""):
    body = await request.body()
    if request.query_params.get("fail") == "1" or rest.startswith("fail"):
        _received.appendleft({"at": dt.datetime.now(dt.UTC).isoformat(), "method": request.method, "path": rest,
                              "body": body[:2000].decode(errors="replace"), "status": 500})
        from fastapi.responses import JSONResponse
        return JSONResponse({"ok": False, "error": "simulated failure"}, status_code=500)
    entry = {"at": dt.datetime.now(dt.UTC).isoformat(), "method": request.method, "path": rest,
             "headers": {k: v for k, v in request.headers.items() if k.lower() in ("content-type", "x-run-id", "idempotency-key")},
             "body": body[:2000].decode(errors="replace"), "status": 200}
    _received.appendleft(entry)
    return {"ok": True, "received_at": entry["at"], "ticket_ref": f"EXT-{len(_received):04d}"}


@router.get("/received")
async def received():
    return list(_received)
