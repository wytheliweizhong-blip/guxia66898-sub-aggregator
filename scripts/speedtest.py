#!/usr/bin/env python3
"""节点测速与筛选：用 mihomo 内核做真实连通性/速度测试。

流程: 读取 output/merged.yaml
  1. 并发测全部节点延迟（HTTP 204 探活）筛掉死节点
  2. 取延迟最低的 TOP_K 个做真实下载测速
  3. 按下载速度排序，保留 KEEP 个，写出最终订阅

输出:
  output/clash.yaml   Clash/mihomo 客户端订阅（含 PROXY 手选组 + AUTO 自动优选组）
  output/v2ray.txt    v2rayN/v2rayNG 等通用 base64 订阅
  output/report.md    本轮测速报告

用法: python scripts/speedtest.py
环境变量: MIHOMO=mihomo 可执行文件路径  TOP_K=30 KEEP=30 LIMIT=0(限制测速节点数,调试用)
"""
import base64
import concurrent.futures as cf
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import yaml

# 测速必须直连：清掉代理环境变量，避免 urllib/curl 绕回本地代理
for _k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
    os.environ.pop(_k, None)

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "output"
WORK = ROOT / "work"
MIHOMO = os.environ.get("MIHOMO", str(ROOT / "mihomo"))
MIXED_PORT = int(os.environ.get("MIXED_PORT", "7890"))
CONTROLLER = os.environ.get("CONTROLLER", "127.0.0.1:9090")
API = f"http://{CONTROLLER}"
DELAY_URL = "https://www.gstatic.com/generate_204"
SPEED_URL = "https://speed.cloudflare.com/__down?bytes=25000000"
TOP_K = int(os.environ.get("TOP_K", "30"))     # 参加下载测速的候选数
KEEP = int(os.environ.get("KEEP", "30"))       # 最终保留节点数
LIMIT = int(os.environ.get("LIMIT", "0"))      # >0 时只测前 N 个节点（调试用）
SPEED_TIMEOUT = int(os.environ.get("SPEED_TIMEOUT", "20"))


def ydump(data) -> str:
    try:
        return yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=4096)
    except TypeError:  # PyYAML < 5.1 无 sort_keys 参数
        return yaml.safe_dump(data, allow_unicode=True, width=4096)


def api(path: str, payload=None, method: str = None, timeout: int = 20):
    req = urllib.request.Request(API + path, headers={"Content-Type": "application/json"})
    if method:
        req.get_method = lambda: method
    data = json.dumps(payload).encode() if payload is not None else (b"" if method in ("PUT", "POST") else None)
    with urllib.request.urlopen(req, data=data, timeout=timeout) as r:
        body = r.read().decode()
    return json.loads(body) if body else {}


def wait_core():
    for _ in range(60):
        try:
            api("/version", timeout=5)
            return
        except Exception:
            time.sleep(1)
    log = (WORK / "mihomo.log").read_text(encoding="utf-8", errors="ignore")
    raise SystemExit("mihomo 启动失败，日志末尾:\n" + "\n".join(log.splitlines()[-30:]))


def delay(name: str):
    try:
        r = api(
            f"/proxies/{urllib.parse.quote(name, safe='')}/delay"
            f"?timeout=5000&url={urllib.parse.quote(DELAY_URL, safe='')}",
            timeout=10,
        )
        return name, r.get("delay")
    except Exception:
        return name, None


def download_speed(name: str) -> float:
    """把 GLOBAL 切到该节点，通过本地混合端口真实下载一个文件测带宽（字节/秒）"""
    try:
        api("/proxies/GLOBAL", {"name": name}, "PUT")
        out = subprocess.run(
            ["curl", "-x", f"http://127.0.0.1:{MIXED_PORT}", "-o", os.devnull,
             "-sS", "-w", "%{speed_download}", "--max-time", str(SPEED_TIMEOUT), SPEED_URL],
            capture_output=True, text=True, timeout=SPEED_TIMEOUT + 15,
        ).stdout.strip()
        return float(out)
    except Exception:
        return 0.0


def main():
    nodes_file = Path(os.environ.get("NODES_FILE", str(OUT / "merged.yaml")))
    uris_file = Path(os.environ.get("URIS_FILE", str(OUT / "merged-uris.json")))
    proxies = yaml.safe_load(nodes_file.read_text(encoding="utf-8"))["proxies"]
    uris_map = json.loads(uris_file.read_text(encoding="utf-8"))
    if LIMIT > 0:
        proxies = proxies[:LIMIT]
    print(f"loaded {len(proxies)} proxies")

    WORK.mkdir(exist_ok=True)
    test_cfg = {
        "mixed-port": MIXED_PORT,
        "mode": "global",
        "external-controller": CONTROLLER,
        "log-level": "warning",
        "proxies": proxies,
    }
    cfg_path = WORK / "test-config.yaml"
    cfg_path.write_text(ydump(test_cfg), encoding="utf-8")
    log = open(WORK / "mihomo.log", "w", encoding="utf-8")
    proc = subprocess.Popen([MIHOMO, "-f", str(cfg_path), "-d", str(WORK)],
                            stdout=log, stderr=subprocess.STDOUT)
    try:
        wait_core()
        print("core up, delay testing...")
        with cf.ThreadPoolExecutor(max_workers=16) as ex:
            results = list(ex.map(delay, [p["name"] for p in proxies]))
        alive = sorted([(n, d) for n, d in results if d], key=lambda x: x[1])
        print(f"alive {len(alive)}/{len(proxies)}")

        cands = [n for n, _ in alive[:TOP_K]]
        speed = {}
        for i, n in enumerate(cands):
            speed[n] = download_speed(n)
            print(f"  [{i + 1}/{len(cands)}] {speed[n] / 1e6:6.2f} MB/s  {n}")
        ranked = sorted(cands, key=lambda n: speed[n], reverse=True)
        keep = ranked[:KEEP]
        # 测速候选不足 KEEP 时用其余存活节点（按延迟）补齐
        if len(keep) < KEEP:
            keep += [n for n, _ in alive if n not in speed][: KEEP - len(keep)]

        by_name = {p["name"]: p for p in proxies}
        final = [by_name[n] for n in keep if n in by_name]
        if not final:
            raise SystemExit("没有可用节点，检查 merged.yaml 或网络")
        names = [p["name"] for p in final]

        sub_cfg = {
            "mixed-port": 7890,
            "allow-lan": False,
            "mode": "rule",
            "log-level": "warning",
            "proxies": final,
            "proxy-groups": [
                {"name": "PROXY", "type": "select", "proxies": ["AUTO"] + names},
                {"name": "AUTO", "type": "url-test", "url": DELAY_URL,
                 "interval": 300, "tolerance": 50, "proxies": names},
            ],
            "rules": ["MATCH,PROXY"],
        }
        (OUT / "clash.yaml").write_text(ydump(sub_cfg), encoding="utf-8")
        sub_uris = [uris_map[n] for n in keep if n in uris_map]
        (OUT / "v2ray.txt").write_text(
            base64.b64encode("\n".join(sub_uris).encode()).decode(), encoding="utf-8"
        )

        lat = dict(alive)

        def esc(s: str) -> str:  # 防止节点名里的 | 破坏 Markdown 表格
            return s.replace("|", "\\|")

        lines = ["# 测速报告", "",
                 f"- 节点总数: {len(proxies)}，存活: {len(alive)}，"
                 f"下载测速: {len(cands)}，保留: {len(final)}", "",
                 "| # | 节点 | 延迟 | 下载速度 |", "|---|---|---|---|"]
        for i, n in enumerate(keep):
            d = lat.get(n)
            mb = speed.get(n)
            tail = f"{(mb / 1e6):.2f} MB/s" if mb is not None else "未测"
            lines.append(f"| {i + 1} | {esc(n)} | {d} ms | {tail} |")
        (OUT / "report.md").write_text("\n".join(lines), encoding="utf-8")
        print(f"done -> output/clash.yaml ({len(final)} nodes)")
    finally:
        proc.terminate()
        log.close()


if __name__ == "__main__":
    main()
