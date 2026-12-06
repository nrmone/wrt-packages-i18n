#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_draft.py —— 一次性种子抽取：把三个上游源整理成 data/*.tsv 初稿 + 覆盖率报告。

    uv run tools/build_draft.py            # 生成 data/packages.tsv / alias.tsv / todo.tsv / coverage.md
    uv run tools/build_draft.py --force    # 覆盖已存在的主表（会丢掉 Step 3 手写的中文，慎用）

三个上游源（首次运行抓到 .cache/，该目录已 gitignore；sha256 + 来源 URL 记在 .cache/MANIFEST.txt）：
  1. iStore 元数据   linkease/openwrt-app-meta   （git clone --depth 1）
     —— 取 META_DEPENDS 里的 +luci-app-*；中文短名/备注/分类都用它自带的 META_TITLE/META_DESCRIPTION/META_TAGS。
  2. whiskyrye 对照表 whiskyrye/ImmortalWrt-Actions 的 immortalwrt官方插件库对照表.md
     —— **只取包名清单**（方案 b）：中文短名与备注全部我们自己写，不抄它的中文（那份表无 LICENSE，中文措辞受版权保护）。
  3. 官方 Packages 索引  ImmortalWrt 24.10.7 luci feed
     —— 只为给"我们自己写中文"提供英文 Description 依据；抓 1 次存 .cache/，不入库。

为什么 whiskyrye 只取包名：包名是事实、不受版权保护；中文措辞才是受保护的部分。所以对照表的中文列一律不用。

安全：data/packages.tsv 里会有 Step 3 手写的中文。本脚本默认**拒绝覆盖已存在的主表**，除非 --force。
      coverage.md / todo.tsv / alias.tsv 是纯派生产物，随主表一起由本脚本生成。
"""

import os
import re
import sys
import hashlib
import subprocess
import argparse
import datetime
import urllib.request

# ---------------------------------------------------------------------------
# 路径与上游来源（溯源用）
# ---------------------------------------------------------------------------
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, ".cache")
DATA = os.path.join(ROOT, "data")

ISTORE_REPO = "https://github.com/linkease/openwrt-app-meta.git"
ISTORE_DIR = os.path.join(CACHE, "openwrt-app-meta")

WHISKYRYE_URL = ("https://raw.githubusercontent.com/whiskyrye/ImmortalWrt-Actions/main/"
                 "immortalwrt%E5%AE%98%E6%96%B9%E6%8F%92%E4%BB%B6%E5%BA%93%E5%AF%B9%E7%85%A7%E8%A1%A8.md")
WHISKYRYE_FILE = os.path.join(CACHE, "whiskyrye.md")

# 官方 Packages 索引：ImmortalWrt 24.10.7 / mips_24kc / luci feed（带 Description/Section/URL/License 的全量索引）
PACKAGES_URL = "https://downloads.immortalwrt.org/releases/24.10.7/packages/mips_24kc/luci/Packages"
PACKAGES_FILE = os.path.join(CACHE, "Packages-24.10.7-luci")

# 覆盖率基准：复用 wrt-web-builder 的 app.db（immortalwrt 24.10.7 + 25.12.2 去重包名），只读不写。
APPDB_DEFAULT = "/workspace/wrt-web-builder/data/app.db"

# ---------------------------------------------------------------------------
# 分类（与 tools/check.py 的 CATEGORIES 保持一致；这里只用到映射与关键词）
# ---------------------------------------------------------------------------
# iStore 的 META_TAGS（英文）→ 中文 cat。
TAG_TO_CAT = {
    "net": "网络", "networking": "组网与内网穿透", "tool": "工具", "service": "服务",
    "system": "系统", "multimedia": "多媒体", "nas": "NAS", "download": "下载",
    "dev": "开发工具", "monitor": "监控与通知", "docker": "Docker", "ai": "人工智能",
}
# 多 tag 时的优先级（高→低）。前 8 个是计划里"组网/NAS/下载/多媒体/Docker/人工智能/监控/开发"那一档，
# 其后 系统 > 服务 > 网络 > 工具。
CAT_PRIORITY = [
    "组网与内网穿透", "NAS", "下载", "多媒体", "Docker", "人工智能", "监控与通知", "开发工具",
    "系统", "服务", "网络", "工具",
]

# whiskyrye 独有行的分类关键词规则（保守：只在包名含明确关键词时归类，拿不准一律留空进 todo）。
# 顺序即优先级：先匹配先归属（一个包只归一类）。关键词对"剥掉 luci-app- 前缀后的名字"做子串匹配。
WHISKY_CAT_RULES = [
    ("校园网与认证", ["mentohust", "bitsrunlogin", "njitclient", "scutclient", "sysuh3c",
                      "cd8021x", "drcom", "dr.com", "校园", "campus", "8021x"]),
    ("DNS与广告屏蔽", ["adblock", "adguard", "dns-proxy", "nextdns", "unbound", "smartdns",
                       "pihole", "antiad", "adhome", "dnsfaq", "dns-"]),
    # 不收录泛词 "proxy"：omcproxy（IGMP 组播代理，放 IPTV 用）会被误判进来，它不是翻墙/VPN；
    # homeproxy / tinyproxy / privoxy 已各自单独列出，不受影响。
    # "=tor" 表示按连字符分段整词匹配：真正的 Tor 包名就是 luci-app-tor，而 autoreboot 里恰好含
    # "tor" 三个字母，子串匹配会误判，整词匹配可避免（详见 whisky_cat）。
    ("代理与VPN", ["vpn", "v2ray", "xray", "clash", "passwall", "trojan", "shadowsocks",
                   "ssrp", "gost", "microsocks", "privoxy", "tinyproxy", "softether", "ocserv",
                   "libreswan", "strongswan", "ipsec", "openvpn", "sshtunnel", "=tor", "dae",
                   "daed", "homeproxy", "sing-box", "hysteria", "naiveproxy", "wstunnel", "squid"]),
    ("NAS", ["samba", "ksmbd", "cifs", "nfs", "dlna", "minidlna", "ps3netsrv"]),
    ("下载", ["amule", "aria2", "transmission", "qbittorrent", "deluge", "yasea", "download"]),
]

# alias.tsv 的 6 行（计划锁定）。前 1 个是品牌名→真实包；后 5 个是"剥完找不到主包"的 i18n base，
# 目标是它们实际翻译的 luci-mod-*/luci-proto-*/luci-base（官方 Packages 索引 Description 可证），
# 这些不是"应用主包"，所以不在主表里——check.py 用 ALIAS_NON_APP_TARGETS 放行这 5 个目标。
ALIASES = [
    ("Tailscale", "luci-app-tailscale-community"),
    ("base", "luci-base"),
    ("battstatus", "luci-mod-battstatus"),
    ("dashboard", "luci-mod-dashboard"),
    ("dsl", "luci-mod-dsl"),
    ("minieap", "luci-proto-minieap"),
]

PKG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")


# ---------------------------------------------------------------------------
# 抓取（幂等：.cache/ 已有则跳过；--refetch 强制重抓）
# ---------------------------------------------------------------------------
def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def download(url, dest):
    print(f"  下载 {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "wrt-packages-i18n-build-draft"})
    with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
        f.write(r.read())


def ensure_seeds(refetch=False):
    """确保三个种子都在 .cache/，返回 manifest 列表 [(name, path, url, sha256)]。"""
    os.makedirs(CACHE, exist_ok=True)
    manifest = []

    # 1. iStore 仓库（git clone --depth 1）
    if refetch and os.path.exists(ISTORE_DIR):
        subprocess.run(["rm", "-rf", ISTORE_DIR], check=True)
    if not os.path.exists(ISTORE_DIR):
        print(f"  git clone --depth 1 {ISTORE_REPO}")
        subprocess.run(["git", "clone", "--depth", "1", ISTORE_REPO, ISTORE_DIR],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    # iStore 是目录树，记录一个聚合 sha256（对所有 Makefile 内容排序后哈希）便于溯源
    mk_files = []
    for dirpath, _dirs, files in os.walk(os.path.join(ISTORE_DIR, "applications")):
        for fn in files:
            if fn == "Makefile":
                mk_files.append(os.path.join(dirpath, fn))
    agg = hashlib.sha256()
    for p in sorted(mk_files):
        agg.update(p.encode("utf-8"))
        with open(p, "rb") as f:
            agg.update(f.read())
    manifest.append(("iStore openwrt-app-meta (Makefiles 聚合)", ISTORE_DIR, ISTORE_REPO, agg.hexdigest()))

    # 2. whiskyrye 对照表
    if refetch or not os.path.exists(WHISKYRYE_FILE):
        download(WHISKYRYE_URL, WHISKYRYE_FILE)
    manifest.append(("whiskyrye 对照表", WHISKYRYE_FILE, WHISKYRYE_URL, sha256_of(WHISKYRYE_FILE)))

    # 3. 官方 Packages 索引
    if refetch or not os.path.exists(PACKAGES_FILE):
        download(PACKAGES_URL, PACKAGES_FILE)
    manifest.append(("官方 Packages 索引 24.10.7 luci", PACKAGES_FILE, PACKAGES_URL, sha256_of(PACKAGES_FILE)))

    # 写 MANIFEST（溯源）
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with open(os.path.join(CACHE, "MANIFEST.txt"), "w", encoding="utf-8") as f:
        f.write(f"# build_draft.py 种子溯源（生成于 {now}）\n")
        f.write("# 格式：名称 | 本地路径 | 来源 URL | sha256\n")
        for name, path, url, sha in manifest:
            f.write(f"{name} | {os.path.relpath(path, ROOT)} | {url} | {sha}\n")
    return manifest


# ---------------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------------
def parse_makefile(path):
    d = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = re.match(r"^(META_[A-Z_]+(?:\.en)?)\s*:?=\s*(.*)$", line.rstrip("\n"))
            if m:
                d[m.group(1)] = m.group(2).strip()
    return d


def parse_istore():
    """返回 {pkg: {title, desc, tags(list), entry}}，pkg 取自 META_DEPENDS 的 +luci-app-*。

    归属规则：一个包可能被多个 app 的 META_DEPENDS 引用（例如 claude-code / codex / kimi /
    opencode 都依赖 +luci-app-mise 来提供运行时环境）。此时把包优先归属给「同名 app 目录」——
    app-meta-<base> 才是这个包自己的元数据来源；找不到同名目录时，才退回「排序后第一个引用者」。

    旧写法是单纯先到先得（if p not in out）。sorted() 字母序下 app-meta-claude-code 排在
    app-meta-mise 之前，于是 claude-code 的标题/描述/标签抢占了 luci-app-mise，把 mise 自己的
    数据（运行时环境 / dev / 开发工具）盖掉——packages.tsv 里 luci-app-mise 一行曾因此出错。
    """
    apps_dir = os.path.join(ISTORE_DIR, "applications")
    refs = {}  # pkg -> [(目录名, meta), ...]，按目录名字母序累积全部引用者
    for d in sorted(os.listdir(apps_dir)):
        mk = os.path.join(apps_dir, d, "Makefile")
        if not os.path.isfile(mk):
            continue
        meta = parse_makefile(mk)
        depends = meta.get("META_DEPENDS", "")
        pkgs = list(dict.fromkeys(re.findall(r"\+(luci-app-[A-Za-z0-9._+-]+)", depends)))
        for p in pkgs:
            refs.setdefault(p, []).append((d, meta))
    out = {}
    for p, lst in refs.items():
        base = p[len("luci-app-"):] if p.startswith("luci-app-") else p
        # 同名 app 目录优先；否则退回第一个引用者（与旧行为一致，保证单引用包不变）
        _d, meta = next(((dd, mm) for dd, mm in lst if dd == "app-meta-" + base), lst[0])
        out[p] = {
            "title": meta.get("META_TITLE", ""),
            "desc": meta.get("META_DESCRIPTION", ""),
            "tags": meta.get("META_TAGS", "").split(),
            "entry": meta.get("META_LUCI_ENTRY", ""),
        }
    return out


def parse_whiskyrye():
    """返回 (rows, tailscale)。rows=[(pkg, cn, desc)] 按表内顺序；cn/desc 仅用于核对，不入主表。"""
    rows = []
    with open(WHISKYRYE_FILE, encoding="utf-8") as f:
        for line in f:
            line = line.rstrip("\n")
            if not line.startswith("|"):
                continue
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) < 4 or not re.match(r"^\d+$", cells[0]):
                continue
            rows.append((cells[1], cells[2], cells[3]))
    return rows


def parse_packages_index(path):
    """解析 opkg Packages 索引 → {pkg: {Description, URL, Section, ...}}。"""
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    pkgs = {}
    for stanza in re.split(r"\n\s*\n", text):
        if not stanza.strip():
            continue
        fields = {}
        cur_key = None
        for line in stanza.split("\n"):
            if line[:1] in (" ", "\t") and cur_key:
                fields[cur_key] = (fields[cur_key] + " " + line.strip()).strip()
                continue
            m = re.match(r"^([A-Za-z0-9-]+):(.*)$", line)
            if m:
                cur_key = m.group(1)
                fields[cur_key] = m.group(2).strip()
        if "Package" in fields:
            pkgs[fields["Package"]] = fields
    return pkgs


# ---------------------------------------------------------------------------
# 分类
# ---------------------------------------------------------------------------
def sanitize(s):
    """TSV 单行化：把 Tab/换行压成空格，去首尾空白。"""
    return re.sub(r"[\t\r\n]+", " ", s).strip()


def tag_to_cat(tags):
    cats = [TAG_TO_CAT[t] for t in tags if t in TAG_TO_CAT]
    if not cats:
        return ""
    for c in CAT_PRIORITY:  # 取优先级最高的
        if c in cats:
            return c
    return cats[0]


def whisky_cat(pkg):
    name = pkg[len("luci-app-"):] if pkg.startswith("luci-app-") else pkg
    tokens = set(name.split("-"))
    for cat, keys in WHISKY_CAT_RULES:
        for k in keys:
            if k.startswith("="):
                # "=xxx"：整词匹配（按 - 分段后精确相等），避免短关键词是别的词子串而误判。
                if k[1:] in tokens:
                    return cat
            elif k in name:
                return cat
    return ""


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="wrt-packages-i18n 种子抽取（一次性）")
    ap.add_argument("--force", action="store_true", help="覆盖已存在的 data/packages.tsv（会丢手写中文）")
    ap.add_argument("--refetch", action="store_true", help="强制重抓三个上游源")
    ap.add_argument("--appdb", default=APPDB_DEFAULT, help="覆盖率基准 app.db 路径（只读）")
    args = ap.parse_args()

    packages_tsv = os.path.join(DATA, "packages.tsv")
    if os.path.exists(packages_tsv) and not args.force:
        print(f"错误：{os.path.relpath(packages_tsv, ROOT)} 已存在。")
        print("build_draft.py 是一次性生成器，默认不覆盖（保护 Step 3 手写的中文）。")
        print("确要用种子重新生成并丢弃手写内容，请加 --force。")
        return 1

    os.makedirs(DATA, exist_ok=True)
    print("== 步骤 1/4：确保种子在 .cache/ ==")
    manifest = ensure_seeds(refetch=args.refetch)
    for name, _p, _u, sha in manifest:
        print(f"  {name}: sha256={sha[:16]}…")

    print("== 步骤 2/4：解析三源 ==")
    istore = parse_istore()
    whisky_rows = parse_whiskyrye()
    idx = parse_packages_index(PACKAGES_FILE)
    print(f"  iStore 包名 {len(istore)} 个；whiskyrye 行 {len(whisky_rows)} 个；官方索引 {len(idx)} 个包")

    # Tailscale 不是包名 → alias；其余 whiskyrye 包名去重
    whisky_pkgs = []
    for pkg, _cn, _desc in whisky_rows:
        if pkg == "Tailscale":
            continue
        if pkg not in whisky_pkgs:
            whisky_pkgs.append(pkg)

    # 合并：iStore 优先（同包名用 iStore 的中文/备注/分类）
    merged = {}
    for p, meta in istore.items():
        merged[p] = {
            "zh": sanitize(meta["title"]),
            "note": sanitize(meta["desc"]),
            "cat": tag_to_cat(meta["tags"]),
            "src": "istore",
        }
    whisky_only = []
    for p in whisky_pkgs:
        if p in merged:
            continue  # iStore 优先
        merged[p] = {"zh": "", "note": "", "cat": whisky_cat(p), "src": "whiskyrye"}
        whisky_only.append(p)

    # 官方清单（覆盖率基准，来自 app.db，只读）
    official_app, official_i18n = set(), set()
    appdb_ok = os.path.exists(args.appdb)
    if appdb_ok:
        import sqlite3
        con = sqlite3.connect(f"file:{args.appdb}?mode=ro", uri=True)
        for (n,) in con.execute("SELECT DISTINCT name FROM meta_packages"):
            if n.startswith("luci-app-"):
                official_app.add(n)
            elif n.startswith("luci-i18n-") and n.endswith("-zh-cn"):
                official_i18n.add(n)
        con.close()

    print("== 步骤 3/4：写 data/*.tsv ==")
    # packages.tsv（按 pkg 的 LC_ALL=C 字节序排序）
    rows = sorted(merged.items(), key=lambda kv: kv[0].encode("utf-8"))
    with open(packages_tsv, "w", encoding="utf-8", newline="\n") as f:
        f.write("pkg\tzh\tnote\tcat\n")
        for pkg, r in rows:
            f.write(f"{pkg}\t{r['zh']}\t{r['note']}\t{r['cat']}\n")

    # alias.tsv
    with open(os.path.join(DATA, "alias.tsv"), "w", encoding="utf-8", newline="\n") as f:
        f.write("alias\tpkg\n")
        for a, p in sorted(ALIASES, key=lambda x: x[0].encode("utf-8")):
            f.write(f"{a}\t{p}\n")

    # todo.tsv：no-zh（官方 app 缺中文名，不在主表）+ cat（缺分类，在主表且 cat 空）
    todo = []
    if appdb_ok:
        for p in sorted(official_app - set(merged), key=lambda x: x.encode("utf-8")):
            todo.append((p, "no-zh"))
    for pkg, r in merged.items():
        if r["cat"] == "":
            todo.append((pkg, "cat"))
    todo.sort(key=lambda x: x[0].encode("utf-8"))
    with open(os.path.join(DATA, "todo.tsv"), "w", encoding="utf-8", newline="\n") as f:
        f.write("pkg\treason\n")
        for p, reason in todo:
            f.write(f"{p}\t{reason}\n")

    # Step 3 参考：whiskyrye 独有包的官方英文 Description（不在索引的留空）
    ref_path = os.path.join(CACHE, "whiskyrye-en-reference.tsv")
    with open(ref_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("pkg\tin_index\tdescription\turl\n")
        for pkg in sorted(whisky_only, key=lambda x: x.encode("utf-8")):
            e = idx.get(pkg, {})
            f.write(f"{pkg}\t{'Y' if pkg in idx else 'N'}\t{sanitize(e.get('Description',''))}\t{sanitize(e.get('URL',''))}\n")

    print("== 步骤 4/4：写 coverage.md ==")
    write_coverage(merged, istore, whisky_only, len(whisky_pkgs), official_app, official_i18n, idx, appdb_ok, args.appdb)

    # 汇总
    n_zh_filled = sum(1 for r in merged.values() if r["zh"])
    n_cat_filled = sum(1 for r in merged.values() if r["cat"])
    print()
    print(f"主表 data/packages.tsv：{len(rows)} 行（iStore {len(istore)} + whiskyrye 独有 {len(whisky_only)}，去重后）")
    print(f"  已有中文 zh：{n_zh_filled} 行（全部来自 iStore）；whiskyrye 独有 {len(whisky_only)} 行 zh 为空，待 Step 3 手写")
    print(f"  已分类 cat：{n_cat_filled}；留空待补：{len(merged) - n_cat_filled}")
    print(f"alias.tsv：{len(ALIASES)} 行；todo.tsv：{len(todo)} 行（no-zh {sum(1 for _,r in todo if r=='no-zh')} + cat {sum(1 for _,r in todo if r=='cat')}）")
    print(f"Step 3 英文依据：{os.path.relpath(ref_path, ROOT)}")
    print("完成。接着跑：uv run tools/check.py --check  （此刻 whiskyrye 独有行 zh 为空会报错，属预期，Step 3 补齐后即绿）")
    return 0


def write_coverage(merged, istore, whisky_only, whisky_total, official_app, official_i18n, idx, appdb_ok, appdb_path):
    """覆盖率报告：所有数字由脚本重算，不手填。"""
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    L = []
    L.append("# 覆盖率报告（coverage.md）")
    L.append("")
    L.append(f"> 由 `tools/build_draft.py` 生成于 {now}。所有数字脚本重算，请勿手改。")
    L.append("> 覆盖率基准：`wrt-web-builder/data/app.db` 的 `meta_packages`（ImmortalWrt 24.10.7 + 25.12.2 去重包名），只读。")
    L.append("")
    L.append("## 主表规模")
    L.append("")
    L.append(f"- 主表 `data/packages.tsv` 共 **{len(merged)}** 行（不含表头）。")
    L.append(f"  - 来源 iStore：**{len(istore)}** 个包名（从 142 个 `app-meta-*` 的 `META_DEPENDS` 取 `+luci-app-*`）。")
    L.append(f"  - 来源 whiskyrye 独有：**{len(whisky_only)}** 个包名（对照表 164 行，去掉与 iStore 重叠及非包名的 `Tailscale`）。")
    overlap = whisky_total - len(whisky_only)
    L.append(f"  - 两源重叠 **{overlap}** 个包名（iStore 与 whiskyrye 表都有；同包名以 iStore 的中文文本优先）。")
    L.append("")
    if appdb_ok:
        covered = official_app & set(merged)
        missing = sorted(official_app - set(merged))
        L.append("## 对官方 `luci-app-*` 的覆盖")
        L.append("")
        L.append(f"- 官方 `luci-app-*` 共 **{len(official_app)}** 个（app.db 去重）。")
        L.append(f"- 主表覆盖 **{len(covered)}/{len(official_app)}** = {len(covered)/len(official_app)*100:.1f}%。")
        L.append(f"- 仍缺 **{len(missing)}** 个（已列入 `data/todo.tsv`，reason=`no-zh`）：")
        L.append("")
        for m in missing:
            L.append(f"  - `{m}`")
        L.append("")
        # i18n 规则回退
        def base_of(n):
            m = re.match(r"^luci-i18n-(.+)-zh-cn$", n)
            return m.group(1) if m else None
        hit = sum(1 for n in official_i18n if base_of(n) and f"luci-app-{base_of(n)}" in merged)
        L.append("## `luci-i18n-*-zh-cn` 规则回退命中")
        L.append("")
        L.append(f"- 官方 `luci-i18n-*-zh-cn` 共 **{len(official_i18n)}** 个。")
        L.append(f"- 规则「剥掉 `luci-i18n-<base>-zh-cn` 后试 `luci-app-<base>` 是否在表」命中 **{hit}/{len(official_i18n)}**"
                 f" = {hit/len(official_i18n)*100:.1f}%（1 行主表平均覆盖多个 i18n 包）。")
        L.append("")
    else:
        L.append("## 覆盖率")
        L.append("")
        L.append(f"- 未找到 app.db（{appdb_path}），跳过官方覆盖率统计。")
        L.append("")
    # 表内"官方索引查不到"的行
    not_in_idx = [p for p in merged if p not in idx]
    L.append("## 主表里不在 24.10.7 官方 luci 索引的行")
    L.append("")
    L.append(f"- 共 **{len(not_in_idx)}** 行（iStore 专有包、改名包、下架包等）。保留无害：查询未命中界面显示英文原名。")
    L.append("")
    # 分类分布
    L.append("## 分类（cat）分布")
    L.append("")
    from collections import Counter
    catc = Counter(r["cat"] if r["cat"] else "（留空）" for r in merged.values())
    L.append("| cat | 行数 |")
    L.append("|---|---|")
    for c, n in catc.most_common():
        L.append(f"| {c} | {n} |")
    L.append("")
    L.append("## 溯源")
    L.append("")
    L.append("三个上游源的 sha256 + URL 见 `.cache/MANIFEST.txt`（该目录 gitignore，不入库）。")
    L.append("whiskyrye 独有包的英文 `Description` 依据见 `.cache/whiskyrye-en-reference.tsv`。")
    L.append("")
    with open(os.path.join(DATA, "coverage.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(L))


if __name__ == "__main__":
    sys.exit(main())
