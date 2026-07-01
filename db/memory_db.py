#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
memory_db.py — 记忆数据库核心模块
管理 SQLite 双库：sessions.db（情景记忆）+ l2.db（经验库 + BM25 索引）
版本：v1.0.0 | 2026-06-10
"""

import os, re, json, sqlite3, hashlib
from datetime import datetime, timedelta
from pathlib import Path

# ============================================================
# 常量
# ============================================================
MEMORY_DIR = os.path.join(
    r"D:\use for something\Lingxi Data", "系统", "记忆"
)
DB_DIR = os.path.join(MEMORY_DIR, "db")
SESSIONS_DB = os.path.join(DB_DIR, "sessions.db")
L2_DB = os.path.join(DB_DIR, "l2.db")

VALID_TAGS = {"trap", "defect", "quality", "code", "pre_check", "workflow", "insight"}

class MemoryDB:
    """记忆数据库统一入口"""

    def __init__(self):
        os.makedirs(DB_DIR, exist_ok=True)
        self._init_sessions_db()
        self._init_l2_db()

    # ========================================================
    # sessions.db — 情景记忆
    # ========================================================

    def _init_sessions_db(self):
        with sqlite3.connect(SESSIONS_DB) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS sessions_v2 (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    project TEXT,
                    started_at TEXT NOT NULL,
                    ended_at TEXT,
                    summary TEXT,
                    decisions TEXT,
                    outputs TEXT,
                    tools_used TEXT,
                    raw_turns TEXT,
                    tags TEXT,
                    status TEXT DEFAULT 'open',
                    created_at TEXT DEFAULT (datetime('now', 'localtime'))
                )
            """)
            conn.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS sessions_fts 
                USING fts5(summary, decisions, tags, project, 
                           content=sessions_v2, content_rowid=id)
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_project ON sessions_v2(project)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_time ON sessions_v2(started_at DESC)")
            conn.commit()

    def save_session(self, session_id, project=None, summary="",
                    decisions=None, outputs=None, tools_used=None,
                    raw_turns=None, tags=None):
        with sqlite3.connect(SESSIONS_DB) as conn:
            cur = conn.execute("SELECT id FROM sessions_v2 WHERE session_id = ?", (session_id,))
            existing = cur.fetchone()
            if existing:
                conn.execute("""
                    UPDATE sessions_v2 SET summary=?, decisions=?, outputs=?,
                    tools_used=?, raw_turns=?, tags=?, ended_at=?, status='finalized'
                    WHERE session_id=?
                """, (summary, json.dumps(decisions or []), json.dumps(outputs or []),
                      json.dumps(tools_used or []), json.dumps(raw_turns or []),
                      json.dumps(tags or []), datetime.now().isoformat(), session_id))
            else:
                conn.execute("""
                    INSERT INTO sessions_v2 
                    (session_id, project, summary, decisions, outputs, tools_used, raw_turns, tags, started_at)
                    VALUES (?,?,?,?,?,?,?,?,?)
                """, (session_id, project, summary, json.dumps(decisions or []),
                      json.dumps(outputs or []), json.dumps(tools_used or []),
                      json.dumps(raw_turns or []), json.dumps(tags or []),
                      datetime.now().isoformat()))
            conn.commit()

    def search_sessions(self, query, project=None, limit=10):
        with sqlite3.connect(SESSIONS_DB) as conn:
            sql = """SELECT s.id, s.session_id, s.project, s.started_at,
                     s.summary, s.decisions, s.outputs, s.status,
                     bm25(sessions_fts) as score
                     FROM sessions_v2 s JOIN sessions_fts f ON s.id = f.rowid
                     WHERE sessions_fts MATCH ?"""
            params = [query]
            if project:
                sql += " AND s.project=?"
                params.append(project)
            sql += " ORDER BY score LIMIT ?"
            params.append(limit)
            rows = conn.execute(sql, params).fetchall()
            return [self._row_to_session(r) for r in rows]

    def get_recent_sessions(self, project=None, limit=5):
        with sqlite3.connect(SESSIONS_DB) as conn:
            sql = """SELECT id, session_id, project, started_at, summary,
                     decisions, outputs, status FROM sessions_v2 WHERE status='finalized'"""
            params = []
            if project:
                sql += " AND project=?"
                params.append(project)
            sql += " ORDER BY started_at DESC LIMIT ?"
            params.append(limit)
            return [self._row_to_session(r) for r in conn.execute(sql, params).fetchall()]

    def _row_to_session(self, row):
        return {
            "id": row[0], "session_id": row[1], "project": row[2],
            "started_at": row[3], "summary": row[4],
            "decisions": json.loads(row[5]) if row[5] else [],
            "outputs": json.loads(row[6]) if row[6] else [],
            "status": row[7],
        }

    # ========================================================
    # l2.db — L2 经验库
    # ========================================================

    def _init_l2_db(self):
        with sqlite3.connect(L2_DB) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS l2_memory (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tag TEXT NOT NULL,
                    title TEXT NOT NULL,
                    content TEXT NOT NULL,
                    context TEXT,
                    project TEXT,
                    source_session TEXT,
                    source_tag TEXT DEFAULT 'd41_review',
                    severity TEXT,
                    created_at TEXT DEFAULT (datetime('now', 'localtime')),
                    updated_at TEXT DEFAULT (datetime('now', 'localtime')),
                    ref_count INTEGER DEFAULT 0,
                    last_referenced TEXT,
                    status TEXT DEFAULT 'active'
                )
            """)
            conn.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS l2_fts 
                USING fts5(title, content, context, tag, project,
                           content=l2_memory, content_rowid=id)
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_l2_tag ON l2_memory(tag)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_l2_project ON l2_memory(project)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_l2_time ON l2_memory(created_at DESC)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_l2_status ON l2_memory(status)")
            # 轻量知识图谱
            conn.execute("""
                CREATE TABLE IF NOT EXISTS knowledge_graph (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    concept TEXT NOT NULL,
                    related_concept TEXT NOT NULL,
                    relation_type TEXT DEFAULT 'co_occurrence',
                    weight REAL DEFAULT 1.0,
                    source_id INTEGER REFERENCES l2_memory(id),
                    created_at TEXT DEFAULT (datetime('now', 'localtime'))
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_kg_concept ON knowledge_graph(concept)")
            conn.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_kg_pair 
                           ON knowledge_graph(concept, related_concept)""")
            conn.commit()

    def validate_experience(self, tag, title, content):
        if tag not in VALID_TAGS:
            return False, f"标签 '{tag}' 无效，允许: {', '.join(sorted(VALID_TAGS))}"
        if not title or len(title.strip()) < 3:
            return False, "标题太短（至少3字符）"
        if not content or len(content.strip()) < 10:
            return False, "内容太短（至少10字符）"
        with sqlite3.connect(L2_DB) as conn:
            similar = conn.execute(
                "SELECT id, title FROM l2_memory WHERE tag=? AND title LIKE ?",
                (tag, f"%{title.strip()}%")).fetchall()
            if similar:
                return False, f"已存在相似经验: [{similar[0][1]}] (id={similar[0][0]})"
        return True, ""

    def add_experience(self, tag, title, content, context=None,
                      project=None, source_session=None, severity="medium"):
        valid, error = self.validate_experience(tag, title, content)
        if not valid:
            return {"success": False, "error": error}
        with sqlite3.connect(L2_DB) as conn:
            cur = conn.execute("""
                INSERT INTO l2_memory (tag, title, content, context, project, source_session, severity)
                VALUES (?,?,?,?,?,?,?)
            """, (tag, title.strip(), content.strip(), context, project, source_session, severity))
            exp_id = cur.lastrowid
            self._update_graph_from_experience(conn, exp_id, title, content)
            conn.commit()
        return {"success": True, "id": exp_id}

    def add_experiences_batch(self, experiences):
        results = []
        with sqlite3.connect(L2_DB) as conn:
            for exp in experiences:
                try:
                    cur = conn.execute("""
                        INSERT INTO l2_memory (tag, title, content, context, project, severity)
                        VALUES (?,?,?,?,?,?)
                    """, (exp.get("tag","insight"), exp.get("title",""), exp.get("content",""),
                          exp.get("context"), exp.get("project"), exp.get("severity","medium")))
                    results.append({"success": True, "id": cur.lastrowid})
                except Exception as e:
                    results.append({"success": False, "error": str(e)})
            conn.commit()
        return results

    def search_experiences(self, query, project=None, tag=None, limit=10, min_score=-2.0):
        with sqlite3.connect(L2_DB) as conn:
            sql = """SELECT l.id, l.tag, l.title, l.content, l.context,
                     l.project, l.severity, l.created_at, l.ref_count,
                     bm25(l2_fts) as score
                     FROM l2_memory l JOIN l2_fts f ON l.id = f.rowid
                     WHERE l2_fts MATCH ? AND l.status='active'"""
            params = [query]
            if project:
                sql += " AND l.project=?"
                params.append(project)
            if tag:
                sql += " AND l.tag=?"
                params.append(tag)
            sql += " AND score>=? ORDER BY score LIMIT ?"
            params.extend([min_score, limit])
            return [self._row_to_experience(r) for r in conn.execute(sql, params).fetchall()]

    def get_experiences_by_tag(self, tag, limit=20):
        with sqlite3.connect(L2_DB) as conn:
            return [self._row_to_experience(r) for r in conn.execute("""
                SELECT id, tag, title, content, context, project, severity, created_at, ref_count
                FROM l2_memory WHERE tag=? AND status='active' ORDER BY created_at DESC LIMIT ?
            """, (tag, limit)).fetchall()]

    def touch_experience(self, exp_id):
        with sqlite3.connect(L2_DB) as conn:
            conn.execute("""UPDATE l2_memory SET ref_count=ref_count+1,
                           last_referenced=datetime('now','localtime') WHERE id=?""", (exp_id,))
            conn.commit()

    def get_stats(self):
        stats = {}
        with sqlite3.connect(SESSIONS_DB) as conn:
            stats["sessions"] = (conn.execute("SELECT COUNT(*) FROM sessions_v2").fetchone() or (0,))[0]
        with sqlite3.connect(L2_DB) as conn:
            for tag in VALID_TAGS:
                stats[f"l2_{tag}"] = (conn.execute(
                    "SELECT COUNT(*) FROM l2_memory WHERE tag=? AND status='active'", (tag,)
                ).fetchone() or (0,))[0]
            stats["l2_total"] = (conn.execute(
                "SELECT COUNT(*) FROM l2_memory WHERE status='active'"
            ).fetchone() or (0,))[0]
            stats["graph_edges"] = (conn.execute(
                "SELECT COUNT(*) FROM knowledge_graph"
            ).fetchone() or (0,))[0]
            stats["graph_nodes"] = (conn.execute(
                "SELECT COUNT(DISTINCT concept) FROM knowledge_graph"
            ).fetchone() or (0,))[0]
        return stats

    def _update_graph_from_experience(self, conn, exp_id, title, content):
        text = f"{title} {content}"
        chinese = re.findall(r'[\u4e00-\u9fff]{2,6}', text)
        english = re.findall(r'[a-zA-Z]{3,}', text)
        keywords = list(set(chinese + english))[:10]
        for i, kw1 in enumerate(keywords):
            for kw2 in keywords[i+1:]:
                conn.execute("""
                    INSERT INTO knowledge_graph (concept, related_concept, source_id, weight)
                    VALUES (?,?,?,1.0)
                    ON CONFLICT(concept, related_concept) DO UPDATE SET weight=weight+1.0
                """, (kw1, kw2, exp_id))

    def search_graph(self, concept, depth=1, limit=15):
        with sqlite3.connect(L2_DB) as conn:
            rows = conn.execute("""
                SELECT DISTINCT CASE WHEN concept=? THEN related_concept ELSE concept END as node,
                       weight, relation_type
                FROM knowledge_graph WHERE concept=? OR related_concept=?
                ORDER BY weight DESC LIMIT ?
            """, (concept, concept, concept, limit)).fetchall()
            results = []
            seen = set()
            for r in rows:
                if r[0] not in seen:
                    results.append({"concept": r[0], "weight": r[1], "relation": r[2]})
                    seen.add(r[0])
            return results

    def dedup_experiences(self):
        with sqlite3.connect(L2_DB) as conn:
            rows = conn.execute(
                "SELECT id, tag, title FROM l2_memory WHERE status='active'").fetchall()
            to_deprecate = []
            seen = {}
            for r in rows:
                eid, tag, title = r
                key = f"{tag}:{title.strip().lower()}"
                if key in seen:
                    to_deprecate.append(eid)
                else:
                    seen[key] = eid
            for eid in to_deprecate:
                conn.execute("UPDATE l2_memory SET status='deprecated' WHERE id=?", (eid,))
            conn.commit()
            return len(to_deprecate)

    def _row_to_experience(self, row):
        return {
            "id": row[0], "tag": row[1], "title": row[2],
            "content": row[3], "context": row[4], "project": row[5],
            "severity": row[6], "created_at": row[7],
            "ref_count": row[8], "score": row[9] if len(row) > 9 else 0,
        }


if __name__ == "__main__":
    db = MemoryDB()
    stats = db.get_stats()
    print("记忆系统统计:")
    for k, v in stats.items():
        print(f"  {k}: {v}")
