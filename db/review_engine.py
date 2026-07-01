#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
review_engine.py — D41 四步复盘引擎
每次会话结束前强制执行的结构化复盘，结果写入 L2 经验库
版本：v1.0.0 | 2026-06-10

四步闭环：
  STEP 1: 完整复盘总结（traps/defects/quality_ops/code_analysis）
  STEP 2: 前置隐患排查（根因 + 影响范围 + 严重程度 + 规避方案）
  STEP 3: 优化过程避坑（复用 quality_ops，避开已知坑点）
  STEP 4: 标准化 L2 注入（将复盘结果转为经验写入 l2.db）
"""

import os
import sys
import json
from datetime import datetime

DB_PATH = os.path.join(
    r"D:\use for something\Lingxi Data", "系统", "记忆", "db", "memory_db.py"
)
DB_DIR = os.path.dirname(DB_PATH)

def _get_db():
    sys.path.insert(0, DB_DIR)
    from memory_db import MemoryDB
    return MemoryDB()


class ReviewReport:
    """D41 复盘报告数据结构"""

    def __init__(self, project=None, session_id=None):
        self.project = project
        self.session_id = session_id or datetime.now().strftime("%Y%m%d-%H%M")
        self.created_at = datetime.now().isoformat()
        
        # STEP 1: 四类记录
        self.traps = []       # [{"title": ..., "detail": ..., "avoidance": ...}]
        self.defects = []     # [{"title": ..., "detail": ..., "fix": ...}]
        self.quality_ops = [] # [{"title": ..., "detail": ..., "benefit": ...}]
        self.code_analysis = []  # [{"issue": ..., "approach": ...}]
        
        # STEP 2: 隐患排查
        self.risks = []       # [{"title": ..., "root_cause": ..., "impact": ..., "severity": ..., "avoidance": ...}]
        
        # STEP 3: 标注（内部使用）
        self.step3_applied = False
        
        # STEP 4: 注入结果
        self.injected_experiences = []  # [{"tag": ..., "title": ..., "content": ...}]

    def to_markdown(self):
        """输出为 Markdown 格式"""
        lines = []
        lines.append(f"# D41 复盘报告")
        lines.append(f"**项目**: {self.project or '未指定'} | "
                     f"**会话**: {self.session_id} | "
                     f"**时间**: {self.created_at}")
        lines.append("")
        
        # STEP 1
        lines.append("## STEP 1: 复盘总结")
        if self.traps:
            lines.append("### 陷阱 (traps)")
            for t in self.traps:
                lines.append(f"- **{t['title']}**: {t['detail']}")
                lines.append(f"  - 规避方案: {t.get('avoidance', '待补充')}")
        if self.defects:
            lines.append("### 缺陷 (defects)")
            for d in self.defects:
                lines.append(f"- **{d['title']}**: {d['detail']}")
                lines.append(f"  - 修复方案: {d.get('fix', '待补充')}")
        if self.quality_ops:
            lines.append("### 优质操作 (quality_ops)")
            for q in self.quality_ops:
                lines.append(f"- **{q['title']}**: {q['detail']}")
                lines.append(f"  - 收益: {q.get('benefit', '—')}")
        if self.code_analysis:
            lines.append("### 代码分析")
            for c in self.code_analysis:
                lines.append(f"- **{c['issue']}**: {c['approach']}")
        if not any([self.traps, self.defects, self.quality_ops, self.code_analysis]):
            lines.append("（本轮无特殊记录）")
        
        # STEP 2
        lines.append("")
        lines.append("## STEP 2: 隐患排查")
        if self.risks:
            for i, r in enumerate(self.risks, 1):
                lines.append(f"### 风险 {i}: {r['title']}")
                lines.append(f"- 根因: {r['root_cause']}")
                lines.append(f"- 影响: {r['impact']}")
                lines.append(f"- 严重程度: {r.get('severity', 'medium')}")
                lines.append(f"- 规避方案: {r['avoidance']}")
        else:
            lines.append("（本轮无发现隐患）")
        
        # STEP 4
        lines.append("")
        lines.append("## STEP 4: L2 注入结果")
        if self.injected_experiences:
            for exp in self.injected_experiences:
                icon = {"trap": "⚠️", "defect": "🔧", "quality": "✅", 
                        "code": "💻", "pre_check": "📋", "workflow": "🔄", "insight": "💡"}
                lines.append(f"- [{exp['tag']}] {exp['title']} → id={exp.get('db_id', '?')}")
            lines.append(f"\n共注入 {len(self.injected_experiences)} 条经验")
        else:
            lines.append("（无经验注入）")
        
        return "\n".join(lines)

    def to_dict(self):
        return {
            "project": self.project,
            "session_id": self.session_id,
            "created_at": self.created_at,
            "traps": self.traps,
            "defects": self.defects,
            "quality_ops": self.quality_ops,
            "code_analysis": self.code_analysis,
            "risks": self.risks,
            "injected_experiences": self.injected_experiences,
        }

    def has_content(self):
        """是否有实际复盘内容"""
        return bool(self.traps or self.defects or self.quality_ops 
                    or self.code_analysis or self.risks)


class ReviewEngine:
    """D41 复盘引擎"""

    def __init__(self):
        self.db = _get_db()

    def execute_review(self, report):
        """执行完整的 D41 四步复盘
        
        参数:
            report: ReviewReport 实例（AI 层已填好 STEP 1-3 内容）
        
        返回:
            更新后的 report（含 STEP 4 注入结果）
        """
        if not isinstance(report, ReviewReport):
            raise ValueError("需要 ReviewReport 实例")
        
        # STEP 4: 标准化 L2 注入
        self._step4_inject(report)
        
        return report

    def _step4_inject(self, report):
        """STEP 4: 将复盘结果标准化写入 L2 经验库"""
        
        # 陷阱 → trap
        for trap in report.traps:
            content = f"陷阱: {trap['detail']}\n\n规避方案: {trap.get('avoidance', '待补充')}"
            context = f"项目: {report.project} | 会话: {report.session_id}"
            result = self.db.add_experience(
                tag="trap", title=trap['title'], content=content,
                context=context, project=report.project,
                source_session=report.session_id,
                severity=trap.get('severity', 'high')
            )
            exp = {"tag": "trap", "title": trap['title'], "content": content}
            if result["success"]:
                exp["db_id"] = result["id"]
            else:
                exp["error"] = result.get("error", "未知错误")
            report.injected_experiences.append(exp)
        
        # 缺陷 → defect
        for defect in report.defects:
            content = f"缺陷: {defect['detail']}\n\n修复方案: {defect.get('fix', '待补充')}"
            context = f"项目: {report.project} | 会话: {report.session_id}"
            result = self.db.add_experience(
                tag="defect", title=defect['title'], content=content,
                context=context, project=report.project,
                source_session=report.session_id,
                severity=defect.get('severity', 'medium')
            )
            exp = {"tag": "defect", "title": defect['title'], "content": content}
            if result["success"]:
                exp["db_id"] = result["id"]
            else:
                exp["error"] = result.get("error", "未知错误")
            report.injected_experiences.append(exp)
        
        # 优质操作 → quality
        for qop in report.quality_ops:
            content = f"做法: {qop['detail']}\n\n收益: {qop.get('benefit', '—')}"
            context = f"项目: {report.project} | 会话: {report.session_id}"
            result = self.db.add_experience(
                tag="quality", title=qop['title'], content=content,
                context=context, project=report.project,
                source_session=report.session_id,
                severity="low"
            )
            exp = {"tag": "quality", "title": qop['title'], "content": content}
            if result["success"]:
                exp["db_id"] = result["id"]
            else:
                exp["error"] = result.get("error", "未知错误")
            report.injected_experiences.append(exp)
        
        # 代码分析 → code
        for code in report.code_analysis:
            content = f"问题: {code['issue']}\n\n做法: {code['approach']}"
            context = f"项目: {report.project} | 会话: {report.session_id}"
            result = self.db.add_experience(
                tag="code", title=code['issue'], content=content,
                context=context, project=report.project,
                source_session=report.session_id,
                severity="medium"
            )
            exp = {"tag": "code", "title": code['issue'], "content": content}
            if result["success"]:
                exp["db_id"] = result["id"]
            else:
                exp["error"] = result.get("error", "未知错误")
            report.injected_experiences.append(exp)
        
        # 隐患 → pre_check
        for risk in report.risks:
            content = f"根因: {risk['root_cause']}\n影响: {risk['impact']}\n\n规避方案: {risk['avoidance']}"
            context = f"项目: {report.project} | 会话: {report.session_id}"
            result = self.db.add_experience(
                tag="pre_check", title=f"检查: {risk['title']}", content=content,
                context=context, project=report.project,
                source_session=report.session_id,
                severity=risk.get('severity', 'medium')
            )
            exp = {"tag": "pre_check", "title": f"检查: {risk['title']}", "content": content}
            if result["success"]:
                exp["db_id"] = result["id"]
            else:
                exp["error"] = result.get("error", "未知错误")
            report.injected_experiences.append(exp)

    def quick_review(self, project, summary, tools_used=None, issues=None):
        """快速复盘模式（简化版，用于无详细复盘场景）
        
        参数:
            project: 项目名
            summary: 会话摘要
            tools_used: 使用的工具列表
            issues: 遇到的问题列表 [{"problem": ..., "solution": ...}]
        """
        report = ReviewReport(project=project)
        
        if issues:
            for issue in issues:
                report.traps.append({
                    "title": issue.get("problem", "未知问题"),
                    "detail": issue.get("problem", ""),
                    "avoidance": issue.get("solution", ""),
                })
        
        # 至少一条 quality_ops
        report.quality_ops.append({
            "title": f"会话完成 - {project}",
            "detail": summary[:200] if summary else "正常完成",
            "benefit": "经验积累",
        })
        
        return self.execute_review(report)


def create_review_report(project=None, session_id=None):
    """创建空白复盘报告供 AI 填充"""
    return ReviewReport(project=project, session_id=session_id)


def finalize_review(report):
    """执行复盘并返回结果"""
    engine = ReviewEngine()
    return engine.execute_review(report)


if __name__ == "__main__":
    # 测试：创建一个示例复盘
    report = ReviewReport(project="测试项目")
    report.traps.append({
        "title": "文件路径拼接错误",
        "detail": "os.path.join 使用了绝对路径导致拼接失败",
        "avoidance": "路径拼接前检查是否有绝对路径前缀",
    })
    report.quality_ops.append({
        "title": "使用 context manager 管理数据库连接",
        "detail": "with sqlite3.connect() 确保连接正确关闭",
        "benefit": "防止数据库连接泄漏",
    })
    report.code_analysis.append({
        "issue": "BM25 查询需处理特殊字符",
        "approach": "FTS5 中双引号需转义，建议用 tokenize 模式",
    })
    
    engine = ReviewEngine()
    result = engine.execute_review(report)
    print(result.to_markdown())
    
    # 验证数据库
    db = _get_db()
    print(f"\n数据库统计: {db.get_stats()}")
