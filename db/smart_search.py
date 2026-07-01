#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
smart_search.py — 智能检索模块
混合检索：英文 BM25 + 中文 LIKE 回退 + 查询扩展 + 时间衰减
版本：v1.1.0 | 2026-07-01
"""

import os, sys, re, sqlite3
import jieba
from datetime import datetime

DB_DIR = os.path.join(r"D:\use for something\Lingxi Data", "系统", "记忆", "db")
SESSIONS_DB = os.path.join(DB_DIR, "sessions.db")
L2_DB = os.path.join(DB_DIR, "l2.db")

def _get_db():
    sys.path.insert(0, DB_DIR)
    from memory_db import MemoryDB
    return MemoryDB()

# ============================================================
# 查询扩展：同义词
# ============================================================
SYNONYMS = {
    "归档": "filing 结案 收尾 整理",
    "记忆": "memory 经验 回忆 记录",
    "技能": "skill 技巧 能力",
    "文件": "file 文档 资源 素材",
    "项目": "project 任务 工作",
    "代码": "code 脚本 python 编程",
    "文档": "doc 文件 word 文稿",
    "表格": "excel xlsx 表 table",
    "演示": "ppt 幻灯片 演示文稿",
    "图表": "chart graph 可视化 画图",
    "搜索": "search 查找 检索 查询",
    "推送": "push 通知 提醒 todo",
    "浏览器": "browser 网页 selenium playwright",
    "数据库": "database db sqlite sql",
    "复盘": "review 回顾 总结 d41",
    "经验": "experience 教训 lesson",
    "知识": "knowledge 知识图谱 图谱",
}

def _has_chinese(text):
    return bool(re.search(r'[\u4e00-\u9fff]', text))


def _tokenize_chinese(text):
    """jieba 分词，过滤停用词和单字"""
    if not _has_chinese(text):
        return [text]
    words = jieba.cut_for_search(text)
    stopwords = {"的", "了", "在", "是", "我", "有", "和", "就", "不", "人", "都", "一",
                 "上", "也", "很", "到", "说", "要", "去", "你", "会", "着", "没有",
                 "看", "好", "自己", "这", "他", "她", "它", "们", "那", "把", "被",
                 "让", "给", "对", "用", "为", "以", "及", "但", "而", "与", "或",
                 "等", "个", "中", "可以", "如何", "什么", "为什么"}
    return [w for w in words if len(w) >= 2 and w not in stopwords]

def expand_query(query):
    """扩展查询词"""
    terms = query.split()
    expanded = list(terms)
    for term in terms:
        term_clean = term.strip('"').strip("'")
        if term_clean in SYNONYMS:
            expanded.extend(SYNONYMS[term_clean].split())
    seen = set()
    result = []
    for t in expanded:
        if t.lower() not in seen:
            seen.add(t.lower())
            result.append(t)
    return " ".join(result)

def _like_search_experiences(query_terms, project=None, limit=20):
    """中文 LIKE 回退检索"""
    if not query_terms:
        return []
    
    conditions = []
    params = []
    for term in query_terms:
        if _has_chinese(term) and len(term) >= 2:
            # 用 jieba 分词后再匹配，提高中文检索精度
            tokens = _tokenize_chinese(term)
            for tok in tokens:
                if len(tok) >= 2:
                    conditions.append("(title LIKE ? OR content LIKE ? OR context LIKE ?)")
                    params.extend([f"%{tok}%", f"%{tok}%", f"%{tok}%"])
        elif len(term) >= 2:
            conditions.append("(title LIKE ? OR content LIKE ? OR context LIKE ?)")
            params.extend([f"%{term}%", f"%{term}%", f"%{term}%"])
    
    if not conditions:
        return []
    
    where = " AND ".join(conditions)
    sql = f"""
        SELECT id, tag, title, content, context, project, severity, 
               created_at, ref_count, 0 as score
        FROM l2_memory WHERE status='active' AND ({where})
    """
    params_all = []
    if project:
        sql += " AND project=?"
        params_all.append(project)
    sql += " ORDER BY created_at DESC LIMIT ?"
    all_params = params + [project] if project else list(params)
    all_params.append(limit)
    
    with sqlite3.connect(L2_DB) as conn:
        rows = conn.execute(sql, all_params).fetchall()
        return [{"id":r[0],"tag":r[1],"title":r[2],"content":r[3],
                 "context":r[4],"project":r[5],"severity":r[6],
                 "created_at":r[7],"ref_count":r[8],"score":r[9]} 
                for r in rows]

def _bm25_search_experiences(query, project=None, limit=20):
    """英文 BM25 检索"""
    db = _get_db()
    # 尝试 BM25，如果失败（如查询含中文不支持），返回空
    try:
        return db.search_experiences(query, project=project, limit=limit, min_score=-99)
    except Exception:
        return []

def smart_search(query, project=None, limit=10):
    """智能检索入口：BM25 + LIKE + 时间衰减 + 图谱关联"""
    db = _get_db()
    
    # 1. 扩展查询
    expanded = expand_query(query)
    terms = expanded.split()
    
    # 2. 双路检索
    bm25_results = _bm25_search_experiences(expanded, project, limit=limit*2) if not _has_chinese(query) else []
    like_results = _like_search_experiences(terms, project, limit=limit*2)
    
    # 3. 合并去重
    seen_ids = set()
    experiences = []
    for r in bm25_results:
        if r["id"] not in seen_ids:
            seen_ids.add(r["id"])
            experiences.append(r)
    for r in like_results:
        if r["id"] not in seen_ids:
            seen_ids.add(r["id"])
            experiences.append(r)
    
    # 4. 时间衰减评分
    now = datetime.now()
    for exp in experiences:
        created = datetime.fromisoformat(exp["created_at"]) if exp.get("created_at") else now
        age_days = max(0, (now - created).total_seconds() / 86400)
        exp["age_days"] = int(age_days)
        decay = 0.5 ** (age_days / 7.0)
        base_score = abs(exp.get("score", 0)) + 1  # LIKE 结果 score=0，给基础分1
        ref_boost = min(exp.get("ref_count", 0) * 0.1, 1.0)
        exp["final_score"] = base_score * decay * (1 + ref_boost)
    
    # 5. 图谱关联
    for exp in experiences:
        concepts = re.findall(r'[\u4e00-\u9fff]{2,6}', exp.get("title","") + exp.get("content",""))[:3]
        graph_related = []
        for c in concepts:
            try:
                related = db.search_graph(c, limit=3)
                graph_related.extend(related)
            except Exception:
                pass
        exp["graph_related"] = graph_related[:5] if graph_related else []
    
    # 6. 排序
    experiences.sort(key=lambda x: x.get("final_score", 0), reverse=True)
    return experiences[:limit]


def format_search_results(results, verbose=False):
    if not results:
        return "（未找到相关经验）"
    
    tag_label = {
        "trap": "[陷阱]", "defect": "[缺陷]", "quality": "[优质]",
        "code": "[代码]", "pre_check": "[检查]", "workflow": "[流程]",
        "insight": "[发现]"
    }
    
    lines = [f"找到 {len(results)} 条相关经验:\n"]
    for i, r in enumerate(results, 1):
        icon = tag_label.get(r["tag"], f"[{r['tag']}]")
        lines.append(f"{i}. {icon} **{r['title']}**")
        if verbose:
            lines.append(f"   项目: {r.get('project','—')} | "
                        f"得分: {r.get('final_score',0):.2f} | "
                        f"引用: {r.get('ref_count',0)} | "
                        f"{r.get('age_days',0)}天前")
        lines.append(f"   {r['content'][:100]}...")
        if r.get("graph_related"):
            concepts = [g["concept"] for g in r["graph_related"][:3]]
            lines.append(f"   关联: {', '.join(concepts)}")
        lines.append("")
    return "\n".join(lines)


def get_relevant_context(query, project=None):
    """获取与查询相关的记忆上下文（供注入 AI 工作区）"""
    results = smart_search(query, project=project, limit=5)
    if not results:
        return None
    
    context = {"query": query, "found": len(results), "experiences": [], "graph_concepts": set()}
    for r in results:
        context["experiences"].append({
            "tag": r["tag"], "title": r["title"],
            "content": r["content"][:200],
            "score": round(r.get("final_score", 0), 2),
            "project": r.get("project"),
        })
        for g in r.get("graph_related", []):
            context["graph_concepts"].add(g["concept"])
    context["graph_concepts"] = list(context["graph_concepts"])[:10]
    return context


if __name__ == "__main__":
    query = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "归档"
    results = smart_search(query)
    print(format_search_results(results, verbose=True))
