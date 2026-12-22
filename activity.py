import hashlib

from flask import abort, jsonify, request

from CTFd.cache import cache
from CTFd.models import ChallengeFiles, Users, db
from CTFd.plugins import bypass_csrf_protection
from CTFd.utils.security.signing import unserialize
from CTFd.utils.user import authed, get_current_user, is_admin

from . import frontend, settings
from .common import ASSETS, blueprint, request_path
from .detection import _client_label, classify_client
from .models import ClientEvent

SAMPLE_WINDOW = 600
# A frontend may report the same refused request many times (a crawler retrying).
REPORT_WINDOW = 60
IGNORED_PREFIXES = ("/themes/", "/files/", "/static/", ASSETS)
# CTFd signs a challenge file's link for one hour (`CTFd.views.files`).
SIGNED_LINK_AGE = 3600


def _header(name, size=255):
    return (frontend.client_header(name) or "")[:size] or None


def _record(user, kind, label, method=None, path=None):
    """`user` is None for a request nobody was signed in for (reported by a frontend)."""
    try:
        db.session.add(
            ClientEvent(
                user_id=user.id if user else None,
                team_id=user.team_id if user else None,
                kind=kind,
                label=label[:64],
                ip=frontend.client_ip(),
                user_agent=_header("User-Agent"),
                referer=None if request.endpoint == "views.files" else _header("Referer"),
                method=method or request.method,
                path=(path or request_path())[:255],
            )
        )
        db.session.commit()
    except Exception:
        db.session.rollback()


def before_request(path, user):
    if request.endpoint == "views.files" or path.startswith(IGNORED_PREFIXES):
        return
    if frontend.background():
        return
    found = classify_client()
    if not found:
        return
    kind, label = found
    # A frontend without a key that sends the browser's own headers with the player's token:
    # keep the browser's client signal visible even though the transport is token-based.
    if kind == "api-token":
        client = _client_label()
        if client:
            kind = client[0]
    ua = frontend.client_header("User-Agent") or ""
    # Sample per route so session checks cannot mask a flag attempt or instance action.
    key = f"warden:client:{user.id}:{kind}:{request.method}:{request.endpoint}:{hashlib.sha256(ua.encode()).hexdigest()[:12]}"
    if cache.add(key, 1, timeout=SAMPLE_WINDOW):
        _record(user, kind, label)


def _download_user():
    """Who a challenge file is served to: the signed-in player, or the player a signed link was made for.

    CTFd's file links carry a signed token (`?token=`) that works without a session, so a link
    pasted into an AI assistant is fetched by the assistant itself, under its own User-Agent.
    That request is the player's: the token says whose link it is.
    """
    if authed():
        return None if is_admin() else get_current_user()
    token = request.args.get("token", "")
    if not token:
        return None
    try:
        data = unserialize(token, max_age=SIGNED_LINK_AGE)
        user = Users.query.filter_by(id=data.get("user_id")).first()
    except Exception:
        return None
    return None if user is None or user.type == "admin" else user


def _attachment(response):
    if request.method != "GET" or response.status_code not in (200, 206):
        return
    if frontend.background():
        return
    user = _download_user()
    if user is None:
        return
    file = ChallengeFiles.query.filter_by(location=request.view_args["path"]).first()
    if not file or not file.challenge:
        return
    # Only retain the filename. Signed URLs and storage directories are private.
    filename = file.location.rsplit("/", 1)[-1]
    kind, client = _client_label() or ("attachment", "")
    label = f"{response.status_code} · {file.challenge.name}"
    if client:
        label = f"{client} · {label}"
    _record(user, kind, label, path=f"/files/{filename}")


def after_request(response):
    if request.endpoint == "views.files":
        return _attachment(response)
    if (
        request.method != "POST"
        or request_path().rstrip("/") != "/api/v1/tokens"
        or response.status_code != 200
        or not authed()
        or is_admin()
    ):
        return
    user = get_current_user()
    if user is None:
        return
    data = (response.get_json(silent=True) or {}).get("data") or {}
    note = (data.get("description") or "").strip()
    _record(
        user,
        "api-token",
        "API token created" + (f": {note}" if note else ""),
        method="POST",
        path="/api/v1/tokens",
    )


@blueprint.route("/warden/client-signal", methods=["POST"])
def client_signal():
    if not authed() or is_admin() or not settings.enabled("client_activity"):
        return jsonify({"success": True})
    body = request.get_json(silent=True) or {}
    if not isinstance(body, dict) or not isinstance(body.get("signals", []), list):
        return jsonify({"success": False, "message": "Expected a list of signals."}), 400
    signals = [s[:40] for s in body.get("signals", [])[:6] if isinstance(s, str)]
    if not signals:
        return jsonify({"success": True})
    user = get_current_user()
    if cache.add(f"warden:client:{user.id}:webdriver", 1, timeout=SAMPLE_WINDOW):
        page = str(body.get("page") or "").split("?", 1)[0]
        _record(
            user,
            "automation",
            "browser automation: " + ", ".join(signals),
            method="JS",
            path=page or "-",
        )
    return jsonify({"success": True})


@blueprint.route("/warden/frontend/event", methods=["POST"])
@bypass_csrf_protection
def frontend_event():
    """A request the frontend saw and CTFd never will: refused, or to a page of the frontend's own.

    The frontend forwards the client's headers as for any call and says what was asked for:

        {"path": "/files/brief.zip", "method": "GET", "status": 401, "user_id": 12}

    `user_id` is CTFd's id of the player when the frontend can tell whose request it is (its own
    signed link, a session), else left out. Warden classifies the client itself and records the
    request only when it is an AI agent or automation; the frontend may also give its own verdict
    (`"kind": "ai" | "automation"`, with a short `"label"`), for signals only it can see.
    The answer says what was found, so the frontend can act on it.
    """
    if not frontend.trusted():
        abort(403)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"success": False, "message": "Expected a JSON object."}), 400
    if not settings.enabled("client_activity") or frontend.background():
        return jsonify({"success": True, "recorded": False})

    user = None
    if body.get("user_id") is not None:
        try:
            user = Users.query.filter_by(id=int(body["user_id"])).first()
        except (TypeError, ValueError):
            user = None
        if user is None:
            return jsonify({"success": False, "message": "No user with that ID."}), 404
        if user.type == "admin":
            return jsonify({"success": True, "recorded": False})

    note = str(body.get("label") or "").strip()[:32]
    found = _client_label()
    if found:
        kind, label = found
    elif body.get("kind") in ("ai", "automation"):
        kind, label = body["kind"], note or "reported by the frontend"
        note = ""
    else:
        return jsonify({"success": True, "recorded": False})

    path = str(body.get("path") or "-").split("?", 1)[0][:255]
    method = str(body.get("method") or "GET").upper()[:8]
    status = body.get("status")
    text = " · ".join(str(part) for part in (label, status if isinstance(status, int) else None, note) if part)
    who = f"u{user.id}" if user else f"ip{frontend.client_ip()}"
    key = "warden:report:" + hashlib.sha256(f"{who}:{kind}:{method}:{path}".encode()).hexdigest()[:24]
    recorded = bool(cache.add(key, 1, timeout=REPORT_WINDOW))
    if recorded:
        _record(user, kind, text, method=method, path=path)
    return jsonify({"success": True, "recorded": recorded, "kind": kind, "label": label})
