---
name: suren-seed-filter
description: 素人种草帖子筛选器。给定一批抓取来的帖子 + 一份运营档案（campaign profile），逐条判断「这条帖子适不适合留素人推广评论」，输出 适合/谨慎/跳过 + 契合度分 + 优先级 + 命中信号 + 建议主打角度 + 语言。完全参数化——相关性与卖点匹配全看 profile，换品牌只换 profile。只做判定、不写评论（评论交给 suren-seed-comment）。当用户说「判断这帖能不能评论」「筛选适合评论的帖子」「这批帖子哪些值得留言」「帖子筛选」「scrape 后判断哪些该评论」「过滤一下这些贴」时触发。
---

# 素人种草帖子筛选器（suren-seed-filter）

## 这个 skill 做什么
输入「一批帖子」+「一份运营档案」，对**每条**帖子判定：值不值得让素人号去留推广评论、契合度多高、该用什么角度切入。常作为「抓取 → **筛选** → 生成 → 发布」流水线中的判断步。

**本 skill 只判定，不写评论。** 判定为「适合」的帖子，连同 `suggested_angle` 一起交给 `suren-seed-comment` 生成评论。

为什么要筛：素人号的命脉是「看起来像真人」。在不相关、已下单、或明显反感推广的帖子下硬留广告，既浪费、又会让账号露馅被封。**筛选就是把弹药用在高命中、低风险的帖子上。**

## 完全参数化
不写死品牌。相关性 / 卖点 / 红线全看 campaign profile：
- 字段说明：`references/profile_schema.md`
- 示例（@your_account × @your.clinic）：`references/profile_schema.md`——未指定时用它
开始前先读 profile 的 `category` / `service_menu` / `concern_to_angle` / `constraints`。

---

## 输入（INPUT）
```yaml
posts:                       # 一批帖子（也可只给一条）
  - author: "@handle"        # 可选
    text: "帖子正文"          # 必填
    likes: 0                 # 可选
    replies: 0               # 可选
    age_hours: 6             # 可选，发帖距今多久
    url: "链接"               # 可选，原样回传
profile: "<profile 文本或路径>"   # 不给则用 profile_schema.md
```

---

## 判定逻辑（三步）

### 第 1 步：相关性闸门（硬性，不过就 skip）
帖子只要满足**任一**即视为相关：
- 谈到 profile `category`（如「韩国/首尔医美、皮肤科」）；或
- 在求该品类的推荐 / 经验 / 避雷；或
- 提到 `service_menu` 里的任一项目（麗珠蘭、音波、电波、黄金微针、喬雅露、肉毒…）；或
- 谈到诊所服务覆盖的城市/区域（首尔、江南、新沙、明洞、弘大…）。

都不满足 → `verdict: skip`，`reason: 与品类无关`。**不要硬蹭。**

### 第 2 步：契合度打分（相关帖才打）
从 100 分基准上，按信号加减：

**正向信号（加分，命中越多越值得）**
- 直接求诊所推荐 / 求避雷（+大）
- 提到 `service_menu` 里的具体项目（+，且记进 `mentioned_procedures`）
- 第一次去 / 小白 / 快闪 / 不熟交通（+，profile 卖点正好接得住）
- 怕痛 / 想要睡眠麻醉（+，若诊所有睡麻）
- 诉求正好命中卖点：不要流水线 / 要 1 对 1 / 院长面诊 / 不推销 / 要中文翻译 / 价格透明 / 想要自然审美 / 小资 cp（+大，这是「量身定制」帖）
- 怕被宰 / 怕踩雷（+，可共鸣切入）
- 发帖新鲜（age 小）、有一定互动量（曝光好）

**负向信号（减分或直接 skip）**
- 已经决定 / 已预约 / 已出发做完了 → 多半 skip
- 帖子本身是别家诊所的广告 / 同行自荐 → skip
- 只想做 `service_menu` 里**完全没有**的项目 → skip
- 城市/区域诊所**完全不覆盖**（如只问釜山、而诊所只在首尔）→ skip 或低分
- 帖子很旧（age 很大、楼层已埋）→ 降优先级
- 反医美情绪 / 求医疗急救 / 安全求助 → skip（不蹭、不打扰）

### 第 3 步：定 verdict、angle、优先级
- **verdict**：
  - `comment` —— 相关且契合度尚可（建议阈值 ≥ 50）。
  - `comment_with_care` —— 相关、但 OP 明说「不要业配 / 不要自荐 / 勿私讯 / 不要广告」。**仍可评论**，但必须走软处理（纯个人经历、不提优惠报价、@ 后置），把这点写进 `cautions` 传给生成步。
  - `skip` —— 相关性闸门没过，或负向信号压倒。
- **suggested_angle**：查 profile `concern_to_angle`，把该主打的卖点按顺序列出 → 直接喂给 `suren-seed-comment`。
- **language**：判定 OP 字体（zh-Hant / zh-Hans / yue），让生成步用同款。
- **priority**：契合度 × 曝光（likes/replies）× 新鲜度。高契合 + 高曝光 + 新 = `high`。互动极高也别因「楼太高」直接弃——该号在 53、87、98 楼的帖子下都留过；但若同批有更高契合的，优先它们。

---

## 输出（OUTPUT）
对每条帖子输出一个对象，整批按 priority 从高到低排，外加一行汇总。便于流水线直接消费：

```json
{
  "summary": { "total": 10, "comment": 6, "comment_with_care": 1, "skip": 3 },
  "results": [
    {
      "post_ref": "url 或 author 或批内序号",
      "verdict": "comment | comment_with_care | skip",
      "fit_score": 0,
      "priority": "high | medium | low",
      "language": "zh-Hant | zh-Hans | yue",
      "matched_signals": ["求诊所推荐", "不要流水线", "怕痛"],
      "negative_flags": [],
      "mentioned_procedures": ["麗珠蘭", "黄金微针"],
      "suggested_angle": ["睡麻", "手法稳", "院长1对1"],
      "cautions": [],
      "reason": "一句话理由"
    }
  ]
}
```

---

## 判定示例（取自真实帖型）

**例 1｜典型高契合（comment / high）**
帖：`不要流水线 想找院长1对1、有中文翻译、可预约、适合40+的首尔诊所`
→ verdict `comment`，fit 90，命中「求推荐+不要流水线+1对1+中文翻译」，angle `[院长1对1, 不推销, 中文翻译]`，priority high。

**例 2｜怕痛 + 具体项目（comment / high）**
帖：`超不耐痛 但想打麗珠蘭 有睡眠麻醉的诊所吗`
→ `comment`，fit 88，procedures `[麗珠蘭]`，angle `[睡麻, 手法稳]`。

**例 3｜明说不要业配（comment_with_care）**
帖：`韩国医美推荐 不要流水线 不要业配ㄛ`
→ `comment_with_care`，fit 70，cautions `["OP明说不要业配→纯个人经历、不提优惠报价、@后置"]`，angle `[院长1对1, 自然审美]`。

**例 4｜点名比较几家竞品（comment / medium）**
帖：`kleam / ppang / kate / daybeau 这几家选哪个`
→ `comment`，fit 60，cautions `["软引导，别硬推；可先共鸣再带自家"]`，angle `[院长1对1, 现场拆封]`。

**例 5｜吐槽踩雷（comment / medium，倾向纯共鸣）**
帖：`ppeum �‍是不是在宰外国人 打800发还无感`
→ `comment`，fit 55，cautions `["先共鸣，轻带'下次别去流水线'，可不带@或弱带"]`，angle `[非流水线]`。

**例 6｜已决定（skip）**
帖：`已经约好 daybeau 下周去 谢谢大家`
→ `skip`，reason `已下单，留言无意义`。

**例 7｜无关（skip）**
帖：`求首尔好吃的烤肉店推荐`
→ `skip`，reason `与品类无关`。

**例 8｜城市不覆盖（skip / low）**
帖：`只想在釜山做 有推荐吗`（profile 诊所只在首尔）
→ `skip`，reason `区域不覆盖`。

---

## 守则
- 宁缺毋滥：拿不准相关性时倾向 skip。一条精准评论 > 十条硬蹭。
- `comment_with_care` 不是「跳过」——是「可以评，但要轻」。务必把注意事项写进 `cautions`，下游生成步要照办。
- 永远输出 `suggested_angle` 和 `language`，这是交给 `suren-seed-comment` 的接力棒。
