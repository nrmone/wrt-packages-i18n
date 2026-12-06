# wrt-packages-i18n

OpenWrt / ImmortalWrt 软件包 → 中文短名 的机器可读映射表，作为配套项目 wrt-web-builder 包名中文显示的数据源。

> **数据可自由复用**：本仓库的数据与工具代码以 [CC0-1.0](LICENSE) 放弃版权，任何固件项目都可以直接拿去用，无需署名、无需保留许可声明（来源署名见文末，仅为致谢，不构成许可条件）。

## 里面有什么

一张主表把 OpenWrt / ImmortalWrt 包名（主要是 `luci-app-*`）映射到三样东西：**中文短名**（zh）、**备注**（note，一句话功能说明）、**分类**（cat，可选）。查询侧靠一套固定的 4 步回退规则把各种包名变体（尤其是 `luci-i18n-*-zh-cn` 语言包）解析到主表里的中文名。

## 数据文件

| 文件 | 列 | 说明 |
|---|---|---|
| `data/packages.tsv` | `pkg  zh  note  cat` | 主表。按 `pkg` 的字节序（`LC_ALL=C`）排序。 |
| `data/alias.tsv` | `alias  pkg` | 例外映射，见下文回退规则。 |
| `data/todo.tsv` | `pkg  reason` | 待人工补清单。`reason=no-zh`（缺中文名，尚未入主表）/ `reason=cat`（在主表但缺分类）。 |
| `data/coverage.md` | — | 覆盖率报告，由 `tools/build_draft.py` 生成，**请勿手改**。 |

所有 TSV 一律：UTF-8 **无 BOM** / **LF** / 带表头 / 文件末尾有换行。主表恒为 4 列；`cat` 留空的行以制表符结尾（保证第 4 列存在但为空）。

## 列定义

- **`pkg`** 包名。须匹配 `^[A-Za-z0-9][A-Za-z0-9._+-]*$`，长度 ≤ 64。**大小写敏感、不折叠**（真实包名里有大写的，如 `luci-app-LingTiGameAcc`；只允许小写会误杀 `ShadowVPN`、`UDPspeeder` 这类，逼人为过检改包名，数据源就坏了）。
- **`zh`** 中文短名。**非空**、不含 Tab/换行。建议 ≤ 16 字，超出报 warning（不拦截）。
- **`note`** 备注。一句话中文功能说明。建议 ≤ 160 字符，超出报 warning（不拦截）。允许留空。
- **`cat`** 分类。**允许留空**（留空 = 还没归类，界面按"未分类"排在最后）；非空则必须在下方白名单内，否则 CI 报错。

## 中文名查询：4 步回退规则

界面要给一个包名显示中文名时，按顺序尝试，命中即停：

1. **精确匹配**：`pkg` 直接在主表里（大小写敏感），用它的 `zh`。
2. **i18n 剥离**：`pkg` 形如 `luci-i18n-<base>-<lang>`（`lang` ∈ `zh-cn` / `zh_Hans` / `zh_Hant` / `zh-tw` / `zh`，忽略大小写）时，剥出 `<base>`，改试 `luci-app-<base>` 是否在主表；在，就用它的 `zh`。
3. **alias**：先拿完整 `pkg` 查 `alias.tsv`，查不到再拿剥离出的 `<base>` 查；命中且**目标包在主表里**，就用目标的 `zh`。
4. **放弃**：都没命中就返回空，界面显示英文原包名（不会显示错的东西）。

### alias.tsv 的例外映射

| alias | 目标包 | 说明 |
|---|---|---|
| `Tailscale` | `luci-app-tailscale-community` | 对照表里写的是裸名"Tailscale"，真实包名带 `luci-app-` 前缀。目标在主表里，能解析到中文名。 |
| `base` | `luci-base` | 下面这 5 个是"剥完找不到主包"的 i18n base。它们的目标是**非应用主包**（`luci-base` / `luci-mod-*` / `luci-proto-*`），不在主表里。alias 保留它们是为了**记录映射关系**；回退解析到这一步仍拿不到中文名，界面显示英文原名。 |
| `battstatus` | `luci-mod-battstatus` | ↑ 同上 |
| `dashboard` | `luci-mod-dashboard` | ↑ 同上 |
| `dsl` | `luci-mod-dsl` | ↑ 同上 |
| `minieap` | `luci-proto-minieap` | ↑ 同上 |

除上面这 5 个非应用目标外，alias 的目标**必须存在于主表**（防止把 alias 目标写成不存在的包名）。

## 分类（cat）白名单

共 **15 类**。白名单的**唯一存放处是 `tools/check.py` 里的 `CATEGORIES` 常量**；下面这份清单由 `uv run tools/check.py --print-categories` 生成，两者必须逐字一致（避免"文档一套、校验一套"漂移）：

```text
网络
系统
服务
工具
下载
多媒体
NAS
组网与内网穿透
监控与通知
开发工具
Docker
人工智能
代理与VPN
DNS与广告屏蔽
校园网与认证
```

`cat` 允许留空（= 未分类）；非空必须在名单内，否则 CI 报错。

### iStore tag → cat 映射

iStore 来源行的 `cat` 由 iStore 自带的英文标签（`META_TAGS`）自动映射：

| iStore tag | cat |
|---|---|
| `net` | 网络 |
| `networking` | 组网与内网穿透 |
| `tool` | 工具 |
| `service` | 服务 |
| `system` | 系统 |
| `multimedia` | 多媒体 |
| `nas` | NAS |
| `download` | 下载 |
| `dev` | 开发工具 |
| `monitor` | 监控与通知 |
| `docker` | Docker |
| `ai` | 人工智能 |

一个应用带多个 tag 时，按优先级取第一个（高 → 低）：**组网与内网穿透 > NAS > 下载 > 多媒体 > Docker > 人工智能 > 监控与通知 > 开发工具 > 系统 > 服务 > 网络 > 工具**。

剩下 3 类（**代理与VPN、DNS与广告屏蔽、校园网与认证**）是 iStore 标签里没有、但官方 feed 里占比大、界面最需要单独列出的，由包名关键词规则赋给 whiskyrye 独有行（规则保守：拿不准一律留空进 `todo.tsv`，不为了填满去猜）。

## 工具

全部零依赖（只用 Python 标准库），用 `uv run` 调用：

| 命令 | 用途 |
|---|---|
| `uv run tools/check.py --check` | 校验，给 CI 用。退出码 0 = 通过。 |
| `uv run tools/check.py --fix` | 规范化：排序、去行尾空格、补末尾换行。幂等（连跑两次 md5 不变）。 |
| `uv run tools/check.py --print-categories` | 打印 15 类白名单（README 分类表以此为准）。 |
| `uv run tools/check.py --self-test` | 回退规则单测。 |
| `tools/build_draft.py` | 一次性种子抽取：iStore 元数据 + whiskyrye 包名清单 + 官方英文 `Description` → 生成 `data/*.tsv` 与 `coverage.md`。上游原文的 sha256 + URL 记录在 `.cache/MANIFEST.txt`（该目录已 gitignore，不入库）。 |

不要引入 pandas 之类第三方依赖，否则 CI 变慢、别人本地也跑不动。

## 贡献流程

1. 改 `data/*.tsv`（或从 `data/todo.tsv` 认领一行来补）。
2. 本地跑 `uv run tools/check.py --check`，确认绿色。
3. 提 PR。CI 会自动跑 `--check`，绿了才能合。
4. 合并到 main 后，GitHub Actions 自动打 `vYYYY.M.D` 的 tag（月、日不补零，如 `v2026.12.6`）——**必须打 tag，且 tag 必须是合法 semver**：jsDelivr 对无 tag 的仓库、或 tag 不是合法 semver 的仓库（semver 禁止数字段带前导零，补零的 `v2026.12.06` 就不合法），`@latest` 都会退化成默认分支，你会看到"数据改了但客户端还是旧的、还拿不到可信版本号"。

main 受分支保护：禁止直接推送，一切改动走 PR。

## 来源与署名

本仓库数据以 **CC0-1.0** 发布，但明确 Acknowledge 以下来源：

- **iStore 应用的中文标题/描述**：取自 [`linkease/openwrt-app-meta`](https://github.com/linkease/openwrt-app-meta)。其每个 `Makefile` 头部声明 "licensed under the Apache License, Version 2.0."（无 NOTICE 文件）。
- **包名清单参考**：[`whiskyrye/ImmortalWrt-Actions`](https://github.com/whiskyrye/ImmortalWrt-Actions) 的 `immortalwrt官方插件库对照表.md`。**该仓库没有 LICENSE**（默认保留所有权利），且这份表本身是从恩山论坛 thread-8441841 转发的。本仓库**只取它的包名清单**——包名是事实、不受版权保护；所有中文短名与备注均由我们依据官方 `Packages` 索引的英文 `Description` 独立撰写，**不 copy 它的一字中文措辞**。
- **英文描述依据**：ImmortalWrt 24.10.7 luci feed 的 `Packages` 索引（`Description` / `URL` 等字段），作为自写中文备注的事实依据。

## 许可

**CC0-1.0**——在法律允许的最大范围内，创作者已将本作品（数据与工具代码）的全部版权奉献到公有领域。完整条文见 [LICENSE](LICENSE)。