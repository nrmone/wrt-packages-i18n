<!-- 感谢贡献 wrt-packages-i18n！提 PR 前请过一遍下面的清单。 -->

## 这个 PR 做了什么

<!-- 一句话说明：新增/修改了哪些包的中文名(zh)、备注(note)或分类(cat)；或认领了 data/todo.tsv 的哪一行。 -->

## 检查清单

- [ ] 我跑了 `uv run tools/check.py --check`，本地是绿的（退出码 0）。
- [ ] 我**没有**手改 `data/coverage.md`（它由 `tools/build_draft.py` 生成，手改会造成数字漂移）。
- [ ] `pkg` 是真实存在的包名（大小写敏感，如 `luci-app-LingTiGameAcc`），不是我编的。
- [ ] `zh` 中文短名是我根据包的**实际功能**写的，没有编造；拿不准的应放进 `data/todo.tsv` 而不是硬写一个。
- [ ] `cat` 要么留空，要么是 15 类白名单里的词（`uv run tools/check.py --print-categories` 可查全部）。
- [ ] 如果我动了 `data/*.tsv` 的排序/格式，我跑过 `uv run tools/check.py --fix`（幂等，不会破坏内容）。

## 依据（可选但推荐）

<!-- 为某个包写中文名时，简单说下依据：官方 Packages 索引的英文 Description？还是你熟悉这个包？这能帮评审者快速判断，也方便日后核查。 -->