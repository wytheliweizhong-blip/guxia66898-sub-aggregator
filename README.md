# sub-aggregator — 免费节点聚合 + 自动测速优选

把多个免费聚合订阅源合并成一个**固定不变的订阅链接**，并用 GitHub Actions 每 6 小时自动：
抓取源订阅 → 解析合并去重 → 探活测延迟 → 对延迟最优的节点做真实下载测速 → 只保留最快的节点。

## 一次性部署（约 2 分钟）

1. 注册/登录 GitHub，点右上角 **+** → **Import repository**（或 New repository 后上传本目录全部文件）
   - 仓库名随意（如 `sub-aggregator`），**Public**（Private 无法裸连 raw 链接）
2. 推送后进入仓库 **Actions** 页，选择 **Update Subscription** → **Run workflow** 手动跑第一次
3. 跑完后（约 10~15 分钟），你的专属订阅链接就是（把 `<用户名>/<仓库名>` 换成你的）：

   | 客户端 | 订阅链接 |
   |---|---|
   | Clash Verge Rev / mihomo / OpenClash | `https://raw.githubusercontent.com/<用户名>/<仓库名>/main/output/clash.yaml` |
   | v2rayN / v2rayNG / Shadowrocket | `https://raw.githubusercontent.com/<用户名>/<仓库名>/main/output/v2ray.txt` |
   | 国内 raw 打不开时用 jsdelivr 镜像 | `https://cdn.jsdelivr.net/gh/<用户名>/<仓库名>@main/output/clash.yaml` |

之后 Actions 每 6 小时自动更新一次内容，**链接永远不变**，客户端开"自动更新"即可。

## 文件说明

| 文件 | 作用 |
|---|---|
| `sources.txt` | 订阅源列表，想增删源改这里 |
| `scripts/fetch_and_merge.py` | 抓取、解析（vmess/vless/trojan/ss/hysteria2）、去重合并 |
| `scripts/speedtest.py` | mihomo 内核探活 + 下载测速，输出最终订阅 |
| `output/report.md` | 最近一轮测速报告 |
| `output/clash.yaml` | Clash 系客户端最终订阅（含 PROXY 手选 + AUTO 自动优选组） |
| `output/v2ray.txt` | base64 通用订阅 |

测速规模可用仓库 **Settings → Secrets and variables → Actions → Variables** 或直接改脚本默认值：
`TOP_K`（参加下载测速的候选数，默认 30）、`KEEP`（最终保留节点数，默认 30）。

## 也可以在本机跑（测速更贴近你自己的网络）

GitHub Actions 的测速是在海外机房跑的，反映节点本身质量；想按"你家的网络"测速：

```bash
pip install pyyaml
python scripts/fetch_and_merge.py
# 下载 mihomo 内核（Windows 为 mihomo-windows-amd64-<tag>.zip，解压出 mihomo.exe 改名 mihomo 或设 MIHOMO 环境变量）
MIHOMO=./mihomo.exe python scripts/speedtest.py
```

客户端直接导入本地 `output/clash.yaml`，或用 `python -m http.server -d output 8080` 后订阅 `http://127.0.0.1:8080/clash.yaml`。

## 注意事项

- 免费公共节点来自第三方，**不要**在上面登录网银、主力邮箱等敏感账号。
- 测速在 GitHub 海外 runner 上进行：筛掉的是死节点、排名依据节点自身带宽与机房延迟，与你本地的实际延迟会有差异（用上面的本地模式可消除）。
- 免费仓库源随时可能失效，`sources.txt` 里多放几个源可互为备份；某源挂了只会少一批节点，不影响流程。
- 定时任务若长期（60 天）无仓库活动可能被 GitHub 暂停，跑一次手动 Run workflow 即可恢复。
- 仅供个人学习网络技术使用，请遵守当地法律法规。
