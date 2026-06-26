# Campaign Profile Schema（运营档案字段说明）

> 两个 skill 完全参数化：所有「诊所信息 + 人设语气」都从一份 campaign profile 读取，skill 本身不写死任何品牌。
> 换诊所 / 换账号时，只改 profile，不改 skill。
> 已填好的示例见同目录 `profile_schema.md`。

## 如何把 profile 喂给 skill
编排用的 AI 在调用任一 skill 时，应一并提供当前 campaign profile（直接贴文本，或指向一个 profile 文件）。若未提供，默认使用 `profile_schema.md`（）。

## 字段

| 区块 | 字段 | 必填 | 说明 |
|---|---|---|---|
| A platform | 平台名 | 是 | 如 Threads / 小红书 / IG。影响评论形态。 |
| B persona | account | 是 | 素人账号 handle。 |
| | 身份设定 | 是 | 这个「素人」是谁（真实顾客 / 带家人去过 等），决定可信叙事。 |
| | 默认语言 | 是 | 默认产出语言。 |
| | 语言自适应 | 是 | 遇不同语言 OP 如何切换（简体 / 粤语 / 繁体）。 |
| | 语气标记 | 是 | 必带的口语词、口头禅。**人设的灵魂。** |
| | 标点习惯 | 是 | 例如「空格断句、少标点」。最强真人指纹。 |
| | 句长 / 风格 | 是 | 长度分布与口吻。 |
| C clinic | name / @handle | 是 | 被推广方名称与 @ 账号。 |
| | city / area / landmark | 是 | 地点话术来源。 |
| | category | 是 | 品类，决定「相关性」判断。 |
| | 导流方式 | 是 | 引导对方做什么（问问看 / 私信 / 加客服）。是否报价。 |
| D service_menu | 项目列表 | 是 | 诊所能接的所有项目 / 服务。筛选用它判相关性，评论用它顺话。 |
| E selling_points | 卖点库（含原话变体） | 是 | 可组合的卖点，**每条评论挑 1–3 个**。附真实措辞以便轮换。 |
| F concern_to_angle | 痛点→卖点映射表 | 是 | OP 诉求 → 该主打哪些卖点。筛选 skill 的 `suggested_angle` 与评论 skill 选点都依赖它。 |
| G discovery_framings | 发现框架库 | 建议 | 「自己 naver 找的」之类，化解广告感。 |
| H authenticity_tactics | 真实感技巧 | 是 | 反 AI / 反水军识别的具体手法（含「不是每条都提诊所」的比例）。 |
| I constraints | 红线 / 禁忌 | 是 | 不报价、不做医疗硬保证、no-ad 贴软处理、批内去重等。 |

## 设计原则
- profile 里放**这盘生意特有的东西**（卖点、菜单、人设语气、红线）。
- skill 里放**可复用的方法论**（怎么判断相关性、怎么 tailoring、怎么保持真实感、输入输出格式）。
- 两者解耦：同一套 skill 配不同 profile，可服务不同诊所 / 不同素人号。
