# 字段与判定参考

标注说明：**可靠** = 字段含义直接可观察或经对照实验验证；**经验判断** = TikTok 未公开文档，来自观察与业内经验，报告里写成推测。

## 存储集群（可靠）

看 `videoSpec.videoStorage` 与 `account.avatarStorage`，以及视频页 `tiktok-environment.regionInfo.vregion`。

| 集群标记 | 含义 | 对应目标区 |
| --- | --- | --- |
| `tos-useast5-*-tx`、`tos-useast8-*-tx`、域名含 `.us.tiktok.com` / `tiktokcdn-us.com`；`vregion: US-TTP2` | 美国数据隔离集群 | US |
| `euttp`、`useast2a`、`no1a`；`vregion` 含 `EU` | 欧洲数据隔离集群 | GB / EU |
| `tos-alisg-*-sg`；`vregion: Singapore-Central` | 新加坡集群 | 亚太 |
| `tos-maliva-*` | 弗吉尼亚国际通用集群 | 其他地区 |

已验证的陷阱：浏览器带着别的地区账号的登录态访问时，播放和头像地址会被改写到该观察者所在集群（实测美区号在港新号登录态下显示为 `tos-alisg`）。所以机房结论只认零 Cookie 抓取的结果。

目标国从视频 `locationCreated` 的多数值推断；0 作品账号要问用户。

## 账号字段

| 字段 | 读法 | 可信度 |
| --- | --- | --- |
| `snowflakeIdTimestamp` vs `createTime` | UID 高 32 位是 ID 生成时间。与注册时间相差 ≥ 7 天，说明 ID 早于注册生成（老设备/预生成环境），只作背景信息 | 时间解算可靠；成因属经验判断 |
| `videoCount = 0` 但用户说发过 | 视频未进入公开库：可能仍在审核、被设为私密、或被静默隐藏 | 现象可靠；原因需用户确认 |
| `statusCode ≠ 0` | 账号异常（封禁/不存在） | 可靠 |

## 视频字段

| 字段 | 读法 | 可信度 |
| --- | --- | --- |
| `locationCreated` | 发布时被判定的国家 | 可靠 |
| 分辨率短边 < 1080 | 未以 1080p 存储；常见原因是导出规格低、未开"高清上传"、低数据模式 | 存储规格可靠；原因属经验判断 |
| `VQScore` | 平台画质分。< 65 偏低，≥ 75 较好；刚发布几小时内为 0 表示还在计算 | 阈值属经验判断 |
| `IsAigc=false` 且 `ShowAIGC=false`，但 `aigcLabelType`/`moderationAigcLabelType` 为 1 或 2 | Web 端主动开启 AI 声明后通常表现为 `ShowAIGC=true`；两者皆为 `false` 却有 `aigcLabelType` 标记时，表示可能未主动声明 AI。具体取值含义未公开，可能只是"已检测"标记 | 经验判断 |
| `adAuthorization=true` | 开启了广告授权（允许投流/Spark Ads）。对自然流量的影响未经证实，不投流时建议关闭以减少变量 | 经验判断 |
| `diversificationId` / `diversificationLabels` | 平台给视频的内容分类，三级标签从细到粗。同一账号分类越分散，越难积累稳定受众 | 字段可靠；影响属经验判断 |
| `borderlineHashtagsHit` | 命中易被判为暗示性内容的标签（如 feet、solesfantasy） | 经验判断 |
| `typoHashtagsHit` | 常见拼写错误（如 `flp` → `fyp`） | 可靠 |
| `music.isOriginalSound` | 原声会生成新音频 ID；使用已有热门音频可多一条按音频推荐的路径 | 经验判断 |

## 推荐池汇总

`aggregateDiagnosis.diversificationPoolsRanked` 按赞播比、平均播放排序。用它回答"哪个分类的观众买账"。样本少于 3 条的池只作参考，写明样本量。

## 网络判定

| `connectionClass` | 含义 |
| --- | --- |
| `GENUINE_RESIDENTIAL_ISP` | 家庭宽带，最适合 |
| `PROBABLE_ISP_VERIFY_PING0` | 标签是 ISP，但需 ping0 确认不是骨干网机房 |
| `IDC_SERVER_OR_FAKE_DUAL_ISP` | 机房 IP。商家常以"双 ISP 家宽"宣传，因为 ASN 和公司字段都标 ISP（如 NTT、Cogent 等骨干网），但 ping0 显示 IDC 机房 |
| `IDC_DATACENTER_HOSTING` | 普通云主机/数据中心 |

辅助信号：无反向解析主机名（机房常见）、Scamalytics `Server: Yes`、ping0 共享人数（越少越好）、风控值。机房 IP 不等于不能用：如果账号视频能稳定拿到几十到几百播放，说明能进初始推荐，主要矛盾可能在内容。

本机指纹：`localTimezoneMismatchWithIp=true` 表示电脑时区与 IP 所在地不一致。只有这台电脑访问 TikTok 时才构成风险。
