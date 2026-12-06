# 覆盖率报告（coverage.md）

> 由 `tools/build_draft.py` 生成于 2026-12-06。所有数字脚本重算，请勿手改。
> 覆盖率基准：`wrt-web-builder/data/app.db` 的 `meta_packages`（ImmortalWrt 24.10.7 + 25.12.2 去重包名），只读。

## 主表规模

- 主表 `data/packages.tsv` 共 **277** 行（不含表头）。
  - 来源 iStore：**141** 个包名（从 142 个 `app-meta-*` 的 `META_DEPENDS` 取 `+luci-app-*`）。
  - 来源 whiskyrye 独有：**136** 个包名（对照表 164 行，去掉与 iStore 重叠及非包名的 `Tailscale`）。
  - 两源重叠 **27** 个包名（iStore 与 whiskyrye 表都有；同包名以 iStore 的中文文本优先）。

## 对官方 `luci-app-*` 的覆盖

- 官方 `luci-app-*` 共 **168** 个（app.db 去重）。
- 主表覆盖 **154/168** = 91.7%。
- 仍缺 **14** 个（已列入 `data/todo.tsv`，reason=`no-zh`）：

  - `luci-app-adguardhome`
  - `luci-app-cjdns`
  - `luci-app-cshark`
  - `luci-app-dynapoint`
  - `luci-app-haproxy-tcp`
  - `luci-app-hnet`
  - `luci-app-librespeed`
  - `luci-app-olsrd2`
  - `luci-app-openthread`
  - `luci-app-radicale3`
  - `luci-app-siitwizard`
  - `luci-app-ustreamer`
  - `luci-app-weechat`
  - `luci-app-wifihistory`

## `luci-i18n-*-zh-cn` 规则回退命中

- 官方 `luci-i18n-*-zh-cn` 共 **157** 个。
- 规则「剥掉 `luci-i18n-<base>-zh-cn` 后试 `luci-app-<base>` 是否在表」命中 **146/157** = 93.0%（1 行主表平均覆盖多个 i18n 包）。

## 主表里不在 24.10.7 官方 luci 索引的行

- 共 **125** 行（iStore 专有包、改名包、下架包等）。保留无害：查询未命中界面显示英文原名。

## 分类（cat）分布

| cat | 行数 |
|---|---|
| （留空） | 97 |
| 网络 | 50 |
| 代理与VPN | 21 |
| NAS | 18 |
| 多媒体 | 15 |
| 组网与内网穿透 | 13 |
| 系统 | 13 |
| 人工智能 | 11 |
| 服务 | 9 |
| 下载 | 6 |
| 校园网与认证 | 6 |
| 监控与通知 | 5 |
| DNS与广告屏蔽 | 5 |
| Docker | 4 |
| 工具 | 3 |
| 开发工具 | 1 |

## 溯源

三个上游源的 sha256 + URL 见 `.cache/MANIFEST.txt`（该目录 gitignore，不入库）。
whiskyrye 独有包的英文 `Description` 依据见 `.cache/whiskyrye-en-reference.tsv`。
