---
name: system-audit
description: 系统架构巡检。对论文写作工作流、记忆管理体系、文件管理系统、技能生命周期四大子体系执行健康度检查，输出简洁巡检报告。当用户要求"巡检""检查系统""系统健康""审计""daily audit"等意图时触发。
---
<!-- original metadata:
version: "1.2.0"
-->

# 每日系统架构巡检

## 概述

对灵犀助手运行所依赖的**四大子体系**执行健康度检查，确保长期运行中不会出现隐性退化。巡检是**只读检查**，不修改任何文件（发现问题只报告，不自动修复）。

> **脚本优先**：快速巡检调用 `python D:\use for something\Lingxi Data\系统\sys_ops.py health-check`，覆盖域 A-C 的核心检查项（注册表一致性、冷记忆完整性、技能文件存在性、备份一致性等）。本技能的完整检查项表用于需要深度巡检时参考。

## 四大巡检域

| 域 | 巡检对象 | 覆盖范围 | 基准来源 |
|----|---------|---------|---------|
| A. 论文工作流 | thesis-assistant + paper-writer + 文献系统 | 技能完整性、进度一致性、总表字段、调度关系 | thesis-assistant SKILL.md |
| B. 记忆系统 | 热记忆 + 冷记忆库 + L2 经验库(db/) + _索引.md + memory-manager | 路径正确性、索引时效性、冷热一致性、协议合规、L2 可查询 | memory-protocol v3.4 |
| C. 文件管理 | 用户文件体系 + 各项目文件索引 + file-manager | 目录结构、路径有效性、临时目录清理、命名规范 | file-manager SKILL.md |
| D. 技能生命周期 | 所有 skill + 技能版本表 + 技能变更队列 | 外部仓库同步、API 健康、网站可用、依赖漂移、版本一致性、调度链完整性 | 技能版本表.md |

## 技能调度关系（巡检基准）

巡检时需理解以下技能间的调度关系，用于域 D 检查调度链完整性：

```
filing（建档归档入口）
  ├── memory-manager（记忆管理）— 独立使用时也可直接触发
  └── file-manager（文件管理）— 独立使用时也可直接触发

thesis-assistant（论文全流程）
  ├── paper-writer（学术写作引擎，通常不独立触发）
  └── literature-downloader（文献下载，通常由 thesis-assistant 调度）

system-audit（本技能）
  ├── 调用 sys_ops.py health-check（域 B/C 基础项）
  ├── 读取 file-manager SKILL.md（域 C 基准）
  └── 读取 memory-protocol.md（域 B 基准）

browser-unified（统一浏览器，替代旧 selenium-browser）
role-permission-config（多维表权限，引用 dbsheet）
deep_research（深度调研，调度 browser/docx/pdf/pptx/xlsx）
```

## 巡检流程

### 快速巡检（推荐，覆盖域 B/C 核心项）

```bash
python D:\use for something\Lingxi Data\系统\sys_ops.py health-check
```

脚本覆盖：A1-A7（记忆体系核心）、B1-B2（文件体系核心）、C1-C3（技能体系核心）。输出 PASS/FAIL 报告。

### 深度巡检（全量检查项）

```
读取热记忆 → 调用 sys_ops.py health-check（基础项）
    ↓
补充执行脚本未覆盖的检查项（域 A 论文工作流细节、域 D 技能生命周期）
    ↓
汇总发现 → 输出报告
    ↓
如有问题 → 提出具体修复建议（附修复入口技能）
```

## 巡检检查项

### 域 A：论文工作流

| 编号 | 检查项 | 检查方法 | 判定标准 |
|------|--------|---------|---------|
| A1 | 技能文件完整性 | 检查 thesis-assistant 的 SKILL.md 和 references/ 全部文件是否存在 | 全部文件存在为通过 |
| A2 | SKILL.md 无遗留标记 | 搜索 thesis-assistant 的"需重写""需更新""TODO""FIXME"等标记 | 无遗留标记为通过 |
| A3 | 参考文件总表约束 | 检查 literature-review-guide/writing-knowledge/main-body 等文件是否包含"文献来源约束"声明 | 全部包含为通过 |
| A4 | 总表路径一致性 | 检查 thesis-assistant SKILL.md 和 literature-management.md 中引用的总表路径是否匹配实际磁盘上的最新 V{n} 文件 | 匹配为通过 |
| A5 | 总表字段数 | 检查实际总表的列数是否 >= 18（V7起含DOI） | >= 18 为通过 |
| A6 | 进度状态一致性 | 对比热记忆项目脉搏 vs 冷记忆决策日志最新条目 | 两者描述的当前阶段一致为通过 |
| A7 | 文件索引时效性 | 检查论文项目/文件索引.md 最后更新日期 | 距今不超过 14 天为通过 |
| A8 | 经验沉淀条目数 | 统计 thesis-assistant SKILL.md 中经验沉淀部分的条目数 | 条目数 >= 上一巡检次数（不减少）为通过 |
| A9 | paper-writer 调度标记 | 检查 paper-writer description 中是否包含"由 thesis-assistant 调度"等非独立触发说明 | 包含为通过 |

### 域 B：记忆系统

> B1/B2/B4/B7 由 `sys_ops.py health-check` 覆盖，深度巡检时无需重复。

| 编号 | 检查项 | 检查方法 | 判定标准 | 脚本覆盖 |
|------|--------|---------|---------|
| B1 | 冷记忆路径正确性 | 逐条检查 _索引.md 中列出的项目 vs `系统/记忆/项目级/` 实际子目录 | 两者一致为通过 | health-check A4/A5 |
| B2 | 热记忆字符数 | 统计热记忆 user 全文字符数 | <= 2500 字符为通过 | health-check D2 |
| B3 |  |  |  | — | 对话记录健康度 | 统计各项目对话记录.md 的条目数 | <= 30 条为通过（超出需归档） |
| B4 | 索引文件时效性 | 检查 _索引.md 最后更新日期 | 距今不超过 14 天为通过 | health-check A7 |
| B5 |  |  |  | — | 冷记忆文件大小 | 检查各冷记忆文件字节数 | 单文件 <= 80 KB 为通过 |
| B6 |  |  |  | — | 热记忆路径有效性 | 检查热记忆中引用的文件路径是否存在 | 全部存在为通过 |
| B7 | memory-manager 技能存在 | 检查 memory-manager SKILL.md 是否存在且 description 包含记忆管理触发词 | 存在且包含为通过 | health-check C1 |
| B8 |  |  |  | — | filing 技能调度完整性 | 检查 filing SKILL.md 是否同时引用 memory-manager 和 file-manager 作为调度目标 | 同时引用为通过 |

### 域 C：文件管理

> C1 由 `sys_ops.py health-check` 覆盖；路径校验额外可用 `sys_ops.py validate-paths`。

| 编号 | 检查项 | 检查方法 | 判定标准 | 脚本覆盖 |
|------|--------|---------|---------|
| C1 | 目录结构完整性 | 检查 `项目/`、`01_成品/`、`归档/`、`系统/模板/`、`系统/记忆/` 是否存在 | 全部存在为通过 |
| C2 | 路径速查表准确性 | 检查 file-manager 路径速查表中的路径是否全部存在 | 全部存在为通过 |
| C3 | 临时目录残留 | 检查根目录下 `timer-*` 和 `YYYYMMDD-*` 临时目录数量 | <= 5 个为通过（超出需清理） |
| C4 | 空临时目录 | 检查临时目录中是否有空目录 | 0 个为通过 |
| C5 | 文件命名合规性 | 抽样 `项目/论文/` 下 5 个文件检查命名规范 | 符合 `{YYYYMMDD}_{项目名}_B{N}_{描述}.ext`（多批次加_B1/_B2，首次不加B）为通过 |
| C6 | 参考文献总表版本 | 检查论文工作区中是否存在 `参考文献总表_V{n}.xlsx` | 存在且列数 >= 18 为通过 |
| C7 | 模板文件完整性 | 检查 `系统/模板/论文模板/开题报告模板.docx` 是否存在 | 存在为通过 |
| C8 | file-manager 路由标记 | 检查 file-manager description 中是否将"建档""归档"路由到 filing | 包含路由说明为通过 |

### 域 D：技能生命周期

> 以 `系统/记忆/系统级/技能版本表.md` 为基准数据源。

| 编号 | 检查项 | 检查方法 | 判定标准 |
|------|--------|---------|---------|
| D1 | 外部仓库同步状态 | 对比 `literature-downloader` 本地脚本文件 hash 与 GitHub 最新 commit 的文件 hash | 一致为通过（差异则写入技能变更队列） |
| D2 | 平台 API 健康度 | 调用 `api.wps.cn` 关键端点，对比返回结构与 SKILL.md 记录是否一致 | 一致为通过 |
| D3 | 外部网站可用性 | 检查技能版本表中记录的外部网站（知网、百度、东方财富等）URL 是否可达 | 全部可达为通过 |
| D4 | Python 依赖版本漂移 | 对比 `pip list` 实际版本与技能版本表中记录的版本 | 无 breaking 变化为通过 |
| D5 | Skill 间依赖一致性 | 读取技能版本表中的依赖关系，检查底层 skill 的 version 是否 >= 上层要求的最低版本 | 全部满足为通过 |
| D6 | SKILL.md 遗留标记 | 扫描所有 SKILL.md 的 TODO/FIXME/需更新/待验证/需重写 标记 | 无遗留标记为通过 |
| D7 | 技能文件完整性 | 检查所有 SKILL.md 中引用的 `references/`、`scripts/` 文件是否实际存在 | 全部存在为通过 |
| D8 | 变更队列积压 | 检查 `系统/记忆/系统级/技能变更队列.md` 的待审条目数 | <= 10 条为通过 |
| D9 | SKILL.md 版本一致性 | 对比技能版本表中记录的 hash 与各 SKILL.md 实际 hash | 一致为通过（不一致则更新版本表） |
| D10 | 新技能版本表覆盖 | 检查 browser-unified、memory-manager、filing 是否已录入技能版本表 | 全部录入为通过 |
| D11 | 已删除技能残留 | 检查技能版本表中是否仍包含已删除技能（如 selenium-browser）的活跃条目 | 无残留为通过 |

### 域 E：自进化效果

> 仅在深度巡检时执行，或每月 1 日心跳任务触发。

| 编号 | 检查项 | 检查方法 | 判定标准 |
|------|--------|---------|----------|
| E1 | _overrides 目录完整性 | 检查 skill-registry 覆盖表中注册的每个官方技能是否都有 _overrides/ 子目录且含 SKILL-supplement.md + .memory.md | 全部存在为通过 |
| E2 | evolution_log 完整性 | 检查 evolution_log.md 是否存在且最后一条记录距今不超过 2 天 | 存在且未过期为通过 |
| E3 | learnings_log 经验流转率 | 统计 HOT/WARM/COLD/APPLIED 各层级条目数 | WARM 积压 >= 10 条为警告；HOT 积压 >= 20 条为警告 |
| E4 | 拒绝缓冲积压 | 统计 rejection_buffer.md 中待复审条目数 | >= 20 条为警告；>= 50 条为失败 |
| E5 | STALE 经验清理 | 统计标记为 STALE 或 archived 超过 180 天的条目数 | > 0 条为警告（应清理） |
| E6 | 热记忆 NEVER 条目数 | 统计热记忆中 skill_overrides 相关条目 | >= 5 条时是否已迁移到 _overrides（未迁移为警告） |
| E7 | .memory.md 时效性 | 检查各 .memory.md 的"最后更新"字段，距今不超过 30 天的文件比例 | >= 80% 为通过 |

## 输出规范

### 报告格式

巡检报告为结构化文档，包含以下部分：

1. **巡检摘要**：日期、检查项总数、通过/警告/失败数量
2. **各域检查结果**：表格形式，每项标注状态（通过/警告/失败）
3. **发现的问题**：仅列出未通过的项，附具体描述和修复建议
4. **改进建议汇总**：按优先级排序的可操作建议表
5. **结论**：一句话总结系统健康状态

### 状态定义

| 状态 | 含义 | 严重程度 |
|------|------|---------|
| 通过 | 检查项正常 | — |
| 警告 | 不影响运行但建议尽快处理 | 低 |
| 失败 | 可能影响正常运行，需立即处理 | 高 |

## 巡检后动作

巡检只发现问题，不执行修复。修复按问题类型路由到对应技能、脚本或手动执行：

| 问题类型 | 修复入口 | 修复方式 |
|---------|---------|---------|
| 综合巡检 | `sys_ops.py health-check` | 快速巡检基础项，输出 PASS/FAIL |
| 技能灾备恢复 | `sys_ops.py restore-skills` | 从备份恢复技能文件 |
| 技能备份 | `sys_ops.py backup-skills` | 同步备份最新技能 |
| 路径校验 | `sys_ops.py validate-paths` | 批量校验文件索引路径 |
| 临时目录残留 | file-manager | 操作4（批量清理） |
| 文件命名不规范 | file-manager | 规范化重命名 |
| 路径不存在 | file-manager / memory-manager | 更新 SKILL.md / 文件索引 / 热记忆 |
| 总表字段不足 | thesis-assistant | 调度 paper-writer / literature-downloader 扩展 |
| 参考文件缺约束 | thesis-assistant | 补充总表约束声明 |
| 对话记录过多 | memory-manager / filing | 归档旧条目，保留最近30条 |
| 冷记忆过大 | memory-manager | 合并旧条目，精简内容 |
| L2 经验库缺失/损坏 | 手动 | 重新初始化 db/：python -c "from memory_db import init_all_dbs(); init_all_dbs()" |
| L2 经验库模块缺失 | sys_ops.py restore-skills | 从备份恢复技能文件，或从技能目录复制 db/ 模块 |
| 热记忆膨胀 | memory-manager | 精简至 2500 字符以内 |
| 索引过期 | memory-manager | 更新 _索引.md |
| 新项目需建档 | filing | 全链路创建（记忆+文件+索引） |
| 技能版本表过时 | 手动 | 重新计算 hash 并更新版本表 |
| 外部仓库有更新 | 手动 | 审阅变更内容，同步到本地 |
| API 返回结构变化 | 手动 | 更新对应 SKILL.md 中的 API 调用说明 |
| 外部网站不可达 | 手动 | 检查是否改版，更新 URL 模式和选择器 |
| 依赖版本漂移 | 手动 | 评估 breaking changes，更新 SKILL.md 适配说明 |
| 变更队列积压 | 手动 | 审阅并合并经验，或关闭无效条目 |
| E3 经验积压 | 心跳任务/手动 | 检查三视角评估阈值是否需要调整，或手动批量处理 |
| E4 拒绝缓冲积压 | 手动 | 审阅拒绝缓冲区条目，重新评估或归档 |
| E5 STALE 未清理 | 心跳任务 L5 | 月度检查时自动执行 STALE 清理 |
| E6 热记忆未迁移 | 心跳任务 | 自动迁移到 _overrides 对应目录 |
| E7 .memory.md 过时 | 心跳任务 | 下次写入时自动更新

## 与其他技能的联动

| 技能 | 联动方式 |
|------|---------|
| file-manager | 域 C 以其 SKILL.md 的路径速查表为准；修复涉及文件操作时路由到 file-manager |
| memory-manager | 域 B 以 memory-protocol v3.3 为准；修复涉及记忆操作时路由到 memory-manager |
| filing | 域 B/C 发现的综合问题（记忆+文件同时需要修复）可建议用户执行 filing |
| thesis-assistant | 域 A 以其 SKILL.md 为准；论文相关修复路由到 thesis-assistant |
