---
name: tiktok-account-doctor
description: 诊断 TikTok 账号为什么没流量：用零 Cookie 抓取主页和近期视频的服务端数据，查存储机房、发布地、画质分、AI 标记、推荐池分类（diversificationId）和风险标签；再查发帖网络是机房 IP 还是家宽。用户给出 TikTok 账号链接或 @用户名、问"号是不是废了 / 限流 / 是账号还是网络问题"、或要查某个 IP 能不能做 TikTok 时使用。
---

# tiktok-account-doctor

两段式问诊：第 1 阶段只摆数据并追问网页看不到的事；第 2 阶段拿到回答再下结论和处方。脚本在本 Skill 的 `scripts/` 目录，字段含义与判定表在 [references/field-reference.md](references/field-reference.md)，写报告前读它。

## 第 1 阶段：取证

### 1. 零 Cookie 抓取账号与视频

用你当前可用的浏览器工具打开 `https://www.tiktok.com/@<handle>`，在页面里执行下面的脚本。它用 `credentials: "omit"` 重新请求主页和视频页，拿到的是目标账号本身的数据，不受浏览器里已登录账号影响。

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

把返回的 JSON 字符串存成文件（例如 `<工作目录>/tiktok_<handle>_raw.json`），然后解析：

```bash
python3 scripts/parse_tiktok.py -i <raw.json> -o <parsed.json>
```

完成标准：`parsed.json` 里 `profile.statusCode` 为 0，`videos` 条数等于抽样条数（公开作品 ≤ 15 条时全抓，否则最新 12 条 + 页面上播放最高的 3 条，去重后最多 15 条）。

遇到下面情况立即停止抓取，如实告诉用户原因，不尝试绕过：

- 页面出现验证码、"verify you are human" 或滑块；
- 请求被拒绝或连接被关闭（常见原因是用户本机代理把 TikTok 域名设成了 REJECT，这是用户为保护发帖 IP 主动做的隔离，保持原样）；
- `profile.observerSessionWarning` 不为空：说明请求仍带了登录态，机房结论作废，换无 Cookie 方式重抓。

主页里视频链接是滚动加载的。页面只显示了部分作品且总数 > 15 时，先滚动到能拿到最新 12 条再执行脚本。

### 2. 网络体检

```bash
python3 scripts/audit_ip.py --ip <用户给的IP> -o <ip.json>   # 用户给了 IP
python3 scripts/audit_ip.py -o <ip.json>                      # 没给 IP，测本机出口
```

脚本需要联网。再用浏览器打开 `https://scamalytics.com/ip/<IP>` 和 `https://ping0.cc/ip/<IP>`，把页面文字各存成 txt，带上 `--scamalytics-file` 和 `--ping0-file` 重跑一次，得到最终 `connectionAssessment`。ping0 的"IP 类型"是区分"机房双 ISP"与真家宽的主要依据。

没给 IP 时，报告里写明：**这是当前电脑的网络，不一定是发帖手机的网络。**

### 3. 交付第 1 阶段报告

按 field-reference 的判定表，输出三张表：

1. **账号与机房**：UID、ID 内时间戳与注册时间差、头像/视频存储集群、推断目标国、集群是否对齐、公开作品数（为 0 时标出"疑似吞帖或未发布"）。
2. **视频明细**：每条的发布时间、播放/赞/藏/转、分辨率、VQScore、AI 声明与 AI 标记、adAuthorization、diversificationId 与标签、命中的风险或拼错标签。表后按推荐池汇总平均播放和赞播比，指出表现最好和最差的池。
3. **网络出口**：IP、运营商、连接类别、反向解析、ARIN 注册时间、Scamalytics 分数、ping0 类型/风控值/共享人数、本机时区语言是否与 IP 一致。

把数据、由数据做的推断、尚不知道的事分开写。

报告结尾只问 2～3 个问题：

1. 用发帖手机打开 `https://api.ipapi.is`，IP 是多少？（用来判断手机和电脑是否共用同一 IP）
2. 这台手机上登录过几个 TikTok 账号？
3. 仅当公开作品为 0 时：你自己登录后能看到已发的视频吗？目标运营国家是哪里？

第 1 阶段到此结束，等用户回答。

## 第 2 阶段：定性与处方

收到回答后：

- 手机 IP 与已测 IP 不同 → 对手机 IP 重跑第 2 步。
- 手机 IP 与电脑相同，且电脑时区/语言或已登录账号属于别的地区 → 判定存在"跨设备同 IP 关联"风险。
- 一机多号 → 标出多号关联风险。

先给一句结论（主要是账号/网络问题，还是内容问题，或两者叠加），再按三层给整改清单，每条写明依据的数据：

1. **网络与设备**：IP 类别是否适合、是否需要专机专线、时区/语言/SIM/定位是否与 IP 一致。
2. **账号与赛道**：一机一号；用推荐池汇总表指出应集中的 diversificationId，去掉把视频引到错配池的标签。
3. **视频规格与开关**：1080p 竖屏导出、开启高清上传、AI 内容主动声明、不做投流时关闭广告授权、去掉风险标签。

处方保持工具中立。用户提到具体客户端（如某个代理软件或手机型号）时，再给该工具的操作步骤。

结论只说明已发生的数据，不承诺照做就会有流量。field-reference 里标为"经验判断"的字段，在报告里也写成推测。
