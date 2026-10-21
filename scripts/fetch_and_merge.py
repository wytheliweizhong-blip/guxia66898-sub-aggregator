#!/usr/bin/env python3
"""抓取 sources.txt 里的免费聚合订阅源，解析为 Clash(mihomo) proxies 并去重合并。

输出:
  output/merged.yaml      全部节点的 proxies 列表（测速用）
  output/merged-uris.json 节点名 -> 原始分享链接（生成 v2ray 订阅用）

用法: python scripts/fetch_and_merge.py
"""
import base64
import json
import re
import urllib.parse
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SOURCES_FILE = ROOT / "sources.txt"
OUT_DIR = ROOT / "output"

UA = {"User-Agent": "Mozilla/5.0 (sub-aggregator/1.0)"}
URI_RE = re.compile(
    r"(?:vmess|vless|trojan|ss|hysteria2|hy2|tuic)://[A-Za-z0-9+/@:%._~#?&=-]+", re.I
)
KNOWN_NETWORKS = {"tcp", "ws", "grpc", "h2", "httpupgrade"}


def b64pad(s: str) -> str:
    return s + "=" * (-len(s) % 4)


def fetch(url: str, timeout: int = 60) -> str:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def extract_uris(text: str) -> list:
    text = text.strip()
    if "://" not in text:  # 大多数聚合源是整体 base64 编码
        try:
            decoded = base64.urlsafe_b64decode(b64pad(text)).decode("utf-8", "ignore")
            if "://" in decoded:
                text = decoded
        except Exception:
            pass
    return [u.strip() for u in URI_RE.findall(text)]


def uniq_name(name, used: set) -> str:
    name = re.sub(r"[\r\n\t]", " ", (name or "").strip())[:80] or "node"
    base, i = name, 2
    while name in used:
        name = f"{base}#{i}"
        i += 1
    used.add(name)
    return name


def clean(p: dict) -> dict:
    return {k: v for k, v in p.items() if v is not None and v != ""}


def parse_vmess(uri: str):
    try:
        payload = uri[8:].split("#", 1)[0].split("/", 1)[0]
        info = json.loads(base64.b64decode(b64pad(payload)))
        server, port, uuid_ = str(info["add"]), int(info["port"]), str(info["id"])
        if not server or not port or not uuid_:
            return None
        p = {
            "name": info.get("ps") or f"{server}:{port}",
            "type": "vmess",
            "server": server,
            "port": port,
            "uuid": uuid_,
            "alterId": int(info.get("aid") or 0),
            "cipher": info.get("scy") or "auto",
            "udp": True,
        }
        net = (info.get("net") or "tcp").lower()
        if info.get("tls") == "tls":
            p["tls"] = True
            p["servername"] = info.get("sni") or info.get("host")
        if net == "ws":
            p["network"] = "ws"
            p["ws-opts"] = {"path": info.get("path") or "/"}
            if info.get("host"):
                p["ws-opts"]["headers"] = {"Host": info["host"]}
        elif net == "grpc":
            p["network"] = "grpc"
            p["grpc-opts"] = {"grpc-service-name": info.get("path") or ""}
        elif net in KNOWN_NETWORKS and net != "tcp":
            p["network"] = net
        return clean(p)
    except Exception:
        return None


def parse_vless(uri: str):
    try:
        u = urllib.parse.urlsplit(uri)
        q = urllib.parse.parse_qs(u.query)

        def g(k, d=None):
            return (q.get(k) or [d])[0]

        if not u.hostname or not u.port or not u.username:
            return None
        p = {
            "name": urllib.parse.unquote(u.fragment) or f"{u.hostname}:{u.port}",
            "type": "vless",
            "server": u.hostname,
            "port": u.port,
            "uuid": u.username,
            "udp": True,
        }
        sec = (g("security") or "").lower()
        if sec in ("tls", "reality"):
            p["tls"] = True
            p["servername"] = g("sni") or g("host")
            if sec == "reality":
                ro = {}
                if g("pbk"):
                    ro["public-key"] = g("pbk")
                if g("sid"):
                    ro["short-id"] = g("sid")
                if ro:
                    p["reality-opts"] = ro
            if g("fp"):
                p["client-fingerprint"] = g("fp")
        if g("flow"):
            p["flow"] = g("flow")
        net = (g("type") or "tcp").lower()
        if net == "ws":
            p["network"] = "ws"
            ws = {"path": urllib.parse.unquote(g("path") or "/")}
            if g("host"):
                ws["headers"] = {"Host": g("host")}
            p["ws-opts"] = ws
        elif net == "grpc":
            p["network"] = "grpc"
            p["grpc-opts"] = {
                "grpc-service-name": urllib.parse.unquote(
                    g("serviceName") or g("path") or ""
                )
            }
        elif net in KNOWN_NETWORKS and net != "tcp":
            p["network"] = net
        if str(g("allowInsecure") or g("insecure") or "").lower() in ("1", "true"):
            p["skip-cert-verify"] = True
        return clean(p)
    except Exception:
        return None


def parse_trojan(uri: str):
    try:
        u = urllib.parse.urlsplit(uri)
        q = urllib.parse.parse_qs(u.query)

        def g(k, d=None):
            return (q.get(k) or [d])[0]

        if not u.hostname or not u.port or not u.username:
            return None
        p = {
            "name": urllib.parse.unquote(u.fragment) or f"{u.hostname}:{u.port}",
            "type": "trojan",
            "server": u.hostname,
            "port": u.port,
            "password": urllib.parse.unquote(u.username),
            "udp": True,
        }
        sni = g("sni") or g("peer")
        if sni:
            p["servername"] = sni
        if g("fp"):
            p["client-fingerprint"] = g("fp")
        net = (g("type") or "tcp").lower()
        if net == "ws":
            p["network"] = "ws"
            ws = {"path": urllib.parse.unquote(g("path") or "/")}
            if g("host"):
                ws["headers"] = {"Host": g("host")}
            p["ws-opts"] = ws
        elif net == "grpc":
            p["network"] = "grpc"
            p["grpc-opts"] = {"grpc-service-name": g("serviceName") or ""}
        if str(g("allowInsecure") or "").lower() in ("1", "true"):
            p["skip-cert-verify"] = True
        return clean(p)
    except Exception:
        return None


def parse_ss(uri: str):
    body = uri[5:].split("#", 1)
    name = urllib.parse.unquote(body[1]).strip() if len(body) > 1 else ""
    main = body[0].split("?", 1)[0].split("/", 1)[0]
    try:
        if "@" in main:
            cred_b64, hostport = main.rsplit("@", 1)
            try:
                cred = base64.b64decode(b64pad(cred_b64)).decode()
            except Exception:
                cred = urllib.parse.unquote(cred_b64)
        else:
            whole = base64.b64decode(b64pad(main)).decode()
            cred, hostport = whole.rsplit("@", 1)
        method, password = cred.split(":", 1)
        host, port = hostport.rsplit(":", 1)
        p = {
            "name": name or f"{host}:{port}",
            "type": "ss",
            "server": host.strip("[]"),
            "port": int(port),
            "cipher": method,
            "password": password,
            "udp": True,
        }
        if "?" in uri:
            q = urllib.parse.parse_qs(uri.split("?", 1)[1])
            plugin = (q.get("plugin") or [None])[0]
            if plugin:
                parts = plugin.split(";")
                if parts[0] in ("obfs-local", "simple-obfs"):
                    po = {"mode": "http"}
                    for kv in parts[1:]:
                        if kv.startswith("obfs="):
                            po["mode"] = kv[5:]
                        elif kv.startswith("obfs-host="):
                            po["host"] = kv[10:]
                    p["plugin"] = "obfs"
                    p["plugin-opts"] = po
                elif parts[0] == "v2ray-plugin":
                    po = {"mode": "websocket"}
                    for kv in parts[1:]:
                        if kv.startswith("mode="):
                            po["mode"] = kv[5:]
                        elif kv.startswith("host="):
                            po["host"] = kv[5:]
                        elif kv.startswith("path="):
                            po["path"] = kv[5:]
                        elif kv == "tls":
                            po["tls"] = True
                    p["plugin"] = "v2ray-plugin"
                    p["plugin-opts"] = po
        return clean(p)
    except Exception:
        return None


def parse_hysteria2(uri: str):
    try:
        u = urllib.parse.urlsplit(uri)
        q = urllib.parse.parse_qs(u.query)

        def g(k, d=None):
            return (q.get(k) or [d])[0]

        if not u.hostname or not u.port:
            return None
        p = {
            "name": urllib.parse.unquote(u.fragment) or f"{u.hostname}:{u.port}",
            "type": "hysteria2",
            "server": u.hostname,
            "port": u.port,
            "password": urllib.parse.unquote(u.username or ""),
        }
        if g("sni"):
            p["sni"] = g("sni")
        if str(g("insecure") or g("allowInsecure") or "").lower() in ("1", "true"):
            p["skip-cert-verify"] = True
        if g("obfs"):
            p["obfs"] = g("obfs")
            if g("obfs-password"):
                p["obfs-password"] = g("obfs-password")
        return clean(p)
    except Exception:
        return None


def parse_uri(uri: str):
    low = uri.lower()
    if low.startswith("vmess://"):
        return parse_vmess(uri)
    if low.startswith("vless://"):
        return parse_vless(uri)
    if low.startswith("trojan://"):
        return parse_trojan(uri)
    if low.startswith("ss://"):
        return parse_ss(uri)
    if low.startswith(("hysteria2://", "hy2://")):
        return parse_hysteria2(uri)
    return None  # tuic/ssr 等少见协议暂不处理


def ydump(data) -> str:
    try:
        return yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=4096)
    except TypeError:  # PyYAML < 5.1 无 sort_keys 参数
        return yaml.safe_dump(data, allow_unicode=True, width=4096)


def dedupe_key(px: dict) -> str:
    return "|".join(
        str(px.get(k, ""))
        for k in ("type", "server", "port", "uuid", "password")
    )


def main():
    sources = [
        ln.strip()
        for ln in SOURCES_FILE.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    all_proxies, uris_map, used_names, seen = [], {}, set(), set()

    for src in sources:
        kept = dropped = 0
        try:
            text = fetch(src)
        except Exception as e:
            print(f"[FETCH_FAIL {e}] {src}")
            continue

        # Clash YAML 源（含 proxies: 字段），直接取 proxies
        if re.match(r"^\s*(proxies|mixed-port|port|mode|rules)\s*:", text):
            try:
                doc = yaml.safe_load(text)
                for px in (doc or {}).get("proxies") or []:
                    if not isinstance(px, dict) or not px.get("server"):
                        continue
                    key = dedupe_key(px)
                    if key in seen:
                        continue
                    seen.add(key)
                    px["name"] = uniq_name(str(px.get("name") or "node"), used_names)
                    all_proxies.append(px)
                    kept += 1
            except Exception:
                pass
            print(f"[yaml ok={kept}] {src}")
            continue

        uris = extract_uris(text)
        for u in uris:
            px = parse_uri(u)
            if not px:
                dropped += 1
                continue
            key = dedupe_key(px)
            if key in seen:
                dropped += 1
                continue
            seen.add(key)
            px["name"] = uniq_name(px["name"], used_names)
            all_proxies.append(px)
            uris_map[px["name"]] = u
            kept += 1
        print(f"[ok={kept} dropped={dropped}] {src}")

    OUT_DIR.mkdir(exist_ok=True)
    (OUT_DIR / "merged.yaml").write_text(ydump({"proxies": all_proxies}), encoding="utf-8")
    (OUT_DIR / "merged-uris.json").write_text(
        json.dumps(uris_map, ensure_ascii=False), encoding="utf-8"
    )
    print(f"TOTAL merged: {len(all_proxies)} proxies -> output/merged.yaml")


if __name__ == "__main__":
    main()
