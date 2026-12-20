# 日志文件检查报表 · tariff 站点

> 检查区间：**2026-12-12 00:00:00 ~ 2026-12-20 19:05:59**（UTC）  
> 生成时间：2026-12-20 19:07:01 UTC  
> 数据来源：GitHub Actions 运行记录与运行日志（`/repos/bydnkj/tariff/actions/runs`）  
> 覆盖工作流运行 **2000** 次，下载检查日志包 **24** 个

## 一、运行记录总览

| 指标 | 数值 |
| --- | --- |
| 运行总数 | 2000 |
| 成功 | 1321 |
| 失败 | 31 |
| 取消 | 644 |
| 运行中 | 4 |
| 平均单次耗时 | 12.7 分钟 |
| 最长单次耗时 | 165.9 分钟 |

### 按工作流

| 工作流 | 次数 |
| --- | ---: |
| pages build and deployment | 679 |
| Fetch Status | 373 |
| History Day Packs & Version Days | 346 |
| Build Watchdog | 98 |
| Mobile Heartbeat | 78 |
| Ops Heartbeat | 77 |
| Mobile Fetch & Build | 73 |
| GB Fetch & Build | 70 |
| Telecom Fetch & Build | 66 |
| Unicom Fetch & Build | 65 |
| Announce Sync | 42 |
| 自动同步上游核心更新 | 19 |
| Tariff Notify | 13 |
| Log File Audit & Report | 1 |

### 按触发方式 / 按日期

| 触发方式 | 次数 |
| --- | ---: |
| workflow_dispatch | 878 |
| dynamic | 679 |
| workflow_run | 225 |
| schedule | 218 |

| 日期(UTC) | 运行次数 |
| --- | ---: |
| 2026-12-15 | 183 |
| 2026-12-16 | 338 |
| 2026-12-17 | 401 |
| 2026-12-18 | 376 |
| 2026-12-19 | 405 |
| 2026-12-20 | 297 |

说明：`pages build and deployment` 的 cancelled 多为同并发组新构建覆盖旧构建，`Fetch Status` / `Mobile Heartbeat` 的 cancelled 多为 `workflow_run` 并发组互斥，均属预期行为。

## 二、错误逻辑 / Bug 检查

| 编号 | 问题 | 命中日志行(节选) | 修复措施 | 状态 |
| --- | --- | --- | --- | --- |
| TIMEOUT | 请求/线路超时 | `=== tianjin 完成，用时 121.8s ===`；`=== hebei 完成，用时 285.8s ===` | line-router.js 8s 超时换线 + 连续 3 次失败择优备用线路；update-client.js 45s 包超时 | 已上线容灾；持续观察 |
| STEP_FAIL | 工作流步骤以非零退出码结束 | `##[error]Process completed with exit code 1.` | 按报表中「失败运行明细」定位到具体 step 后处理 | 需结合明细判断 |

### 已修复项（本次上线）

1. **四站停更根因**：提交 `403019c4` 引入的「禁止半量提交」把任一省份/分类失败写成整轮 `RuntimeError`，与源站按 IP+UA 限流冲突；现改为容忍少量失败、定点重抓、大面积故障才拒绝。
2. **广电站更新包清单停更**：`[update-pack] gb semantic changes: 0, skip` 使清单停在 `2026-12-11 10:59:12` 而 `latest.json` 已到次日；现每轮刷新清单并生成极小标记包。
3. **自动压缩可用性**：确定性 gzip + 解压回环校验 + 失败降级，新增 `check_update_pack.py` 清单自检。
4. **增量客户端**：流式解压、最新优先、首包先展示、单包超时、部分成功安全推进版本、不支持流式解压时回落普通载入。
5. **线路择优**：`line-router.js` 8s 超时换线、连续 3 次失败 10 分钟内择优备用线路。

## 三、失败 / 异常运行明细与日志主要内容

### Unicom Fetch & Build · `50625399275` · failure

- 时间：2026-12-20T12:30:44Z；触发：workflow_dispatch；提交：`55ec39de0`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000014097 |
| 日志正文 | Evaluating build.if |
| 日志正文 | Evaluating: success() |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/unicom-build.yml@refs/heads/main |

### Unicom Fetch & Build · `50577009035` · failure

- 时间：2026-12-20T03:42:48Z；触发：workflow_dispatch；提交：`86f00b1ab`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013870 |
| 日志正文 | Evaluating build.if |
| 日志正文 | Evaluating: success() |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/unicom-build.yml@refs/heads/main |

### Unicom Fetch & Build · `50562079028` · failure

- 时间：2026-12-20T00:56:16Z；触发：schedule；提交：`ba5029797`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013820 |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/unicom-build.yml@refs/heads/main |
| 日志正文 | Waiting for a runner to pick up this job... |
| 日志正文 | Evaluating build.if |

### Unicom Fetch & Build · `50561466250` · failure

- 时间：2026-12-20T00:49:37Z；触发：workflow_dispatch；提交：`f2f9ad32d`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013776 |
| 日志正文 | Evaluating build.if |
| 日志正文 | Evaluating: success() |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/unicom-build.yml@refs/heads/main |

### Unicom Fetch & Build · `50484311453` · failure

- 时间：2026-12-19T11:56:02Z；触发：workflow_dispatch；提交：`e2553cc98`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013353 |
| 日志正文 | Evaluating build.if |
| 日志正文 | Evaluating: success() |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/unicom-build.yml@refs/heads/main |

### Unicom Fetch & Build · `50476352179` · failure

- 时间：2026-12-19T10:28:49Z；触发：workflow_dispatch；提交：`186b2a690`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013311 |
| 日志正文 | Evaluating build.if |
| 日志正文 | Evaluating: success() |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/unicom-build.yml@refs/heads/main |

### Unicom Fetch & Build · `50468206700` · failure

- 时间：2026-12-19T09:00:23Z；触发：workflow_dispatch；提交：`186b2a690`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013297 |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/unicom-build.yml@refs/heads/main |
| 日志正文 | Waiting for a runner to pick up this job... |
| 日志正文 | Evaluating build.if |

### Unicom Fetch & Build · `50459976933` · failure

- 时间：2026-12-19T07:28:59Z；触发：workflow_dispatch；提交：`a91106bc4`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013245 |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/unicom-build.yml@refs/heads/main |
| 日志正文 | Waiting for a runner to pick up this job... |
| 日志正文 | Evaluating build.if |

### Unicom Fetch & Build · `50431781727` · failure

- 时间：2026-12-19T02:28:12Z；触发：workflow_dispatch；提交：`60b142cd9`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013098 |
| 日志正文 | Evaluating build.if |
| 日志正文 | Evaluating: success() |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/unicom-build.yml@refs/heads/main |

### Unicom Fetch & Build · `50422325033` · failure

- 时间：2026-12-19T01:01:35Z；触发：workflow_dispatch；提交：`c3bbce4c0`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000013047 |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/unicom-build.yml@refs/heads/main |
| 日志正文 | Waiting for a runner to pick up this job... |
| 日志正文 | Evaluating build.if |

### Mobile Fetch & Build · `50351588185` · failure

- 时间：2026-12-18T17:38:27Z；触发：schedule；提交：`b7fcd6434`
- 日志文件：`0_build.txt`, `1_subsites.txt`, `build/system.txt`, `subsites/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 心跳/新鲜度闸门 | [36;1m# 手动选 default（或定时触发）时跟随仓库变量 SCRAPE_MODE / FOCUS_PROVS，[0m |
| 心跳/新鲜度闸门 | [36;1m# 也减少下轮定时前线上数据陈旧的概率。[0m |
| 工作流标注错误 | [36;1mif [ "$EC" -ne 0 ]; then echo "::error::移动抓取连续失败"; exit "$EC"; fi[0m |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 心跳/新鲜度闸门 | [36;1m  [ "$ok" = "1" ] \|\| echo "::warning::$wf 本轮未派发，由看门狗 / 心跳兜底"[0m |
| 日志正文 | ﻿2026-12-18T17:40:36.8382568Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 日志正文 | Version: 20261207.648 |
| 日志正文 | Commit: 28fb6ac5947595b6550f32bd231881ac121b6eb5 |
| 日志正文 | Build Date: 2026-12-07T12:11:09Z |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000012798 |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/mobile-build.yml@refs/heads/main |
| 日志正文 | Waiting for a runner to pick up this job... |
| 日志正文 | Evaluating build.if |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000012797 |

### Mobile Fetch & Build · `50315479351` · failure

- 时间：2026-12-18T14:27:43Z；触发：workflow_dispatch；提交：`26fd21754`
- 日志文件：`0_subsites.txt`, `1_build.txt`, `build/system.txt`, `subsites/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 心跳/新鲜度闸门 | [36;1m  [ "$ok" = "1" ] \|\| echo "::warning::$wf 本轮未派发，由看门狗 / 心跳兜底"[0m |
| 日志正文 | ﻿2026-12-18T14:27:53.0982656Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 日志正文 | Version: 20261207.648 |
| 日志正文 | Commit: 28fb6ac5947595b6550f32bd231881ac121b6eb5 |
| 日志正文 | Build Date: 2026-12-07T12:11:09Z |
| 心跳/新鲜度闸门 | [36;1m# 手动选 default（或定时触发）时跟随仓库变量 SCRAPE_MODE / FOCUS_PROVS，[0m |
| 心跳/新鲜度闸门 | [36;1m# 也减少下轮定时前线上数据陈旧的概率。[0m |
| 工作流标注错误 | [36;1mif [ "$EC" -ne 0 ]; then echo "::error::移动抓取连续失败"; exit "$EC"; fi[0m |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000012711 |
| 日志正文 | Evaluating build.if |
| 日志正文 | Evaluating: success() |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/mobile-build.yml@refs/heads/main |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000012712 |

### Mobile Fetch & Build · `50302263235` · failure

- 时间：2026-12-18T13:11:18Z；触发：workflow_dispatch；提交：`9dffdf773`
- 日志文件：`0_build.txt`, `1_subsites.txt`, `build/system.txt`, `subsites/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 心跳/新鲜度闸门 | [36;1m# 手动选 default（或定时触发）时跟随仓库变量 SCRAPE_MODE / FOCUS_PROVS，[0m |
| 心跳/新鲜度闸门 | [36;1m# 也减少下轮定时前线上数据陈旧的概率。[0m |
| 工作流标注错误 | [36;1mif [ "$EC" -ne 0 ]; then echo "::error::移动抓取连续失败"; exit "$EC"; fi[0m |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 心跳/新鲜度闸门 | [36;1m  [ "$ok" = "1" ] \|\| echo "::warning::$wf 本轮未派发，由看门狗 / 心跳兜底"[0m |
| 日志正文 | ﻿2026-12-18T13:11:27.3261910Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 日志正文 | Version: 20261207.648 |
| 日志正文 | Commit: 28fb6ac5947595b6550f32bd231881ac121b6eb5 |
| 日志正文 | Build Date: 2026-12-07T12:11:09Z |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000012684 |
| 日志正文 | Evaluating build.if |
| 日志正文 | Evaluating: success() |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/mobile-build.yml@refs/heads/main |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000012683 |

### Unicom Fetch & Build · `50290822755` · failure

- 时间：2026-12-18T12:00:24Z；触发：workflow_dispatch；提交：`eef3d5411`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000012648 |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 日志正文 | Evaluating build.if |
| 日志正文 | Evaluating: success() |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/unicom-build.yml@refs/heads/main |

### Mobile Fetch & Build · `50290742408` · failure

- 时间：2026-12-18T11:59:57Z；触发：schedule；提交：`eef3d5411`
- 日志文件：`0_subsites.txt`, `1_build.txt`, `build/system.txt`, `subsites/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 心跳/新鲜度闸门 | [36;1m  [ "$ok" = "1" ] \|\| echo "::warning::$wf 本轮未派发，由看门狗 / 心跳兜底"[0m |
| 日志正文 | ﻿2026-12-18T12:00:21.8547353Z Current runner version: '2.338.2' |
| 日志正文 | Hosted Compute Agent |
| 日志正文 | Version: 20261207.648 |
| 日志正文 | Commit: 28fb6ac5947595b6550f32bd231881ac121b6eb5 |
| 日志正文 | Build Date: 2026-12-07T12:11:09Z |
| 心跳/新鲜度闸门 | [36;1m# 手动选 default（或定时触发）时跟随仓库变量 SCRAPE_MODE / FOCUS_PROVS，[0m |
| 心跳/新鲜度闸门 | [36;1m# 也减少下轮定时前线上数据陈旧的概率。[0m |
| 工作流标注错误 | [36;1mif [ "$EC" -ne 0 ]; then echo "::error::移动抓取连续失败"; exit "$EC"; fi[0m |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000012646 |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 日志正文 | Evaluating build.if |
| 日志正文 | Evaluating: success() |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/mobile-build.yml@refs/heads/main |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000012647 |

### Unicom Fetch & Build · `50223154717` · failure

- 时间：2026-12-18T04:14:26Z；触发：workflow_dispatch；提交：`d7064fe5a`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000012432 |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/unicom-build.yml@refs/heads/main |
| 日志正文 | Waiting for a runner to pick up this job... |
| 日志正文 | Evaluating build.if |

### Unicom Fetch & Build · `50211708558` · failure

- 时间：2026-12-18T02:44:15Z；触发：workflow_dispatch；提交：`6d0bdfb65`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000012393 |
| 日志正文 | Evaluating build.if |
| 日志正文 | Evaluating: success() |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/unicom-build.yml@refs/heads/main |

### Unicom Fetch & Build · `50199336584` · failure

- 时间：2026-12-18T01:13:48Z；触发：workflow_dispatch；提交：`470daa929`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000012351 |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/unicom-build.yml@refs/heads/main |
| 日志正文 | Waiting for a runner to pick up this job... |
| 日志正文 | Evaluating build.if |

### Unicom Fetch & Build · `50042493684` · failure

- 时间：2026-12-17T11:29:33Z；触发：workflow_dispatch；提交：`86aa2cc3d`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000011939 |
| 日志正文 | Evaluating build.if |
| 日志正文 | Evaluating: success() |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/unicom-build.yml@refs/heads/main |

### Unicom Fetch & Build · `50026833658` · failure

- 时间：2026-12-17T10:01:54Z；触发：workflow_dispatch；提交：`31bda415e`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000011908 |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/unicom-build.yml@refs/heads/main |
| 日志正文 | Waiting for a runner to pick up this job... |
| 日志正文 | Evaluating build.if |

### Unicom Fetch & Build · `50010945824` · failure

- 时间：2026-12-17T08:31:39Z；触发：workflow_dispatch；提交：`a4d7fccba`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000011880 |
| 日志正文 | Evaluating build.if |
| 日志正文 | Evaluating: success() |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/unicom-build.yml@refs/heads/main |

### Unicom Fetch & Build · `49986954997` · failure

- 时间：2026-12-17T05:50:45Z；触发：schedule；提交：`6b87726cb`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000011824 |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/unicom-build.yml@refs/heads/main |
| 日志正文 | Waiting for a runner to pick up this job... |
| 日志正文 | Evaluating build.if |

### Unicom Fetch & Build · `49985443979` · failure

- 时间：2026-12-17T05:39:38Z；触发：workflow_dispatch；提交：`0df9191a5`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000011796 |
| 日志正文 | Evaluating build.if |
| 日志正文 | Evaluating: success() |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/unicom-build.yml@refs/heads/main |

### Unicom Fetch & Build · `49973709226` · failure

- 时间：2026-12-17T04:11:43Z；触发：workflow_dispatch；提交：`a8212167f`
- 日志文件：`0_build.txt`, `build/system.txt`

| 类别 | 日志主要内容 |
| --- | --- |
| 抓取结果 | [36;1mpython3 -c "import json;d=json.load(open('../lt/data/latest.json',encoding='utf-8'));print('[联通] updated =',d.get('updated'),'\| 板块 =',len(d.get('sections',[])))"[0m |
| 步骤退出码 | ##[error]Process completed with exit code 1. |
| 心跳/新鲜度闸门 | [36;1mecho "已触发 Fetch Status"[0m |
| 心跳/新鲜度闸门 | [36;1m  echo "已触发 History Day Packs & Version Days"[0m |
| 心跳/新鲜度闸门 | 已触发 Fetch Status |
| 心跳/新鲜度闸门 | 已触发 History Day Packs & Version Days |
| 步骤生命周期 | Post job cleanup. |
| 步骤生命周期 | Job is about to start running on the hosted runner: GitHub Actions 1000011745 |
| 步骤生命周期 | Job is waiting for a hosted runner to come online. |
| 日志正文 | Requested labels: ubuntu-latest |
| 日志正文 | Job defined at: bydnkj/tariff/.github/workflows/unicom-build.yml@refs/heads/main |
| 日志正文 | Waiting for a runner to pick up this job... |
| 日志正文 | Evaluating build.if |

## 四、结论与后续

- 区间内真实失败运行 **31** 次；取消运行以 Pages 构建并发覆盖与心跳/workflow_run 互斥为主，非故障。
- 已识别并修复的错误逻辑见第二节；剩余 `HTTP_ERR` / `TIMEOUT` 类由线路容灾与重试兜底，持续观察。
- 报表由 `scripts/log_audit.py` 生成，可由 `.github/workflows/log-report.yml` 定时重跑。
## 五、本次定时任务自动修复执行记录

- `mobile` 清单自检通过，无需修复
- `unicom` 清单自检通过，无需修复
- `telecom` 清单自检通过，无需修复
- `gb` 清单自检通过，无需修复

自动修复触发站点数：0 个（0 表示全部健康）

