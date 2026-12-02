"""可选局域网 / Tailscale 远程托管模式：默认严格关闭（仅 127.0.0.1），开启后通过一次性配对令牌授权远程设备。

安全边界：
1. 默认 `enabled = False`：后端只接受本机 Host（127.0.0.1 / localhost），外机全部 403。
2. 启用后，仅本机（localhost）可修改远程设置、生成一次性配对码或一键注销全部远程设备。
3. 远程设备必须兑换 10 分钟有效的单次配对令牌，换取存库哈希的 HttpOnly Cookie / Bearer 会话；
   所有非 GET 变更接口依然强制校验 X-Studio-Client 请求头防 CSRF。
"""
from __future__ import annotations

import hashlib
import ipaddress
import os
import secrets
import shutil
import socket
import subprocess
import time
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from ..store.db import Store

REMOTE_SETTINGS_KEY = "remote_access"
SESSION_COOKIE_NAME = "phynoma_remote_session"
LOCAL_HOSTS = {"127.0.0.1", "localhost", "testserver", "::1"}
PAIRING_TTL_SECONDS = 600

router = APIRouter()


class RemoteSettings(BaseModel):
    enabled: bool = False
    allow_lan: bool = True
    allow_tailscale: bool = True
    session_ttl_days: int = Field(default=30, ge=1, le=90)


@dataclass
class PairingToken:
    token_hash: str
    label: str
    created_at: float
    expires_at: float


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def is_local_host(host_header: str | None) -> bool:
    raw = (host_header or "").strip()
    if raw.startswith("["):
        host = raw.split("]", 1)[0].lstrip("[")
    else:
        host = raw.rsplit(":", 1)[0]
    return host.lower() in LOCAL_HOSTS


def is_local_client(request: Request) -> bool:
    if not is_local_host(request.headers.get("host")):
        return False
    client_host = request.client.host if request.client else ""
    if not client_host or client_host in ("testclient", "127.0.0.1", "::1", "localhost"):
        return True
    try:
        return ipaddress.ip_address(client_host).is_loopback
    except ValueError:
        return False


def detect_network_addresses() -> dict[str, list[str]]:
    """被动探测本机局域网 IPv4 与 Tailscale IPv4（100.64.0.0/10），供生成配对链接。"""
    lan: list[str] = []
    tailscale: list[str] = []
    cgnat = ipaddress.ip_network("100.64.0.0/10")

    # 1. 尝试探测默认路由出口 IP
    candidates: set[str] = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            candidates.add(s.getsockname()[0])
        finally:
            s.close()
    except OSError:
        pass

    # 2. 枚举本机主机名关联的 IPv4
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip_str = info[4][0]
            if ip_str:
                candidates.add(ip_str)
    except OSError:
        pass

    # 3. 若安装了 tailscale CLI，顺带获取 Tailscale IPv4
    ts_bin = shutil.which("tailscale")
    if ts_bin:
        try:
            flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            r = subprocess.run([ts_bin, "ip", "-4"], capture_output=True, text=True, timeout=2, creationflags=flags)
            if r.returncode == 0:
                for line in r.stdout.splitlines():
                    ip_str = line.strip()
                    if ip_str:
                        candidates.add(ip_str)
        except Exception:
            pass

    for ip_str in sorted(candidates):
        try:
            addr = ipaddress.ip_address(ip_str)
        except ValueError:
            continue
        if addr.is_loopback or addr.is_link_local or addr.is_multicast:
            continue
        if addr in cgnat:
            tailscale.append(ip_str)
        elif addr.is_private:
            lan.append(ip_str)

    return {"lan": lan, "tailscale": tailscale}


class RemoteAccessManager:
    """管理远程模式配置、内存一次性配对码和数据库持久化会话。"""

    def __init__(self, store: Store, *, listening_host: str = "127.0.0.1", port: int = 8765):
        self.store = store
        self.listening_host = listening_host
        self.port = port
        self._pairings: dict[str, PairingToken] = {}

    def settings(self) -> RemoteSettings:
        raw = self.store.get_setting(REMOTE_SETTINGS_KEY)
        if not isinstance(raw, dict):
            return RemoteSettings()
        try:
            return RemoteSettings.model_validate(raw)
        except Exception:
            return RemoteSettings()

    def save_settings(self, cfg: RemoteSettings) -> RemoteSettings:
        self.store.set_setting(REMOTE_SETTINGS_KEY, cfg.model_dump())
        if not cfg.enabled:
            self._pairings.clear()
        return cfg

    def _prune_pairings(self) -> None:
        now = time.time()
        expired = [k for k, v in self._pairings.items() if v.expires_at <= now]
        for k in expired:
            self._pairings.pop(k, None)

    def create_pairing(self, label: str = "手机 / 远程设备") -> dict[str, Any]:
        self._prune_pairings()
        raw_token = secrets.token_urlsafe(24)
        th = hash_token(raw_token)
        now = time.time()
        exp = now + PAIRING_TTL_SECONDS
        self._pairings[th] = PairingToken(token_hash=th, label=label[:60] or "远程设备", created_at=now, expires_at=exp)
        addrs = detect_network_addresses()
        cfg = self.settings()
        urls: list[dict[str, str]] = []
        if cfg.allow_tailscale:
            for ip in addrs["tailscale"]:
                urls.append({"kind": "tailscale", "ip": ip, "url": f"http://{ip}:{self.port}/?pair={raw_token}"})
        if cfg.allow_lan:
            for ip in addrs["lan"]:
                urls.append({"kind": "lan", "ip": ip, "url": f"http://{ip}:{self.port}/?pair={raw_token}"})
        if not urls:
            urls.append({"kind": "local", "ip": "127.0.0.1", "url": f"http://127.0.0.1:{self.port}/?pair={raw_token}"})
        return {
            "token": raw_token,
            "expires_at": exp,
            "ttl_seconds": PAIRING_TTL_SECONDS,
            "urls": urls,
        }

    def redeem_pairing(self, raw_token: str, *, label: str | None = None, client_ip: str = "", user_agent: str = "") -> tuple[str, dict[str, Any]]:
        self._prune_pairings()
        th = hash_token((raw_token or "").strip())
        entry = self._pairings.pop(th, None)
        if entry is None or entry.expires_at <= time.time():
            raise ValueError("配对令牌无效、已过期或已被使用，请在主机重新生成。")
        cfg = self.settings()
        session_token = secrets.token_urlsafe(32)
        sess = self.store.create_remote_session(
            token_hash=hash_token(session_token),
            label=(label or entry.label or "远程设备").strip()[:80],
            client_ip=client_ip,
            user_agent=user_agent,
            ttl_seconds=cfg.session_ttl_days * 86400,
        )
        return session_token, sess

    def authenticate(self, request: Request) -> dict[str, Any] | None:
        raw = request.cookies.get(SESSION_COOKIE_NAME)
        if not raw:
            auth = request.headers.get("authorization") or ""
            if auth.lower().startswith("bearer "):
                raw = auth[7:].strip()
        if not raw:
            return None
        sess = self.store.get_remote_session_by_hash(hash_token(raw))
        if not sess:
            return None
        # 节流更新 last_seen_at（每 60 秒最多写一次库）
        if time.time() - float(sess.get("last_seen_at") or 0) > 60:
            client_ip = request.client.host if request.client else ""
            self.store.touch_remote_session(sess["id"], client_ip)
        return sess

    def status_payload(self, *, is_local: bool) -> dict[str, Any]:
        self._prune_pairings()
        cfg = self.settings()
        addrs = detect_network_addresses()
        return {
            "enabled": cfg.enabled,
            "allow_lan": cfg.allow_lan,
            "allow_tailscale": cfg.allow_tailscale,
            "session_ttl_days": cfg.session_ttl_days,
            "listening_host": self.listening_host,
            "port": self.port,
            "needs_restart_to_bind": bool(cfg.enabled and self.listening_host in ("127.0.0.1", "localhost")),
            "addresses": addrs,
            "sessions": self.store.list_remote_sessions(),
            "pending_pairings": len(self._pairings),
            "is_local": is_local,
        }


def _mgr(request: Request) -> RemoteAccessManager:
    return request.app.state.remote


def _require_local(request: Request) -> None:
    if not is_local_client(request):
        raise HTTPException(403, "此安全操作仅允许在本机控制台执行")


@router.get("/api/remote/status")
async def get_remote_status(request: Request):
    return _mgr(request).status_payload(is_local=is_local_client(request))


@router.put("/api/remote/settings")
async def put_remote_settings(body: RemoteSettings, request: Request):
    _require_local(request)
    mgr = _mgr(request)
    mgr.save_settings(body)
    return mgr.status_payload(is_local=True)


class PairBody(BaseModel):
    label: str = "手机 / 远程设备"


@router.post("/api/remote/pair")
async def create_remote_pair(body: PairBody, request: Request):
    _require_local(request)
    mgr = _mgr(request)
    if not mgr.settings().enabled:
        raise HTTPException(400, "请先开启「局域网 / Tailscale 远程访问」后再生成配对链接")
    return mgr.create_pairing(body.label)


class RedeemBody(BaseModel):
    token: str = Field(min_length=8)
    label: str | None = None


@router.post("/api/remote/redeem")
async def redeem_remote_pair(body: RedeemBody, request: Request, response: Response):
    mgr = _mgr(request)
    if not mgr.settings().enabled:
        raise HTTPException(403, "主机未开启远程访问模式")
    client_ip = request.client.host if request.client else ""
    ua = request.headers.get("user-agent") or ""
    try:
        session_token, sess = mgr.redeem_pairing(body.token, label=body.label, client_ip=client_ip, user_agent=ua)
    except ValueError as e:
        raise HTTPException(401, str(e))
    max_age = mgr.settings().session_ttl_days * 86400
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session_token,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        path="/",
    )
    return {
        "ok": True,
        "session_token": session_token,
        "session": {
            "id": sess["id"],
            "label": sess["label"],
            "expires_at": sess["expires_at"],
        },
    }


@router.post("/api/remote/logout")
async def logout_remote(request: Request, response: Response):
    mgr = _mgr(request)
    sess = mgr.authenticate(request)
    if sess:
        mgr.store.revoke_remote_session(sess["id"])
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    return {"ok": True}


@router.delete("/api/remote/sessions/{sid}")
async def revoke_remote_session(sid: str, request: Request):
    _require_local(request)
    if not _mgr(request).store.revoke_remote_session(sid):
        raise HTTPException(404, "远程会话不存在")
    return {"ok": True}


@router.post("/api/remote/sessions/revoke-all")
async def revoke_all_remote_sessions(request: Request):
    _require_local(request)
    count = _mgr(request).store.revoke_all_remote_sessions()
    return {"ok": True, "revoked": count}
