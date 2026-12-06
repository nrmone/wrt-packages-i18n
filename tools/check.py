#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
check.py —— wrt-packages-i18n 数据校验 + 规范化工具（零依赖，仅标准库）。

用法（在仓库根目录）：
    uv run tools/check.py --check             # CI / 提交前：只校验，出错退出码非 0
    uv run tools/check.py --fix               # 本地：先规范化格式（排序/BOM/CRLF/行尾空格/末尾换行），再校验
    uv run tools/check.py --print-categories  # 打印 cat 白名单（15 类），README 的分类表以此为准
    uv run tools/check.py --self-test         # 跑回退规则单测（验证 README 的 4 步回退规则）

数据文件（相对仓库根）：
    data/packages.tsv   主表：pkg <TAB> zh <TAB> note <TAB> cat      （带表头，4 列）
    data/alias.tsv      例外映射：alias <TAB> pkg                     （带表头，2 列）
    data/todo.tsv       待补清单：pkg <TAB> reason                    （带表头，2 列；reason ∈ {no-zh, cat}）

规则的唯一权威说明在 README.md；本文件是规则的可执行版本。两者若漂移，以本文件的常量为准并同步改 README。
"""

import sys
import os
import re
import argparse

# ---------------------------------------------------------------------------
# 常量（唯一存放处；README 的分类表由 --print-categories 生成，避免"文档一套、校验一套"）
# ---------------------------------------------------------------------------

# cat 白名单（方案 A+，共 15 类）。前 12 类与 iStore 的 META_TAGS 一一对应，后 3 类是
# iStore 没有、但官方 feed 里占比大、界面最需要单独列出的。cat 允许留空（= 还没归类）。
CATEGORIES = [
    "网络", "系统", "服务", "工具", "下载", "多媒体", "NAS",
    "组网与内网穿透", "监控与通知", "开发工具", "Docker", "人工智能",
    "代理与VPN", "DNS与广告屏蔽", "校园网与认证",
]

# 包名正则：允许大写、点、下划线、加号、连字符（真实包名如 luci-app-LingTiGameAcc、
# ShadowVPN、UDPspeeder 都合法）。不能只允许小写，否则 CI 会误杀、有人为过检改包名，数据源就坏了。
PKG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
PKG_MAX_LEN = 64          # 真实包名长度上限（留足余量）

ZH_WARN_LEN = 16          # zh 建议 ≤ 16 字符；超出只报 warning，不拦
NOTE_MAX_LEN = 160        # note 建议 ≤ 160 字符；超出只报 warning，不拦

TODO_REASONS = {"no-zh", "cat"}   # todo.tsv 合法的 reason 取值

# alias.tsv 里 5 个"剥完找不到主包"的 i18n base，它们的目标是 luci-mod-*/luci-proto-*/luci-base
# ——这些是真实的 LuCI 模块/协议包（官方 Packages 索引的 Description 可证），但不是"应用主包"，
# 所以不在主表里。alias 保留它们是为了记录映射关系；回退解析到这一步仍拿不到中文名（界面显示英文原名）。
# 除这 5 个外，alias 的目标必须存在于主表（防止把 alias 目标写成不存在的包名）。
ALIAS_NON_APP_TARGETS = {
    "luci-base",            # luci-i18n-base-zh-cn        → "Translation for luci-base"
    "luci-mod-battstatus",  # luci-i18n-battstatus-zh-cn  → "Translation for luci-mod-battstatus"
    "luci-mod-dashboard",   # luci-i18n-dashboard-zh-cn   → "Translation for luci-mod-dashboard"
    "luci-mod-dsl",         # luci-i18n-dsl-zh-cn         → "Translation for luci-mod-dsl"
    "luci-proto-minieap",   # luci-i18n-minieap-zh-cn     → "Translation for luci-proto-minieap"
}

# 文件路径（相对仓库根 = 本文件上级目录的上级目录）
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
PACKAGES_TSV = os.path.join(DATA_DIR, "packages.tsv")
ALIAS_TSV = os.path.join(DATA_DIR, "alias.tsv")
TODO_TSV = os.path.join(DATA_DIR, "todo.tsv")

HEADERS = {
    "packages": ["pkg", "zh", "note", "cat"],
    "alias": ["alias", "pkg"],
    "todo": ["pkg", "reason"],
}


# ---------------------------------------------------------------------------
# 报告器
# ---------------------------------------------------------------------------

class Report:
    """收集 error / warning。error 让 --check 退出码非 0；warning 不影响退出码。"""

    def __init__(self):
        self.errors = []    # (relpath, lineno, msg)  lineno 为 0 表示文件级
        self.warnings = []

    def error(self, relpath, lineno, msg):
        self.errors.append((relpath, lineno, msg))

    def warn(self, relpath, lineno, msg):
        self.warnings.append((relpath, lineno, msg))

    def dump(self):
        for relpath, lineno, msg in self.errors:
            loc = f"{relpath}:{lineno}" if lineno else relpath
            print(f"  ERROR  {loc}: {msg}")
        for relpath, lineno, msg in self.warnings:
            loc = f"{relpath}:{lineno}" if lineno else relpath
            print(f"  WARN   {loc}: {msg}")
        print(f"共 {len(self.errors)} 个错误、{len(self.warnings)} 个警告。")
        return len(self.errors) == 0


# ---------------------------------------------------------------------------
# 文件读取 / 规范化
# ---------------------------------------------------------------------------

def read_tsv(path):
    """
    读取 TSV，返回 (rows, meta)。
    rows: list[list[str]]，已去掉表头、已去掉因末尾换行产生的空尾元素；中间空行保留为 [] 以便报错。
    meta: dict，含 has_bom / has_crlf / missing_trailing_nl / raw。
    """
    with open(path, "rb") as f:
        raw = f.read()
    has_bom = raw.startswith(b"\xef\xbb\xbf")
    if has_bom:
        raw = raw[3:]
    text = raw.decode("utf-8")
    has_crlf = "\r\n" in text
    text = text.replace("\r\n", "\n")
    missing_trailing_nl = not text.endswith("\n")
    lines = text.split("\n")
    # 去掉因末尾换行产生的最后一个空元素
    if lines and lines[-1] == "":
        lines.pop()
    return lines, {
        "has_bom": has_bom,
        "has_crlf": has_crlf,
        "missing_trailing_nl": missing_trailing_nl,
        "text": text,
    }


def normalize_text(lines, header):
    """
    给定已解码的行（不含表头），产出规范化后的完整文本：
    表头 + 按首列 LC_ALL=C 字节序排序的数据行 + 每行去行尾空格 + 单个末尾换行。
    中间空行被丢弃（--fix 语境下视为噪声）。
    """
    out = ["\t".join(header)]
    data = [ln for ln in lines if ln != ""]
    # 首列字节序排序（pkg/alias 均为 ASCII，Python str 比较 == LC_ALL=C 字节序）
    data.sort(key=lambda ln: ln.split("\t", 1)[0].encode("utf-8"))
    # 只去行尾【空格】，保留行尾【制表符】：TSV 里"最后一列为空"的行就是 f1\tf2\tf3\t（行尾制表符
    # 是空字段的分隔符，去掉会把它削成 3 列）。意外空白只会是空格，制表符是合法分隔符。
    out.extend(row.rstrip(" ") for row in data)
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------------------
# 校验
# ---------------------------------------------------------------------------

def check_pkg_name(rep, relpath, lineno, pkg, field="pkg"):
    if pkg == "":
        rep.error(relpath, lineno, f"{field} 为空")
        return False
    if not PKG_RE.match(pkg):
        rep.error(relpath, lineno, f"{field} `{pkg}` 不符合包名正则 ^[A-Za-z0-9][A-Za-z0-9._+-]*$")
        return False
    if len(pkg) > PKG_MAX_LEN:
        rep.error(relpath, lineno, f"{field} `{pkg}` 长度 {len(pkg)} 超过 {PKG_MAX_LEN}")
        return False
    return True


def check_packages(rep, fix):
    relpath = "data/packages.tsv"
    if not os.path.exists(PACKAGES_TSV):
        rep.error(relpath, 0, "文件不存在")
        return {}
    lines, meta = read_tsv(PACKAGES_TSV)
    header = HEADERS["packages"]

    if fix:
        # 先规范化格式问题
        if meta["has_bom"]:
            rep.warn(relpath, 0, "含 BOM，--fix 已去除")
        if meta["has_crlf"]:
            rep.warn(relpath, 0, "含 CRLF，--fix 已转为 LF")
        if meta["missing_trailing_nl"]:
            rep.warn(relpath, 0, "缺少末尾换行，--fix 已补")
        body = lines[1:] if lines and lines[0] == "\t".join(header) else lines
        normalized = normalize_text(body, header)
        with open(PACKAGES_TSV, "wb") as f:
            f.write(normalized.encode("utf-8"))
        lines = normalized.split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        meta = {"has_bom": False, "has_crlf": False, "missing_trailing_nl": False}

    # 表头
    if not lines or lines[0] != "\t".join(header):
        rep.error(relpath, 1, f"表头应为 `{chr(9).join(header)}`，实际 `{lines[0] if lines else '<空>'}`")
        return {}
    body = lines[1:]

    # 文件格式（非 fix 模式报错；fix 模式已处理）
    if not fix:
        if meta["has_bom"]:
            rep.error(relpath, 0, "含 BOM（UTF-8 应无 BOM）；跑 --fix 去除")
        if meta["has_crlf"]:
            rep.error(relpath, 0, "含 CRLF（应为 LF）；跑 --fix 转换")
        if meta["missing_trailing_nl"]:
            rep.error(relpath, 0, "缺少末尾换行；跑 --fix 补上")

    seen = {}
    rows = []           # (pkg, zh, note, cat)
    prev_key = None
    sorted_ok = True
    for i, line in enumerate(body, start=2):   # 行号从 2 起（第 1 行是表头）
        if line == "":
            rep.error(relpath, i, "空行（TSV 不应有空行）")
            continue
        # 行尾空格
        if line != line.rstrip(" "):
            if fix:
                pass
            else:
                rep.error(relpath, i, "行尾有多余空格；跑 --fix 去除")
        cols = line.split("\t")
        if len(cols) != 4:
            rep.error(relpath, i, f"列数应为 4，实际 {len(cols)}")
            continue
        pkg, zh, note, cat = cols

        ok = check_pkg_name(rep, relpath, i, pkg)
        if pkg in seen:
            rep.error(relpath, i, f"重复 pkg `{pkg}`（首次出现在第 {seen[pkg]} 行）；重复不会自动合并，请手工决定保留哪一份")
        else:
            seen[pkg] = i

        # 排序检查（仅对合法 pkg 行）
        if ok:
            key = pkg.encode("utf-8")
            if prev_key is not None and key < prev_key:
                sorted_ok = False
            prev_key = key

        if zh == "":
            rep.error(relpath, i, f"zh 为空（pkg `{pkg}`）")
        elif len(zh) > ZH_WARN_LEN:
            rep.warn(relpath, i, f"zh `{zh}` 长度 {len(zh)} 建议 ≤ {ZH_WARN_LEN}")

        if len(note) > NOTE_MAX_LEN:
            rep.warn(relpath, i, f"note 长度 {len(note)} 建议 ≤ {NOTE_MAX_LEN}（pkg `{pkg}`）")

        if cat != "" and cat not in CATEGORIES:
            rep.error(relpath, i, f"cat `{cat}` 不在白名单内（pkg `{pkg}`）。合法值见 --print-categories")

        rows.append((pkg, zh, note, cat))

    if not sorted_ok and not fix:
        rep.error(relpath, 0, "数据行未按 pkg 的 LC_ALL=C 字节序排序；跑 --fix 排序")

    return {pkg: (zh, note, cat) for pkg, zh, note, cat in rows}


def check_alias(rep, pkg_index, fix):
    relpath = "data/alias.tsv"
    if not os.path.exists(ALIAS_TSV):
        rep.error(relpath, 0, "文件不存在")
        return {}
    lines, meta = read_tsv(ALIAS_TSV)
    header = HEADERS["alias"]

    if fix:
        if meta["has_bom"] or meta["has_crlf"] or meta["missing_trailing_nl"]:
            body = lines[1:] if lines and lines[0] == "\t".join(header) else lines
            normalized = normalize_text(body, header)
            with open(ALIAS_TSV, "wb") as f:
                f.write(normalized.encode("utf-8"))
            lines = normalized.split("\n")
            if lines and lines[-1] == "":
                lines.pop()
            meta = {"has_bom": False, "has_crlf": False, "missing_trailing_nl": False}

    if not lines or lines[0] != "\t".join(header):
        rep.error(relpath, 1, f"表头应为 `{chr(9).join(header)}`")
        return {}
    body = lines[1:]

    if not fix:
        if meta["has_bom"]:
            rep.error(relpath, 0, "含 BOM；跑 --fix")
        if meta["has_crlf"]:
            rep.error(relpath, 0, "含 CRLF；跑 --fix")
        if meta["missing_trailing_nl"]:
            rep.error(relpath, 0, "缺少末尾换行；跑 --fix")

    seen = {}
    prev_key = None
    sorted_ok = True
    result = {}
    for i, line in enumerate(body, start=2):
        if line == "":
            rep.error(relpath, i, "空行")
            continue
        if not fix and line != line.rstrip(" "):
            rep.error(relpath, i, "行尾有多余空格；跑 --fix")
        cols = line.split("\t")
        if len(cols) != 2:
            rep.error(relpath, i, f"列数应为 2，实际 {len(cols)}")
            continue
        alias, target = cols
        check_pkg_name(rep, relpath, i, alias, field="alias")
        if alias in seen:
            rep.error(relpath, i, f"重复 alias `{alias}`")
        seen[alias] = i
        key = alias.encode("utf-8")
        if prev_key is not None and key < prev_key:
            sorted_ok = False
        prev_key = key

        # 目标必须存在于主表（或属于已记录的非应用例外）
        if target not in pkg_index and target not in ALIAS_NON_APP_TARGETS:
            rep.error(relpath, i, f"alias 目标 `{target}` 不存在于主表（也不在非应用例外名单）")
        result[alias] = target

    if not sorted_ok and not fix:
        rep.error(relpath, 0, "alias 未按 LC_ALL=C 排序；跑 --fix")
    return result


def check_todo(rep, pkg_index, fix):
    relpath = "data/todo.tsv"
    if not os.path.exists(TODO_TSV):
        rep.error(relpath, 0, "文件不存在")
        return {}
    lines, meta = read_tsv(TODO_TSV)
    header = HEADERS["todo"]

    if fix:
        if meta["has_bom"] or meta["has_crlf"] or meta["missing_trailing_nl"]:
            body = lines[1:] if lines and lines[0] == "\t".join(header) else lines
            normalized = normalize_text(body, header)
            with open(TODO_TSV, "wb") as f:
                f.write(normalized.encode("utf-8"))
            lines = normalized.split("\n")
            if lines and lines[-1] == "":
                lines.pop()
            meta = {"has_bom": False, "has_crlf": False, "missing_trailing_nl": False}

    if not lines or lines[0] != "\t".join(header):
        rep.error(relpath, 1, f"表头应为 `{chr(9).join(header)}`")
        return {}
    body = lines[1:]

    if not fix:
        if meta["has_bom"]:
            rep.error(relpath, 0, "含 BOM；跑 --fix")
        if meta["has_crlf"]:
            rep.error(relpath, 0, "含 CRLF；跑 --fix")
        if meta["missing_trailing_nl"]:
            rep.error(relpath, 0, "缺少末尾换行；跑 --fix")

    seen = {}
    prev_key = None
    sorted_ok = True
    result = {}
    for i, line in enumerate(body, start=2):
        if line == "":
            rep.error(relpath, i, "空行")
            continue
        if not fix and line != line.rstrip(" "):
            rep.error(relpath, i, "行尾有多余空格；跑 --fix")
        cols = line.split("\t")
        if len(cols) != 2:
            rep.error(relpath, i, f"列数应为 2，实际 {len(cols)}")
            continue
        pkg, reason = cols
        check_pkg_name(rep, relpath, i, pkg)
        if reason not in TODO_REASONS:
            rep.error(relpath, i, f"reason `{reason}` 非法（应为 {sorted(TODO_REASONS)} 之一）")
        if pkg in seen:
            rep.error(relpath, i, f"重复 pkg `{pkg}` 出现在 todo（reason={reason} 与第 {seen[pkg]} 行冲突）")
        seen[pkg] = i
        key = pkg.encode("utf-8")
        if prev_key is not None and key < prev_key:
            sorted_ok = False
        prev_key = key

        # 交叉校验：
        #   reason=no-zh —— 该包还不在主表（在的话说明已补，todo 过期）
        #   reason=cat   —— 该包已在主表且 cat 为空（不在/已填都说明 todo 过期）
        if reason == "no-zh" and pkg in pkg_index:
            rep.error(relpath, i, f"reason=no-zh 但 `{pkg}` 已在主表（中文名已补？请从 todo 移除）")
        if reason == "cat":
            if pkg not in pkg_index:
                rep.error(relpath, i, f"reason=cat 但 `{pkg}` 不在主表（应为缺分类的行，请先在主表建该行）")
            else:
                _zh, _note, cat = pkg_index[pkg]
                if cat != "":
                    rep.error(relpath, i, f"reason=cat 但 `{pkg}` 的 cat 已填为 `{cat}`（请从 todo 移除）")
        result[pkg] = reason

    if not sorted_ok and not fix:
        rep.error(relpath, 0, "todo 未按 LC_ALL=C 排序；跑 --fix")
    return result


# ---------------------------------------------------------------------------
# 回退规则参考实现（README 的 4 步回退规则；供 --self-test 与 wrt-web-builder 参照）
# ---------------------------------------------------------------------------

I18N_RE = re.compile(r"^luci-i18n-(?P<base>[A-Za-z0-9._+-]+)-(?P<lang>zh-cn|zh_Hans|zh_Hant|zh-tw|zh)$", re.IGNORECASE)


def resolve(pkg, pkg_index, alias_index):
    """
    给定设备上的包名 pkg，返回 (中文短名 或 None, 命中的规则说明)。
    4 步回退（README 为权威说明，这里为参考实现）：
      1. 精确匹配：pkg 直接在主表（大小写敏感，不折叠）。
      2. i18n 剥离：pkg 形如 luci-i18n-<base>-<lang> 时，试 luci-app-<base> 是否在表。
      3. alias：先按完整 pkg 查 alias，再按剥离出的 <base> 查 alias；命中后取目标的 zh。
      4. 放弃：返回 None（界面显示英文原名）。
    """
    # 1. 精确
    if pkg in pkg_index:
        return pkg_index[pkg][0], "rule1:exact"
    # 2. i18n 剥离
    m = I18N_RE.match(pkg)
    base = m.group("base") if m else None
    if base is not None:
        cand = f"luci-app-{base}"
        if cand in pkg_index:
            return pkg_index[cand][0], f"rule2:strip->{cand}"
    # 3. alias（完整名优先，再剥离名）
    for key in (pkg, base):
        if key is None:
            continue
        if key in alias_index:
            target = alias_index[key]
            if target in pkg_index:
                return pkg_index[target][0], f"rule3:alias[{key}]->{target}"
            return None, f"rule3:alias[{key}]->{target}(目标不在主表，无中文名)"
    # 4. 放弃
    return None, "rule4:giveup"


def self_test():
    """验证 README 的 4 步回退规则。用真实表 + 少量合成用例。"""
    rep = Report()
    pkg_index = check_packages(rep, fix=False)
    alias_index = check_alias(rep, pkg_index, fix=False)
    print("== 回退规则单测（--self-test）==")
    if rep.errors:
        print("注意：数据本身有错误，先修数据再跑 self-test。以下为基于当前数据的解析结果：")
        rep.dump()
        rep = Report()

    cases = []
    # 验证项 6 的真实例子
    cases.append(("luci-i18n-adguardhome-zh-cn", "luci-app-adguardhome 在主表则 rule2 命中；当前在 todo（缺中文名），故应 rule4"))
    cases.append(("luci-i18n-base-zh-cn", "走 alias：base→luci-base，但 luci-base 非应用主包不在主表，故无中文名"))
    cases.append(("luci-app-openclash", "rule1 精确（openclash 无 zh-cn 语言包但主表有它）"))
    # 大小写不折叠：合成一个含大写的包名
    synth = dict(pkg_index)
    synth["luci-app-LingTiGameAcc"] = ("灵提游戏加速", "合成测试", "")
    cases.append(("luci-app-LingTiGameAcc", "rule1 精确命中（大小写敏感）——合成行"))
    cases.append(("luci-app-lingtigameacc", "小写不应命中大写行（大小写不折叠）——合成行"))

    for pkg, expect in cases:
        idx = synth if pkg in synth else pkg_index
        zh, how = resolve(pkg, idx, alias_index)
        print(f"  {pkg:42s} -> zh={zh!r:20s} [{how}]")
        print(f"      预期：{expect}")
    print("（rule3 对 base→luci-base 这类非应用目标会解析到目标但目标无 zh，最终仍无中文名——符合设计）")


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def run_check(fix):
    rep = Report()
    pkg_index = check_packages(rep, fix)
    alias_index = check_alias(rep, pkg_index, fix)
    check_todo(rep, pkg_index, fix)
    return rep


def main():
    ap = argparse.ArgumentParser(description="wrt-packages-i18n 数据校验 + 规范化")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--check", action="store_true", help="只校验，出错退出码非 0（CI 用）")
    g.add_argument("--fix", action="store_true", help="先规范化格式再校验（本地用）")
    g.add_argument("--print-categories", action="store_true", help="打印 cat 白名单（15 类，每行一个）")
    g.add_argument("--self-test", action="store_true", help="跑回退规则单测")
    args = ap.parse_args()

    if args.print_categories:
        for c in CATEGORIES:
            print(c)
        return 0

    if args.self_test:
        self_test()
        return 0

    ok = run_check(fix=args.fix)
    mode = "--fix" if args.fix else "--check"
    print(f"check.py {mode}:")
    good = ok.dump()
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
