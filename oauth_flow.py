"""
OAuth 2.0 "Connect" flow for Jira (Atlassian 3LO), GitHub, Slack and ClickUp.
"""
import os
import secrets
from datetime import datetime, timedelta
from urllib.parse import urlencode

import requests
from flask import Blueprint, jsonify, redirect, request, session
from requests.auth import HTTPBasicAuth

from database import (
    SessionLocal, delete_connection, get_connection, list_connections, save_connection,
    get_oauth_client, save_oauth_client,
)

MARKER = "__oauth__"
oauth_bp = Blueprint("oauth", __name__)

class OAuthError(Exception):
    pass

PROVIDERS = {
    "github": {
        "label": "GitHub",
        "authorize_url": "https://github.com/login/oauth/authorize",
        "token_url": "https://github.com/login/oauth/access_token",
        "scope": "repo read:user",
    },
    "slack": {
        "label": "Slack",
        "authorize_url": "https://slack.com/oauth/v2/authorize",
        "token_url": "https://slack.com/api/oauth.v2.access",
        "user_scope": "channels:read,groups:read,channels:history,groups:history,users:read,lists:read",
    },
    "jira": {
        "label": "Jira",
        "authorize_url": "https://auth.atlassian.com/authorize",
        "token_url": "https://auth.atlassian.com/oauth/token",
        "scope": "read:jira-work read:jira-user offline_access",
        "env_prefix": "JIRA",
    },
    "clickup": {
        "label": "ClickUp",
        "authorize_url": "https://app.clickup.com/api",
        "token_url": "https://api.clickup.com/api/v2/oauth/token",
    },
}

def _client(provider):
    prefix = PROVIDERS[provider].get("env_prefix") or provider.upper()
    cid = os.environ.get(f"{prefix}_CLIENT_ID", "").strip()
    secret = os.environ.get(f"{prefix}_CLIENT_SECRET", "").strip()
    if cid and secret:
        return cid, secret
    db = SessionLocal()
    try:
        return get_oauth_client(db, provider)
    finally:
        db.close()

def _configured(provider):
    cid, secret = _client(provider)
    return bool(cid and secret)

def _redirect_uri(provider):
    base = os.environ.get("OAUTH_REDIRECT_BASE", "").strip().rstrip("/") or request.host_url.rstrip("/")
    return f"{base}/oauth/{provider}/callback"

def _api_key_ok():
    key = os.environ.get("TEAM_PULSE_API_KEY", "").strip()
    return bool(key) and (request.headers.get("X-API-Key") or "").strip() == key

def _authed():
    # Trust the session cookie (Admin login) OR the API key
    return bool(session.get("authenticated")) or _api_key_ok()

def _json(res, what):
    try:
        return res.json()
    except ValueError:
        raise OAuthError(f"{what} returned an unreadable response (HTTP {res.status_code}).")

def _exchange(provider, code):
    cid, secret = _client(provider)
    cfg = PROVIDERS[provider]
    redirect_uri = _redirect_uri(provider)

    if provider == "github":
        j = _json(requests.post(cfg["token_url"], headers={"Accept": "application/json"}, timeout=20, data={
            "client_id": cid, "client_secret": secret, "code": code, "redirect_uri": redirect_uri}), "GitHub")
        if not j.get("access_token"):
            raise OAuthError(j.get("error_description") or j.get("error") or "GitHub did not return a token.")
        me = _json(requests.get("https://api.github.com/user", timeout=15, headers={
            "Authorization": f"Bearer {j['access_token']}", "Accept": "application/vnd.github+json"}), "GitHub")
        return {"access_token": j["access_token"], "refresh_token": None, "expires_in": None,
                "account": me.get("login", ""), "extra": {"login": me.get("login", ""), "name": me.get("name") or ""}}

    if provider == "slack":
        j = _json(requests.post(cfg["token_url"], timeout=20, data={
            "client_id": cid, "client_secret": secret, "code": code, "redirect_uri": redirect_uri}), "Slack")
        if not j.get("ok"):
            raise OAuthError(f"Slack: {j.get('error', 'token exchange failed')}")
        user = j.get("authed_user") or {}
        token = user.get("access_token")
        if not token:
            raise OAuthError("Slack did not return a user token. Check the app's User Token Scopes.")
        auth = _json(requests.get("https://slack.com/api/auth.test", timeout=15,
                                  headers={"Authorization": f"Bearer {token}"}), "Slack")
        who = auth.get("user") or user.get("id", "")
        team = auth.get("team") or (j.get("team") or {}).get("name", "")
        return {"access_token": token, "refresh_token": user.get("refresh_token"),
                "expires_in": user.get("expires_in"),
                "account": f"{who} on {team}".strip(), "extra": {"team": team, "user": who}}

    if provider == "jira":
        j = _json(requests.post(cfg["token_url"], timeout=20, json={
            "grant_type": "authorization_code", "client_id": cid, "client_secret": secret,
            "code": code, "redirect_uri": redirect_uri}), "Atlassian")
        if not j.get("access_token"):
            raise OAuthError(j.get("error_description") or j.get("error") or "Atlassian did not return a token.")
        token = j["access_token"]
        sites = _json(requests.get("https://api.atlassian.com/oauth/token/accessible-resources", timeout=15,
                                   headers={"Authorization": f"Bearer {token}", "Accept": "application/json"}),
                      "Atlassian")
        if not isinstance(sites, list) or not sites:
            raise OAuthError("This Atlassian account has no Jira site the app can access.")
        site = sites[0]
        wanted = os.environ.get("JIRA_SITE_URL", "").strip().rstrip("/")
        if wanted:
            site = next((s for s in sites if (s.get("url") or "").rstrip("/") == wanted), site)
        me = _json(requests.get(f"https://api.atlassian.com/ex/jira/{site['id']}/rest/api/3/myself", timeout=15,
                                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"}), "Jira")
        domain = (site.get("url") or "").replace("https://", "").replace("http://", "").strip("/")
        return {"access_token": token, "refresh_token": j.get("refresh_token"), "expires_in": j.get("expires_in"),
                "account": me.get("displayName") or me.get("emailAddress") or "",
                "extra": {"cloud_id": site["id"], "domain": domain, "site_name": site.get("name", ""),
                          "email": me.get("emailAddress") or ""}}

    if provider == "clickup":
        res = requests.post(cfg["token_url"], timeout=20, json={
            "client_id": cid, "client_secret": secret, "code": code})
        j = _json(res, "ClickUp")
        if not j.get("access_token"):
            raise OAuthError(j.get("err") or j.get("error") or "ClickUp did not return a token.")
        me = _json(requests.get("https://api.clickup.com/api/v2/user", timeout=15,
                                headers={"Authorization": j["access_token"]}), "ClickUp")
        u = me.get("user") or {}
        return {"access_token": j["access_token"], "refresh_token": None, "expires_in": None,
                "account": u.get("username") or u.get("email") or "", "extra": {"email": u.get("email") or ""}}

    raise OAuthError("Unknown provider.")

def _refresh(provider, conn):
    cid, secret = _client(provider)
    cfg = PROVIDERS[provider]
    if provider == "jira":
        j = _json(requests.post(cfg["token_url"], timeout=20, json={
            "grant_type": "refresh_token", "client_id": cid, "client_secret": secret,
            "refresh_token": conn["refresh_token"]}), "Atlassian")
    elif provider == "slack":
        j = _json(requests.post(cfg["token_url"], timeout=20, data={
            "grant_type": "refresh_token", "client_id": cid, "client_secret": secret,
            "refresh_token": conn["refresh_token"]}), "Slack")
        if not j.get("ok"):
            raise OAuthError(f"Slack refresh failed: {j.get('error')}")
        j = {"access_token": j.get("access_token"), "refresh_token": j.get("refresh_token"),
             "expires_in": j.get("expires_in")}
    else:
        raise OAuthError(f"{provider} tokens cannot be refreshed.")
    if not j.get("access_token"):
        raise OAuthError(j.get("error_description") or "Refresh failed. Reconnect this account in Settings.")
    expires = datetime.utcnow() + timedelta(seconds=int(j["expires_in"])) if j.get("expires_in") else None
    db = SessionLocal()
    try:
        save_connection(db, provider, j["access_token"], j.get("refresh_token") or conn["refresh_token"],
                        expires, conn["account"], conn["extra"])
    finally:
        db.close()
    return j["access_token"]

def fresh_connection(provider):
    db = SessionLocal()
    try:
        conn = get_connection(db, provider)
    finally:
        db.close()
    if not conn:
        return None
    exp = conn.get("expires_at")
    if exp and exp - datetime.utcnow() < timedelta(seconds=90) and conn.get("refresh_token"):
        try:
            conn["access_token"] = _refresh(provider, conn)
        except Exception as e:
            print(f"[oauth] refresh failed for {provider}: {e}")
    return conn

def connected_providers():
    db = SessionLocal()
    try:
        return set(list_connections(db))
    finally:
        db.close()

def jira_request(method, domain, path, email, token, **kwargs):
    db = SessionLocal()
    try:
        conn = get_connection(db, "jira")
    finally:
        db.close()
    if conn and token and token == conn["access_token"]:
        url = f"https://api.atlassian.com/ex/jira/{conn['extra']['cloud_id']}{path}"
        headers = dict(kwargs.pop("headers", {}) or {})
        headers.update({"Authorization": f"Bearer {token}", "Accept": "application/json"})
        return requests.request(method, url, headers=headers, **kwargs)
    return requests.request(method, f"https://{domain}{path}", auth=HTTPBasicAuth(email, token), **kwargs)

@oauth_bp.route("/oauth/status")
def oauth_status():
    db = SessionLocal()
    try:
        conns = list_connections(db)
    finally:
        db.close()
    out = {}
    for p, cfg in PROVIDERS.items():
        c = conns.get(p)
        out[p] = {"label": cfg["label"], "configured": _configured(p), "connected": bool(c),
                  "account": (c or {}).get("account", ""), "redirect_uri": _redirect_uri(p), "email": (c or {}).get("email", ""),
                  "domain": (c or {}).get("domain", ""), "site_name": (c or {}).get("site_name", "")}
    return jsonify({"providers": out, "session": bool(session.get("authenticated")),
                    "encrypted": bool(os.environ.get("TEAM_PULSE_ENC_KEY", "").strip())})

@oauth_bp.route("/oauth/<provider>/config", methods=["POST"])
def oauth_config(provider):
    if provider not in PROVIDERS:
        return jsonify({"error": "Unknown provider"}), 404
    data = request.get_json(silent=True) or {}
    cid = str(data.get("client_id") or "").strip()
    secret = str(data.get("client_secret") or "").strip()
    if not cid or not secret:
        return jsonify({"error": "Client ID and Client Secret are both required."}), 400

    # If the Admin session cookie is active, allow saving.
    if not _authed():
        enforced = bool(os.environ.get("TEAM_PULSE_API_KEY", "").strip())
        env_cid = os.environ.get(f"{PROVIDERS[provider].get('env_prefix') or provider.upper()}_CLIENT_ID", "").strip()
        if enforced or env_cid or any(_client(provider)):
            return jsonify({"error": "Unauthorized."}), 401

    db = SessionLocal()
    try:
        save_oauth_client(db, provider, cid, secret)
    finally:
        db.close()
    return jsonify({"success": True})

@oauth_bp.route("/oauth/<provider>/start")
def oauth_start(provider):
    if provider not in PROVIDERS:
        return redirect("/?oauth_error=Unknown+provider")
    if not _configured(provider):
        prefix = PROVIDERS[provider].get("env_prefix") or provider.upper()
        return redirect("/?oauth_error=" + f"{PROVIDERS[provider]['label']} is not configured. Set {prefix}_CLIENT_ID and {prefix}_CLIENT_SECRET.".replace(" ", "+"))
    cfg = PROVIDERS[provider]
    cid, _ = _client(provider)
    state = secrets.token_urlsafe(24)
    session["oauth_state"] = state
    session["oauth_provider"] = provider
    redirect_uri = _redirect_uri(provider)

    if provider == "github":
        params = {"client_id": cid, "redirect_uri": redirect_uri, "scope": cfg["scope"], "state": state}
    elif provider == "slack":
        params = {"client_id": cid, "redirect_uri": redirect_uri, "user_scope": cfg["user_scope"], "state": state}
    elif provider == "jira":
        params = {"audience": "api.atlassian.com", "client_id": cid, "scope": cfg["scope"],
                  "redirect_uri": redirect_uri, "state": state, "response_type": "code", "prompt": "consent"}
    else:
        params = {"client_id": cid, "redirect_uri": redirect_uri, "state": state}
    return redirect(f"{cfg['authorize_url']}?{urlencode(params)}")

@oauth_bp.route("/oauth/<provider>/callback")
def oauth_callback(provider):
    def back(**q):
        return redirect("/?" + urlencode(q))

    if provider not in PROVIDERS:
        return back(oauth_error="Unknown provider")
    expected = session.pop("oauth_state", None)
    expected_provider = session.pop("oauth_provider", None)
    if request.args.get("error"):
        return back(oauth_error=f"{PROVIDERS[provider]['label']}: {request.args.get('error_description') or request.args['error']}")
    if not expected or expected != request.args.get("state") or expected_provider != provider:
        return back(oauth_error="The sign-in session expired or did not match. Please try Connect again.")
    code = request.args.get("code")
    if not code:
        return back(oauth_error="No authorization code was returned.")
    try:
        r = _exchange(provider, code)
        expires = datetime.utcnow() + timedelta(seconds=int(r["expires_in"])) if r.get("expires_in") else None
        db = SessionLocal()
        try:
            save_connection(db, provider, r["access_token"], r.get("refresh_token"), expires,
                            r.get("account", ""), r.get("extra") or {})
        finally:
            db.close()
    except (OAuthError, requests.exceptions.RequestException) as e:
        return back(oauth_error=str(e))
    session["authenticated"] = True
    return back(oauth="connected", provider=provider)

@oauth_bp.route("/oauth/<provider>/disconnect", methods=["POST"])
def oauth_disconnect(provider):
    if provider not in PROVIDERS:
        return jsonify({"error": "Unknown provider"}), 404
    if not _authed():
        return jsonify({"error": "Unauthorized."}), 401
    db = SessionLocal()
    try:
        delete_connection(db, provider)
    except Exception as e:                      # e.g. database unreachable: answer with a readable JSON error
        db.rollback()
        return jsonify({"error": f"Could not disconnect {provider}: {type(e).__name__}: {e}"}), 500
    finally:
        db.close()
    return jsonify({"success": True})

TOKEN_KEYS = (("ghToken", "github"), ("slackToken", "slack"), ("clickupToken", "clickup"))

def inject_oauth_tokens(body):
    if not isinstance(body, dict):
        return
    for key, provider in TOKEN_KEYS:
        if body.get(key) == MARKER:
            conn = fresh_connection(provider)
            body[key] = conn["access_token"] if conn else ""
    if body.get("jiraToken") == MARKER:
        conn = fresh_connection("jira")
        if conn:
            body["jiraToken"] = conn["access_token"]
            body["jiraEmail"] = conn["extra"].get("email") or "oauth-user"
            body["jiraDomain"] = conn["extra"].get("domain", "")
        else:
            body["jiraToken"] = ""

def init_oauth(app):
    app.register_blueprint(oauth_bp)

    @app.before_request
    def _inject_tokens():
        if request.method != "POST" or not request.path.startswith("/api/") or not _authed():
            return None
        body = request.get_json(silent=True)
        inject_oauth_tokens(body)
        return None