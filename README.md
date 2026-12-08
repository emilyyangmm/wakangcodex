# brain-lab：WorldQuant BRAIN 自动研究与回测

代码快照包含总调度、独立诊断、研究调优、独立研究审查、执行前审查、回测器、本地SC和提交前核验。正式提交由人工操作。

当前方向HKG/D1；主线3槽、调优1槽，日额度4600和400，仍受账号真实剩余额度约束。普通RA指标初筛Sharpe≥1.58、Fitness≥1.0，双2优选；指标过线不等于全部门禁通过。

## 文件

- research_flow/：研究、审查、信号交接、本地知识和卡点跟进。
- tools/：回测器、守护、SC和交付报告。
- lib/：BRAIN接口客户端。
- foundation/：规则及研究参考，历史知识须核对实时平台事实。
- flow_tests/、tests/：回归测试。
- config_examples/：HKG配置示例，字段列表为空，自动研究默认关闭。

## 准备

需要Python 3.10+；建议创建虚拟环境，再安装requirements.txt。

```sh
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 -m unittest discover -s flow_tests
```

部分历史工具另需pandas、numpy、openpyxl等依赖。账号配置、字段数据库、回测结果和登录状态不在仓库中，需在目标电脑单独准备。代码里的本机路径需按目标机器调整，凭据不要提交Git。

配置示例须放到对应的30_runs/smart_<计划名>/plan.json，并用官方接口确认设置、填入有效字段。研究配置放到30_runs/research_flow/bridge_config.json。

以下命令仅在配置和账号准备完成后使用，会请求平台并可能消耗额度；同一计划只启动一个守护。

```sh
python3 tools/smart_watchdog.py --name hkg_d1_theme --slots 3 --daily-cap 4600 --secondary --sc-mode local --batch 6
python3 tools/smart_watchdog.py --name hkg_d1_opt --slots 1 --daily-cap 400 --secondary --sc-mode local --batch 6
python3 -m research_flow.autopilot --watch
python3 tools/delivery_watch.py --watch --interval 60 --plans hkg_d1_theme hkg_d1_opt
```

## 当前验证与限制

2026-12-07：458项研究流程测试通过，HKG已收到真实模拟回执。模型配额、平台限流和SC/PC结果仍可能阻塞。进程存活、研究结束、重试、复用均不代表产生合格Alpha。

这是代码备份，不含本机运行账本，克隆后不会直接复现实时状态。主题倍数以平台核验为准，历史文档与当前指示冲突时以当前用户规则及实时平台事实为准。

## 主题字段筛选

接入官方 GET /users/self/themes 与 /data-fields?theme=true；按地区、宇宙、D1、主题有效期及字段主题ID核验。推荐数据集不能替代字段资格证明。香港地区基础2倍与单库含指定字段3倍条件分别判断，最终以平台为准。新电脑需重新获取本地字段目录及主题证据，旧缓存不能证明当前可用。

## 2026-12-08 香港新探针实验

本轮聚焦 fundamental / analyst / pv 的官方 Theme 字段；新一阶在原六探针上增加行业内 group_rank 和 group_zscore，默认 decay=4，有依据再定向试8，不穷举。主线3槽、调优1槽。旧回执保留且对照设置不改；新campaign分别记录，旧形态弱结果不直接封新实验。不是所有字段均获主题资格；必须保留theme=true精确校验。分组样本表现不能外推为100%成功。
