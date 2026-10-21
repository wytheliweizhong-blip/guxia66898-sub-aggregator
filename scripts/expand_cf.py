#!/usr/bin/env python3
"""把 Cloudflare 系 WS 节点复制绑定到本机实测优选的 CF IP 上。

CF 的 anycast 特性：同一个 worker/站点，任何可达的 CF 边缘 IP 都能接入，
靠 SNI/Host 路由。所以把 servername+host 完整的 WS 节点逐个复制到
CloudflareSpeedTest 测出的快 IP 上，就能得到一批"墙内真连得上"的节点。

输入: output/merged.yaml + ips.csv（cfst 结果）
输出: work/candidates.yaml（复制节点+原始节点） + work/cand-uris.json（可回推分享链接）

用法: python scripts/expand_cf.py [CF_IP数量]
"""
import base64
import csv
import ipaddress
import json
import re
import sys
import urllib.parse
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CF_NETS = [ipaddress.ip_network(c) for c in [
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22",
    "141.101.64.0/18", "108.162.192.0/18", "190.93.240.0/20", "188.114.96.0/20",
    "197.234.240.0/22", "198.41.128.0/17", "162.158.0.0/15", "104.16.0.0/13",
    "104.24.0.0/14", "172.64.0.0/13", "131.103.16.0/20",
]]


def is_cf(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.version == 4 and any(a in n for n in CF_NETS)


def read_ips(n: int) -> list:
    path = ROOT / "ips.csv"
    if not path.exists():
        raise SystemExit("缺少 ips.csv，先运行 CloudflareSpeedTest: cfst.exe -dd -p 30 -o ips.csv")
    rows = []
    with open(path, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            key = "IP 地址" if "IP 地址" in r else "IP"
            rows.append(r.get(key))
    return [x for x in rows if x][:n]


def to_uri(px: dict) -> str:
    """proxy dict -> 分享链接（用于生成 v2ray.txt）"""
    t = px.get("type")
    host = px["server"]
    port = px["port"]
    name = urllib.parse.quote(str(px.get("name", "")))
    if t == "vless":
        q = {"encryption": "none"}
        if px.get("tls"):
            q["security"] = "reality" if px.get("reality-opts") else "tls"
            if px.get("servername"):
                q["sni"] = px["servername"]
            if px.get("flow"):
                q["flow"] = px["flow"]
            if px.get("client-fingerprint"):
                q["fp"] = px["client-fingerprint"]
            for k, p in (px.get("reality-opts") or {}).items():
                q[{"public-key": "pbk", "short-id": "sid"}[k]] = p
        net = px.get("network")
        if net:
            q["type"] = net
        if net == "ws":
            ws = px.get("ws-opts") or {}
            q["path"] = ws.get("path", "/")
            h = (ws.get("headers") or {}).get("Host")
            if h:
                q["host"] = h
        if px.get("skip-cert-verify"):
            q["allowInsecure"] = "1"
        qs = urllib.parse.urlencode(q)
        return f"vless://{px['uuid']}@{host}:{port}?{qs}#{name}"
    if t == "trojan":
        q = {}
        if px.get("servername"):
            q["sni"] = px["servername"]
        net = px.get("network")
        if net:
            q["type"] = net
        if net == "ws":
            ws = px.get("ws-opts") or {}
            q["path"] = ws.get("path", "/")
        qs = urllib.parse.urlencode(q)
        return f"trojan://{urllib.parse.quote(px['password'])}@{host}:{port}?{qs}#{name}"
    if t == "vmess":
        info = {
            "v": "2", "ps": px.get("name", ""), "add": host, "port": port,
            "id": px["uuid"], "aid": px.get("alterId", 0),
            "scy": px.get("cipher", "auto"), "net": px.get("network", "tcp"),
            "type": "none", "host": "", "path": "", "tls": "", "sni": "",
        }
        if px.get("tls"):
            info["tls"] = "tls"
            info["sni"] = px.get("servername", "")
        if info["net"] == "ws":
            ws = px.get("ws-opts") or {}
            info["path"] = ws.get("path", "")
            info["host"] = (ws.get("headers") or {}).get("Host", "")
        if info["net"] == "grpc":
            info["path"] = (px.get("grpc-opts") or {}).get("grpc-service-name", "")
        b = base64.b64encode(json.dumps(info, ensure_ascii=False).encode()).decode()
        return f"vmess://{b}#{name}"
    if t == "ss":
        cred = base64.b64encode(
            f"{px.get('cipher')}:{px.get('password')}".encode()).decode()
        return f"ss://{urllib.parse.quote(cred)}@{host}:{port}#{name}"
    return ""


def main():
    n_ip = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    ips = read_ips(n_ip)
    proxies = yaml.safe_load(
        (ROOT / "output" / "merged.yaml").read_text(encoding="utf-8"))["proxies"]

    templates = [p for p in proxies
                 if p.get("type") in ("vless", "vmess", "trojan")
                 and p.get("network") == "ws"
                 and is_cf(str(p.get("server", "")))
                 and p.get("servername")
                 and (p.get("ws-opts") or {}).get("headers", {}).get("Host")]
    if not templates:
        print("警告：没找到可复制的 CF-WS 模板节点，仅测原始节点")

    cands = list(proxies)
    uris = {}
    used = set(p["name"] for p in proxies)
    for tp in templates:
        for i, ip in enumerate(ips, 1):
            cp = dict(tp)
            cp["server"] = ip
            nm = f"{tp['name'][:50]} | CF{i:02d}"
            while nm in used:
                nm += "x"
            used.add(nm)
            cp["name"] = nm
            cands.append(cp)
            u = to_uri(cp)
            if u:
                uris[nm] = u

    (ROOT / "work").mkdir(exist_ok=True)
    (ROOT / "work" / "candidates.yaml").write_text(
        yaml.safe_dump({"proxies": cands}, allow_unicode=True, sort_keys=False, width=4096),
        encoding="utf-8")
    (ROOT / "work" / "cand-uris.json").write_text(
        json.dumps(uris, ensure_ascii=False), encoding="utf-8")
    print(f"模板 {len(templates)} 个 × 优选 IP {len(ips)} 个 = 复制 {len(templates)*len(ips)}，"
          f"合计候选 {len(cands)} -> work/candidates.yaml")


if __name__ == "__main__":
    main()
