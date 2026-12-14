# 日志文件检查报表 · tariff 站点

> 检查区间：**2026-12-12 00:00:00 ~ 2026-12-12 18:00:57**（UTC）  
> 生成时间：2026-12-12 18:01:42 UTC  
> 数据来源：GitHub Actions 运行记录与运行日志（`/repos/rdtscx/tariff/actions/runs`）  
> 覆盖工作流运行 **238** 次，下载检查日志包 **30** 个

## 一、运行记录总览

| 指标 | 数值 |
| --- | --- |
| 运行总数 | 238 |
| 成功 | 151 |
| 失败 | 2 |
| 取消 | 80 |
| 运行中 | 5 |
| 平均单次耗时 | 12.9 分钟 |
| 最长单次耗时 | 101.0 分钟 |

### 按工作流

| 工作流 | 次数 |
| --- | ---: |
| pages build and deployment | 83 |
| Fetch Status | 56 |
| Mobile Heartbeat | 18 |
| Build Watchdog | 15 |
| Ops Heartbeat | 14 |
| Mobile Fetch & Build | 12 |
| GB Fetch & Build | 11 |
| Telecom Fetch & Build | 11 |
| Unicom Fetch & Build | 10 |
| Sync Source Zip | 4 |
| Tariff Notify | 2 |
| Announce Sync | 2 |

### 按触发方式 / 按日期

| 触发方式 | 次数 |
| --- | ---: |
| workflow_dispatch | 107 |
| dynamic | 83 |
| workflow_run | 32 |
| schedule | 12 |
| push | 4 |

| 日期(UTC) | 运行次数 |
| --- | ---: |
| 2026-12-12 | 238 |

说明：`pages build and deployment` 的 cancelled 多为同并发组新构建覆盖旧构建，`Fetch Status` / `Mobile Heartbeat` 的 cancelled 多为 `workflow_run` 并发组互斥，均属预期行为。

## 二、错误逻辑 / Bug 检查

| 编号 | 问题 | 命中日志行(节选) | 修复措施 | 状态 |
| --- | --- | --- | --- | --- |
| STRICT_GATE | 「任一省份/分类失败即整轮拒绝」闸门过严导致停更 | `raise RuntimeError("移动全量抓取不完整: %s" % ",".join(skipped))` | 四管线改为容忍少量失败 + 定点重抓，仅大面积失败才整轮拒绝（MAX_SKIPPED_SECTIONS / MAX_FAILED_SCOPES） | 已修复并上线 a2a422d7 |
| PACK_STALE | 无语义变化时跳过，导致更新包清单版本停滞于旧版本 | `[update-pack] gb semantic changes: 0, skip` | build_update_pack.py 每轮刷新清单，版本前进但无语义变化时生成只含 latest.json 的极小标记包 | 已修复并上线 a2a422d7 |
| TIMEOUT | 请求/线路超时 | `[fetch] 请求失败，2s 后重试(2/6): <urlopen error timed out>`；`=== tianjin 完成，用时 195.8s ===` | line-router.js 8s 超时换线 + 连续 3 次失败择优备用线路；update-client.js 45s 包超时 | 已上线容灾；持续观察 |
| HTTP_ERR | 源站/接口返回错误或限流 | `发现疑似漏抓编号 128752 个 —— 极可能是源站限流返回了确定性子集，`；`发现疑似漏抓编号 128790 个 —— 极可能是源站限流返回了确定性子集，` | 管线重试 + 保留旧快照；备用数据线路 jsDelivr / raw.githubusercontent | 已有容灾；持续观察 |
| STEP_FAIL | 工作流步骤以非零退出码结束 | `##[error]Process completed with exit code 1.` | 按报表中「失败运行明细」定位到具体 step 后处理 | 需结合明细判断 |

### 已修复项（本次上线）

1. **四站停更根因**：提交 `403019c4` 引入的「禁止半量提交」把任一省份/分类失败写成整轮 `RuntimeError`，与源站按 IP+UA 限流冲突；现改为容忍少量失败、定点重抓、大面积故障才拒绝。
2. **广电站更新包清单停更**：`[update-pack] gb semantic changes: 0, skip` 使清单停在 `2026-12-11 10:59:12` 而 `latest.json` 已到次日；现每轮刷新清单并生成极小标记包。
3. **自动压缩可用性**：确定性 gzip + 解压回环校验 + 失败降级，新增 `check_update_pack.py` 清单自检。
4. **增量客户端**：流式解压、最新优先、首包先展示、单包超时、部分成功安全推进版本、不支持流式解压时回落普通载入。
5. **线路择优**：`line-router.js` 8s 超时换线、连续 3 次失败 10 分钟内择优备用线路。

## 三、失败 / 异常运行明细与日志主要内容

### Mobile Fetch & Build · `48989552088` · failure

- 时间：2026-12-12T15:08:17Z；触发：workflow_dispatch；提交：`346e155d0`
- 日志文件：`0_subsites.txt`, `1_build.txt`, `build/system.txt`, `subsites/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 心跳/新鲜度闸门 | [36;1m  [ "$ok" = "1" ] \|\| echo "::warning::$wf 本轮未派发，由看门狗 / 心跳兜底"[0m |
| 日志正文 | ﻿2026-12-12T15:08:21.2292583Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 日志正文 | Version: 20261111.635 |
| 日志正文 | Commit: b8a594ea514ff44cadb5342986c68b1eac6e22ed |
| 日志正文 | Build Date: 2026-11-11T01:49:01Z |
| 心跳/新鲜度闸门 | [36;1m# 手动选 default（或定时触发）时跟随仓库变量 SCRAPE_MODE / FOCUS_PROVS，[0m |
| 心跳/新鲜度闸门 | [36;1m# 也减少下轮定时前线上数据陈旧的概率。[0m |
| 工作流标注错误 | [36;1mif [ "$EC" -ne 0 ]; then echo "::error::移动抓取连续失败"; exit "$EC"; fi[0m |
| 板块/省份失败 | [无数据] 板块 2 个: ['ningxia', 'xinjiang'] |
| 脚本异常 | Traceback (most recent call last): |
| 脚本异常 | raise RuntimeError("移动全量抓取不完整: %s" % ",".join(skipped)) |
| 脚本异常 | RuntimeError: 移动全量抓取不完整: ningxia,xinjiang |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013502 |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 日志正文 | Evaluating build.if |
| 日志正文 | Evaluating: success() |
| 日志正文 | Requested labels: ubuntu-latest |

### Unicom Fetch & Build · `48959900992` · failure

- 时间：2026-12-12T09:50:49Z；触发：workflow_dispatch；提交：`9b30de0dc`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 步骤生命周期 | Post job cleanup. |
| 日志正文 | ﻿2026-12-12T09:50:53.8347617Z Current runner version: '2.338.2' |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013285 |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: rdtscx/tariff/.github/workflows/unicom-build.yml@refs/heads/main |
| 日志正文 | Waiting for a runner to pick up this job... |
| 日志正文 | Evaluating build.if |

### GB Fetch & Build · `49006674117` · success

- 时间：2026-12-12T17:54:59Z；触发：workflow_dispatch；提交：`db47f2cc5`
- 日志文件：`0_build.txt`, `build/13_Post Run actions_setup-python@v5.txt`, `build/14_Post Run actions_checkout@v4.txt`, `build/15_Complete job.txt`, `build/1_Set up job.txt`, `build/2_Run actions_checkout@v4.txt`, `build/3_Run actions_setup-python@v5.txt`, `build/4_新鲜度闸门（数据未过期不重复抓取）.txt`, `build/5_抓取广电资费（全国 + 31 省 + 深圳）.txt`, `build/6_提交.txt`, `build/7_触发抓取状态汇总.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../gd/data/latest.json',encoding='utf-8'));print('[广电] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 抓取结果 | [广电] updated = 2026-12-12 17:56:56 \| 板块 = 33 |
| 工作流标注错误 | [36;1m  \|\| echo "::error::gb 更新包生成失败（本轮数据照常提交，避免停更）"[0m |
| 工作流标注错误 | [36;1m  \|\| echo "::error::gb 更新包清单自检未通过，详见上方输出"[0m |
| 工作流标注错误 | [36;1mcp -a gd/data /tmp/art/data \|\| { echo "::error::产物缺失"; exit 1; }[0m |
| 工作流标注错误 | [36;1m  cp -a /tmp/art/data gd/data \|\| { echo "::error::data 复制失败"; exit 1; }[0m |
| 提交动作 | [36;1m  git add -A gd/data[0m |
| 提交动作 | [36;1m  git add -f gd/data/updates 2>/dev/null \|\| true[0m |
| 工作流标注错误 | [36;1m  if [ -n "$BAD" ]; then echo "::error::检测到非数据文件被暂存，已中止"; echo "$BAD"; exit 1; fi[0m |
| 提交动作 | [36;1m  git commit -q -m "gb fetch $(date -u +%FT%TZ)"[0m |
| 提交动作 | [36;1m  if git push origin main; then echo "已推送"; exit 0; fi[0m |
| 工作流标注错误 | [36;1mecho "::error::连续 5 次 push 均失败"[0m |
| 更新包生成 | [update-pack] gb 仅版本推进 → 生成极小标记包（只含 latest.json） |
| 更新包生成 | [update-pack] gb version 2026-12-12 17:56:56 files 1 bytes 1330 gzip_level 6 packages 4 |
| 更新包清单自检 | [pack-check] gb version 2026-12-12 17:56:56 generated_at 2026-12-12 17:56:58 cutoff 2026-12-09 17:56:56 packages 4 坏包 0 |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | ﻿2026-12-12T17:57:01.0658513Z Post job cleanup. |
| 日志正文 | (node:2612) [DEP0040] DeprecationWarning: The `punycode` module is deprecated. Please use a userland alternative instead. |
| 日志正文 | (Use `node --trace-deprecation ...` to show where the warning was created) |
| 步骤生命周期 | ﻿2026-12-12T17:57:01.2076056Z Post job cleanup. |

### GB Fetch & Build · `49005850881` · success

- 时间：2026-12-12T17:46:49Z；触发：workflow_dispatch；提交：`cd67937c9`
- 日志文件：`0_build.txt`, `build/13_Post Run actions_setup-python@v5.txt`, `build/14_Post Run actions_checkout@v4.txt`, `build/15_Complete job.txt`, `build/1_Set up job.txt`, `build/2_Run actions_checkout@v4.txt`, `build/3_Run actions_setup-python@v5.txt`, `build/4_新鲜度闸门（数据未过期不重复抓取）.txt`, `build/5_抓取广电资费（全国 + 31 省 + 深圳）.txt`, `build/6_提交.txt`, `build/7_触发抓取状态汇总.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../gd/data/latest.json',encoding='utf-8'));print('[广电] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 抓取结果 | [广电] updated = 2026-12-12 17:54:37 \| 板块 = 33 |
| 工作流标注错误 | [36;1mcp -a gd/data /tmp/art/data \|\| { echo "::error::产物缺失"; exit 1; }[0m |
| 工作流标注错误 | [36;1m  cp -a /tmp/art/data gd/data \|\| { echo "::error::data 复制失败"; exit 1; }[0m |
| 提交动作 | [36;1m  git add -A gd/data[0m |
| 提交动作 | [36;1m  git add -f gd/data/updates 2>/dev/null \|\| true[0m |
| 工作流标注错误 | [36;1m  if [ -n "$BAD" ]; then echo "::error::检测到非数据文件被暂存，已中止"; echo "$BAD"; exit 1; fi[0m |
| 提交动作 | [36;1m  git commit -q -m "gb fetch $(date -u +%FT%TZ)"[0m |
| 提交动作 | [36;1m  if git push origin main; then echo "已推送"; exit 0; fi[0m |
| 工作流标注错误 | [36;1mecho "::error::连续 5 次 push 均失败"[0m |
| 更新包生成 | [update-pack] gb semantic changes: 0, skip |
| 心跳/新鲜度闸门 | HEAD is now at a2a422d fix: 修复四站停更闸门与更新包停更，上线流式增量客户端和数据线路择优容灾 |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | ﻿2026-12-12T17:54:41.0444859Z Post job cleanup. |
| 日志正文 | (node:2708) [DEP0040] DeprecationWarning: The `punycode` module is deprecated. Please use a userland alternative instead. |
| 日志正文 | (Use `node --trace-deprecation ...` to show where the warning was created) |
| 步骤生命周期 | ﻿2026-12-12T17:54:41.1797578Z Post job cleanup. |
| 日志正文 | [command]/usr/bin/git version |
| 日志正文 | git version 2.56.1 |
| 日志正文 | Temporarily overriding HOME='/home/runner/work/_temp/0333ed6c-79e2-4350-b963-5597fa63106c' before making global git config changes |

### Telecom Fetch & Build · `49001344641` · success

- 时间：2026-12-12T17:03:30Z；触发：workflow_dispatch；提交：`0edb7d095`
- 日志文件：`0_build.txt`, `build/15_Post Run actions_setup-python@v5.txt`, `build/16_Post Run actions_checkout@v4.txt`, `build/17_Complete job.txt`, `build/1_Set up job.txt`, `build/2_Run actions_checkout@v4.txt`, `build/3_Run actions_setup-python@v5.txt`, `build/4_新鲜度闸门（数据未过期不重复抓取）.txt`, `build/5_Run pip install pycryptodome.txt`, `build/6_抓取电信资费（全国 + 31 省）.txt`, `build/7_提交.txt`, `build/8_触发抓取状态汇总.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../dx/data/latest.json',encoding='utf-8'));print('[电信] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 抓取结果 | [电信] updated = 2026-12-12 17:16:36 \| 板块 = 32 |
| 工作流标注错误 | [36;1mcp -a dx/data /tmp/art/data \|\| { echo "::error::产物缺失"; exit 1; }[0m |
| 工作流标注错误 | [36;1m  cp -a /tmp/art/data dx/data \|\| { echo "::error::data 复制失败"; exit 1; }[0m |
| 提交动作 | [36;1m  git add -A dx/data[0m |
| 提交动作 | [36;1m  git add -f dx/data/updates 2>/dev/null \|\| true[0m |
| 工作流标注错误 | [36;1m  if [ -n "$BAD" ]; then echo "::error::检测到非数据文件被暂存，已中止"; echo "$BAD"; exit 1; fi[0m |
| 提交动作 | [36;1m  git commit -q -m "telecom fetch $(date -u +%FT%TZ)"[0m |
| 提交动作 | [36;1m  if git push origin main; then echo "已推送"; exit 0; fi[0m |
| 工作流标注错误 | [36;1mecho "::error::连续 5 次 push 均失败"[0m |
| 更新包生成 | [update-pack] telecom version 2026-12-12 17:16:36 files 33 bytes 2511822 packages 25 |
| 提交/状态 | HEAD is now at 8df8af4 chore(status): 更新四站抓取状态 |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | ﻿2026-12-12T17:16:42.5269169Z Post job cleanup. |
| 日志正文 | (node:2650) [DEP0040] DeprecationWarning: The `punycode` module is deprecated. Please use a userland alternative instead. |
| 日志正文 | (Use `node --trace-deprecation ...` to show where the warning was created) |
| 步骤生命周期 | ﻿2026-12-12T17:16:42.6281315Z Post job cleanup. |
| 日志正文 | [command]/usr/bin/git version |
| 日志正文 | git version 2.56.1 |
| 日志正文 | Temporarily overriding HOME='/home/runner/work/_temp/4d033cfa-7d90-4624-8e3b-2cc58a027e94' before making global git config changes |

### Mobile Fetch & Build · `49001027668` · success

- 时间：2026-12-12T17:00:33Z；触发：workflow_dispatch；提交：`c8b2a0ef5`
- 日志文件：`0_build.txt`, `1_subsites.txt`, `build/10_触发抓取状态汇总.txt`, `build/19_Post Run actions_setup-python@v5.txt`, `build/1_Set up job.txt`, `build/20_Post Run actions_checkout@v4.txt`, `build/21_Complete job.txt`, `build/2_Run actions_checkout@v4.txt`, `build/3_Run actions_setup-python@v5.txt`, `build/4_Run pip install pycryptodome.txt`, `build/5_抓取移动资费快照（31省+全网）.txt`, `build/6_抓取 31 省公告（随业务抓取同步一次）.txt`, `build/7_构建站点数据.txt`, `build/8_同步产物到仓库.txt`, `build/9_提交.txt`, `build/system.txt`, `subsites/1_Set up job.txt`, `subsites/2_派发三家子站跟随本轮刷新.txt`, `subsites/3_Complete job.txt`, `subsites/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 心跳/新鲜度闸门 | [36;1m# 手动选 default（或定时触发）时跟随仓库变量 SCRAPE_MODE / FOCUS_PROVS，[0m |
| 心跳/新鲜度闸门 | [36;1m# 也减少下轮定时前线上数据陈旧的概率。[0m |
| 工作流标注错误 | [36;1mif [ "$EC" -ne 0 ]; then echo "::error::移动抓取连续失败"; exit "$EC"; fi[0m |
| 构建步骤 | [36;1m# ★ 管道退出码：否则 build_site.py 失败会被 tail 的退出码覆盖，[0m |
| 构建步骤 | [36;1m# build_site 固定读 ./snapshots（snapshot.py 输出在 pipelines/mobile/snapshots）[0m |
| 工作流标注错误 | [36;1m  echo "::error::本轮抓取未产出任何快照（源站异常或网络失败），已保留现有数据"[0m |
| 构建步骤 | [36;1mpython3 scripts/build_site.py 2>&1 \| tail -40[0m |
| 工作流标注错误 | [36;1m  echo "::error::新构建结果为 0，放弃覆盖 data/，改用现有数据重建 latest.json"[0m |
| Pages 部署 | [36;1m# 根目录文件即 Pages 部署源，由 git 维护。[0m |
| 提交动作 | [36;1m# git add -A 会把「data 目录消失」当成正常变更提交上去。[0m |
| 工作流标注错误 | [36;1m  echo "::error::产物目录缺失（/tmp/art/data），中止提交以避免误删线上数据"[0m |
| 工作流标注错误 | [36;1mcp -a /tmp/art/data ./data.new \|\| { echo "::error::data 复制失败，中止"; exit 1; }[0m |
| 工作流标注错误 | [36;1mmv data.new data \|\| { echo "::error::data 替换失败，中止"; exit 1; }[0m |
| 提交动作 | [36;1m# 只暂存数据产物，不用 git add -A，避免顺带提交界面/脚本的改动[0m |
| 提交动作 | [36;1mgit add -A data pipelines/mobile/snapshots tariff-fetch-source.zip[0m |
| 提交动作 | [36;1mgit add -f data/updates 2>/dev/null \|\| true[0m |
| 心跳/新鲜度闸门 | [36;1m# ★ UI 闸门：暂存区里只允许出现数据产物，否则立即中止（宁可不发数据，也不覆盖页面）[0m |
| 工作流标注错误 | [36;1mif [ -n "$BAD" ]; then echo "::error::检测到非数据文件被暂存，已中止（页面文件不会被自动化改动）"; echo "$BAD"; exit 1; fi[0m |
| 心跳/新鲜度闸门 | [36;1m  [ "$ok" = "1" ] \|\| echo "::warning::$wf 本轮未派发，由看门狗 / 心跳兜底"[0m |
| 日志正文 | ﻿2026-12-12T17:03:28.4642216Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 日志正文 | Version: 20261111.635 |

### Unicom Fetch & Build · `48997698989` · success

- 时间：2026-12-12T16:28:08Z；触发：workflow_dispatch；提交：`1624d4317`
- 日志文件：`0_build.txt`, `build/10_写入缓存.txt`, `build/11_提交.txt`, `build/12_触发抓取状态汇总.txt`, `build/1_Set up job.txt`, `build/23_Post Run actions_setup-python@v5.txt`, `build/24_Post Run actions_checkout@v4.txt`, `build/25_Complete job.txt`, `build/2_Run actions_checkout@v4.txt`, `build/3_Run actions_setup-python@v5.txt`, `build/4_新鲜度闸门（数据未过期不重复抓取）.txt`, `build/5_还原联通累积池.txt`, `build/6_解压累积池.txt`, `build/7_抓取联通资费（全国 + 31 省）.txt`, `build/8_体量闸门（防池残缺导致数据缩水）.txt`, `build/9_保存联通累积池.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 抓取结果 | [联通] updated = 2026-12-12 17:25:23 \| 板块 = 32 |
| 工作流标注错误 | [36;1m  echo "::error::本轮全网条数较上轮缩水超过 40%，疑似累积池残缺，放弃提交并保留线上数据"[0m |
| 工作流标注错误 | [36;1m  echo "::error::本轮省份条数较上轮缩水超过 15%，疑似分页截断，放弃提交并保留线上数据"[0m |
| 工作流标注错误 | [36;1mcp -a lt/data /tmp/art/data \|\| { echo "::error::产物缺失"; exit 1; }[0m |
| 工作流标注错误 | [36;1m  cp -a /tmp/art/data lt/data \|\| { echo "::error::data 复制失败"; exit 1; }[0m |
| 提交动作 | [36;1m  git add -A lt/data[0m |
| 提交动作 | [36;1m  git add -f lt/data/updates 2>/dev/null \|\| true[0m |
| 工作流标注错误 | [36;1m  if [ -n "$BAD" ]; then echo "::error::检测到非数据文件被暂存，已中止"; echo "$BAD"; exit 1; fi[0m |
| 提交动作 | [36;1m  git commit -q -m "unicom fetch $(date -u +%FT%TZ)"[0m |
| 提交动作 | [36;1m  if git push origin main; then echo "已推送"; exit 0; fi[0m |
| 工作流标注错误 | [36;1mecho "::error::连续 5 次 push 均失败"[0m |
| 更新包生成 | [update-pack] unicom version 2026-12-12 17:25:23 files 20 bytes 9477649 packages 15 |
| 提交/状态 | HEAD is now at b16718d chore(status): 更新四站抓取状态 |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 步骤生命周期 | Post job cleanup. |
| 日志正文 | ﻿2026-12-12T17:25:29.9711334Z ##[group]Run actions/cache/save@v4 |
| 日志正文 | path: lt/_pool.json.gz |
| 日志正文 | key: unicom-poolgz-48997698989 |
| 日志正文 | enableCrossOsArchive: false |
| 日志正文 | pythonLocation: /opt/hostedtoolcache/Python/3.11.18/x64 |

### Mobile Fetch & Build · `48997689004` · success

- 时间：2026-12-12T16:28:02Z；触发：workflow_dispatch；提交：`1624d4317`
- 日志文件：`0_subsites.txt`, `1_build.txt`, `build/10_触发抓取状态汇总.txt`, `build/19_Post Run actions_setup-python@v5.txt`, `build/1_Set up job.txt`, `build/20_Post Run actions_checkout@v4.txt`, `build/21_Complete job.txt`, `build/2_Run actions_checkout@v4.txt`, `build/3_Run actions_setup-python@v5.txt`, `build/4_Run pip install pycryptodome.txt`, `build/5_抓取移动资费快照（31省+全网）.txt`, `build/6_抓取 31 省公告（随业务抓取同步一次）.txt`, `build/7_构建站点数据.txt`, `build/8_同步产物到仓库.txt`, `build/9_提交.txt`, `build/system.txt`, `subsites/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 心跳/新鲜度闸门 | [36;1m  [ "$ok" = "1" ] \|\| echo "::warning::$wf 本轮未派发，由看门狗 / 心跳兜底"[0m |
| 日志正文 | ﻿2026-12-12T16:28:06.9013157Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 日志正文 | Version: 20261111.635 |
| 日志正文 | Commit: b8a594ea514ff44cadb5342986c68b1eac6e22ed |
| 日志正文 | Build Date: 2026-11-11T01:49:01Z |
| 心跳/新鲜度闸门 | [36;1m# 手动选 default（或定时触发）时跟随仓库变量 SCRAPE_MODE / FOCUS_PROVS，[0m |
| 心跳/新鲜度闸门 | [36;1m# 也减少下轮定时前线上数据陈旧的概率。[0m |
| 工作流标注错误 | [36;1mif [ "$EC" -ne 0 ]; then echo "::error::移动抓取连续失败"; exit "$EC"; fi[0m |
| 构建步骤 | [36;1m# ★ 管道退出码：否则 build_site.py 失败会被 tail 的退出码覆盖，[0m |
| 构建步骤 | [36;1m# build_site 固定读 ./snapshots（snapshot.py 输出在 pipelines/mobile/snapshots）[0m |
| 工作流标注错误 | [36;1m  echo "::error::本轮抓取未产出任何快照（源站异常或网络失败），已保留现有数据"[0m |
| 构建步骤 | [36;1mpython3 scripts/build_site.py 2>&1 \| tail -40[0m |
| 工作流标注错误 | [36;1m  echo "::error::新构建结果为 0，放弃覆盖 data/，改用现有数据重建 latest.json"[0m |
| Pages 部署 | [36;1m# 根目录文件即 Pages 部署源，由 git 维护。[0m |
| 提交动作 | [36;1m# git add -A 会把「data 目录消失」当成正常变更提交上去。[0m |
| 工作流标注错误 | [36;1m  echo "::error::产物目录缺失（/tmp/art/data），中止提交以避免误删线上数据"[0m |
| 工作流标注错误 | [36;1mcp -a /tmp/art/data ./data.new \|\| { echo "::error::data 复制失败，中止"; exit 1; }[0m |
| 工作流标注错误 | [36;1mmv data.new data \|\| { echo "::error::data 替换失败，中止"; exit 1; }[0m |
| 提交动作 | [36;1m# 只暂存数据产物，不用 git add -A，避免顺带提交界面/脚本的改动[0m |
| 提交动作 | [36;1mgit add -A data pipelines/mobile/snapshots tariff-fetch-source.zip[0m |
| 提交动作 | [36;1mgit add -f data/updates 2>/dev/null \|\| true[0m |

### GB Fetch & Build · `48989565109` · success

- 时间：2026-12-12T15:08:25Z；触发：workflow_dispatch；提交：`346e155d0`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../gd/data/latest.json',encoding='utf-8'));print('[广电] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 抓取结果 | [广电] updated = 2026-12-12 15:27:40 \| 板块 = 33 |
| 工作流标注错误 | [36;1mcp -a gd/data /tmp/art/data \|\| { echo "::error::产物缺失"; exit 1; }[0m |
| 工作流标注错误 | [36;1m  cp -a /tmp/art/data gd/data \|\| { echo "::error::data 复制失败"; exit 1; }[0m |
| 提交动作 | [36;1m  git add -A gd/data[0m |
| 提交动作 | [36;1m  git add -f gd/data/updates 2>/dev/null \|\| true[0m |
| 工作流标注错误 | [36;1m  if [ -n "$BAD" ]; then echo "::error::检测到非数据文件被暂存，已中止"; echo "$BAD"; exit 1; fi[0m |
| 提交动作 | [36;1m  git commit -q -m "gb fetch $(date -u +%FT%TZ)"[0m |
| 提交动作 | [36;1m  if git push origin main; then echo "已推送"; exit 0; fi[0m |
| 工作流标注错误 | [36;1mecho "::error::连续 5 次 push 均失败"[0m |
| 更新包生成 | [update-pack] gb semantic changes: 0, skip |
| 提交/状态 | HEAD is now at d8ec3ca chore(status): 更新四站抓取状态 |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013505 |
| 日志正文 | Evaluating build.if |
| 日志正文 | Evaluating: success() |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: rdtscx/tariff/.github/workflows/gb-build.yml@refs/heads/main |

### Telecom Fetch & Build · `48989562006` · success

- 时间：2026-12-12T15:08:23Z；触发：workflow_dispatch；提交：`346e155d0`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../dx/data/latest.json',encoding='utf-8'));print('[电信] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 抓取结果 | [电信] updated = 2026-12-12 15:21:58 \| 板块 = 32 |
| 工作流标注错误 | [36;1mcp -a dx/data /tmp/art/data \|\| { echo "::error::产物缺失"; exit 1; }[0m |
| 工作流标注错误 | [36;1m  cp -a /tmp/art/data dx/data \|\| { echo "::error::data 复制失败"; exit 1; }[0m |
| 提交动作 | [36;1m  git add -A dx/data[0m |
| 提交动作 | [36;1m  git add -f dx/data/updates 2>/dev/null \|\| true[0m |
| 工作流标注错误 | [36;1m  if [ -n "$BAD" ]; then echo "::error::检测到非数据文件被暂存，已中止"; echo "$BAD"; exit 1; fi[0m |
| 提交动作 | [36;1m  git commit -q -m "telecom fetch $(date -u +%FT%TZ)"[0m |
| 提交动作 | [36;1m  if git push origin main; then echo "已推送"; exit 0; fi[0m |
| 工作流标注错误 | [36;1mecho "::error::连续 5 次 push 均失败"[0m |
| 更新包生成 | [update-pack] telecom version 2026-12-12 15:21:58 files 32 bytes 2357950 packages 25 |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013504 |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: rdtscx/tariff/.github/workflows/telecom-build.yml@refs/heads/main |
| 日志正文 | Waiting for a runner to pick up this job... |
| 日志正文 | Evaluating build.if |

### Mobile Fetch & Build · `48973506446` · success

- 时间：2026-12-12T12:20:33Z；触发：workflow_dispatch；提交：`403019c4f`
- 日志文件：`0_build.txt`, `1_subsites.txt`, `build/system.txt`, `subsites/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 心跳/新鲜度闸门 | [36;1m# 手动选 default（或定时触发）时跟随仓库变量 SCRAPE_MODE / FOCUS_PROVS，[0m |
| 心跳/新鲜度闸门 | [36;1m# 也减少下轮定时前线上数据陈旧的概率。[0m |
| 工作流标注错误 | [36;1mif [ "$EC" -ne 0 ]; then echo "::error::移动抓取连续失败"; exit "$EC"; fi[0m |
| 构建步骤 | [36;1m# ★ 管道退出码：否则 build_site.py 失败会被 tail 的退出码覆盖，[0m |
| 构建步骤 | [36;1m# build_site 固定读 ./snapshots（snapshot.py 输出在 pipelines/mobile/snapshots）[0m |
| 工作流标注错误 | [36;1m  echo "::error::本轮抓取未产出任何快照（源站异常或网络失败），已保留现有数据"[0m |
| 构建步骤 | [36;1mpython3 scripts/build_site.py 2>&1 \| tail -40[0m |
| 工作流标注错误 | [36;1m  echo "::error::新构建结果为 0，放弃覆盖 data/，改用现有数据重建 latest.json"[0m |
| Pages 部署 | [36;1m# 根目录文件即 Pages 部署源，由 git 维护。[0m |
| 提交动作 | [36;1m# git add -A 会把「data 目录消失」当成正常变更提交上去。[0m |
| 工作流标注错误 | [36;1m  echo "::error::产物目录缺失（/tmp/art/data），中止提交以避免误删线上数据"[0m |
| 工作流标注错误 | [36;1mcp -a /tmp/art/data ./data.new \|\| { echo "::error::data 复制失败，中止"; exit 1; }[0m |
| 工作流标注错误 | [36;1mmv data.new data \|\| { echo "::error::data 替换失败，中止"; exit 1; }[0m |
| 提交动作 | [36;1m# 只暂存数据产物，不用 git add -A，避免顺带提交界面/脚本的改动[0m |
| 提交动作 | [36;1mgit add -A data pipelines/mobile/snapshots tariff-fetch-source.zip[0m |
| 提交动作 | [36;1mgit add -f data/updates 2>/dev/null \|\| true[0m |
| 心跳/新鲜度闸门 | [36;1m# ★ UI 闸门：暂存区里只允许出现数据产物，否则立即中止（宁可不发数据，也不覆盖页面）[0m |
| 工作流标注错误 | [36;1mif [ -n "$BAD" ]; then echo "::error::检测到非数据文件被暂存，已中止（页面文件不会被自动化改动）"; echo "$BAD"; exit 1; fi[0m |
| 心跳/新鲜度闸门 | [36;1m  [ "$ok" = "1" ] \|\| echo "::warning::$wf 本轮未派发，由看门狗 / 心跳兜底"[0m |
| 日志正文 | ﻿2026-12-12T12:44:00.6982579Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 日志正文 | Version: 20261111.635 |

### GB Fetch & Build · `48973502126` · success

- 时间：2026-12-12T12:20:30Z；触发：workflow_dispatch；提交：`403019c4f`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../gd/data/latest.json',encoding='utf-8'));print('[广电] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 抓取结果 | [广电] updated = 2026-12-12 12:24:38 \| 板块 = 33 |
| 工作流标注错误 | [36;1mcp -a gd/data /tmp/art/data \|\| { echo "::error::产物缺失"; exit 1; }[0m |
| 工作流标注错误 | [36;1m  cp -a /tmp/art/data gd/data \|\| { echo "::error::data 复制失败"; exit 1; }[0m |
| 提交动作 | [36;1m  git add -A gd/data[0m |
| 提交动作 | [36;1m  git add -f gd/data/updates 2>/dev/null \|\| true[0m |
| 工作流标注错误 | [36;1m  if [ -n "$BAD" ]; then echo "::error::检测到非数据文件被暂存，已中止"; echo "$BAD"; exit 1; fi[0m |
| 提交动作 | [36;1m  git commit -q -m "gb fetch $(date -u +%FT%TZ)"[0m |
| 提交动作 | [36;1m  if git push origin main; then echo "已推送"; exit 0; fi[0m |
| 工作流标注错误 | [36;1mecho "::error::连续 5 次 push 均失败"[0m |
| 更新包生成 | [update-pack] gb semantic changes: 0, skip |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013360 |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: rdtscx/tariff/.github/workflows/gb-build.yml@refs/heads/main |
| 日志正文 | Waiting for a runner to pick up this job... |
| 日志正文 | Evaluating build.if |

### pages build and deployment · `49006875554` · cancelled

- 时间：2026-12-12T17:57:00Z；触发：dynamic；提交：`d9890747c`
- 日志文件：`2_build.txt`, `build/1_Set up job.txt`, `build/2_Checkout.txt`, `build/6_Post Checkout.txt`, `build/7_Complete job.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| Pages 部署 | Pages: write |
| Pages 部署 | Download action repository 'actions/upload-pages-artifact@v3' (SHA:56afc609e74202658d3ffba0e8f6dda462b719fa) |
| Pages 部署 | Download action repository 'actions/upload-artifact@v4' (SHA:ea165f8d65b6e75b540449e92b4886f43607fa02) |
| 步骤生命周期 | Post job cleanup. |
| 日志正文 | ﻿2026-12-12T17:57:05.1999371Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| Pages 部署 | Pages: write |
| Pages 部署 | Download action repository 'actions/upload-pages-artifact@v3' (SHA:56afc609e74202658d3ffba0e8f6dda462b719fa) |
| Pages 部署 | Download action repository 'actions/upload-artifact@v4' (SHA:ea165f8d65b6e75b540449e92b4886f43607fa02) |
| 日志正文 | ﻿2026-12-12T17:57:05.1998461Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 日志正文 | Version: 20261111.635 |
| 日志正文 | ﻿2026-12-12T17:57:06.4841979Z ##[group]Run actions/checkout@v7.0.1 |
| 日志正文 | submodules: recursive |
| 日志正文 | repository: rdtscx/tariff |
| 日志正文 | ssh-strict: true |
| 日志正文 | ssh-user: git |
| 日志正文 | persist-credentials: true |
| 步骤生命周期 | ﻿2026-12-12T17:57:10.2449449Z Post job cleanup. |
| 日志正文 | [command]/usr/bin/git version |
| 日志正文 | git version 2.56.1 |
| 日志正文 | Temporarily overriding HOME='/home/runner/work/_temp/e5ff3107-c12d-44f1-b707-328296122e9d' before making global git config changes |

### Fetch Status · `49006875488` · cancelled

- 时间：2026-12-12T17:57:00Z；触发：workflow_dispatch；提交：`d9890747c`
- 日志文件：`0_status.txt`, `status/1_Set up job.txt`, `status/2_汇总四站状态并提交.txt`, `status/3_Complete job.txt`, `status/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 提交/状态 | [36;1m    "message": "chore(status): 更新四站抓取状态",[0m |
| 日志正文 | ﻿2026-12-12T17:57:04.4910184Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 日志正文 | Version: 20261111.635 |
| 日志正文 | Commit: b8a594ea514ff44cadb5342986c68b1eac6e22ed |
| 日志正文 | Build Date: 2026-11-11T01:49:01Z |
| 日志正文 | ﻿2026-12-12T17:57:04.4909349Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 日志正文 | Version: 20261111.635 |
| 日志正文 | Commit: b8a594ea514ff44cadb5342986c68b1eac6e22ed |
| 日志正文 | Build Date: 2026-11-11T01:49:01Z |
| 日志正文 | Worker ID: {cf53f598-4061-4a54-9ce5-98ac83d17246} |
| 提交/状态 | [36;1m    "message": "chore(status): 更新四站抓取状态",[0m |
| 日志正文 | ﻿2026-12-12T17:57:04.6210921Z ##[group]Run set -e |
| 日志正文 | [36;1mset -e[0m |
| 日志正文 | [36;1mpython3 - <<'PY'[0m |
| 日志正文 | [36;1mimport base64[0m |
| 日志正文 | [36;1mimport datetime[0m |
| 日志正文 | ﻿2026-12-12T17:57:07.7684925Z Cleaning up orphan processes |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013567 |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 日志正文 | Requested labels: ubuntu-latest |

### pages build and deployment · `49006657167` · cancelled

- 时间：2026-12-12T17:54:49Z；触发：dynamic；提交：`db47f2cc5`
- 日志文件：（日志已过期或不可下载）

### pages build and deployment · `49006643079` · cancelled

- 时间：2026-12-12T17:54:40Z；触发：dynamic；提交：`49938d395`
- 日志文件：`2_build.txt`, `build/1_Set up job.txt`, `build/2_Checkout.txt`, `build/6_Post Checkout.txt`, `build/7_Complete job.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| Pages 部署 | Pages: write |
| Pages 部署 | Download action repository 'actions/upload-pages-artifact@v3' (SHA:56afc609e74202658d3ffba0e8f6dda462b719fa) |
| Pages 部署 | Download action repository 'actions/upload-artifact@v4' (SHA:ea165f8d65b6e75b540449e92b4886f43607fa02) |
| 步骤生命周期 | Post job cleanup. |
| 日志正文 | ﻿2026-12-12T17:54:46.6592500Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| Pages 部署 | Pages: write |
| Pages 部署 | Download action repository 'actions/upload-pages-artifact@v3' (SHA:56afc609e74202658d3ffba0e8f6dda462b719fa) |
| Pages 部署 | Download action repository 'actions/upload-artifact@v4' (SHA:ea165f8d65b6e75b540449e92b4886f43607fa02) |
| 日志正文 | ﻿2026-12-12T17:54:46.6592116Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 日志正文 | Version: 20261111.635 |
| 日志正文 | ﻿2026-12-12T17:54:49.2902762Z ##[group]Run actions/checkout@v7.0.1 |
| 日志正文 | submodules: recursive |
| 日志正文 | repository: rdtscx/tariff |
| 日志正文 | ssh-strict: true |
| 日志正文 | ssh-user: git |
| 日志正文 | persist-credentials: true |
| 步骤生命周期 | ﻿2026-12-12T17:54:51.0704577Z Post job cleanup. |
| 日志正文 | Syncing repository: rdtscx/tariff |
| 日志正文 | Working directory is '/home/runner/work/tariff/tariff' |
| 日志正文 | [command]/usr/bin/git version |

### pages build and deployment · `49006609360` · cancelled

- 时间：2026-12-12T17:54:19Z；触发：dynamic；提交：`a2a422d7f`
- 日志文件：`2_build.txt`, `build/1_Set up job.txt`, `build/2_Checkout.txt`, `build/6_Post Checkout.txt`, `build/7_Complete job.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| Pages 部署 | Pages: write |
| Pages 部署 | Download action repository 'actions/upload-pages-artifact@v3' (SHA:56afc609e74202658d3ffba0e8f6dda462b719fa) |
| Pages 部署 | Download action repository 'actions/upload-artifact@v4' (SHA:ea165f8d65b6e75b540449e92b4886f43607fa02) |
| 步骤生命周期 | Post job cleanup. |
| 日志正文 | ﻿2026-12-12T17:54:23.6670819Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| Pages 部署 | Pages: write |
| Pages 部署 | Download action repository 'actions/upload-pages-artifact@v3' (SHA:56afc609e74202658d3ffba0e8f6dda462b719fa) |
| Pages 部署 | Download action repository 'actions/upload-artifact@v4' (SHA:ea165f8d65b6e75b540449e92b4886f43607fa02) |
| 日志正文 | ﻿2026-12-12T17:54:23.6669774Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 日志正文 | Version: 20261111.635 |
| 日志正文 | ﻿2026-12-12T17:54:24.8074107Z ##[group]Run actions/checkout@v7.0.1 |
| 日志正文 | submodules: recursive |
| 日志正文 | repository: rdtscx/tariff |
| 日志正文 | ssh-strict: true |
| 日志正文 | ssh-user: git |
| 日志正文 | persist-credentials: true |
| 步骤生命周期 | ﻿2026-12-12T17:54:42.1848677Z Post job cleanup. |
| 日志正文 | [command]/usr/bin/git version |
| 日志正文 | git version 2.56.1 |
| 日志正文 | Temporarily overriding HOME='/home/runner/work/_temp/2d5c62f4-a0de-4e1a-826b-9c3661fe192f' before making global git config changes |

### Mobile Heartbeat · `49005831282` · cancelled

- 时间：2026-12-12T17:46:37Z；触发：workflow_run；提交：`4550e6397`
- 日志文件：（日志已过期或不可下载）

### pages build and deployment · `49005823185` · cancelled

- 时间：2026-12-12T17:46:32Z；触发：dynamic；提交：`4550e6397`
- 日志文件：`2_build.txt`, `build/1_Set up job.txt`, `build/2_Checkout.txt`, `build/6_Post Checkout.txt`, `build/7_Complete job.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| Pages 部署 | Pages: write |
| Pages 部署 | Download action repository 'actions/upload-pages-artifact@v3' (SHA:56afc609e74202658d3ffba0e8f6dda462b719fa) |
| Pages 部署 | Download action repository 'actions/upload-artifact@v4' (SHA:ea165f8d65b6e75b540449e92b4886f43607fa02) |
| 步骤生命周期 | Post job cleanup. |
| 日志正文 | ﻿2026-12-12T17:46:37.1442200Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| Pages 部署 | Pages: write |
| Pages 部署 | Download action repository 'actions/upload-pages-artifact@v3' (SHA:56afc609e74202658d3ffba0e8f6dda462b719fa) |
| Pages 部署 | Download action repository 'actions/upload-artifact@v4' (SHA:ea165f8d65b6e75b540449e92b4886f43607fa02) |
| 日志正文 | ﻿2026-12-12T17:46:37.1441186Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 日志正文 | Version: 20261111.635 |
| 日志正文 | ﻿2026-12-12T17:46:38.2501661Z ##[group]Run actions/checkout@v7.0.1 |
| 日志正文 | submodules: recursive |
| 日志正文 | repository: rdtscx/tariff |
| 日志正文 | ssh-strict: true |
| 日志正文 | ssh-user: git |
| 日志正文 | persist-credentials: true |
| 步骤生命周期 | ﻿2026-12-12T17:46:44.7309800Z Post job cleanup. |
| 日志正文 | [command]/usr/bin/git version |
| 日志正文 | git version 2.56.1 |
| 日志正文 | Temporarily overriding HOME='/home/runner/work/_temp/99c2d10d-a253-4cef-8210-94e2f9fabb47' before making global git config changes |

### Fetch Status · `49005823060` · cancelled

- 时间：2026-12-12T17:46:32Z；触发：workflow_dispatch；提交：`4550e6397`
- 日志文件：`0_status.txt`, `status/1_Set up job.txt`, `status/2_汇总四站状态并提交.txt`, `status/3_Complete job.txt`, `status/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 提交/状态 | [36;1m    "message": "chore(status): 更新四站抓取状态",[0m |
| 日志正文 | ﻿2026-12-12T17:46:37.6118957Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 日志正文 | Version: 20261111.635 |
| 日志正文 | Commit: b8a594ea514ff44cadb5342986c68b1eac6e22ed |
| 日志正文 | Build Date: 2026-11-11T01:49:01Z |
| 日志正文 | ﻿2026-12-12T17:46:37.6118494Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 日志正文 | Version: 20261111.635 |
| 日志正文 | Commit: b8a594ea514ff44cadb5342986c68b1eac6e22ed |
| 日志正文 | Build Date: 2026-11-11T01:49:01Z |
| 日志正文 | Worker ID: {b2ab3be4-934d-4e4c-9b14-0d0f41e77a60} |
| 提交/状态 | [36;1m    "message": "chore(status): 更新四站抓取状态",[0m |
| 日志正文 | ﻿2026-12-12T17:46:37.7200128Z ##[group]Run set -e |
| 日志正文 | [36;1mset -e[0m |
| 日志正文 | [36;1mpython3 - <<'PY'[0m |
| 日志正文 | [36;1mimport base64[0m |
| 日志正文 | [36;1mimport datetime[0m |
| 日志正文 | ﻿2026-12-12T17:46:42.4359166Z Cleaning up orphan processes |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013547 |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 日志正文 | Evaluating status.if |

### pages build and deployment · `49003716694` · cancelled

- 时间：2026-12-12T17:26:05Z；触发：dynamic；提交：`fd66a00b9`
- 日志文件：`2_build.txt`, `build/1_Set up job.txt`, `build/2_Checkout.txt`, `build/6_Post Checkout.txt`, `build/7_Complete job.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| Pages 部署 | Pages: write |
| Pages 部署 | Download action repository 'actions/upload-pages-artifact@v3' (SHA:56afc609e74202658d3ffba0e8f6dda462b719fa) |
| Pages 部署 | Download action repository 'actions/upload-artifact@v4' (SHA:ea165f8d65b6e75b540449e92b4886f43607fa02) |
| 步骤生命周期 | Post job cleanup. |
| 日志正文 | ﻿2026-12-12T17:26:09.3447801Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| Pages 部署 | Pages: write |
| Pages 部署 | Download action repository 'actions/upload-pages-artifact@v3' (SHA:56afc609e74202658d3ffba0e8f6dda462b719fa) |
| Pages 部署 | Download action repository 'actions/upload-artifact@v4' (SHA:ea165f8d65b6e75b540449e92b4886f43607fa02) |
| 日志正文 | ﻿2026-12-12T17:26:09.3446917Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 日志正文 | Version: 20261111.635 |
| 日志正文 | ﻿2026-12-12T17:26:10.3306041Z ##[group]Run actions/checkout@v7.0.1 |
| 日志正文 | submodules: recursive |
| 日志正文 | repository: rdtscx/tariff |
| 日志正文 | ssh-strict: true |
| 日志正文 | ssh-user: git |
| 日志正文 | persist-credentials: true |
| 步骤生命周期 | ﻿2026-12-12T17:26:15.8952715Z Post job cleanup. |
| 日志正文 | [command]/usr/bin/git version |
| 日志正文 | git version 2.56.1 |
| 日志正文 | Temporarily overriding HOME='/home/runner/work/_temp/2fcd30e5-166c-46cc-8fed-80b165c0f730' before making global git config changes |

### pages build and deployment · `49002727357` · cancelled

- 时间：2026-12-12T17:16:42Z；触发：dynamic；提交：`592793cd5`
- 日志文件：`2_build.txt`, `build/1_Set up job.txt`, `build/2_Checkout.txt`, `build/6_Post Checkout.txt`, `build/7_Complete job.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| Pages 部署 | Pages: write |
| Pages 部署 | Download action repository 'actions/upload-pages-artifact@v3' (SHA:56afc609e74202658d3ffba0e8f6dda462b719fa) |
| Pages 部署 | Download action repository 'actions/upload-artifact@v4' (SHA:ea165f8d65b6e75b540449e92b4886f43607fa02) |
| 步骤生命周期 | Post job cleanup. |
| 日志正文 | ﻿2026-12-12T17:16:47.3347824Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| Pages 部署 | Pages: write |
| Pages 部署 | Download action repository 'actions/upload-pages-artifact@v3' (SHA:56afc609e74202658d3ffba0e8f6dda462b719fa) |
| Pages 部署 | Download action repository 'actions/upload-artifact@v4' (SHA:ea165f8d65b6e75b540449e92b4886f43607fa02) |
| 日志正文 | ﻿2026-12-12T17:16:47.3347384Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 日志正文 | Version: 20261111.635 |
| 日志正文 | ﻿2026-12-12T17:16:50.0984902Z ##[group]Run actions/checkout@v7.0.1 |
| 日志正文 | submodules: recursive |
| 日志正文 | repository: rdtscx/tariff |
| 日志正文 | ssh-strict: true |
| 日志正文 | ssh-user: git |
| 日志正文 | persist-credentials: true |
| 步骤生命周期 | ﻿2026-12-12T17:16:52.8020104Z Post job cleanup. |
| 日志正文 | [command]/usr/bin/git version |
| 日志正文 | git version 2.56.1 |
| 日志正文 | Temporarily overriding HOME='/home/runner/work/_temp/0f6ae483-7c3a-4fbd-8a8d-309c8626f146' before making global git config changes |

### pages build and deployment · `49001331280` · cancelled

- 时间：2026-12-12T17:03:23Z；触发：dynamic；提交：`0edb7d095`
- 日志文件：`2_build.txt`, `build/1_Set up job.txt`, `build/2_Checkout.txt`, `build/6_Post Checkout.txt`, `build/7_Complete job.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| Pages 部署 | Pages: write |
| Pages 部署 | Download action repository 'actions/upload-pages-artifact@v3' (SHA:56afc609e74202658d3ffba0e8f6dda462b719fa) |
| Pages 部署 | Download action repository 'actions/upload-artifact@v4' (SHA:ea165f8d65b6e75b540449e92b4886f43607fa02) |
| 步骤生命周期 | Post job cleanup. |
| 日志正文 | ﻿2026-12-12T17:03:27.0861518Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| Pages 部署 | Pages: write |
| Pages 部署 | Download action repository 'actions/upload-pages-artifact@v3' (SHA:56afc609e74202658d3ffba0e8f6dda462b719fa) |
| Pages 部署 | Download action repository 'actions/upload-artifact@v4' (SHA:ea165f8d65b6e75b540449e92b4886f43607fa02) |
| 日志正文 | ﻿2026-12-12T17:03:27.0861054Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 日志正文 | Version: 20261111.635 |
| 日志正文 | ﻿2026-12-12T17:03:28.0877164Z ##[group]Run actions/checkout@v7.0.1 |
| 日志正文 | submodules: recursive |
| 日志正文 | repository: rdtscx/tariff |
| 日志正文 | ssh-strict: true |
| 日志正文 | ssh-user: git |
| 日志正文 | persist-credentials: true |
| 步骤生命周期 | ﻿2026-12-12T17:03:34.4231585Z Post job cleanup. |
| 日志正文 | [command]/usr/bin/git version |
| 日志正文 | git version 2.56.1 |
| 日志正文 | Temporarily overriding HOME='/home/runner/work/_temp/e721aeed-2604-4407-936b-8e37f596a07a' before making global git config changes |

### pages build and deployment · `49001020425` · cancelled

- 时间：2026-12-12T17:00:29Z；触发：dynamic；提交：`c8b2a0ef5`
- 日志文件：`2_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| Pages 部署 | Pages: write |
| Pages 部署 | Download action repository 'actions/upload-pages-artifact@v3' (SHA:56afc609e74202658d3ffba0e8f6dda462b719fa) |
| Pages 部署 | Download action repository 'actions/upload-artifact@v4' (SHA:ea165f8d65b6e75b540449e92b4886f43607fa02) |
| Pages 部署 | name: github-pages |
| Pages 部署 | ##[start-action display=Archive artifact;id=__actions_upload-pages-artifact.__run] |
| Pages 部署 | [36;1mecho ::group::Archive artifact[0m |
| Pages 部署 | [36;1m  -cvf "$RUNNER_TEMP/artifact.tar" \[0m |
| Pages 部署 | ./.nojekyll |
| 构建步骤 | ./scripts/build_site.py |
| Pages 部署 | ##[end-action id=__actions_upload-pages-artifact.__run;outcome=success;conclusion=success;duration_ms=968] |
| Pages 部署 | ##[start-action display=Archive artifact;id=__actions_upload-pages-artifact.__run_2] |
| Pages 部署 | ##[end-action id=__actions_upload-pages-artifact.__run_2;outcome=skipped;conclusion=skipped;duration_ms=0] |
| Pages 部署 | ##[start-action display=Archive artifact;id=__actions_upload-pages-artifact.__run_3] |
| Pages 部署 | ##[end-action id=__actions_upload-pages-artifact.__run_3;outcome=skipped;conclusion=skipped;duration_ms=0] |
| Pages 部署 | ##[start-action display=Upload artifact;id=__actions_upload-pages-artifact.upload-artifact] |
| Pages 部署 | path: /home/runner/work/_temp/artifact.tar |
| Pages 部署 | Artifact name is valid! |
| Pages 部署 | Beginning upload of artifact content to blob storage |
| Pages 部署 | Job defined at: /dynamic/pages/pages-build-deployment@refs/heads/main |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013524 |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 日志正文 | Requested labels: ubuntu-latest |

### Mobile Heartbeat · `49000200787` · cancelled

- 时间：2026-12-12T16:52:18Z；触发：workflow_dispatch；提交：`1624d4317`
- 日志文件：`0_heartbeat.txt`, `heartbeat/1_Set up job.txt`, `heartbeat/2_循环驱动抓取.txt`, `heartbeat/3_Complete job.txt`, `heartbeat/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 心跳/新鲜度闸门 | Complete job name: heartbeat |
| 心跳/新鲜度闸门 | [36;1m# 触发过一轮后至少隔 20 分钟再试，避免构建连续失败时原地热循环[0m |
| 心跳/新鲜度闸门 | [36;1m# 末尾，于是心跳链彻底断掉（2026-11-06 实测断链，靠 schedule 与看门狗[0m |
| 心跳/新鲜度闸门 | [36;1m# 统一走 curl：runner 上 gh CLI 曾整体失败（错误被吞掉，心跳永远判定[0m |
| 心跳/新鲜度闸门 | [36;1m      -H "User-Agent: mobile-heartbeat" "$url" 2>/tmp/api_err); then[0m |
| 心跳/新鲜度闸门 | [36;1m      -H "User-Agent: mobile-heartbeat" \[0m |
| 心跳/新鲜度闸门 | [36;1m  # 已有别的运行在跑/排队时不要再派一个：心跳与 workflow_run 触发会同秒撞车，[0m |
| 心跳/新鲜度闸门 | [36;1m  # 出现两个同分钟启动的 Mobile Heartbeat，新运行 cancel-in-progress 立刻把[0m |
| 心跳/新鲜度闸门 | [36;1m  n=$(api "https://api.github.com/repos/${GITHUB_REPOSITORY}/actions/workflows/mobile-heartbeat.yml/runs?per_page=10" 2>/dev/null \[0m |
| 心跳/新鲜度闸门 | [36;1m    echo "已有 $n 个心跳在运行/排队，跳过续期"[0m |
| 心跳/新鲜度闸门 | [36;1m  if api_post "https://api.github.com/repos/${GITHUB_REPOSITORY}/actions/workflows/mobile-heartbeat.yml/dispatches"; then[0m |
| 心跳/新鲜度闸门 | [36;1m    echo "已续期新心跳 $(date -u +%FT%TZ)"[0m |
| 心跳/新鲜度闸门 | [36;1m    echo "::warning::心跳续期失败，等待 build-watchdog 兜底"[0m |
| 心跳/新鲜度闸门 | [36;1m  # 取不到运行列表时按「有运行」处理，宁可本轮不触发，下轮再试[0m |
| 心跳/新鲜度闸门 | [36;1m# 抓取已从 ~25 分钟涨到 ~50 分钟，心跳若在整点前 30 分钟内再派发一[0m |
| 心跳/新鲜度闸门 | [36;1m      echo "已触发下一轮抓取 $(date -u +%FT%TZ)"[0m |
| 心跳/新鲜度闸门 | [36;1m      echo "::warning::触发抓取失败，等下一轮循环或兜底任务补上"[0m |
| 心跳/新鲜度闸门 | 已续期新心跳 2026-12-12T17:46:47Z |
| 心跳/新鲜度闸门 | Complete job name: heartbeat |
| 日志正文 | ﻿2026-12-12T16:52:23.1559168Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 日志正文 | Version: 20261111.635 |

### pages build and deployment · `48991542482` · cancelled

- 时间：2026-12-12T15:27:44Z；触发：dynamic；提交：`84796293d`
- 日志文件：`2_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| Pages 部署 | Pages: write |
| Pages 部署 | Download action repository 'actions/upload-pages-artifact@v3' (SHA:56afc609e74202658d3ffba0e8f6dda462b719fa) |
| Pages 部署 | Download action repository 'actions/upload-artifact@v4' (SHA:ea165f8d65b6e75b540449e92b4886f43607fa02) |
| 步骤生命周期 | Post job cleanup. |
| 日志正文 | ﻿2026-12-12T15:27:49.0053943Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| Pages 部署 | Job defined at: /dynamic/pages/pages-build-deployment@refs/heads/main |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013512 |
| 日志正文 | Evaluating build.if |
| 日志正文 | Evaluating: success() |
| 日志正文 | Requested labels: ubuntu-latest |

### pages build and deployment · `48990968790` · cancelled

- 时间：2026-12-12T15:22:05Z；触发：dynamic；提交：`00f4f8e7c`
- 日志文件：`2_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| Pages 部署 | Pages: write |
| Pages 部署 | Download action repository 'actions/upload-pages-artifact@v3' (SHA:56afc609e74202658d3ffba0e8f6dda462b719fa) |
| Pages 部署 | Download action repository 'actions/upload-artifact@v4' (SHA:ea165f8d65b6e75b540449e92b4886f43607fa02) |
| 步骤生命周期 | Post job cleanup. |
| 日志正文 | ﻿2026-12-12T15:22:09.1459832Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013507 |
| Pages 部署 | Job defined at: /dynamic/pages/pages-build-deployment@refs/heads/main |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Waiting for a runner to pick up this job... |
| 日志正文 | Evaluating build.if |

### Mobile Heartbeat · `48989865160` · cancelled

- 时间：2026-12-12T15:11:21Z；触发：workflow_dispatch；提交：`346e155d0`
- 日志文件：`0_heartbeat.txt`, `heartbeat/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 心跳/新鲜度闸门 | Complete job name: heartbeat |
| 心跳/新鲜度闸门 | [36;1m# 触发过一轮后至少隔 20 分钟再试，避免构建连续失败时原地热循环[0m |
| 心跳/新鲜度闸门 | [36;1m# 末尾，于是心跳链彻底断掉（2026-11-06 实测断链，靠 schedule 与看门狗[0m |
| 心跳/新鲜度闸门 | [36;1m# 统一走 curl：runner 上 gh CLI 曾整体失败（错误被吞掉，心跳永远判定[0m |
| 心跳/新鲜度闸门 | [36;1m      -H "User-Agent: mobile-heartbeat" "$url" 2>/tmp/api_err); then[0m |
| 心跳/新鲜度闸门 | [36;1m      -H "User-Agent: mobile-heartbeat" \[0m |
| 心跳/新鲜度闸门 | [36;1m  # 已有别的运行在跑/排队时不要再派一个：心跳与 workflow_run 触发会同秒撞车，[0m |
| 心跳/新鲜度闸门 | [36;1m  # 出现两个同分钟启动的 Mobile Heartbeat，新运行 cancel-in-progress 立刻把[0m |
| 心跳/新鲜度闸门 | [36;1m  n=$(api "https://api.github.com/repos/${GITHUB_REPOSITORY}/actions/workflows/mobile-heartbeat.yml/runs?per_page=10" 2>/dev/null \[0m |
| 心跳/新鲜度闸门 | [36;1m    echo "已有 $n 个心跳在运行/排队，跳过续期"[0m |
| 心跳/新鲜度闸门 | [36;1m  if api_post "https://api.github.com/repos/${GITHUB_REPOSITORY}/actions/workflows/mobile-heartbeat.yml/dispatches"; then[0m |
| 心跳/新鲜度闸门 | [36;1m    echo "已续期新心跳 $(date -u +%FT%TZ)"[0m |
| 心跳/新鲜度闸门 | [36;1m    echo "::warning::心跳续期失败，等待 build-watchdog 兜底"[0m |
| 心跳/新鲜度闸门 | [36;1m  # 取不到运行列表时按「有运行」处理，宁可本轮不触发，下轮再试[0m |
| 心跳/新鲜度闸门 | [36;1m# 抓取已从 ~25 分钟涨到 ~50 分钟，心跳若在整点前 30 分钟内再派发一[0m |
| 心跳/新鲜度闸门 | [36;1m      echo "已触发下一轮抓取 $(date -u +%FT%TZ)"[0m |
| 心跳/新鲜度闸门 | [36;1m      echo "::warning::触发抓取失败，等下一轮循环或兜底任务补上"[0m |
| 心跳/新鲜度闸门 | 已触发下一轮抓取 2026-12-12T16:28:02Z |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013506 |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 心跳/新鲜度闸门 | Evaluating heartbeat.if |
| 心跳/新鲜度闸门 | Job defined at: rdtscx/tariff/.github/workflows/mobile-heartbeat.yml@refs/heads/main |

### pages build and deployment · `48980582515` · cancelled

- 时间：2026-12-12T13:36:01Z；触发：dynamic；提交：`3b5d8d872`
- 日志文件：`2_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| Pages 部署 | Pages: write |
| Pages 部署 | Download action repository 'actions/upload-pages-artifact@v3' (SHA:56afc609e74202658d3ffba0e8f6dda462b719fa) |
| Pages 部署 | Download action repository 'actions/upload-artifact@v4' (SHA:ea165f8d65b6e75b540449e92b4886f43607fa02) |
| 步骤生命周期 | Post job cleanup. |
| 日志正文 | ﻿2026-12-12T13:36:06.1998438Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| Pages 部署 | Job defined at: /dynamic/pages/pages-build-deployment@refs/heads/main |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013427 |
| 日志正文 | Evaluating build.if |
| 日志正文 | Evaluating: success() |
| 日志正文 | Requested labels: ubuntu-latest |

### Fetch Status · `48980582512` · cancelled

- 时间：2026-12-12T13:36:01Z；触发：workflow_dispatch；提交：`3b5d8d872`
- 日志文件：`0_status.txt`, `status/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 提交/状态 | [36;1m    "message": "chore(status): 更新四站抓取状态",[0m |
| 日志正文 | ﻿2026-12-12T13:36:04.8776125Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 日志正文 | Version: 20261111.635 |
| 日志正文 | Commit: b8a594ea514ff44cadb5342986c68b1eac6e22ed |
| 日志正文 | Build Date: 2026-11-11T01:49:01Z |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013426 |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 日志正文 | Evaluating status.if |
| 日志正文 | Evaluating: success() |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: rdtscx/tariff/.github/workflows/fetch-status.yml@refs/heads/main |

## 四、结论与后续

- 区间内真实失败运行 **2** 次；取消运行以 Pages 构建并发覆盖与心跳/workflow_run 互斥为主，非故障。
- 已识别并修复的错误逻辑见第二节；剩余 `HTTP_ERR` / `TIMEOUT` 类由线路容灾与重试兜底，持续观察。
- 报表由 `scripts/log_audit.py` 生成，可由 `.github/workflows/log-report.yml` 定时重跑。
