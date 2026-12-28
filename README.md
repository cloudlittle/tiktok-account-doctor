# tiktok-account-doctor

一个面向 AI Agent 的 **TikTok 账号与网络底层诊断 Skill**。

通过 **零 Cookie 纯净抓取** 获取 TikTok 账号主页与近期视频的服务端 SSR 数据，再结合 **多源 IP 纯净度穿透检查**，帮你快速排查"发视频没流量 / 疑似限流 / 到底是不是网络或账号问题"。

## 核心能力

采用**两段式问诊流程**：

1. **第 1 阶段（只摆数据 + 追问盲区）**
   - **账号与机房对齐**：解析 UID 的 Snowflake 时间戳与注册时间差、头像与视频物理存储集群（`tos-useast5/8-*-tx` / `US-TTP2`、`euttp`、`tos-alisg-*-sg`、`tos-maliva-*`）、`locationCreated` 推断目标国及跨区错位状态；强制以 `credentials: "omit"` 零 Cookie 请求并检测 `observerSessionWarning`，彻底避免浏览器已登录其他地区账号导致的"假机房"误判。
   - **视频明细与推荐池汇总**：提取播放 / 点赞 / 收藏 / 转发、分辨率与码率、`VQScore` 画质分、AI 主动声明（`IsAigc` / `ShowAIGC`）与平台侧 AI 标记（`aigcLabelType` / `moderationAigcLabelType`）、广告授权（`adAuthorization`）、内容推荐池分类（`diversificationId` / `diversificationLabels`）、常见拼错标签与高危擦边标签。默认 `≤ 15` 条全量解析，`> 15` 条抽样「最新 12 条 + 首屏最高播 3 条」。
   - **网络出口多源审计**：联查 `ipinfo.io`、`api.ipapi.is`、`rdap.arin.net`，并支持解析 `scamalytics.com` 与 `ping0.cc` 文本，识别真家庭宽带 ISP vs 商业服务器 / 伪双 ISP 机房段，同时检测当前运行电脑的时区语言指纹。
   - **精准追问**：报告末尾只追问网页看不见的 2～3 个手机端物理事实（发帖手机真实 IP、是否一机多号、0 作品账号后台是否可见）。
2. **第 2 阶段（综合定性 + 三层处方）**
   - 结合发帖手机实际情况判断是否跨设备同 IP 关联污染或一机多号，按「网络与设备 → 账号与赛道（聚焦高转化 `diversificationId`）→ 视频规格与开关」输出工具中立的整改清单。

## 目录结构

```text
tiktok-account-doctor/
├── SKILL.md                     # 主流程说明与零 Cookie 浏览器采集脚本
├── references/
│   └── field-reference.md       # 字段含义、机房集群与判定可信度参考表
└── scripts/
    ├── parse_tiktok.py          # TikTok 主页/视频 SSR 数据确定性解析器（仅用 Python 标准库）
    └── audit_ip.py              # 多源 IP 与网络纯净度审计脚本（仅用 Python 标准库）
```

## 安装

### 方式一：使用 `skills` CLI 一键安装

```bash
npx skills add cloudlittle/tiktok-account-doctor
```

### 方式二：手动克隆并软链接到各 Agent

```bash
git clone https://github.com/cloudlittle/tiktok-account-doctor.git ~/.agents/skills/tiktok-account-doctor
```

支持直接读取 `~/.agents/skills/` 的 Agent（如 Codex、Cursor、Gemini CLI 等）无需额外操作；使用专属目录的 Agent 可按需建立符号链接：

```bash
ln -s ~/.agents/skills/tiktok-account-doctor ~/.claude/skills/tiktok-account-doctor
ln -s ~/.agents/skills/tiktok-account-doctor ~/.gemini/config/skills/tiktok-account-doctor
```

## 环境要求

- Python 3.8+（脚本仅依赖标准库，无需 `pip install` 第三方包）
- 任一支持执行页面 JS 的 Agent 浏览器工具（不绑定特定浏览器）

## 隐私与免责声明

- 本工具仅分析公开页面服务端数据与网络公开注册信息，不收集 Cookie、登录凭证或个人身份信息，也不尝试绕过验证码或访问控制。
- 部分未公开字段（如 `VQScore` 阈值、`aigcLabelType` 含义、`adAuthorization` 对自然流的影响等）已在 `references/field-reference.md` 中明确标注为"经验判断"，诊断结论仅供参考，不构成对平台算法规则的保证或流量承诺。
