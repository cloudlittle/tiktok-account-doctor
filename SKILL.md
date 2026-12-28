---
name: tiktok-account-doctor
description: 诊断 TikTok 账号为什么没流量：用零 Cookie 抓取主页和近期视频的服务端数据，查存储机房、发布地、画质分、AI 标记、推荐池分类（diversificationId）和风险标签；再查发帖网络是机房 IP 还是家宽。用户给出 TikTok 账号链接或 @用户名、问"号是不是废了 / 限流 / 是账号还是网络问题"、或要查某个 IP 能不能做 TikTok 时使用。
---

# tiktok-account-doctor

本 Skill 分两阶段执行：第 1 阶段采集并列出客观数据，向用户确认网页无法读取的设备信息；第 2 阶段结合用户回复，给出原因判断和调整清单。

脚本位于本 Skill 的 `scripts/` 目录，字段含义与判定规则位于 [references/field-reference.md](references/field-reference.md)，生成报告前先读取该参考文件。

## 第 1 阶段：数据采集与现状汇总

### 1. 零 Cookie 抓取账号与视频

使用当前可用的浏览器工具打开 `https://www.tiktok.com/@<handle>`，在页面内执行下面的脚本。该脚本以 `credentials: "omit"` 重新请求主页与视频页，返回目标账号自身的数据，不受浏览器中已登录账号的影响。

```js
async () => {
  const handle = location.pathname.split("/")[1].replace("@", "");
  const get = async (u) => (await fetch(u, { credentials: "omit" })).text();
  const profileHtml = await get(`https://www.tiktok.com/@${handle}`);
  const links = [...new Set([...document.querySelectorAll(`a[href*="/@${handle}/video/"]`)].map(a => a.href.split("?")[0]))];
  const views = (h) => { const el = [...document.querySelectorAll(`a[href^="${h}"]`)].map(a => a.closest('[data-e2e="user-post-item"]')).find(Boolean); const t = el?.querySelector('[data-e2e="video-views"]')?.textContent || "0"; const n = parseFloat(t); return /K/i.test(t) ? n * 1e3 : /M/i.test(t) ? n * 1e6 : n; };
  let picked = links;
  if (links.length > 15) {
    const top = [...links].sort((a, b) => views(b) - views(a)).slice(0, 3);
    picked = [...new Set([...links.slice(0, 12), ...top])].slice(0, 15);
  }
  const videos = [];
  for (let i = 0; i < picked.length; i += 4) {
    const batch = await Promise.all(picked.slice(i, i + 4).map(async (url) => ({ url, html: await get(url) })));
    videos.push(...batch);
  }
  return JSON.stringify({ handle, profileHtml, totalLinksOnPage: links.length, videos });
}
```

将返回的 JSON 字符串保存为本地文件（例如 `<工作目录>/tiktok_<handle>_raw.json`），再运行解析脚本：

```bash
python3 scripts/parse_tiktok.py -i <raw.json> -o <parsed.json>
```

完成标准：`parsed.json` 中的 `profile.statusCode` 为 `0`，`videos` 条数与抽样规则一致（公开作品 ≤ 15 条时全量抓取；超过 15 条时抓取最新 12 条和页面可见播放量最高的 3 条，去重后最多 15 条）。

主页视频列表为滚动加载。页面仅加载部分作品且账号总作品数大于 15 时，先向下滚动至至少加载出最新 12 条视频，再执行抓取脚本。

遇到以下任一情况立即停止抓取，向用户说明具体原因，不尝试绕过：

- 页面出现验证码、`verify you are human` 提示或滑块验证；
- 请求被拒绝或连接被关闭（常见原因是用户本机代理将 TikTok 域名设为 `REJECT` 以保护发帖 IP，保持该设置不变）；
- `profile.observerSessionWarning` 不为空（说明请求仍带有登录态，机房判断无效，需改用无 Cookie 方式重新抓取）。

### 2. 网络出口检查

运行 IP 检查脚本（需要联网）：

```bash
python3 scripts/audit_ip.py --ip <用户给的IP> -o <ip.json>   # 用户已提供目标 IP
python3 scripts/audit_ip.py -o <ip.json>                      # 未提供 IP，检测本机出口
```

再用浏览器打开 `https://scamalytics.com/ip/<IP>` 与 `https://ping0.cc/ip/<IP>`，将页面正文分别保存为 txt 文件，附加 `--scamalytics-file` 和 `--ping0-file` 参数重跑 `audit_ip.py`，生成最终的 `connectionAssessment`。其中 `ping0.cc` 的「IP 类型」字段用于区分商业机房双 ISP 与真实家庭宽带。

用户未提供具体 IP 时，在报告中明确标注：**以下结果为当前运行电脑的出口网络，不一定等同于发帖手机使用的网络。**

### 3. 输出第 1 阶段报告

按照 `references/field-reference.md` 的判定规则，输出三张数据表：

1. **账号与机房**：UID、ID 时间戳与注册时间差、头像与视频存储集群、推断的目标运营国、集群与目标国是否对齐、公开作品数（为 0 时标注「疑似未进入公开库或尚未发布」）。
2. **视频明细与推荐池汇总**：逐条列出发布时间、播放、点赞、收藏、转发、分辨率、`VQScore`、AI 声明与平台 AI 标记、`adAuthorization`、`diversificationId` 与分类标签、命中的风险标签或拼写错误标签；表后按 `diversificationId` 汇总各分类的平均播放量与赞播比，指出表现最高和最低的分类。
3. **网络出口**：IP、运营商、连接类别、反向解析主机名、ARIN 注册时间、Scamalytics 风险分、`ping0.cc` IP 类型、风控值、共享人数，以及本机时区和语言是否与 IP 地区一致。

报告中将「已采集数据」「基于数据的推断」「尚无法确认的事实」分开陈述。

报告末尾仅向用户确认以下 2～3 项网页无法读取的信息：

1. 用发帖手机打开 `https://api.ipapi.is`，返回的 IP 是多少？（用于确认手机与电脑是否共用同一 IP）
2. 这台发帖手机登录过几个 TikTok 账号？
3. 仅当公开作品数为 0 时追问：你自己登录后能否看到已发布的视频？计划运营的目标国家是哪里？

第 1 阶段到此结束，等待用户回复。

## 第 2 阶段：原因判断与调整清单

收到用户回复后，先按以下条件补齐核查：

- 发帖手机 IP 与第 1 阶段已测 IP 不同：对手机 IP 重新执行第 1 阶段的「2. 网络出口检查」。
- 发帖手机 IP 与电脑相同，且电脑时区、系统语言或已登录账号属于其他地区：标注存在「跨设备同 IP 关联」风险。
- 同一台发帖手机登录超过 1 个 TikTok 账号：标注存在「一机多号关联」风险。

接着按顺序交付两部分内容：

### 1. 一句话原因判断

用一句话说明当前低播放的主要归因：属于账号与网络环境问题、内容与发布设置问题，还是两者共同影响。判断仅基于已采集数据和用户确认的事实。

### 2. 三类调整清单

按以下三类列出具体动作，每条动作写明所依据的检测数据：

1. **网络与设备**：根据 IP 检测结果说明当前网络是否需要更换；说明是否需要将发帖设备与日常办公设备的网络访问隔离；核对发帖设备的时区、系统语言、SIM 卡状态与定位设置是否与目标 IP 地区一致。
2. **账号与内容分类**：说明一台发帖设备只保留一个主账号；依据推荐池汇总表指出播放和点赞比例最高的 `diversificationId` 分类，列出将视频引向低效分类的标签并建议移除。
3. **视频规格与发布开关**：依据视频明细表列出需要调整的项目，包括统一导出 `1080p` 竖屏并开启高清上传、为 AI 生成视频开启主动声明、不投放付费广告时关闭 `adAuthorization`（广告授权），以及移除命中的风险标签和拼写错误标签。

### 表达与边界要求

- 调整清单默认不绑定具体软件或设备；用户说明自己使用的代理客户端或手机型号后，再补充对应工具的操作步骤。
- 结论只解释已发生的数据，不承诺按清单调整后必然获得流量。
- `references/field-reference.md` 中标注为「经验判断」的字段，在报告中统一写明为推测，不表述为平台官方规则。
