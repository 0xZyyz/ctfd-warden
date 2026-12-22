"""A frontend between the players and CTFd.

Some events keep CTFd private and put their own site in front of it: the site signs players in,
calls CTFd's API with each player's token, and serves the pages. CTFd then sees one client (the
site) instead of the players' browsers, and Warden would judge the site's IP and User-Agent.

A frontend that sends the key (`X-Warden-Frontend-Key`) is trusted to say who it is calling for:

    X-Warden-Client-IP           the player's address
    X-Warden-Client-User-Agent   the player's User-Agent, as received (empty when there was none)
    X-Warden-Client-<Header>     Accept-Language, Sec-CH-UA, Signature-Agent, Signature-Input, Referer
    X-Warden-Client-Device       a stable id for the player's browser (32 hex characters)

Without the key those headers are ignored, so a player who reaches CTFd directly cannot set them.
A trusted request with no `X-Warden-Client-IP` is the frontend's own work (a sync, a cron job):
nothing is recorded for it.
"""

import hashlib
import hmac
import ipaddress
import os
import re
import secrets

from flask import g, has_request_context, request

from CTFd.utils import get_config, set_config
from CTFd.utils.user import get_ip

KEY_HEADER = "X-Warden-Frontend-Key"
PREFIX = "X-Warden-Client-"
IP_HEADER = PREFIX + "IP"
DEVICE_HEADER = PREFIX + "Device"
# Headers Warden reads about a client; a trusted frontend forwards them with the prefix.
FORWARDED = ("User-Agent", "Accept-Language", "Sec-CH-UA", "Signature-Agent", "Signature-Input", "Referer")
CONFIG = "warden_frontend_key_hash"
ENV = "WARDEN_FRONTEND_KEY"


def _digest(key):
    return hashlib.sha256(key.encode()).hexdigest()


def _stored():
    """(digest of the key, where it comes from) or (None, None)."""
    key = os.environ.get(ENV, "").strip()
    if key:
        return _digest(key), "env"
    digest = (get_config(CONFIG) or "").strip()
    return (digest, "config") if digest else (None, None)


def source():
    """Where the key comes from: "env", "config" or None when no frontend is set up."""
    return _stored()[1]


def generate_key():
    """Store a new key (its digest only) and return it once, to be copied into the frontend."""
    key = secrets.token_urlsafe(32)
    set_config(CONFIG, _digest(key))
    return key


def clear_key():
    set_config(CONFIG, "")


def trusted():
    """True when this request carries the frontend's key."""
    if not has_request_context():
        return False
    if "warden_frontend" not in g:
        sent = request.headers.get(KEY_HEADER, "")
        digest = _stored()[0] if sent else None
        g.warden_frontend = bool(digest) and hmac.compare_digest(_digest(sent), digest)
    return g.warden_frontend


def background():
    """A trusted request the frontend makes for itself, not for a player's browser."""
    return trusted() and IP_HEADER not in request.headers


def client_header(name, default=None):
    """A header of the player's client: forwarded by a trusted frontend, else the request's own."""
    if trusted():
        return request.headers.get(PREFIX + name, default) if name in FORWARDED else default
    return request.headers.get(name, default)


def client_ip():
    if trusted():
        value = (request.headers.get(IP_HEADER) or "").strip()
        try:
            return str(ipaddress.ip_address(value))
        except ValueError:
            return None
    return get_ip()


def client_device():
    """The device id a trusted frontend keeps for the player's browser, or None."""
    value = request.headers.get(DEVICE_HEADER, "") if trusted() else ""
    return value if re.fullmatch(r"[0-9a-f]{32}", value) else None
