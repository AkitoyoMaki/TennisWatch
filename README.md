# 🎾 网球场空场监视 · 云端接力（GitHub Actions）

电脑开着 → Chrome 扩展在查，每 15 分钟发一次「心跳」。
电脑关了 → 心跳断了约 25 分钟后，GitHub 自动接手，每 5 分钟左右查一次，有新空场推送到手机（ntfy）。
再打开 Chrome → 心跳恢复，GitHub 自动停下。

## 你的两个话题名（已帮你随机生成）

| 用途 | 名字 | 手机要不要订阅 |
|---|---|---|
| 空场通知 | `tennis-ebda73a83c` | ✅ 要（ntfy App 里订阅） |
| 心跳（电脑↔云端暗号） | `tennis-hb-be64ef48b3b7` | ❌ 不要 |

## 一、手机
1. 装 **ntfy** App（App Store / Google Play）。
2. 点「+」→ 订阅 `tennis-ebda73a83c`。

## 二、GitHub（只做一次，约 10 分钟）
1. 注册/登录 https://github.com
2. 右上角「+」→ **New repository**
   - 名字随意，比如 `tennis-watch`
   - 选 **Public**（公开仓库的 Actions 免费不限时长；私有仓库每 5 分钟跑一次会超出免费额度）
   - 公开的只有代码和你选的公园，话题名放在 Secrets 里，别人看不到。
3. 仓库页面 →「Add file」→「Upload files」→ 把这个文件夹里的
   `check.py`、`config.json`、`parks.json`、`seen.json`、`README.md` 拖进去 →「Commit changes」
4. 「Add file」→「Create new file」→ 文件名框里输入 **`.github/workflows/watch.yml`**（斜杠会自动变成文件夹）→ 把本文件夹里 `watch.yml` 的内容整段粘贴进去 →「Commit changes」
5. 「Settings」→ 左边「Secrets and variables」→「Actions」→「New repository secret」，加两个：
   - Name `NTFY_TOPIC`　Secret `tennis-ebda73a83c`
   - Name `HEARTBEAT_TOPIC`　Secret `tennis-hb-be64ef48b3b7`
6. `config.json` 不用手动改：Chrome 扩展开着时，它的公园 / 日期 / 时间设置会跟着心跳发过来，
   云端每次运行都会自动写进 `config.json` 并提交（扩展设置页会显示「✅ 已同步」）。
   `dates` 是要查的具体日期（YYYYMMDD），过去的日期会自动跳过。

## 三、第一次测试（很重要）
1. 仓库「Actions」→ 左边「tennis-watch」→ 右边「Run workflow」→ 勾上「强制检查」→ Run。
2. 一两分钟后点进那次运行 →「Check courts」看日志：
   - 看到「空场 X 个…」→ ✅ GitHub 能访问预约网站，搞定。
   - 看到「取得失败」「403」或超时 → ❌ 网站拒绝了海外服务器（GitHub 在美国）。这种情况告诉我，换别的方案。

## 四、Chrome 扩展
设置页：
- ③ 手机 (ntfy) 填 `tennis-ebda73a83c`
- ④ 心跳话题 填 `tennis-hb-be64ef48b3b7`
- 点「保存并开始监视」，下面会显示「✅ 心跳正常」。

## 须知
- GitHub 的定时任务**经常延迟**，写的是 5 分钟，实际可能 5～20 分钟一次。云端是「保底」，不是最快的。
- 电脑关机后约 25～35 分钟云端才接手（要确认心跳真断了）。
- 扩展里点「暂停」也会停发心跳 → 云端接手。
- 公开仓库如果 60 天没有任何提交，GitHub 会停掉定时任务（会先发邮件）。有新空场时脚本会自动提交 `seen.json`，一般不会触发；万一停了，在 Actions 页点「Enable workflow」即可。
