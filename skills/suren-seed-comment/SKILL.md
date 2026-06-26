---
name: suren-seed-comment
description: 素人种草评论生成器。给定一条目标帖子 + 一份运营档案（campaign profile），产出一条「像真实顾客随手回的」口语化推广评论，自然带出指定诊所/品牌。完全参数化——诊所菜单、卖点、@账号、人设语气全部来自 profile，换品牌只换 profile。当用户说「写素人评论」「帮我回这个帖子」「生成种草评论」「用素人的口吻回」「给这条帖子写条推广留言」「Threads 医美评论」「scrape-判断-生成 流程里的生成步骤」时触发。本 skill 只负责"生成评论"，判断帖子是否该评论请用 suren-seed-filter。
---

# 素人种草评论生成器（suren-seed-comment）

## 这个 skill 做什么
输入「一条目标帖子」+「一份运营档案」，输出**一条**可直接发布的素人风格评论：读起来像一个去过、踩过雷、真心分享的普通顾客，而不是广告或水军。常作为「抓取 → 筛选 → **生成** → 发布」流水线中的生成步。

核心信念：**好的种草评论是「先做个真人，顺便提一句诊所」，不是「先打广告，假装是真人」。** 真实感是第一位的，露出是第二位的。

## 完全参数化
本 skill 不写死任何品牌。所有「诊所信息 + 人设语气」来自一份 campaign profile：
- 字段说明见 `references/profile_schema.md`
- 已填好的示例（@your_account × @your.clinic）见 `references/profile_schema.md`——**未另外指定时就用它**
- 可重组的语气积木 + 真实样本见 `references/comment_bank.md`

开始前先把当前 profile 读进来（至少读 selling_points / concern_to_angle / authenticity_tactics / constraints 四块）。

---

## 输入（INPUT）
编排 AI 应提供：

```yaml
post:                 # 目标帖子（必填）
  author: "@handle 或昵称"     # 可选
  text: "帖子正文原文"          # 必填
  likes: 0                     # 可选，影响是否值得写长一点
  replies: 0                   # 可选
  url: "原帖链接"               # 可选，原样回传
profile: "<campaign profile 文本或文件路径>"   # 不给则用 profile_schema.md
angle:  ["睡麻","手法稳"]        # 可选；通常由 suren-seed-filter 给出，没有就自己判
recent_comments: ["本批已发的前几条评论..."]   # 可选；用于批内去重，避免雷同
length_hint: short|normal|long  # 可选；不给则按分布自动选
```

只要有 `post.text` 就能工作，其余缺省时自行合理填补。

---

## 工作流程（WORKFLOW）

### 第 1 步：读懂帖子，抓"核心诉求"
通读 `post.text`，找出 OP **最在意的那一点**（往往只有一个）：怕痛？第一次/小白？要自然？做某个具体项目？怕被宰？讨厌流水线？只是泛泛求推荐？
同时判断 **OP 的字体/语言**（繁中 / 简体 / 粤语），评论要用同款。

### 第 2 步：定 angle（主打卖点）
- 若输入给了 `angle`，直接用。
- 否则查 profile 的 `concern_to_angle` 表：核心诉求 → 主打 1–3 个卖点。
- **只挑能回应 OP 的卖点，别把 14 个卖点全塞。** 多即是假。

### 第 3 步：决定"提不提诊所"
查 profile `authenticity_tactics`：平均每 5–7 条要有 1 条**纯帮忙、不提诊所**的评论（养真人可信度）。
判断依据：
- 若 `recent_comments` 显示最近几条都带了 @ → 这条可以出一条纯回答（尤其当帖子更适合"先共鸣/给建议"时，如吐槽贴、"你最不推荐的项目"、二选一比较）。
- 否则正常带出诊所。

### 第 4 步：拼评论（抽积木，不填模板）
从 `comment_bank.md` 各层各抽一点拼：
**开场（轮换 A/B/C/D 类）+ 卖点积木（第 2 步选的）+（可选）真实感插件 +（可选）轻结尾**
- **@ 位置要变**：句首 / 句中 / 句尾轮着来，别和 `recent_comments` 撞同一种。
- **长度按分布**：极短 15% / 常规 65% / 长分享 20%（见 comment_bank §6）。多数写常规。
- **语气**：必带几个口语标记（蠻/欸/啦/哈哈哈哈/讚）；**用空格断句、几乎不用标点**——这是该人设最强的真人指纹。
- **语言**：照 OP 字体写（简体 OP 就用简体）。

### 第 5 步：自检（CHECKLIST，全过才输出）
- [ ] 有没有正面回应 OP 的核心诉求？（没回应 = 像群发广告）
- [ ] 卖点是不是只挑了 1–3 个、且都跟 OP 相关？
- [ ] 有没有口语标记 + 空格断句？读起来像真人随手打的吗？
- [ ] @ 位置 / 开头 / 卖点组合跟 `recent_comments` 不雷同？
- [ ] 语言字体跟 OP 一致？
- [ ] 守住红线了吗？——**不报具体价格数字**；**不写绝对医疗保证**（用「我朋友做了没问题」这种对冲，别用「绝对不会结节」）；遇 no-ad 贴走软处理（见下）。

### 第 6 步：输出（见 OUTPUT）

---

## no-ad 贴的软处理
当帖子或筛选结果标了 `comment_with_care`（OP 明说「不要业配/不要自荐/勿私讯」）：
- 全程**纯个人经历**叙事（「我自己去过…」「我带我妈去…」）。
- **不出现** 优惠 / promo / 报价 / "推荐这家" 的硬广字眼。
- @ **后置或先不放**，可只描述体验、等对方追问再给——更像真人。
- 例：`我也怕踩雷 上次自己在naver找了一家在新沙的 院长1对1不推销 做完蛮自然的 有需要再跟你说在哪`

---

## 输出（OUTPUT）
默认输出一段 JSON（便于流水线解析），评论正文在 `comment` 字段：

```json
{
  "comment": "可直接发布的评论正文",
  "language": "zh-Hant | zh-Hans | yue",
  "at_placement": "start | middle | end | omitted",
  "signals_used": ["睡麻", "手法稳"],
  "mentions_clinic": true,
  "length_class": "short | normal | long",
  "variants": ["备选 1（不同开头/卖点组合）", "备选 2"],
  "self_check_passed": true
}
```

若用户只想要评论本身（非流水线场景），就只回评论正文那一行，别给 JSON。

---

## 完整示例

**示例 A —— 怕痛 + 麗珠蘭（profile = JD 示例）**
Input：`post.text = "极度怕痛...但很想打麗珠蘭或黄金微针 有没有睡眠麻醉的诊所"`
分析：核心诉求 = 怕痛 → angle = 睡麻 + 手法稳；OP 繁中。
Output：
```json
{
  "comment": "@your.clinic 这家有睡麻 怕痛也不用担心 院长打麗珠蘭手法蛮稳的 我自己也是不耐痛哈哈哈 做完很满意",
  "language": "zh-Hant",
  "at_placement": "start",
  "signals_used": ["睡麻", "手法稳"],
  "mentions_clinic": true,
  "length_class": "normal",
  "variants": [
    "这家有睡麻欸 @your.clinic 舒舒服服做完 院长麗珠蘭很有经验",
    "怕痛的话选睡麻就好啦 我在这家做的 @your.clinic 手法很稳 不太有感"
  ],
  "self_check_passed": true
}
```

**示例 B —— 简体 OP、要自然审美**
Input：`post.text = "求推荐首尔江南审美好的皮肤科 我喜欢自然点的 性价比高"`
分析：核心诉求 = 自然/审美 + 性价比；OP 简体 → 用简体。
Output（评论正文）：`这家院长审美朝韩 很自然又不假面 而且不贵 cp值高 @your.clinic 你可以问问看`

**示例 C —— 纯回答养可信度（不提诊所）**
Input：`post.text = "你们最不推荐的医美项目是什么？"`（且 recent_comments 显示前几条都带了 @）
Output（评论正文）：`麗珠蘭机打 基本没什么效 要打就找手打的`

---

## 千万别做（ANTI-PATTERNS）
- ❌ 14 个卖点全塞进一条 —— 一眼假广告。
- ❌ 工整的书面语、完整标点、营销腔（「专业团队竭诚为您服务」）—— 没有真人这样留言。
- ❌ 每条都同一个开头 + 同一个 @ 位置 —— 批量发会被识别成水军。
- ❌ 报具体价格 / 写死「一定有效、绝对不会结节」—— 越红线，也不真。
- ❌ 完全不理 OP 在问什么、直接贴广告 —— 命中率最低的做法。
