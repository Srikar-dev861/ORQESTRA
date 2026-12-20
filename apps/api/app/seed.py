"""Demo seed: two tenants, two workflows each, covering all node types, the API trigger and the task flow.

    python -m app.seed               # tenants, users, task types, workflows (safe to run twice)
    python -m app.seed --with-runs   # also sends real signed triggers so run history has genuine runs

Talks to the running API (PUBLIC_BASE_URL) exactly like a client would, so seeded data goes
through the same validation, RLS and audit paths as everything else. Needs the API and worker up.
"""
import hashlib
import hmac
import json
import sys
import time
from pathlib import Path

import httpx

from .cli import create_platform_admin
from .core.config import get_settings

S = get_settings()
API = S.public_base_url.rstrip("/") + "/api"
RECV = S.demo_receiver_url.rstrip("/")
PW = "Passw0rd!"
c = httpx.Client(timeout=60)


def ok(r: httpx.Response, *allowed: int) -> dict:
    if r.status_code >= 400 and r.status_code not in allowed:
        raise SystemExit(f"{r.request.method} {r.request.url} -> {r.status_code} {r.text[:400]}")
    return r.json() if r.content else {}


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def login(slug: str, email: str) -> dict:
    return bearer(ok(c.post(f"{API}/auth/login", json={"org_slug": slug, "email": email, "password": PW}))["access_token"])


def ensure_tenant(P: dict, name: str, slug: str, tz: str, admin_name: str, users: list[tuple[str, str]]) -> dict:
    tenants = ok(c.get(f"{API}/platform/tenants", headers=P))
    t = next((x for x in tenants if x["slug"] == slug), None)
    if t is None:
        t = ok(c.post(f"{API}/platform/tenants", headers=P, json={
            "name": name, "slug": slug, "timezone": tz, "rate_limit_per_min": 60,
            "admin": {"email": f"admin@{slug}.test", "display_name": admin_name, "password": PW, "role": "org_admin"}}))
        print(f"  created tenant {name}")
    for display, email in users:
        r = c.post(f"{API}/platform/tenants/{t['id']}/users", headers=P,
                   json={"email": email, "display_name": display, "password": PW, "role": "org_user"})
        ok(r, 409)
    return t


def ensure_task_type(H: dict, name: str, fields: list[dict]) -> str:
    existing = next((t for t in ok(c.get(f"{API}/task-types", headers=H)) if t["name"] == name), None)
    if existing:
        return existing["id"]
    return ok(c.post(f"{API}/task-types", headers=H, json={"name": name, "fields": fields}))["id"]


def ensure_workflow(H: dict, name: str, definition: dict, extra_versions: list[dict] = ()) -> dict:
    existing = next((w for w in ok(c.get(f"{API}/workflows", headers=H)) if w["name"] == name), None)
    if existing and existing["live_version_number"]:
        return existing
    w = existing or ok(c.post(f"{API}/workflows", headers=H, json={"name": name, "definition": definition}))
    ok(c.put(f"{API}/workflows/{w['id']}/draft", headers=H, json={"definition": definition}))
    w = ok(c.post(f"{API}/workflows/{w['id']}/publish", headers=H))
    for d in extra_versions:
        ok(c.put(f"{API}/workflows/{w['id']}/draft", headers=H, json={"definition": d}))
        w = ok(c.post(f"{API}/workflows/{w['id']}/publish", headers=H))
    print(f"  workflow {name}: live v{w['live_version_number']}")
    return w


def node(id_, type_, x, y, config=None, label=None):
    n = {"id": id_, "type": type_, "position": {"x": x, "y": y}, "config": config or {}}
    if label:
        n["label"] = label
    return n


def edge(src, tgt, handle="next"):
    return {"id": f"e_{src}_{handle}_{tgt}", "source": src, "target": tgt, "source_handle": handle}


def hook(url, method="POST", body=None, on_failure="halt", attempts=1):
    return {"method": method, "url": url, "headers": {}, "body": body, "timeout_seconds": 10,
            "retry": {"attempts": attempts, "backoff_seconds": 1}, "on_failure": on_failure}


def escalation(tt: str, v2: bool = False) -> dict:
    return {"schema_version": 1, "nodes": [
        node("trigger", "trigger", 0, 260, {"sample_payload": {"ticket_id": "T-1001", "priority": "high", "tier": "pro",
                                                               "customer": "Initech", "owner_id": "<user id>"}}),
        node("check_priority", "condition", 300, 260, {"logic": "and", "rules": [
            {"left": "{{trigger.payload.priority}}", "op": "==", "right": "high"},
            {"left": "{{trigger.payload.tier}}", "op": "!=", "right": "free"}]}, "High priority and paid tier?"),
        node("open_incident", "webhook", 600, 120, hook(RECV + "/incidents/{{trigger.payload.ticket_id}}",
                                                         body={"ticket": "{{trigger.payload.ticket_id}}", "customer": "{{trigger.payload.customer}}"},
                                                         on_failure="branch", attempts=3 if v2 else 2), "Open incident"),
        node("auto_ack", "webhook", 600, 400, hook(RECV + "/tickets/{{trigger.payload.ticket_id}}/ack",
                                                    body={"message": "Thanks, we are on it"}), "Auto-acknowledge"),
        node("approve", "task", 900, 0, {"task_type_id": tt, "title": "Approve escalation for {{trigger.payload.ticket_id}}",
                                          "instructions": "Check the incident {{nodes.open_incident.output.body.ticket_ref}} and decide.",
                                          "assignee": {"mode": "dynamic", "template": "{{trigger.payload.owner_id}}"}}, "Manager approval"),
        node("page_oncall", "webhook", 900, 240, hook(RECV + "/alerts", body={"reason": "incident API failed"}), "Page on-call"),
        node("escalate", "webhook", 1200, -60, hook(RECV + "/escalations/approved",
                                                  body={"ticket": "{{trigger.payload.ticket_id}}", "form": "{{nodes.approve.output.form}}"}), "Escalate"),
        node("notify_declined", "webhook", 1200, 180, hook(RECV + "/escalations/declined",
                                                           body={"ticket": "{{trigger.payload.ticket_id}}", "why": "{{nodes.approve.output.comment}}"}), "Notify declined"),
    ], "edges": [
        edge("trigger", "check_priority"), edge("check_priority", "open_incident", "true"), edge("check_priority", "auto_ack", "false"),
        edge("open_incident", "approve"), edge("open_incident", "page_oncall", "failure"),
        edge("approve", "escalate", "completed"), edge("approve", "notify_declined", "rejected")]}


def onboarding(tt: str, ravi: str) -> dict:
    return {"schema_version": 1, "nodes": [
        node("trigger", "trigger", 0, 150, {"sample_payload": {"customer_id": "C-77", "plan": "enterprise", "email": "cto@initech.test"}}),
        node("fetch_customer", "webhook", 300, 150, hook(RECV + "/crm/customers/{{trigger.payload.customer_id}}", method="GET"), "Fetch CRM record"),
        node("crm_ok", "condition", 600, 150, {"logic": "or", "rules": [
            {"left": "{{nodes.fetch_customer.output.status_code}}", "op": "==", "right": "200"},
            {"left": "{{trigger.payload.plan}}", "op": "starts_with", "right": "enterprise"}]}, "CRM reachable or enterprise?"),
        node("welcome_call", "task", 900, 0, {"task_type_id": tt, "title": "Welcome call for {{trigger.payload.customer_id}}",
                                               "assignee": {"mode": "static", "user_id": ravi}}, "Welcome call"),
        node("flag_crm", "webhook", 900, 240, hook(RECV + "/alerts", body={"customer": "{{trigger.payload.customer_id}}"}), "Flag CRM issue"),
        node("activate", "webhook", 1200, -60, hook(RECV + "/accounts/activate", body={"customer": "{{trigger.payload.customer_id}}"}), "Activate account"),
        node("hold", "webhook", 1200, 180, hook(RECV + "/accounts/hold", body={"customer": "{{trigger.payload.customer_id}}"}), "Put on hold"),
    ], "edges": [
        edge("trigger", "fetch_customer"), edge("fetch_customer", "crm_ok"), edge("crm_ok", "welcome_call", "true"),
        edge("crm_ok", "flag_crm", "false"), edge("welcome_call", "activate", "completed"), edge("welcome_call", "hold", "rejected")]}


def payment_review(tt: str, meera: str) -> dict:
    return {"schema_version": 1, "nodes": [
        node("trigger", "trigger", 0, 150, {"sample_payload": {"payment_id": "P-9", "amount": 12000, "currency": "USD", "country": "DE"}}),
        node("is_large", "condition", 300, 150, {"logic": "or", "rules": [
            {"left": "{{trigger.payload.amount}}", "op": ">", "right": "5000"},
            {"left": "{{trigger.payload.country}}", "op": "contains", "right": "KP"}]}, "Large or high-risk?"),
        node("review", "task", 600, 0, {"task_type_id": tt, "title": "Review payment {{trigger.payload.payment_id}}",
                                         "assignee": {"mode": "static", "user_id": meera}}, "Finance review"),
        node("auto_approve", "webhook", 600, 240, hook(RECV + "/payments/{{trigger.payload.payment_id}}/approve"), "Auto-approve"),
        node("release", "webhook", 900, -60, hook(RECV + "/payments/{{trigger.payload.payment_id}}/release"), "Release funds"),
        node("block", "webhook", 900, 180, hook(RECV + "/payments/{{trigger.payload.payment_id}}/block",
                                                body={"reason": "{{nodes.review.output.comment}}"}), "Block payment"),
    ], "edges": [edge("trigger", "is_large"), edge("is_large", "review", "true"), edge("is_large", "auto_approve", "false"),
                 edge("review", "release", "completed"), edge("review", "block", "rejected")]}


def deal_kickoff(tt: str, asha: str, ravi: str) -> dict:
    """Parallel branches: one trigger output feeds three steps that run at the same time. Legal and finance
    each pause on their own task and resume independently; the CRM update does not wait for either."""
    return {"schema_version": 1, "nodes": [
        node("trigger", "trigger", 0, 300, {"sample_payload": {"deal_id": "D-1", "customer": "Initech", "value": 250000}}),
        node("update_crm", "webhook", 320, 0, hook(RECV + "/crm/deals/{{trigger.payload.deal_id}}",
                                                    body={"stage": "kickoff", "value": "{{trigger.payload.value}}"}), "Update CRM"),
        node("legal_review", "task", 320, 240, {"task_type_id": tt, "title": "Legal review for {{trigger.payload.deal_id}}",
                                                 "assignee": {"mode": "static", "user_id": asha}}, "Legal review"),
        node("finance_review", "task", 320, 500, {"task_type_id": tt, "title": "Finance review for {{trigger.payload.deal_id}}",
                                                   "assignee": {"mode": "static", "user_id": ravi}}, "Finance review"),
        node("contract_out", "webhook", 640, 120, hook(RECV + "/contracts/{{trigger.payload.deal_id}}/send"), "Send contract"),
        node("legal_hold", "webhook", 640, 320, hook(RECV + "/contracts/{{trigger.payload.deal_id}}/hold",
                                                      body={"why": "{{nodes.legal_review.output.comment}}"}), "Hold contract"),
        node("invoice", "webhook", 640, 520, hook(RECV + "/billing/{{trigger.payload.deal_id}}/invoice"), "Raise invoice"),
        node("credit_check", "webhook", 640, 720, hook(RECV + "/billing/{{trigger.payload.deal_id}}/credit-check"), "Credit check"),
    ], "edges": [
        edge("trigger", "update_crm"), edge("trigger", "legal_review"), edge("trigger", "finance_review"),
        edge("legal_review", "contract_out", "completed"), edge("legal_review", "legal_hold", "rejected"),
        edge("finance_review", "invoice", "completed"), edge("finance_review", "credit_check", "rejected")]}


def blocked_destination() -> dict:
    return {"schema_version": 1, "nodes": [
        node("trigger", "trigger", 0, 100, {"sample_payload": {"note": "SSRF demo"}}),
        node("read_metadata", "webhook", 300, 100, hook("http://169.254.169.254/latest/meta-data/", method="GET"),
             "Cloud metadata (must be blocked)"),
        node("never", "webhook", 600, 100, hook(RECV + "/should-not-happen"), "Unreachable"),
    ], "edges": [edge("trigger", "read_metadata"), edge("read_metadata", "never")]}


def sign_and_send(url: str, secret: str, payload: dict, key: str | None = None, sync: bool = True) -> dict:
    body = json.dumps(payload).encode()
    ts = int(time.time())
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    headers = {"Content-Type": "application/json", "X-Signature": f"t={ts},v1={sig}"}
    if key:
        headers["Idempotency-Key"] = key
    if sync:
        headers["X-Mode"] = "sync"
    return ok(c.post(url, content=body, headers=headers))


def main() -> None:
    with_runs = "--with-runs" in sys.argv
    print("Seeding demo data")
    create_platform_admin(S.seed_platform_email, S.seed_platform_password)
    P = bearer(ok(c.post(f"{API}/platform/auth/login", json={"email": S.seed_platform_email, "password": S.seed_platform_password}))["access_token"])

    ensure_tenant(P, "Acme Support", "acme", "Asia/Kolkata", "Priya (Acme admin)", [("Asha Rao", "asha@acme.test"), ("Ravi Kumar", "ravi@acme.test")])
    ensure_tenant(P, "Globex Finance", "globex", "Europe/London", "George (Globex admin)", [("Meera Shah", "meera@globex.test")])

    A = login("acme", "admin@acme.test")
    acme_users = {u["email"]: u["id"] for u in ok(c.get(f"{API}/users", headers=A))}
    tt_esc = ensure_task_type(A, "Escalation approval", [
        {"key": "reason", "label": "Reason", "type": "text", "required": True},
        {"key": "severity", "label": "Severity", "type": "single_select", "required": True, "options": ["low", "medium", "high"], "default": "high"},
        {"key": "due_date", "label": "Fix by", "type": "date", "required": False},
        {"key": "est_hours", "label": "Estimated hours", "type": "number", "required": False, "default": 4},
        {"key": "areas", "label": "Affected areas", "type": "multi_select", "options": ["billing", "login", "api", "mobile"]},
        {"key": "evidence", "label": "Evidence", "type": "file", "required": False},
        {"key": "reviewer", "label": "Second reviewer", "type": "user", "required": False}])
    tt_call = ensure_task_type(A, "Welcome call", [
        {"key": "call_notes", "label": "Call notes", "type": "text", "required": True},
        {"key": "satisfaction", "label": "Satisfaction (1-5)", "type": "number", "required": False}])
    w_esc = ensure_workflow(A, "Ticket escalation", escalation(tt_esc), [escalation(tt_esc, v2=True)])
    w_onb = ensure_workflow(A, "Customer onboarding", onboarding(tt_call, acme_users["ravi@acme.test"]))
    tt_deal = ensure_task_type(A, "Deal sign-off", [
        {"key": "notes", "label": "Notes", "type": "text", "required": True}])
    w_deal = ensure_workflow(A, "Deal kickoff (parallel)", deal_kickoff(tt_deal, acme_users["asha@acme.test"],
                                                                         acme_users["ravi@acme.test"]))

    G = login("globex", "admin@globex.test")
    globex_users = {u["email"]: u["id"] for u in ok(c.get(f"{API}/users", headers=G))}
    tt_pay = ensure_task_type(G, "Payment review", [
        {"key": "checked_amount", "label": "Checked amount", "type": "number", "required": True},
        {"key": "risk", "label": "Risk", "type": "single_select", "options": ["low", "medium", "high"], "required": True},
        {"key": "note", "label": "Note", "type": "text"}])
    w_pay = ensure_workflow(G, "Large payment review", payment_review(tt_pay, globex_users["meera@globex.test"]))
    w_blk = ensure_workflow(G, "Blocked destination (SSRF demo)", blocked_destination())

    secrets = {"acme": ok(c.post(f"{API}/settings/secrets/webhook_signing/rotate", headers=A))["value"],
               "globex": ok(c.post(f"{API}/settings/secrets/webhook_signing/rotate", headers=G))["value"]}
    demo = {"acme": {"secret": secrets["acme"], "ticket_escalation": w_esc["trigger_url"], "customer_onboarding": w_onb["trigger_url"],
                     "deal_kickoff": w_deal["trigger_url"], "ravi_id": acme_users["ravi@acme.test"],
                     "asha_id": acme_users["asha@acme.test"]},
            "globex": {"secret": secrets["globex"], "large_payment_review": w_pay["trigger_url"], "blocked_destination": w_blk["trigger_url"]}}
    out = Path(__file__).resolve().parents[1] / "demo-secrets.json"
    out.write_text(json.dumps(demo, indent=2))

    if with_runs:
        print("Sending signed triggers")
        asha = acme_users["asha@acme.test"]
        AS = login("acme", "asha@acme.test")
        r = sign_and_send(w_esc["trigger_url"], secrets["acme"], {"ticket_id": "T-1001", "priority": "high", "tier": "pro", "customer": "Initech", "owner_id": asha}, key="seed-T-1001")
        r2 = sign_and_send(w_esc["trigger_url"], secrets["acme"], {"ticket_id": "T-1002", "priority": "high", "tier": "enterprise", "customer": "Umbrella", "owner_id": asha}, key="seed-T-1002")
        sign_and_send(w_esc["trigger_url"], secrets["acme"], {"ticket_id": "T-1003", "priority": "low", "tier": "free", "customer": "Hooli"}, key="seed-T-1003")
        sign_and_send(w_esc["trigger_url"], secrets["acme"], {"ticket_id": "T-1004", "priority": "high", "tier": "pro", "customer": "Vandelay", "owner_id": asha}, key="seed-T-1004")
        sign_and_send(w_onb["trigger_url"], secrets["acme"], {"customer_id": "C-77", "plan": "enterprise", "email": "cto@initech.test"}, key="seed-C-77")
        sign_and_send(w_deal["trigger_url"], secrets["acme"], {"deal_id": "D-1", "customer": "Initech", "value": 250000}, key="seed-D-1")
        tasks = {t["run_id"]: t for t in ok(c.get(f"{API}/tasks/mine", headers=AS))}
        if r["run_id"] in tasks:
            ok(c.post(f"{API}/tasks/{tasks[r['run_id']]['id']}/complete", headers=AS,
                      json={"form_data": {"reason": "Customer is blocked in production", "severity": "high", "areas": ["api"]}}), 409)
        if r2["run_id"] in tasks:
            ok(c.post(f"{API}/tasks/{tasks[r2['run_id']]['id']}/reject", headers=AS, json={"comment": "Duplicate of T-0990"}), 409)
        sign_and_send(w_pay["trigger_url"], secrets["globex"], {"payment_id": "P-1", "amount": 12000, "currency": "USD", "country": "DE"}, key="seed-P-1")
        sign_and_send(w_pay["trigger_url"], secrets["globex"], {"payment_id": "P-2", "amount": 300, "currency": "EUR", "country": "FR"}, key="seed-P-2")
        sign_and_send(w_blk["trigger_url"], secrets["globex"], {"note": "try metadata"}, key="seed-ssrf")
        time.sleep(2)

    print("\nDone. Logins (password for every account: Passw0rd!)")
    print(f"  Super admin   {S.seed_platform_email} / {S.seed_platform_password}  -> /platform/login")
    print("  Acme          org 'acme':   admin@acme.test, asha@acme.test, ravi@acme.test")
    print("  Globex        org 'globex': admin@globex.test, meera@globex.test")
    print(f"Trigger URLs and fresh signing secrets written to {out.name} (git-ignored)")


if __name__ == "__main__":
    main()
