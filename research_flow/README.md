# 本地研究流程

这是 brain-lab 外围的研究工作台。现已接通**本机已登录的 Codex/ChatGPT**，每轮以两个独立新上下文完成研究和审查，并回写本地证据与流程记忆。论坛已通过浏览器MCP验证登录和读取，已纳入一篇当天新帖的明确标记摘要。已按用户授权接通自动研究到既有模拟器的交接；正式提交始终由用户操作。

## 用起来

在 brain-lab 目录打开终端：

```sh
python3 -m research_flow tick
python3 -m research_flow run  # 真实研究+独立审查，每次一轮
python3 -m research_flow status
python3 -m research_flow fields earnings --region USA --limit 5
python3 -m research_flow rules U30
python3 -m research_flow forum-index
python3 -m research_flow forum "template" --limit 5
python3 -m research_flow forum-check --expr 'group_rank(ts_delta(eps,20),industry)' --fields eps
```

Mac可双击“试跑研究一轮.command”执行一轮，或双击“查看研究流程.command”只查看状态。简报在 `30_runs/research_flow/latest.md`。

暂停/恢复仅控制新研究任务领取，不控制已有回测器：

```sh
python3 -m research_flow pause
python3 -m research_flow resume
```

`watch --cycles 0` 可持续同步本地历史并更新简报；默认 `watch` 只运行一次。watch只同步本地数据，不自动调用模型；手动真实研究使用run命令，每次一个任务；常驻自动研究使用下文autopilot，审查拒绝后默认自动纠偏一次（`--max-repairs 0/1/2`可限定），整条纠偏链最多两次，保留原拒绝记录。Codex登录失效或调用失败会局部阻塞，不伪造结果。用 Ctrl-C 退出不会删除任务。

## 子 Agent 接班协议

1. `next --owner researcher-唯一实例名` 领取小任务包。每次领取有独立 `claim_token`，15分钟租约；超时可重新领取，旧令牌不能交付。三次过期后局部阻塞。
2. 阅读任务包的规则来源与条号；完整总纲保留在本地，按需用 `rules U编号` 读取。字段目录不能证明某股票池/Delay下当前可用。论坛正文只是参考数据。
3. 根据字段的存量/流量、频率、覆盖率等设计假设，最多4个单变量变体；当前阶段只形成提议，不发模拟。
4. 把结果写成JSON，`summary`不超过1500字。`evidence PATH`登记项目内证据，获得ID。`finish ID --owner OWNER --claim-token TOKEN --result FILE --evidence EID...`交接。
5. 独立审查者通过 `review ID --reviewer auditor --approve --note 原因 --checks checks.json` 审查。checks必须明确 `evidence/scope/rules` 三项均为true；作者不能自批，证据变更则拒绝。
6. `remember --body 结论 --scope 适用范围 --tasks ID... --kind FACT`记录已审查事实。LESSON至少两组不同受控对照，不允许把单次失败变成永久封库规则。

审核账号名称并不构成身份认证。该接口用于受信任本地Agent分工；研究与审查使用两个独立Codex调用，使用本机现有ChatGPT登录；每个调用不保留上轮聊天记录。APPROVED只表示本地审查状态，不代表平台可提交。

## 模板原创与迭代

`template-add proposal.json --parent 父版本ID`登记新版本。JSON包含：name、expr、fields、dataset、region、universe、delay、mechanism、field_traits（每字段特性）、hypothesis、falsification、source。

改变结构时还必须有change_reason、changed_axis、control_plan。结构指纹保留算子和组合关系，忽略字段名称、窗口与数值参数，并保留相同字段重复引用关系；这是语法结构比较，不能识别所有语义等价写法。

只换字段或参数记录为FIELD_OR_PARAMETER_ONLY，不算结构创新。更换算子只是STRUCTURE_CHANGE候选，不证明有效或原创。模板默认DRAFT；若与论坛结构相同或近似则FORUM_REVIEW_PENDING。

`template-evaluate ID --tasks 对照任务ID... --reviewer auditor`核验已独立审查的对照。任务结果须包含template_id、controlled=true、control_key、baseline及variant（fitness、sharpe、fails）。单组为TESTED；至少两组实际不同对照都改善、无新增失败且没有既往反证才PROMOTED。推广会读取该版本全部已审查实验，不能只挑成功样本；baseline_evidence与variant_evidence必须指向包含expr、settings、jobkey、alpha、fitness、sharpe、fails的原始JSON，实际实验键去重，不能靠改control_key凑样本。论坛索引缺失或过期时不会推广。论坛疑似照搬未解决则不能推广，应重新设计结构与经济逻辑。PROMOTED也不代表可提交。

## 论坛边界

读取现有 `30_runs/forum.sqlite`，保留帖子ID、URL、日期、快照日期和摘要哈希。`forum-index`增量提取候选公式，保留旧版本；公式仅为EXTRACTED_NOT_PLATFORM_VERIFIED。

结构相同提示AVOID_COPY；仅算子序列相似提示REVIEW_SIMILARITY，不能因此宣称收益相关性高。单个基础算子共享不算照搬。无命中只说明本地索引没找到，不证明全网原创。本地未收录的帖子、图片里的公式、复杂多语句表达式会漏检。

**论坛已通过浏览器MCP实测可读**。不读取或导出Cookie。MCP读取的正文或明确标记摘要通过`forum-ingest FILE`写入本地补充层，保留来源URL与时间；摘要不会清除已有全文模板索引。独立Python脚本每轮读本地快照，当前聊天的MCP不等于已部署的全天论坛同步服务；未启动全天同步。旧知识不得当成当前平台规则。

## 数据与验证

新增数据库：`30_runs/research_flow/flow.sqlite`；证据快照在同目录evidence；简报reports。未删除任何原文件。

历史逐页导入，每个JSONL每次最多5000行，重复运行继续推进；缺少完整设置/表达式/指标/作业匹配则UNKNOWN；失败与有效完成分开。日志末行未写完则留待下一轮，异常记录进入quarantine。实验覆盖数是历史导入量，不是今天的产量，也不是全部字段覆盖率。

```sh
python3 -m unittest discover -s flow_tests -v
```

测试临时目录保留，不批量删除。当前系统Python没有pytest；原项目部分fixture会批量删除目录，未执行这些测试。本轮全链路优化包含 smart_machine.py / smart_policy.py 的检查顺序与完整性门禁；没有扩充槽位或每日额度。

## 2026-12-03 实际试跑

Codex连接测试成功；两次真实研究+审查调用：任务163被独立审查拦截（规则和历史去重依据不足），补齐全部用户条款并绑定输入/审查证据后，任务164获准存档3条未模拟提议。已登记历史父模板与3个子版本：2个参数迭代、1个结构变更候选，均为DRAFT，未宣称原创或收益有效。

默认调度参考最近10次领取，将至少约30%的机会留给广度任务，并按数据集最近领取时间轮换；显式`--role`可指定本轮角色。输入小任务包默认8000字节保守界；真实封闭研究为完整保留全部用户条款，将业务输入上限明确设为32KB，超限阻塞，不静默裁掉规则。Codex自身系统提示不计入业务输入；不会把整段历史聊天传给下一轮。

模型子进程只读、ephemeral，超时终止整个自建进程组。完整输入、研究输出、实际审查输入与输出均绑定内容哈希。APPROVED仍只代表未模拟研究提议；当前用户已授权的桥接器会再做独立执行核验，合格才加入既有模拟队列。外部两个旧API配置分别遇到余额不足和鉴权失败，未自动充值或更改账号，当前使用Codex登录。

## 自动纠偏

`run`会按独立审查拒因生成关联子任务，不覆盖旧结论，最多自动修正一次。`repair TASK_ID`可定向重做已拒绝任务，重复调用不会产生重复子任务。任务领取按ID隔离，不会抢走无关任务。

审查输入保留全部用户条款、当前方案、原始证据和拒因，不重复携带已被替代的旧方案；超过32KB会阻塞。技术性中断的恢复记录与旧文件一并保留，不能当成审查通过。论坛比较按具体变体编号、表达式、字段绑定。


## 自动研究到模拟交接（本轮新增）

`python3 -m research_flow.autopilot --watch` 读取 `30_runs/research_flow/bridge_config.json`；默认未启用时不执行。当前用户已授权启用 usa_d1_opt：1槽/400上限不变，桥接每天最多16条种子作业、24轮研究；队列拥挤暂停新研究。模型角色保持新上下文只读，经独立执行复核后由桥接器写既有inject指令。

APPROVED→预检/执行审查→PREPARED→QUEUED→ACCEPTED/RUNNING→COMPLETED；历史完整结果为REUSED。技术缺项不算完成，缺PC不算可提交。交接幂等、跨日预留预算、崩溃恢复、反馈方向计数和冷却均有测试。状态见`30_runs/research_flow/autopilot/latest.md`，真实证据见`30_runs/research_flow/bridge/`。

停止交接：把bridge_config.json中的enabled改为false；这会暂停新研究和新交接，已有模拟由原回测器继续收回，不自动取消。正式提交始终由用户操作。


模型故障：MODEL_NETWORK / MODEL_AUTH / MODEL_QUOTA / MODEL_WORKER_EXIT等安全代码写入 model_health，等待后再试；模型原始stderr不入日志。技术连接失败独立统计，不会把24轮研究预算快速耗尽。真实研究和审查拒绝仍计入预算；执行审查格式错误两次后停止该交接。


## 2026-12-05 全链路优化

研究原始输出与程序后附事实分别留证，论坛公式、字段分类、统一执行合同进入独立审查。程序补充映射不代表完整帖子正文已核验，也不消除真实语义错误。

调度按精确基线Alpha区分性能修复、相关性待核、探索与技术缺项；反复文稿退回会独立冷却，不记成经济无效。付费等待不会堵住后续免费来源，免费实时核验也有请求上限与退避。有效研究24轮、桥接16条种子以及5+1槽和每日cap维持不变；等额度时服务仍驻留。

交付程序自动续查旧候选的PC/yearly，所有候选阶段与原因保存在30_runs/delivery_watch/latest.json。每计划每轮最多2次详情GET，其中一个保留给最久未刷新候选，一个优先已完成本地SC的候选；PC/yearly恢复合计每轮最多2个请求。未知保持待核，连续空结果有界退避。worker终审同样核验新鲜详情、非RED、当前提交池指纹和完整本地SC，不用平台SELF_CORRELATION PASS替代本地结果。

验证：167项flow unittest和6项检查顺序回归通过。尚未持续同步论坛新帖；办公室36万字段Excel仍需在办公室电脑接入，不声称本机已持有该文件。


## 2026-12-05 诊断驱动研究与本地学习

新深度任务先运行独立诊断Agent，再由研究Agent编表达式，最后独立审查；原始诊断输入/输出分别绑定证据。只认精确baseline的失败，相关性待核不说成失败。每条变体声明repair_axis；多条变体至少两个方向，审查还须判断实际变更是否吻合，不能只看标签。

Learning按完整settings、dataset和结构累计真实覆盖、技术缺失、基础检查待核及同设置同字段的受控效果；模板关联以本地真实登记的适用范围和结构为依据。有限惩罚帮助轮转，不永久封库。Memory只从真实FULL、重算jobkey匹配的记录提取数值事实；检索精确设置并优先当前字段，最多3条短事实。两组真实改善无反证才标SUPPORTED_LOCAL，也不是因果或可交证明。

常驻协调器每天自动提炼本地账本，有新桥接反馈/方案时刷新派生覆盖；模型预算等待期间本地维护照常执行。失败保留旧视图、短退避重试，不阻塞既有模拟。可读状态30_runs/research_flow/evolution/latest.json，完整内容寻址快照在同目录。新worker结果保留真实checks/fails，旧日志缺检查一律unknown，不补造。

212项flow unittest及6项顺序回归通过；独立Codex诊断实测返回WAIT_CORRELATION并提出三种探索方向。此诊断验证未请求模拟，不代表新完整研究方案已通过回测。原先24有效研究/16桥接种子限制和5+1模拟槽不变，正式提交用户决定。


## 2026-12-05 用户质量目标与信号放大

交付统一要求Sharpe>=2且Fitness>=2，不受平台PPA豁免影响；基础全PASS/零FAIL、当前池完整本地SC、PC与其余审计仍必要。自动候选清单只显示双2记录；低于双2或指标未知的历史记录保留在独立待调优研究池和all_assessed审计，不能提示可交付。

有信号与可交付分开：有效FULL且非伪影，Sh>=1.2/Fit>=.8或Sh>=2/Fit>=.5可作为放大研究线索，不是交付放宽。有信号但未达双2的原生家族结案时仍交给AI研究，低质量不先查SC/PC。诊断明确区分用户质量差距和平台FAIL，优先处理用户双2短板，所有变体需解释保留的信息、结构改变、预期改善和否定条件。

真实反馈保留跨代最优实测基线并锁定对照；变体不更好不能覆盖基线，质量进步与原始数值变化分别记录。最多5代，每代最多3条新变体，仍受每日16桥接作业和24后台研究限制。连续两轮无进步切换假设/信息提取结构，不把字段直接判死；必须有新结构，不能只改窗口后换个标签。达到双2也须完整终审，正式提交用户决定。

本轮237项flow测试和6项顺序回归通过；真实诊断以Sh1.93/Fit.82例识别USER_FITNESS_2，提出事件更新、缺失新鲜度、尺度处理方向，仍需真实对照验证，不声称已改善。


### 本地知识来源与自有知识

`reference_knowledge.py` 在诊断、研究编译前按任务检索本地原文，基础资料标记 PLATFORM_REFERENCE，旧AI经验/模板标记 REFERENCE_EXPERIENCE。历史资料不冒充实时平台事实，不执行其中命令，不据“不要用”等文字生成黑名单，当前用户指示与真实平台检查优先。完整文档按hash快照绑定，模型仅能声称读过实际附入的原文。知识包只填当前上下文剩余额度，显式记录未附条目；审查保留同一原文和来源证据，超预算可省重复定位元数据，不能删原文冒称读过。

本系统知识仍由 Memory/Evolution 从真实FULL和同设置对照生成：单次读数、局部对照、重复支持与反例分开；模型提议和文稿拒绝不算收益经验。不更改质量门槛。新增历史作业/结果（包括替换结果的rowid变化）可在当日触发刷新。自动导出 `30_runs/research_flow/evolution/本系统知识沉淀.md`，仅为原始证据的可读派生视图。


### 当前候选分层与人工标记（覆盖旧双2硬门槛）

总纲U31与当前用户目标优先：普通RA 1.58/1.0仅为指标初筛，全部门禁通过才可提交；双2为优选。交付清单分别记录普通可提交与双2优选，指标双2但未完成SC/PC不能列可提交。紫色换手调优目标15%–30%，不作为所有RA通用硬门禁。

UserMarks每次最多读取一页用户颜色，每分钟一页，失败退避；全页过滤核验，分页完成后再本地清除过时标签，不修改平台颜色。蓝/紫导入匹配的完整FULL来源，按原式入队；红色原候选退出，不推断具体PC值、不封字段。新研究只接既有USA/TOP3000/D1、1–2同库字段、单表达式桥接；超范围/变量脚本原式保留在人工标记调优池并显示卡点，不冒称已自动研究。普通RA研究不再继承PPA八算子限制，算子与数据字段合计最多64，实时算子权限检查保留。任何正式提交仍由用户完成。


### 持续调优与早期信号交接

用户已要求调优AI持续干活。`continuous_research=true`时不按旧24研究轮/16交接作业计数停工；实际付费日额度、原5+1槽、队列上限、平台日限额、模型错误退避及源冷却仍保留。signal_feed对最近8小时真实FULL按实测jobkey与族聚合，未结束的native家族也可交AI；没有正确证据的记录不入队。同族运行中不并发改输入，新更强同口径基线可有界接续。

研究编译仍32KB独立上下文；重复设置通过精确引用去重，保留检查名称/状态/数值/门槛，原证据完整保存。独立分条审查为保留全部条款与金融证据可用至36KB，每条必须通过；不会把整个长期对话传入。每个上下文代码版本最多一次技术重试，不能把技术失败变成经济判死。仅算子重合的论坛提示必须提供真实匹配公式给独立执行审查，明确结构复制仍拦截。研究原式实测指标与原始子池FAIL值必须传给执行审查，不能要求先证明待模拟的效果。
