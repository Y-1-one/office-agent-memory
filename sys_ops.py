#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
sys_ops.py — 系统运维工具集
用途：将 AI 技能体系中高频重复的"读文件→分析→输出报告"流程脚本化，
      减少每次执行时的 token 消耗（输入侧）。
版本：v1.4.0 | 2026-06-19

命令列表：
  python sys_ops.py skill-save [-m MESSAGE]         保存系统层到Git
  python sys_ops.py skill-history [-n N]            查看Git历史
  python sys_ops.py skill-rollback [TARGET]          回退到指定版本
  python sys_ops.py load-context [--project NAME]   冷记忆加载（含智能检索+任务状态检查）
  python sys_ops.py auto-filing [--dry-run]          定时归档
  python sys_ops.py health-check                     系统健康巡检
  python sys_ops.py task-begin --name N [--task T] [--desc D]  任务开始
  python sys_ops.py task-end --name N [--task T]                任务完成
  python sys_ops.py task-status                                 查看任务状态
  python sys_ops.py sync-index [--project NAME]      索引日期同步
  python sys_ops.py check-hot-memory                 热记忆容量检查
  python sys_ops.py validate-paths [--project NAME]  文件索引路径校验
  python sys_ops.py restore-skills                   灾备恢复
  python sys_ops.py backup-skills                    技能备份（全部技能+上传队列）
  python sys_ops.py memory-stats                    记忆数据库统计
  python sys_ops.py memory-search "查询词"           搜索L2经验库
  python sys_ops.py disaster-backup                  统一灾备（技能+记忆+打包）
  python sys_ops.py memory-prune [--days N] [--execute] [--all]  记忆遗忘扫描
"""

import os
import sys
import re
import json
import hashlib
import shutil
import send2trash
import argparse
import subprocess
from datetime import datetime
from pathlib import Path

# ============================================================
# 常量
# ============================================================
BASE = r"D:\use for something\Lingxi Data"
MEMORY_DIR = os.path.join(BASE, "系统", "记忆")
INDEX_FILE = os.path.join(MEMORY_DIR, "_索引.md")
REGISTRY_FILE = os.path.join(MEMORY_DIR, "系统级", "项目注册表.md")
PROTO_FILE = os.path.join(MEMORY_DIR, "memory-protocol.md")

SKILLS_DIR = os.path.join(
    os.environ.get("APPDATA", ""),
    "WPS 灵犀", "serverdir", "skills"
)

CUSTOM_SKILLS = [
    "filing", "memory-manager", "browser-unified",
    "system-audit", "thesis-assistant"
]

BACKUP_DIR = os.path.join(BASE, "系统", "技能备份")
DISASTER_PACK_DIR = os.path.join(BASE, "系统", "灾备包")
MEMORY_DB_DIR = os.path.join(BASE, "系统", "记忆", "db")
TASK_STATUS_FILE = os.path.join(BASE, "系统", "_task_status.json")
TASK_TIMEOUT_HOURS = 2  # 子任务超时阈值（小时）

# 云端上传队列文件路径（由 backup-skills 生成，AI 读取后调用 manage_skills）
CLOUD_UPLOAD_SKILLS_FILE = os.path.join(BACKUP_DIR, ".upload_queue.json")

# ============================================================
# Git 版本管理
# ============================================================
GIT_DIR = BASE  # Lingxi Data 根目录（全项目版本管理）

def _git(*args):
    """在 GIT_DIR 下执行 git 命令，返回 (returncode, stdout, stderr)"""
    result = subprocess.run(
        ["git"] + list(args),
        cwd=GIT_DIR, capture_output=True, text=True
    )
    return result.returncode, result.stdout.strip(), result.stderr.strip()

def _git_has_changes():
    """检查是否有未提交的变更，返回 (bool, summary_str)"""
    rc, out, _ = _git("status", "--porcelain")
    if rc != 0 or not out:
        return False, ""
    lines = [l for l in out.splitlines() if l.strip()]
    modified = sum(1 for l in lines if l[0] in 'MA ' or l[1] in 'MA')
    deleted = sum(1 for l in lines if l[0] == 'D')
    untracked = sum(1 for l in lines if l[0] == '?')
    summary = f"{modified} 修改, {deleted} 删除, {untracked} 新增"
    return True, summary

# ============================================================
# 工具函数
# ============================================================
def read_file(path, encoding='utf-8'):
    try:
        with open(path, encoding=encoding) as f:
            return f.read()
    except (FileNotFoundError, UnicodeDecodeError, PermissionError):
        return None

def write_file(path, content, encoding='utf-8'):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding=encoding) as f:
        f.write(content)

def file_hash(path):
    h = hashlib.md5()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(8192), b''):
            h.update(chunk)
    return h.hexdigest()[:8]

def parse_registry():
    """解析项目注册表"""
    content = read_file(REGISTRY_FILE)
    if not content:
        return []
    projects = []
    in_table = False
    headers = []
    for line in content.splitlines():
        s = line.strip()
        if s.startswith('|') and '规范名称' in s:
            in_table = True
            headers = [c.strip() for c in s.split('|')[1:-1]]
            continue
        if s.startswith('|') and '---' in s:
            continue
        if in_table and s.startswith('|'):
            cells = [c.strip() for c in s.split('|')[1:-1]]
            if len(cells) >= len(headers):
                proj = dict(zip(headers, cells))
                name = proj.get('规范名称', '')
                if name and name not in ('规范名称', '待填充', '（待填充）'):
                    projects.append(proj)
        if s.startswith('## ') and not s.startswith('## 活跃'):
            in_table = False
    return projects

def extract_paths_from_index(content):
    """从文件索引内容中提取所有 Windows 绝对路径"""
    paths = []
    if not content:
        return paths
    for line in content.splitlines():
        cells = line.split('|')
        for cell in cells:
            cell = cell.strip()
            if ':' in cell and ('\\' in cell or '/' in cell):
                # 清理 markdown 格式符号
                cell = re.sub(r'[*`\[\]]', '', cell)
                # 验证路径格式
                if re.match(r'^[A-Za-z]:[\\\/]', cell) and len(cell) > 5:
                    if os.path.exists(cell):
                        paths.append(cell)
                    else:
                        paths.append(cell)  # 仍记录，标记为失效
    return paths

# ============================================================
# 命令实现
# ============================================================

def cmd_load_context(project_filter=None):
    """冷记忆加载：输出结构化摘要"""
    lines = []
    lines.append("=" * 60)
    lines.append(f"冷记忆上下文加载 | {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    lines.append("=" * 60)

    projects = parse_registry()
    active = [p for p in projects if p.get('状态') == '进行中']
    if project_filter:
        active = [p for p in active if project_filter in p.get('规范名称', '')]

    lines.append(f"\n注册表: 活跃 {len(active)} / 全部 {len(projects)}")
    lines.append(f"{'名称':<18} {'状态':<6} {'最近动态'}")
    lines.append("-" * 60)

    for proj in active:
        name = proj['规范名称']
        mem_dir = os.path.join(MEMORY_DIR, "项目级", name)
        hint = proj.get('说明', '')[:35]
        
        if os.path.isdir(mem_dir):
            # 提取决策日志最后一条
            decision = read_file(os.path.join(mem_dir, '决策日志.md'))
            recent = ""
            if decision:
                for l in reversed(decision.splitlines()):
                    l = l.strip()
                    if l and not l.startswith('#') and not l.startswith('|') and not l.startswith('-'):
                        recent = l[:35]
                        break
            if recent:
                hint = recent
        lines.append(f"{name:<18} {proj.get('状态',''):<6} {hint}")

    lines.append(f"\n--- 项目冷记忆 ---")
    for proj in active:
        name = proj['规范名称']
        mem_dir = os.path.join(MEMORY_DIR, "项目级", name)
        if not os.path.isdir(mem_dir):
            lines.append(f"\n[{name}] 冷记忆目录不存在")
            continue
        lines.append(f"\n[{name}]")
        for sf in ['决策日志.md', '对话记录.md', '文件索引.md']:
            fpath = os.path.join(mem_dir, sf)
            content = read_file(fpath)
            if content:
                row_count = len(content.splitlines())
                # 最近2条非空非标题行
                non_empty = [l.strip() for l in content.splitlines()
                           if l.strip() and not l.startswith('#')]
                recent = non_empty[-2:] if len(non_empty) >= 2 else non_empty
                lines.append(f"  {sf} ({row_count}行)")
                for r in recent:
                    lines.append(f"    {r[:90]}")
            else:
                lines.append(f"  {sf} (空)")

    # 智能检索：从 L2 经验库中搜索相关经验
    db_module = os.path.join(MEMORY_DB_DIR, "smart_search.py")
    if os.path.exists(db_module):
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location("smart_search", db_module)
            smod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(smod)
            
            has_exp = False
            for proj in active:
                name = proj['规范名称']
                context = smod.get_relevant_context(name, project=name)
                if context and context["found"] > 0:
                    if not has_exp:
                        lines.append("\n--- L2 经验检索 ---")
                        has_exp = True
                    lines.append(f"\n[{name}] 相关经验 ({context['found']}条)")
                    for exp in context["experiences"]:
                        tag_label = {"trap":"陷阱","defect":"缺陷","quality":"优质",
                                    "code":"代码","pre_check":"检查","workflow":"流程","insight":"发现"}
                        label = tag_label.get(exp["tag"], exp["tag"])
                        lines.append(f"  [{label}] {exp['title']}")
                        lines.append(f"    {exp['content'][:80]}")
            
            if not has_exp:
                lines.append("\n--- L2 经验检索 ---")
                lines.append("  （经验库暂无相关经验）")
        except Exception as e:
            lines.append("\n--- L2 经验检索 ---")
            lines.append(f"  检索异常: {e}")
    else:
        lines.append("\n--- L2 经验检索 ---")
        lines.append("  （smart_search.py 未安装）")

    # --- 任务状态自动检查 ---
    lines.append("\n--- 任务状态 ---")
    ts_path = TASK_STATUS_FILE
    if os.path.exists(ts_path):
        try:
            ts_data = json.loads(read_file(ts_path) or "{}")
            projects_list = ts_data.get("projects", [])
            active_proj = [p for p in projects_list if p.get("status") == "working"]
            total_active = len(active_proj)
            total_working_tasks = 0
            timeout_warnings = []
            unmarked_warnings = []

            now = datetime.now()
            for proj in active_proj:
                proj_name = proj.get("project_name", "?")
                tasks = proj.get("tasks", [])
                working_tasks = [t for t in tasks if t.get("status") == "working"]
                total_working_tasks += len(working_tasks)
                completed_tasks = [t for t in tasks if t.get("status") == "completed"]

                if not tasks:
                    # 项目无子任务，检查项目本身是否超时
                    started = proj.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] 进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                for t in working_tasks:
                    started = t.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] {t.get('task_name','')} "
                                    f"进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                # 所有子任务完成但项目未标记 completed
                if tasks and all(t.get("status") == "completed" for t in tasks) \
                        and proj.get("status") == "working":
                    unmarked_warnings.append(
                        f"  [{proj_name}] 所有子任务已完成，但项目未标记 completed")

            lines.append(f"活跃 {total_active} 个项目，{total_working_tasks} 个进行中子任务")

            if active_proj:
                for proj in active_proj:
                    proj_name = proj.get("project_name", "?")
                    started = proj.get("started_at", "")
                    started_str = ""
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            started_str = start_dt.strftime("%H:%M")
                        except (ValueError, TypeError):
                            started_str = started[:5] if started else ""
                    lines.append(f"\n  [{proj_name}] working（开始于 {started_str}）")
                    for t in proj.get("tasks", []):
                        tname = t.get("task_name", "?")
                        tstatus = t.get("status", "?")
                        tstarted = t.get("started_at", "")
                        tcompleted = t.get("completed_at", "")
                        ts_str = ""
                        if tstarted:
                            try:
                                ts_str = datetime.fromisoformat(tstarted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                ts_str = tstarted[:5] if tstarted else ""
                        tc_str = ""
                        if tcompleted:
                            try:
                                tc_str = datetime.fromisoformat(tcompleted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                tc_str = tcompleted[:5] if tcompleted else ""
                        if tstatus == "completed":
                            lines.append(f"    ├─ [{tname}] completed（{ts_str}-{tc_str}）")
                        elif tstatus == "working":
                            elapsed = ""
                            if tstarted:
                                try:
                                    start_dt = datetime.fromisoformat(tstarted)
                                    mins = int((now - start_dt).total_seconds() / 60)
                                    elapsed = f"，已 {mins} 分钟"
                                except (ValueError, TypeError):
                                    pass
                            lines.append(f"    ├─ [{tname}] working（{ts_str} 至今{elapsed}）")
                        else:
                            lines.append(f"    └─ [{tname}] {tstatus}")

            if timeout_warnings:
                lines.append("\n⚠ 超时警告：")
                for w in timeout_warnings:
                    lines.append(w)

            if unmarked_warnings:
                lines.append("\n⚠ 未标记完成：")
                for w in unmarked_warnings:
                    lines.append(w)

            if active_proj or timeout_warnings or unmarked_warnings:
                lines.append("\n灵犀：上述项目仍在进行中，继续执行前请先更新任务标记。")
                lines.append("  子任务完成 → python sys_ops.py task-end --name \"...\" --task \"...\"")
                lines.append("  项目完成 → python sys_ops.py task-end --name \"...\"")
            else:
                lines.append("无活跃项目。")

        except (json.JSONDecodeError, KeyError) as e:
            lines.append(f"状态文件解析异常: {e}")
    else:
        lines.append("状态文件不存在（_task_status.json）")

    # --- 未注册项目检测 ---
    report = "\n".join(lines)
    print(report)
    return report


def _detect_version_group(filename, target_dir):
    """在目标目录中查找与 filename 同描述的文件群组，返回最高版本号。
    
    同描述 = 去掉版本号后缀（_V1, _V2, _V1.0 等）后名称相同。
    无版本号后缀的文件视为 V1。
    返回 (核心描述_不含版本号, 最高版本号整数)。
    如果目标目录无任何同描述文件，返回 (原始名称_不含扩展名的stem, 0)。
    """
    name_part, ext_part = os.path.splitext(filename)
    # 尝试从 filename 本身剥离版本号，得到"描述核心"
    m = re.match(r'^(.+?)(?:_V\d+(?:\.\d+)?)?$', name_part)
    if m:
        core = m.group(1)
    else:
        core = name_part
    
    max_ver = 0
    if os.path.isdir(target_dir):
        for existing in os.listdir(target_dir):
            e_name, e_ext = os.path.splitext(existing)
            if e_ext != ext_part:
                continue
            e_match = re.match(r'^(.+?)(?:_V(\d+)(?:\.\d+)?)?$', e_name)
            if not e_match:
                continue
            if e_match.group(1) == core:
                ver_str = e_match.group(2)
                ver = int(ver_str) if ver_str else 1
                max_ver = max(max_ver, ver)
    return core, max_ver


def cmd_auto_filing(dry_run=False):
    """Filing 模式 B：扫描临时目录，自动迁移"""
    lines = []
    lines.append("=" * 60)
    lines.append(f"Filing B | {datetime.now().strftime('%Y-%m-%d %H:%M')} | "
                 f"{'DRY-RUN' if dry_run else 'LIVE'}")
    lines.append("=" * 60)

    projects = parse_registry()
    active = [p for p in projects if p.get('状态') == '进行中']

    temp_dirs = []
    for item in os.listdir(BASE):
        item_path = os.path.join(BASE, item)
        if os.path.isdir(item_path) and re.match(r'\d{8}-\d{2}-\d{2}-\d{2}-\d+', item):
            temp_dirs.append(item_path)

    if not temp_dirs:
        lines.append("无临时会话目录。")
        print("\n".join(lines))
        return "\n".join(lines)

    stats = {"migrated": [], "skipped": [], "failed": [], "cleaned": []}
    ignore_ext = {'.pyc', '.pyo', '.tmp', '.temp', '.log', '.part', '.crdownload',
                '.spec', '.toc', '.pkg', '.map', '.lock'}
    ignore_names = {'desktop.ini'}
    ignore_dirs = {'__pycache__', 'node_modules', '.git', 'venv', '.venv', 'env',
                   'build', 'build2', 'dist', 'target', 'out'}

    for temp_dir in sorted(temp_dirs):
        dir_name = os.path.basename(temp_dir)
        files = []
        for root, dirs, filenames in os.walk(temp_dir):
            dirs[:] = [d for d in dirs if d not in ignore_dirs]
            for f in filenames:
                fpath = os.path.join(root, f)
                if (os.path.splitext(f)[1] not in ignore_ext
                    and f not in ignore_names
                    and os.path.getsize(fpath) > 0):
                    files.append(fpath)
        if not files:
            if not dry_run:
                try:
                    os.rmdir(temp_dir)
                    stats["cleaned"].append(dir_name)
                except OSError:
                    pass
            continue

        for fpath in files:
            fname = os.path.basename(fpath)
            # 匹配项目
            matched = None
            for proj in active:
                if proj['规范名称'] in fname:
                    matched = proj
                    break
            if not matched and ('AI HOT' in fname or 'aihot' in fname.lower()):
                matched = next((p for p in active if '每日推送' in p['规范名称']), None)
            if not matched:
                stats["skipped"].append({"file": fname, "dir": dir_name, "reason": "无法匹配项目"})
                continue

            target_dir = os.path.join(BASE, matched['文件目录'])
            name_part, ext_part = os.path.splitext(fname)
            target_path = os.path.join(target_dir, fname)
            ver = ""

            # 版本冲突检测：查找同描述文件群组的最高版本号
            core, max_ver = _detect_version_group(fname, target_dir)
            if max_ver == 0:
                # 目标无任何同描述文件，直接迁移
                target_path = os.path.join(target_dir, fname)
            else:
                # 已有同描述文件，检查是否完全重复
                exact_path = os.path.join(target_dir, fname)
                if os.path.exists(exact_path) and file_hash(fpath) == file_hash(exact_path):
                    stats["skipped"].append({"file": fname, "dir": dir_name, "reason": "重复"})
                    continue
                # 检查最新版本是否内容相同
                latest_path = os.path.join(target_dir, f"{core}_V{max_ver}{ext_part}")
                if os.path.exists(latest_path) and file_hash(fpath) == file_hash(latest_path):
                    stats["skipped"].append({"file": fname, "dir": dir_name, "reason": f"与V{max_ver}重复"})
                    continue
                # 内容不同 → 版本号递增
                new_ver = max_ver + 1
                target_path = os.path.join(target_dir, f"{core}_V{new_ver}{ext_part}")
                ver = f" (V{new_ver})"

            if dry_run:
                stats["migrated"].append({"file": fname, "target": matched['规范名称'], "ver": ver})
            else:
                try:
                    os.makedirs(target_dir, exist_ok=True)
                    shutil.move(fpath, target_path)
                    stats["migrated"].append({"file": fname, "target": matched['规范名称'], "ver": ver})
                except Exception as e:
                    stats["failed"].append({"file": fname, "reason": str(e)})

    lines.append(f"扫描 {len(temp_dirs)} 个目录")
    lines.append(f"迁移 {len(stats['migrated'])} | 跳过 {len(stats['skipped'])} | "
                 f"失败 {len(stats['failed'])} | 清理 {len(stats['cleaned'])}")

    # Git 同步: 系统层自动提交
    if not dry_run and stats['migrated']:
        has_changes, status_msg = _git_has_changes()
        if has_changes:
            _git("add", "-A")
            ts = datetime.now().strftime('%Y-%m-%d')
            msg = f"归档(auto-filing {ts}): 迁移{len(stats['migrated'])}个文件"
            rc, out, err = _git("commit", "-m", msg)
            if rc == 0:
                rc2, hash_out, _ = _git("log", "--oneline", "-1")
                lines.append(f"Git: {hash_out.strip()}")
            else:
                lines.append(f"Git 提交失败: {err}")
        else:
            lines.append("Git: 无变更")

    # Git 检测: 项目级独立仓库（仅记录，不自动操作）
    project_git_warnings = []
    for proj in active:
        proj_dir = os.path.join(BASE, proj['文件目录'])
        if os.path.isdir(os.path.join(proj_dir, '.git')):
            result = subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=proj_dir, capture_output=True, text=True
            )
            if result.returncode == 0 and result.stdout.strip():
                n = len([l for l in result.stdout.strip().splitlines() if l.strip()])
                project_git_warnings.append(f"{proj['规范名称']} ({n}个未提交)")
    if project_git_warnings:
        lines.append(f"项目级 git 待同步: {', '.join(project_git_warnings)}")

    if stats["migrated"]:
        lines.append("\n迁移明细:")
        for m in stats["migrated"]:
            lines.append(f"  {m['file']} → {m['target']}{m['ver']}")
    if stats["skipped"]:
        lines.append(f"\n跳过 {len(stats['skipped'])} 个")
    if stats["failed"]:
        lines.append(f"\n失败 {len(stats['failed'])} 个")

    # --- 任务状态自动检查 ---
    lines.append("\n--- 任务状态 ---")
    ts_path = TASK_STATUS_FILE
    if os.path.exists(ts_path):
        try:
            ts_data = json.loads(read_file(ts_path) or "{}")
            projects_list = ts_data.get("projects", [])
            active_proj = [p for p in projects_list if p.get("status") == "working"]
            total_active = len(active_proj)
            total_working_tasks = 0
            timeout_warnings = []
            unmarked_warnings = []

            now = datetime.now()
            for proj in active_proj:
                proj_name = proj.get("project_name", "?")
                tasks = proj.get("tasks", [])
                working_tasks = [t for t in tasks if t.get("status") == "working"]
                total_working_tasks += len(working_tasks)
                completed_tasks = [t for t in tasks if t.get("status") == "completed"]

                if not tasks:
                    # 项目无子任务，检查项目本身是否超时
                    started = proj.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] 进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                for t in working_tasks:
                    started = t.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] {t.get('task_name','')} "
                                    f"进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                # 所有子任务完成但项目未标记 completed
                if tasks and all(t.get("status") == "completed" for t in tasks) \
                        and proj.get("status") == "working":
                    unmarked_warnings.append(
                        f"  [{proj_name}] 所有子任务已完成，但项目未标记 completed")

            lines.append(f"活跃 {total_active} 个项目，{total_working_tasks} 个进行中子任务")

            if active_proj:
                for proj in active_proj:
                    proj_name = proj.get("project_name", "?")
                    started = proj.get("started_at", "")
                    started_str = ""
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            started_str = start_dt.strftime("%H:%M")
                        except (ValueError, TypeError):
                            started_str = started[:5] if started else ""
                    lines.append(f"\n  [{proj_name}] working（开始于 {started_str}）")
                    for t in proj.get("tasks", []):
                        tname = t.get("task_name", "?")
                        tstatus = t.get("status", "?")
                        tstarted = t.get("started_at", "")
                        tcompleted = t.get("completed_at", "")
                        ts_str = ""
                        if tstarted:
                            try:
                                ts_str = datetime.fromisoformat(tstarted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                ts_str = tstarted[:5] if tstarted else ""
                        tc_str = ""
                        if tcompleted:
                            try:
                                tc_str = datetime.fromisoformat(tcompleted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                tc_str = tcompleted[:5] if tcompleted else ""
                        if tstatus == "completed":
                            lines.append(f"    ├─ [{tname}] completed（{ts_str}-{tc_str}）")
                        elif tstatus == "working":
                            elapsed = ""
                            if tstarted:
                                try:
                                    start_dt = datetime.fromisoformat(tstarted)
                                    mins = int((now - start_dt).total_seconds() / 60)
                                    elapsed = f"，已 {mins} 分钟"
                                except (ValueError, TypeError):
                                    pass
                            lines.append(f"    ├─ [{tname}] working（{ts_str} 至今{elapsed}）")
                        else:
                            lines.append(f"    └─ [{tname}] {tstatus}")

            if timeout_warnings:
                lines.append("\n⚠ 超时警告：")
                for w in timeout_warnings:
                    lines.append(w)

            if unmarked_warnings:
                lines.append("\n⚠ 未标记完成：")
                for w in unmarked_warnings:
                    lines.append(w)

            if active_proj or timeout_warnings or unmarked_warnings:
                lines.append("\n灵犀：上述项目仍在进行中，继续执行前请先更新任务标记。")
                lines.append("  子任务完成 → python sys_ops.py task-end --name \"...\" --task \"...\"")
                lines.append("  项目完成 → python sys_ops.py task-end --name \"...\"")
            else:
                lines.append("无活跃项目。")

        except (json.JSONDecodeError, KeyError) as e:
            lines.append(f"状态文件解析异常: {e}")
    else:
        lines.append("状态文件不存在（_task_status.json）")

    report = "\n".join(lines)
    print(report)
    return report


def cmd_health_check():
    """系统健康巡检"""
    lines = []
    lines.append("=" * 60)
    lines.append(f"系统巡检 | {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    lines.append("=" * 60)

    passed = failed = warned = 0
    def chk(name, ok, detail=""):
        nonlocal passed, failed, warned
        if ok is True:
            s, passed = "PASS", passed + 1
        elif ok is False:
            s, failed = "FAIL", failed + 1
        else:
            s, warned = "WARN", warned + 1
        lines.append(f"  [{s}] {name}")
        if detail:
            lines.append(f"         {detail}")

    # A. 记忆体系
    lines.append("\nA. 记忆体系")
    chk("A1 索引文件", read_file(INDEX_FILE) is not None)
    chk("A2 注册表", read_file(REGISTRY_FILE) is not None,
        f"{len(parse_registry())} 个项目")
    chk("A3 协议文件", read_file(PROTO_FILE) is not None)

    projects = parse_registry()
    missing_file = [p['规范名称'] for p in projects
                    if not os.path.isdir(os.path.join(BASE, p['文件目录']))]
    chk("A4 注册表↔文件目录", len(missing_file) == 0,
        f"缺失: {missing_file}" if missing_file else "一致")

    missing_mem = [p['规范名称'] for p in projects
                   if not os.path.isdir(os.path.join(MEMORY_DIR, "项目级", p['规范名称']))]
    chk("A5 冷记忆目录", len(missing_mem) == 0,
        f"缺失: {missing_mem}" if missing_mem else "齐全")

    missing_std = []
    for p in projects:
        md = os.path.join(MEMORY_DIR, "项目级", p['规范名称'])
        if os.path.isdir(md):
            for sf in ['决策日志.md', '对话记录.md', '文件索引.md']:
                if not os.path.exists(os.path.join(md, sf)):
                    missing_std.append(f"{p['规范名称']}/{sf}")
    chk("A6 标准三文件", len(missing_std) == 0,
        f"缺失 {len(missing_std)} 个" if missing_std else "齐全")

    idx_age = (datetime.now().timestamp() - os.path.getmtime(INDEX_FILE)) / 86400
    chk("A7 索引时效", idx_age <= 14, f"{idx_age:.0f} 天前更新")

    # B. 文件体系
    lines.append("\nB. 文件体系")
    base_dirs = ['项目', '归档', '系统']
    chk("B1 三级目录", all(os.path.isdir(os.path.join(BASE, d)) for d in base_dirs))
    chk("B2 模板库", os.path.isdir(os.path.join(BASE, "系统", "模板")))

    # C. 技能体系
    lines.append("\nC. 技能体系")
    for sk in CUSTOM_SKILLS:
        chk(f"C1 技能/{sk}", os.path.exists(os.path.join(SKILLS_DIR, sk, "SKILL.md")))
    chk("C2 备份目录", os.path.isdir(BACKUP_DIR))
    if os.path.isdir(BACKUP_DIR):
        mismatch = []
        for sk in ['filing', 'memory-manager', 'system-audit']:
            s = os.path.join(SKILLS_DIR, sk, "SKILL.md")
            b = os.path.join(BACKUP_DIR, sk, "SKILL.md")
            if os.path.exists(s) and os.path.exists(b) and file_hash(s) != file_hash(b):
                mismatch.append(sk)
        chk("C3 备份一致性", len(mismatch) == 0,
            f"不一致: {mismatch}" if mismatch else "抽样一致")

    lines.append(f"\n{'='*60}")
    lines.append(f"PASS {passed} | WARN {warned} | FAIL {failed}")
    status = "健康" if failed == 0 and warned == 0 else "需关注" if failed == 0 else f"需修复({failed}项)"
    lines.append(f"状态: {status}")

    # --- 任务状态自动检查 ---
    lines.append("\n--- 任务状态 ---")
    ts_path = TASK_STATUS_FILE
    if os.path.exists(ts_path):
        try:
            ts_data = json.loads(read_file(ts_path) or "{}")
            projects_list = ts_data.get("projects", [])
            active_proj = [p for p in projects_list if p.get("status") == "working"]
            total_active = len(active_proj)
            total_working_tasks = 0
            timeout_warnings = []
            unmarked_warnings = []

            now = datetime.now()
            for proj in active_proj:
                proj_name = proj.get("project_name", "?")
                tasks = proj.get("tasks", [])
                working_tasks = [t for t in tasks if t.get("status") == "working"]
                total_working_tasks += len(working_tasks)
                completed_tasks = [t for t in tasks if t.get("status") == "completed"]

                if not tasks:
                    # 项目无子任务，检查项目本身是否超时
                    started = proj.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] 进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                for t in working_tasks:
                    started = t.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] {t.get('task_name','')} "
                                    f"进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                # 所有子任务完成但项目未标记 completed
                if tasks and all(t.get("status") == "completed" for t in tasks) \
                        and proj.get("status") == "working":
                    unmarked_warnings.append(
                        f"  [{proj_name}] 所有子任务已完成，但项目未标记 completed")

            lines.append(f"活跃 {total_active} 个项目，{total_working_tasks} 个进行中子任务")

            if active_proj:
                for proj in active_proj:
                    proj_name = proj.get("project_name", "?")
                    started = proj.get("started_at", "")
                    started_str = ""
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            started_str = start_dt.strftime("%H:%M")
                        except (ValueError, TypeError):
                            started_str = started[:5] if started else ""
                    lines.append(f"\n  [{proj_name}] working（开始于 {started_str}）")
                    for t in proj.get("tasks", []):
                        tname = t.get("task_name", "?")
                        tstatus = t.get("status", "?")
                        tstarted = t.get("started_at", "")
                        tcompleted = t.get("completed_at", "")
                        ts_str = ""
                        if tstarted:
                            try:
                                ts_str = datetime.fromisoformat(tstarted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                ts_str = tstarted[:5] if tstarted else ""
                        tc_str = ""
                        if tcompleted:
                            try:
                                tc_str = datetime.fromisoformat(tcompleted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                tc_str = tcompleted[:5] if tcompleted else ""
                        if tstatus == "completed":
                            lines.append(f"    ├─ [{tname}] completed（{ts_str}-{tc_str}）")
                        elif tstatus == "working":
                            elapsed = ""
                            if tstarted:
                                try:
                                    start_dt = datetime.fromisoformat(tstarted)
                                    mins = int((now - start_dt).total_seconds() / 60)
                                    elapsed = f"，已 {mins} 分钟"
                                except (ValueError, TypeError):
                                    pass
                            lines.append(f"    ├─ [{tname}] working（{ts_str} 至今{elapsed}）")
                        else:
                            lines.append(f"    └─ [{tname}] {tstatus}")

            if timeout_warnings:
                lines.append("\n⚠ 超时警告：")
                for w in timeout_warnings:
                    lines.append(w)

            if unmarked_warnings:
                lines.append("\n⚠ 未标记完成：")
                for w in unmarked_warnings:
                    lines.append(w)

            if active_proj or timeout_warnings or unmarked_warnings:
                lines.append("\n灵犀：上述项目仍在进行中，继续执行前请先更新任务标记。")
                lines.append("  子任务完成 → python sys_ops.py task-end --name \"...\" --task \"...\"")
                lines.append("  项目完成 → python sys_ops.py task-end --name \"...\"")
            else:
                lines.append("无活跃项目。")

        except (json.JSONDecodeError, KeyError) as e:
            lines.append(f"状态文件解析异常: {e}")
    else:
        lines.append("状态文件不存在（_task_status.json）")

    report = "\n".join(lines)
    print(report)
    return report


def cmd_sync_index():
    """同步 _索引.md 的最后更新日期（基于实际文件修改时间）"""
    lines = []
    lines.append("=" * 60)
    lines.append(f"索引日期同步 | {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    lines.append("=" * 60)

    content = read_file(INDEX_FILE)
    if not content:
        print("索引文件不存在")
        return

    projects = parse_registry()
    updated = []

    for proj in projects:
        name = proj['规范名称']
        mem_dir = os.path.join(MEMORY_DIR, "项目级", name)
        if not os.path.isdir(mem_dir):
            continue
        for sf in ['决策日志.md', '对话记录.md', '文件索引.md']:
            fpath = os.path.join(mem_dir, sf)
            if os.path.exists(fpath):
                mtime = datetime.fromtimestamp(os.path.getmtime(fpath))
                date_str = mtime.strftime('%Y-%m-%d')
                # 检查索引中的日期是否过期
                pattern = sf
                # 在索引中查找对应行
                for line in content.splitlines():
                    if name in line and sf.replace('.md', '') in line:
                        # 提取索引中的日期
                        m = re.search(r'(\d{4}-\d{2}-\d{2})\s*$', line.strip())
                        if m:
                            idx_date = m.group(1)
                            if idx_date < date_str:
                                updated.append(f"{name}/{sf}: {idx_date} → {date_str}")
                        break

    if updated:
        lines.append(f"发现 {len(updated)} 个日期需要更新:")
        for u in updated:
            lines.append(f"  {u}")
        lines.append("\n提示: 请在 AI 层面执行 edit_memory 或手动更新索引日期")
    else:
        lines.append("所有日期均为最新，无需同步")

    # --- 任务状态自动检查 ---
    lines.append("\n--- 任务状态 ---")
    ts_path = TASK_STATUS_FILE
    if os.path.exists(ts_path):
        try:
            ts_data = json.loads(read_file(ts_path) or "{}")
            projects_list = ts_data.get("projects", [])
            active_proj = [p for p in projects_list if p.get("status") == "working"]
            total_active = len(active_proj)
            total_working_tasks = 0
            timeout_warnings = []
            unmarked_warnings = []

            now = datetime.now()
            for proj in active_proj:
                proj_name = proj.get("project_name", "?")
                tasks = proj.get("tasks", [])
                working_tasks = [t for t in tasks if t.get("status") == "working"]
                total_working_tasks += len(working_tasks)
                completed_tasks = [t for t in tasks if t.get("status") == "completed"]

                if not tasks:
                    # 项目无子任务，检查项目本身是否超时
                    started = proj.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] 进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                for t in working_tasks:
                    started = t.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] {t.get('task_name','')} "
                                    f"进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                # 所有子任务完成但项目未标记 completed
                if tasks and all(t.get("status") == "completed" for t in tasks) \
                        and proj.get("status") == "working":
                    unmarked_warnings.append(
                        f"  [{proj_name}] 所有子任务已完成，但项目未标记 completed")

            lines.append(f"活跃 {total_active} 个项目，{total_working_tasks} 个进行中子任务")

            if active_proj:
                for proj in active_proj:
                    proj_name = proj.get("project_name", "?")
                    started = proj.get("started_at", "")
                    started_str = ""
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            started_str = start_dt.strftime("%H:%M")
                        except (ValueError, TypeError):
                            started_str = started[:5] if started else ""
                    lines.append(f"\n  [{proj_name}] working（开始于 {started_str}）")
                    for t in proj.get("tasks", []):
                        tname = t.get("task_name", "?")
                        tstatus = t.get("status", "?")
                        tstarted = t.get("started_at", "")
                        tcompleted = t.get("completed_at", "")
                        ts_str = ""
                        if tstarted:
                            try:
                                ts_str = datetime.fromisoformat(tstarted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                ts_str = tstarted[:5] if tstarted else ""
                        tc_str = ""
                        if tcompleted:
                            try:
                                tc_str = datetime.fromisoformat(tcompleted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                tc_str = tcompleted[:5] if tcompleted else ""
                        if tstatus == "completed":
                            lines.append(f"    ├─ [{tname}] completed（{ts_str}-{tc_str}）")
                        elif tstatus == "working":
                            elapsed = ""
                            if tstarted:
                                try:
                                    start_dt = datetime.fromisoformat(tstarted)
                                    mins = int((now - start_dt).total_seconds() / 60)
                                    elapsed = f"，已 {mins} 分钟"
                                except (ValueError, TypeError):
                                    pass
                            lines.append(f"    ├─ [{tname}] working（{ts_str} 至今{elapsed}）")
                        else:
                            lines.append(f"    └─ [{tname}] {tstatus}")

            if timeout_warnings:
                lines.append("\n⚠ 超时警告：")
                for w in timeout_warnings:
                    lines.append(w)

            if unmarked_warnings:
                lines.append("\n⚠ 未标记完成：")
                for w in unmarked_warnings:
                    lines.append(w)

            if active_proj or timeout_warnings or unmarked_warnings:
                lines.append("\n灵犀：上述项目仍在进行中，继续执行前请先更新任务标记。")
                lines.append("  子任务完成 → python sys_ops.py task-end --name \"...\" --task \"...\"")
                lines.append("  项目完成 → python sys_ops.py task-end --name \"...\"")
            else:
                lines.append("无活跃项目。")

        except (json.JSONDecodeError, KeyError) as e:
            lines.append(f"状态文件解析异常: {e}")
    else:
        lines.append("状态文件不存在（_task_status.json）")

    report = "\n".join(lines)
    print(report)
    return report


def cmd_validate_paths(project_filter=None):
    """校验文件索引中的路径是否仍然有效"""
    lines = []
    lines.append("=" * 60)
    lines.append(f"路径校验 | {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    lines.append("=" * 60)

    projects = parse_registry()
    if project_filter:
        projects = [p for p in projects if project_filter in p['规范名称']]

    total_checked = 0
    total_invalid = 0
    invalid_details = []

    for proj in projects:
        name = proj['规范名称']
        idx_path = os.path.join(MEMORY_DIR, "项目级", name, "文件索引.md")
        content = read_file(idx_path)
        if not content:
            continue

        paths = extract_paths_from_index(content)
        for p in paths:
            total_checked += 1
            if not os.path.exists(p):
                total_invalid += 1
                fname = os.path.basename(p)
                invalid_details.append({"project": name, "file": fname, "path": p})

    lines.append(f"项目: {len(projects)} | 检查: {total_checked} | 失效: {total_invalid}")
    if invalid_details:
        lines.append(f"\n失效路径:")
        for d in invalid_details[:20]:
            lines.append(f"  [{d['project']}] {d['file']}")
        if len(invalid_details) > 20:
            lines.append(f"  ... 还有 {len(invalid_details)-20} 条")
    else:
        lines.append("所有路径有效")

    # --- 任务状态自动检查 ---
    lines.append("\n--- 任务状态 ---")
    ts_path = TASK_STATUS_FILE
    if os.path.exists(ts_path):
        try:
            ts_data = json.loads(read_file(ts_path) or "{}")
            projects_list = ts_data.get("projects", [])
            active_proj = [p for p in projects_list if p.get("status") == "working"]
            total_active = len(active_proj)
            total_working_tasks = 0
            timeout_warnings = []
            unmarked_warnings = []

            now = datetime.now()
            for proj in active_proj:
                proj_name = proj.get("project_name", "?")
                tasks = proj.get("tasks", [])
                working_tasks = [t for t in tasks if t.get("status") == "working"]
                total_working_tasks += len(working_tasks)
                completed_tasks = [t for t in tasks if t.get("status") == "completed"]

                if not tasks:
                    # 项目无子任务，检查项目本身是否超时
                    started = proj.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] 进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                for t in working_tasks:
                    started = t.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] {t.get('task_name','')} "
                                    f"进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                # 所有子任务完成但项目未标记 completed
                if tasks and all(t.get("status") == "completed" for t in tasks) \
                        and proj.get("status") == "working":
                    unmarked_warnings.append(
                        f"  [{proj_name}] 所有子任务已完成，但项目未标记 completed")

            lines.append(f"活跃 {total_active} 个项目，{total_working_tasks} 个进行中子任务")

            if active_proj:
                for proj in active_proj:
                    proj_name = proj.get("project_name", "?")
                    started = proj.get("started_at", "")
                    started_str = ""
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            started_str = start_dt.strftime("%H:%M")
                        except (ValueError, TypeError):
                            started_str = started[:5] if started else ""
                    lines.append(f"\n  [{proj_name}] working（开始于 {started_str}）")
                    for t in proj.get("tasks", []):
                        tname = t.get("task_name", "?")
                        tstatus = t.get("status", "?")
                        tstarted = t.get("started_at", "")
                        tcompleted = t.get("completed_at", "")
                        ts_str = ""
                        if tstarted:
                            try:
                                ts_str = datetime.fromisoformat(tstarted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                ts_str = tstarted[:5] if tstarted else ""
                        tc_str = ""
                        if tcompleted:
                            try:
                                tc_str = datetime.fromisoformat(tcompleted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                tc_str = tcompleted[:5] if tcompleted else ""
                        if tstatus == "completed":
                            lines.append(f"    ├─ [{tname}] completed（{ts_str}-{tc_str}）")
                        elif tstatus == "working":
                            elapsed = ""
                            if tstarted:
                                try:
                                    start_dt = datetime.fromisoformat(tstarted)
                                    mins = int((now - start_dt).total_seconds() / 60)
                                    elapsed = f"，已 {mins} 分钟"
                                except (ValueError, TypeError):
                                    pass
                            lines.append(f"    ├─ [{tname}] working（{ts_str} 至今{elapsed}）")
                        else:
                            lines.append(f"    └─ [{tname}] {tstatus}")

            if timeout_warnings:
                lines.append("\n⚠ 超时警告：")
                for w in timeout_warnings:
                    lines.append(w)

            if unmarked_warnings:
                lines.append("\n⚠ 未标记完成：")
                for w in unmarked_warnings:
                    lines.append(w)

            if active_proj or timeout_warnings or unmarked_warnings:
                lines.append("\n灵犀：上述项目仍在进行中，继续执行前请先更新任务标记。")
                lines.append("  子任务完成 → python sys_ops.py task-end --name \"...\" --task \"...\"")
                lines.append("  项目完成 → python sys_ops.py task-end --name \"...\"")
            else:
                lines.append("无活跃项目。")

        except (json.JSONDecodeError, KeyError) as e:
            lines.append(f"状态文件解析异常: {e}")
    else:
        lines.append("状态文件不存在（_task_status.json）")

    report = "\n".join(lines)
    print(report)
    return report


def cmd_restore_skills():
    """从备份恢复自定义技能到安装目录"""
    lines = []
    lines.append("=" * 60)
    lines.append(f"技能恢复 | {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    lines.append("=" * 60)

    if not os.path.isdir(BACKUP_DIR):
        lines.append("备份目录不存在!")
        print("\n".join(lines))
        return "\n".join(lines)

    restored = 0
    for skill in CUSTOM_SKILLS:
        src = os.path.join(BACKUP_DIR, skill)
        dst = os.path.join(SKILLS_DIR, skill)
        if not os.path.isdir(src):
            lines.append(f"  [SKIP] {skill}: 备份不存在")
            continue
        count = 0
        for root, dirs, files in os.walk(src):
            dirs[:] = [d for d in dirs if d != '__pycache__']
            for f in files:
                sf = os.path.join(root, f)
                df = os.path.join(dst, os.path.relpath(sf, src))
                os.makedirs(os.path.dirname(df), exist_ok=True)
                shutil.copy2(sf, df)
                count += 1
        lines.append(f"  [OK] {skill}: {count} 个文件已恢复")
        restored += 1

    lines.append(f"\n恢复完成: {restored}/{len(CUSTOM_SKILLS)} 个技能")
    # --- 任务状态自动检查 ---
    lines.append("\n--- 任务状态 ---")
    ts_path = TASK_STATUS_FILE
    if os.path.exists(ts_path):
        try:
            ts_data = json.loads(read_file(ts_path) or "{}")
            projects_list = ts_data.get("projects", [])
            active_proj = [p for p in projects_list if p.get("status") == "working"]
            total_active = len(active_proj)
            total_working_tasks = 0
            timeout_warnings = []
            unmarked_warnings = []

            now = datetime.now()
            for proj in active_proj:
                proj_name = proj.get("project_name", "?")
                tasks = proj.get("tasks", [])
                working_tasks = [t for t in tasks if t.get("status") == "working"]
                total_working_tasks += len(working_tasks)
                completed_tasks = [t for t in tasks if t.get("status") == "completed"]

                if not tasks:
                    # 项目无子任务，检查项目本身是否超时
                    started = proj.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] 进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                for t in working_tasks:
                    started = t.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] {t.get('task_name','')} "
                                    f"进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                # 所有子任务完成但项目未标记 completed
                if tasks and all(t.get("status") == "completed" for t in tasks) \
                        and proj.get("status") == "working":
                    unmarked_warnings.append(
                        f"  [{proj_name}] 所有子任务已完成，但项目未标记 completed")

            lines.append(f"活跃 {total_active} 个项目，{total_working_tasks} 个进行中子任务")

            if active_proj:
                for proj in active_proj:
                    proj_name = proj.get("project_name", "?")
                    started = proj.get("started_at", "")
                    started_str = ""
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            started_str = start_dt.strftime("%H:%M")
                        except (ValueError, TypeError):
                            started_str = started[:5] if started else ""
                    lines.append(f"\n  [{proj_name}] working（开始于 {started_str}）")
                    for t in proj.get("tasks", []):
                        tname = t.get("task_name", "?")
                        tstatus = t.get("status", "?")
                        tstarted = t.get("started_at", "")
                        tcompleted = t.get("completed_at", "")
                        ts_str = ""
                        if tstarted:
                            try:
                                ts_str = datetime.fromisoformat(tstarted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                ts_str = tstarted[:5] if tstarted else ""
                        tc_str = ""
                        if tcompleted:
                            try:
                                tc_str = datetime.fromisoformat(tcompleted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                tc_str = tcompleted[:5] if tcompleted else ""
                        if tstatus == "completed":
                            lines.append(f"    ├─ [{tname}] completed（{ts_str}-{tc_str}）")
                        elif tstatus == "working":
                            elapsed = ""
                            if tstarted:
                                try:
                                    start_dt = datetime.fromisoformat(tstarted)
                                    mins = int((now - start_dt).total_seconds() / 60)
                                    elapsed = f"，已 {mins} 分钟"
                                except (ValueError, TypeError):
                                    pass
                            lines.append(f"    ├─ [{tname}] working（{ts_str} 至今{elapsed}）")
                        else:
                            lines.append(f"    └─ [{tname}] {tstatus}")

            if timeout_warnings:
                lines.append("\n⚠ 超时警告：")
                for w in timeout_warnings:
                    lines.append(w)

            if unmarked_warnings:
                lines.append("\n⚠ 未标记完成：")
                for w in unmarked_warnings:
                    lines.append(w)

            if active_proj or timeout_warnings or unmarked_warnings:
                lines.append("\n灵犀：上述项目仍在进行中，继续执行前请先更新任务标记。")
                lines.append("  子任务完成 → python sys_ops.py task-end --name \"...\" --task \"...\"")
                lines.append("  项目完成 → python sys_ops.py task-end --name \"...\"")
            else:
                lines.append("无活跃项目。")

        except (json.JSONDecodeError, KeyError) as e:
            lines.append(f"状态文件解析异常: {e}")
    else:
        lines.append("状态文件不存在（_task_status.json）")

    report = "\n".join(lines)
    print(report)
    return report


def cmd_backup_skills():
    """备份全部技能到灾备目录（含本地灾备 + 生成云端上传队列）"""
    lines = []
    lines.append("=" * 60)
    lines.append(f"技能备份 | {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    lines.append("=" * 60)

    total_files = 0
    total_bytes = 0
    backed_up_skills = []
    skipped_skills = []

    # 扫描安装目录下全部技能（不限于 CUSTOM_SKILLS）
    if os.path.isdir(SKILLS_DIR):
        all_skill_names = sorted([
            d for d in os.listdir(SKILLS_DIR)
            if os.path.isdir(os.path.join(SKILLS_DIR, d))
            and os.path.exists(os.path.join(SKILLS_DIR, d, "SKILL.md"))
        ])
    else:
        all_skill_names = []
        lines.append("  [WARN] 技能安装目录不存在，仅备份 CUSTOM_SKILLS")
        all_skill_names = list(CUSTOM_SKILLS)

    lines.append(f"扫描到 {len(all_skill_names)} 个技能")

    for skill in all_skill_names:
        src = os.path.join(SKILLS_DIR, skill)
        dst = os.path.join(BACKUP_DIR, skill)
        if os.path.exists(dst):
            send2trash.send2trash(dst)
        if not os.path.isdir(src):
            skipped_skills.append(skill)
            continue
        count = 0
        for root, dirs, files in os.walk(src):
            dirs[:] = [d for d in dirs if d != '__pycache__']
            for f in files:
                sf = os.path.join(root, f)
                df = os.path.join(dst, os.path.relpath(sf, src))
                os.makedirs(os.path.dirname(df), exist_ok=True)
                if f == 'SKILL.md':
                    # SKILL.md 必须使用 LF 换行（manage_skills 不兼容 CRLF）
                    with open(sf, 'rb') as _rf:
                        raw = _rf.read()
                    raw = raw.replace(b'\r\n', b'\n')
                    with open(df, 'wb') as _wf:
                        _wf.write(raw)
                else:
                    shutil.copy2(sf, df)
                count += 1
                total_bytes += os.path.getsize(df)
        total_files += count
        backed_up_skills.append({"name": skill, "files": count})
        lines.append(f"  [OK] {skill}: {count} 个文件")

    for sk in skipped_skills:
        lines.append(f"  [SKIP] {sk}: 源不存在")

    # 备份记忆数据库
    if os.path.isdir(MEMORY_DB_DIR):
        db_backup = os.path.join(BACKUP_DIR, "记忆db")
        if os.path.exists(db_backup):
            send2trash.send2trash(db_backup)
        count = 0
        for root, dirs, files in os.walk(MEMORY_DB_DIR):
            dirs[:] = [d for d in dirs if d != '__pycache__']
            for f in files:
                sf = os.path.join(root, f)
                df = os.path.join(db_backup, os.path.relpath(sf, MEMORY_DB_DIR))
                os.makedirs(os.path.dirname(df), exist_ok=True)
                shutil.copy2(sf, df)
                count += 1
                total_bytes += os.path.getsize(df)
        total_files += count
        lines.append(f"  [OK] 记忆db: {count} 个文件")

    # 生成云端上传队列（供 AI 调用 manage_skills 使用）
    upload_queue = {
        "timestamp": datetime.now().isoformat(),
        "skills": [s["name"] for s in backed_up_skills]
    }
    os.makedirs(BACKUP_DIR, exist_ok=True)
    write_file(CLOUD_UPLOAD_SKILLS_FILE, json.dumps(upload_queue, ensure_ascii=False, indent=2))

    lines.append(f"\n备份完成: {len(backed_up_skills)} 个技能, {total_files} 个文件, {total_bytes/1024:.1f} KB")
    lines.append(f"备份位置: {BACKUP_DIR}")
    lines.append(f"云端上传队列: {CLOUD_UPLOAD_SKILLS_FILE}")
    lines.append(f"\n⚠ 待执行: manage_skills upload {len(backed_up_skills)} 个技能")
    # --- 任务状态自动检查 ---
    lines.append("\n--- 任务状态 ---")
    ts_path = TASK_STATUS_FILE
    if os.path.exists(ts_path):
        try:
            ts_data = json.loads(read_file(ts_path) or "{}")
            projects_list = ts_data.get("projects", [])
            active_proj = [p for p in projects_list if p.get("status") == "working"]
            total_active = len(active_proj)
            total_working_tasks = 0
            timeout_warnings = []
            unmarked_warnings = []

            now = datetime.now()
            for proj in active_proj:
                proj_name = proj.get("project_name", "?")
                tasks = proj.get("tasks", [])
                working_tasks = [t for t in tasks if t.get("status") == "working"]
                total_working_tasks += len(working_tasks)
                completed_tasks = [t for t in tasks if t.get("status") == "completed"]

                if not tasks:
                    # 项目无子任务，检查项目本身是否超时
                    started = proj.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] 进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                for t in working_tasks:
                    started = t.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] {t.get('task_name','')} "
                                    f"进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                # 所有子任务完成但项目未标记 completed
                if tasks and all(t.get("status") == "completed" for t in tasks) \
                        and proj.get("status") == "working":
                    unmarked_warnings.append(
                        f"  [{proj_name}] 所有子任务已完成，但项目未标记 completed")

            lines.append(f"活跃 {total_active} 个项目，{total_working_tasks} 个进行中子任务")

            if active_proj:
                for proj in active_proj:
                    proj_name = proj.get("project_name", "?")
                    started = proj.get("started_at", "")
                    started_str = ""
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            started_str = start_dt.strftime("%H:%M")
                        except (ValueError, TypeError):
                            started_str = started[:5] if started else ""
                    lines.append(f"\n  [{proj_name}] working（开始于 {started_str}）")
                    for t in proj.get("tasks", []):
                        tname = t.get("task_name", "?")
                        tstatus = t.get("status", "?")
                        tstarted = t.get("started_at", "")
                        tcompleted = t.get("completed_at", "")
                        ts_str = ""
                        if tstarted:
                            try:
                                ts_str = datetime.fromisoformat(tstarted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                ts_str = tstarted[:5] if tstarted else ""
                        tc_str = ""
                        if tcompleted:
                            try:
                                tc_str = datetime.fromisoformat(tcompleted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                tc_str = tcompleted[:5] if tcompleted else ""
                        if tstatus == "completed":
                            lines.append(f"    ├─ [{tname}] completed（{ts_str}-{tc_str}）")
                        elif tstatus == "working":
                            elapsed = ""
                            if tstarted:
                                try:
                                    start_dt = datetime.fromisoformat(tstarted)
                                    mins = int((now - start_dt).total_seconds() / 60)
                                    elapsed = f"，已 {mins} 分钟"
                                except (ValueError, TypeError):
                                    pass
                            lines.append(f"    ├─ [{tname}] working（{ts_str} 至今{elapsed}）")
                        else:
                            lines.append(f"    └─ [{tname}] {tstatus}")

            if timeout_warnings:
                lines.append("\n⚠ 超时警告：")
                for w in timeout_warnings:
                    lines.append(w)

            if unmarked_warnings:
                lines.append("\n⚠ 未标记完成：")
                for w in unmarked_warnings:
                    lines.append(w)

            if active_proj or timeout_warnings or unmarked_warnings:
                lines.append("\n灵犀：上述项目仍在进行中，继续执行前请先更新任务标记。")
                lines.append("  子任务完成 → python sys_ops.py task-end --name \"...\" --task \"...\"")
                lines.append("  项目完成 → python sys_ops.py task-end --name \"...\"")
            else:
                lines.append("无活跃项目。")

        except (json.JSONDecodeError, KeyError) as e:
            lines.append(f"状态文件解析异常: {e}")
    else:
        lines.append("状态文件不存在（_task_status.json）")

    report = "\n".join(lines)
    print(report)
    return report



# ============================================================
# 任务生命周期管理（Island Monitor V2 配套）
# ============================================================
def _load_task_status():
    """加载并返回任务状态字典，不存在则返回空模板"""
    if os.path.exists(TASK_STATUS_FILE):
        try:
            data = json.loads(read_file(TASK_STATUS_FILE) or "{}")
            if "projects" in data:
                return data
        except json.JSONDecodeError:
            pass
    return {
        "version": "1.0",
        "updated_at": "",
        "projects": []
    }

def _save_task_status(data):
    """保存任务状态到 JSON 文件"""
    data["updated_at"] = datetime.now().isoformat()
    write_file(TASK_STATUS_FILE, json.dumps(data, ensure_ascii=False, indent=2))

def cmd_task_begin(name, task=None, desc=""):
    """标记任务开始"""
    data = _load_task_status()
    now = datetime.now().isoformat()

    proj = None
    for proj_item in data["projects"]:
        if proj_item.get("project_name") == name:
            proj = proj_item
            break

    if not proj:
        proj = {
            "project_name": name,
            "status": "working",
            "started_at": now,
            "completed_at": None,
            "description": desc,
            "tasks": []
        }
        data["projects"].append(proj)
        print(f"[task-begin] 项目 [{name}] 已创建")
    elif proj.get("status") == "completed":
        proj["status"] = "working"
        proj["completed_at"] = None
        proj["started_at"] = now
        print(f"[task-begin] 项目 [{name}] 已重新激活")
    else:
        print(f"[task-begin] 项目 [{name}] 已存在")

    if task:
        existing = None
        for t in proj.get("tasks", []):
            if t.get("task_name") == task:
                existing = t
                break
        if existing:
            if existing.get("status") != "completed":
                print(f"[task-begin]   子任务 [{task}] 已存在且未完成，跳过")
            else:
                existing["status"] = "working"
                existing["completed_at"] = None
                existing["started_at"] = now
                if desc:
                    existing["description"] = desc
                print(f"[task-begin]   子任务 [{task}] 已重新开始")
        else:
            proj["tasks"].append({
                "task_name": task,
                "status": "working",
                "started_at": now,
                "completed_at": None,
                "description": desc
            })
            print(f"[task-begin]   子任务 [{task}] 已创建")

    _save_task_status(data)

def cmd_task_end(name, task=None):
    """标记任务完成"""
    data = _load_task_status()
    now = datetime.now().isoformat()

    proj = None
    for proj_item in data["projects"]:
        if proj_item.get("project_name") == name:
            proj = proj_item
            break

    if not proj:
        print(f"[task-end] 错误：项目 [{name}] 不存在")
        return

    if task:
        found = False
        for t in proj.get("tasks", []):
            if t.get("task_name") == task:
                t["status"] = "completed"
                t["completed_at"] = now
                found = True
                print(f"[task-end]   子任务 [{task}] 已完成")
                break
        if not found:
            print(f"[task-end] 错误：子任务 [{task}] 不存在")
            return
    else:
        if proj.get("status") == "completed":
            print(f"[task-end] 项目 [{name}] 已是 completed 状态")
            return
        proj["status"] = "completed"
        proj["completed_at"] = now
        for t in proj.get("tasks", []):
            if t.get("status") == "working":
                t["status"] = "completed"
                t["completed_at"] = now
        print(f"[task-end] 项目 [{name}] 已完成")

    _save_task_status(data)

def cmd_task_status():
    """查看当前任务状态"""
    data = _load_task_status()
    projects = data.get("projects", [])
    active = [p for p in projects if p.get("status") == "working"]
    completed_list = [p for p in projects if p.get("status") == "completed"]
    archived = [p for p in projects if p.get("status") == "archived"]

    now = datetime.now()

    print("=" * 60)
    print(f"任务状态 | {now.strftime('%Y-%m-%d %H:%M')}")
    print("=" * 60)
    print(f"活跃 {len(active)} | 已完成 {len(completed_list)} | 已归档 {len(archived)}")

    if active:
        print("\n--- 进行中 ---")
        for p in active:
            pname = p.get("project_name", "?")
            started = p.get("started_at", "")
            elapsed = ""
            if started:
                try:
                    start_dt = datetime.fromisoformat(started)
                    mins = int((now - start_dt).total_seconds() / 60)
                    if mins >= 60:
                        elapsed = f"（{mins//60}h{mins%60}m）"
                    else:
                        elapsed = f"（{mins}m）"
                except (ValueError, TypeError):
                    pass
            print(f"  [{pname}] {elapsed}")
            for t in p.get("tasks", []):
                ts = t.get("status", "?")
                tname = t.get("task_name", "?")
                if ts == "working":
                    t_elapsed = ""
                    t_started = t.get("started_at", "")
                    if t_started:
                        try:
                            td = datetime.fromisoformat(t_started)
                            tm = int((now - td).total_seconds() / 60)
                            if tm >= 60:
                                t_elapsed = f"（{tm//60}h{tm%60}m）"
                            else:
                                t_elapsed = f"（{tm}m）"
                        except (ValueError, TypeError):
                            pass
                    print(f"    ├─ [{tname}] working {t_elapsed}")
                elif ts == "completed":
                    print(f"    └─ [{tname}] completed")

    if completed_list:
        print("\n--- 已完成 ---")
        for p in completed_list:
            pname = p.get("project_name", "?")
            print(f"  [{pname}]")

    if archived:
        print(f"\n--- 已归档 ({len(archived)}) ---")
        for p in archived:
            print(f"  [{p.get('project_name', '?')}]")

    if not projects:
        print("  （无任务记录）")




def cmd_memory_prune(days=90, dry_run=True, include_promoted=False):
    """记忆遗忘扫描：权重衰减 + 版本感知
    不硬删除，只报告低权重条目和被新版本覆盖的旧版本。
    """
    import re as _re
    from datetime import timedelta as _td
    exp_file = os.path.join(MEMORY_DIR, "系统级", "经验教训.md")
    if not os.path.exists(exp_file):
        print(f"文件不存在: {exp_file}")
        return
    with open(exp_file, "r", encoding="utf-8") as f:
        lines = f.readlines()
    entries = []
    cur = None
    for i, line in enumerate(lines):
        if _re.match(r"^### ", line) and ("E" in line[:8] or _re.search(r"\d{4}", line)):
            if cur:
                cur["end"] = i - 1
                entries.append(cur)
            cur = {"title": line.strip(), "start": i, "end": i,
                   "promoted": "已晋升" in line or "已覆盖" in line or "已合并" in line or "已过时" in line,
                   "superseded": "superseded_by" in line or "替代" in line}
            dm = _re.search(r"(\d{4}-\d{2}-\d{2})", line)
            cur["has_date"] = dm is not None
            cur["date_str"] = dm.group(1) if dm else None
        elif cur:
            if "已晋升" in line or "已覆盖" in line or "已合并" in line:
                cur["promoted"] = True
            if "superseded_by" in line or "替代" in line:
                cur["superseded"] = True
            if "已过时" in line or "[待精简]" in line:
                cur["promoted"] = True
    if cur:
        cur["end"] = len(lines) - 1
        entries.append(cur)
    if not entries:
        print("未找到经验条目")
        return
    threshold = datetime.now() - _td(days=days)
    # Weight classification
    low_weight = []  # old + never referenced
    superseded_list = []
    promoted_list = [e for e in entries if e["promoted"]]
    undated = [e for e in entries if not e["has_date"] and not e["promoted"]]
    for e in entries:
        if e["promoted"]:
            continue
        if e["superseded"]:
            superseded_list.append(e)
            continue
        if e["has_date"]:
            try:
                entry_date = datetime.strptime(e["date_str"], "%Y-%m-%d")
                if entry_date < threshold:
                    low_weight.append(e)
            except ValueError:
                undated.append(e)
        else:
            undated.append(e)
    rpt = []
    rpt.append("=" * 60)
    rpt.append(f"记忆遗忘扫描 | {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    rpt.append(f"衰减阈值: {days}天 (仅报告，不删除)")
    rpt.append("=" * 60)
    rpt.append(f"总条目: {len(entries)} | 已晋升/覆盖/合并: {len(promoted_list)}")
    rpt.append("")
    if superseded_list:
        rpt.append(f"--- 被新版本覆盖 ({len(superseded_list)} 条，检索时降权) ---")
        for e in superseded_list:
            rpt.append(f"  [superseded] {e['title'].replace('### ', '')}")
    if low_weight:
        rpt.append(f"\n--- 低权重 ({len(low_weight)} 条，超过{days}天未更新，检索时降权) ---")
        for e in low_weight:
            rpt.append(f"  [{e['date_str']}] {e['title'].replace('### ', '')}")
    if undated:
        rpt.append(f"\n--- 无日期 ({len(undated)} 条，建议补充日期) ---")
        for e in undated[:5]:
            rpt.append(f"  ? {e['title'].replace('### ', '')}")
        if len(undated) > 5:
            rpt.append(f"  ...还有 {len(undated)-5} 条")
    if not superseded_list and not low_weight and not undated:
        rpt.append("  所有条目状态良好。")
    rpt_text = "\n".join(rpt)
    print(rpt_text)
    return rpt_text


def cmd_disaster_backup():
    """统一灾备：技能备份 + 记忆体系快照 + 打包为 zip"""
    lines = []
    lines.append("=" * 60)
    lines.append(f"统一灾备 | {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    lines.append("=" * 60)

    # ---- 第一步：执行技能备份（原有 backup-skills 逻辑） ----
    lines.append("\n[1/3] 技能文件备份...")
    skill_report = cmd_backup_skills()
    # 只取摘要行（跳过详细文件列表）
    report_lines = skill_report.splitlines()
    summary_lines = []
    for l in report_lines:
        if "备份完成:" in l or "备份位置:" in l or "云端上传" in l or "[WARN]" in l:
            summary_lines.append(l)
    if not summary_lines:
        summary_lines.append(f"  技能备份完成（{len([l for l in report_lines if '[OK]' in l])} 个技能）")
    lines.extend(summary_lines)

    # ---- 第二步：打包记忆体系 + 核心文件为 zip ----
    lines.append("\n[2/3] 生成灾备快照包...")
    os.makedirs(DISASTER_PACK_DIR, exist_ok=True)
    zip_name = f"灾备快照_{datetime.now().strftime('%Y%m%d')}.zip"
    zip_path = os.path.join(DISASTER_PACK_DIR, zip_name)

    # 收集需要打包的文件（相对于 BASE）
    pack_sources = [
        # 核心：记忆体系 + 运维脚本
        (os.path.join(BASE, "系统", "记忆"), "系统/记忆"),
        (os.path.join(BASE, "系统", "sys_ops.py"), "系统/sys_ops.py"),
        # 必要：归档规则 + 归档日志 + 使用手册
        (os.path.join(BASE, "系统", "张三_D盘归档习惯.md"), "系统/张三_D盘归档习惯.md"),
        (os.path.join(BASE, "系统", "归档日志.md"), "系统/归档日志.md"),
        (os.path.join(BASE, "系统", "灵犀使用手册.html"), "系统/灵犀使用手册.html"),
        (os.path.join(BASE, "系统", "guide-data.json"), "系统/guide-data.json"),
        # 必要：业务模板
        (os.path.join(BASE, "系统", "模板"), "系统/模板"),
        # 必要：经验总结
        (os.path.join(BASE, "系统", "经验总结"), "系统/经验总结"),
        # Git 配置
        (os.path.join(BASE, "系统", ".gitignore"), "系统/.gitignore"),
    ]
    # 可选扩展：_overrides
    overrides_dir = os.path.join(BASE, "系统", "_overrides")
    if os.path.isdir(overrides_dir):
        pack_sources.append((overrides_dir, "系统/_overrides"))

    import zipfile
    total_pack_size = 0
    file_count = 0
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        for src, arcname in pack_sources:
            if os.path.isfile(src):
                zf.write(src, arcname)
                total_pack_size += os.path.getsize(src)
                file_count += 1
            elif os.path.isdir(src):
                for root, dirs, files in os.walk(src):
                    dirs[:] = [d for d in dirs if d not in ('__pycache__', '.git')]
                    for f in files:
                        if f.endswith(('-shm', '-wal')):
                            continue
                        sf = os.path.join(root, f)
                        try:
                            rel = os.path.relpath(sf, BASE).replace(os.sep, '/')
                            zf.write(sf, rel)
                            total_pack_size += os.path.getsize(sf)
                            file_count += 1
                        except FileNotFoundError:
                            lines.append(f"  [SKIP] 文件已消失: {rel}")

    lines.append(f"  [OK] 灾备包: {zip_name}")
    lines.append(f"  [OK] 文件数: {file_count}, 大小: {total_pack_size/1024:.1f} KB")

    # ---- 第三步：清理旧快照（保留最近7个） ----
    lines.append("\n[3/3] 清理旧快照...")
    existing = sorted([
        f for f in os.listdir(DISASTER_PACK_DIR)
        if f.startswith("灾备快照_") and f.endswith(".zip")
    ])
    if len(existing) > 7:
        to_delete = existing[:-7]
        for f in to_delete:
            fp = os.path.join(DISASTER_PACK_DIR, f)
            os.remove(fp)
            lines.append(f"  [DEL] {f}")
    else:
        lines.append(f"  （当前 {len(existing)} 个快照，无需清理）")

    lines.append(f"\n灾备完成: {zip_path}")
    lines.append(f"快照目录: {DISASTER_PACK_DIR} (保留最近7个)")
    # --- 任务状态自动检查 ---
    lines.append("\n--- 任务状态 ---")
    ts_path = TASK_STATUS_FILE
    if os.path.exists(ts_path):
        try:
            ts_data = json.loads(read_file(ts_path) or "{}")
            projects_list = ts_data.get("projects", [])
            active_proj = [p for p in projects_list if p.get("status") == "working"]
            total_active = len(active_proj)
            total_working_tasks = 0
            timeout_warnings = []
            unmarked_warnings = []

            now = datetime.now()
            for proj in active_proj:
                proj_name = proj.get("project_name", "?")
                tasks = proj.get("tasks", [])
                working_tasks = [t for t in tasks if t.get("status") == "working"]
                total_working_tasks += len(working_tasks)
                completed_tasks = [t for t in tasks if t.get("status") == "completed"]

                if not tasks:
                    # 项目无子任务，检查项目本身是否超时
                    started = proj.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] 进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                for t in working_tasks:
                    started = t.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] {t.get('task_name','')} "
                                    f"进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                # 所有子任务完成但项目未标记 completed
                if tasks and all(t.get("status") == "completed" for t in tasks) \
                        and proj.get("status") == "working":
                    unmarked_warnings.append(
                        f"  [{proj_name}] 所有子任务已完成，但项目未标记 completed")

            lines.append(f"活跃 {total_active} 个项目，{total_working_tasks} 个进行中子任务")

            if active_proj:
                for proj in active_proj:
                    proj_name = proj.get("project_name", "?")
                    started = proj.get("started_at", "")
                    started_str = ""
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            started_str = start_dt.strftime("%H:%M")
                        except (ValueError, TypeError):
                            started_str = started[:5] if started else ""
                    lines.append(f"\n  [{proj_name}] working（开始于 {started_str}）")
                    for t in proj.get("tasks", []):
                        tname = t.get("task_name", "?")
                        tstatus = t.get("status", "?")
                        tstarted = t.get("started_at", "")
                        tcompleted = t.get("completed_at", "")
                        ts_str = ""
                        if tstarted:
                            try:
                                ts_str = datetime.fromisoformat(tstarted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                ts_str = tstarted[:5] if tstarted else ""
                        tc_str = ""
                        if tcompleted:
                            try:
                                tc_str = datetime.fromisoformat(tcompleted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                tc_str = tcompleted[:5] if tcompleted else ""
                        if tstatus == "completed":
                            lines.append(f"    ├─ [{tname}] completed（{ts_str}-{tc_str}）")
                        elif tstatus == "working":
                            elapsed = ""
                            if tstarted:
                                try:
                                    start_dt = datetime.fromisoformat(tstarted)
                                    mins = int((now - start_dt).total_seconds() / 60)
                                    elapsed = f"，已 {mins} 分钟"
                                except (ValueError, TypeError):
                                    pass
                            lines.append(f"    ├─ [{tname}] working（{ts_str} 至今{elapsed}）")
                        else:
                            lines.append(f"    └─ [{tname}] {tstatus}")

            if timeout_warnings:
                lines.append("\n⚠ 超时警告：")
                for w in timeout_warnings:
                    lines.append(w)

            if unmarked_warnings:
                lines.append("\n⚠ 未标记完成：")
                for w in unmarked_warnings:
                    lines.append(w)

            if active_proj or timeout_warnings or unmarked_warnings:
                lines.append("\n灵犀：上述项目仍在进行中，继续执行前请先更新任务标记。")
                lines.append("  子任务完成 → python sys_ops.py task-end --name \"...\" --task \"...\"")
                lines.append("  项目完成 → python sys_ops.py task-end --name \"...\"")
            else:
                lines.append("无活跃项目。")

        except (json.JSONDecodeError, KeyError) as e:
            lines.append(f"状态文件解析异常: {e}")
    else:
        lines.append("状态文件不存在（_task_status.json）")

    report = "\n".join(lines)
    print(report)
    return report


def cmd_memory_stats():
    """记忆数据库统计"""
    db_module = os.path.join(MEMORY_DB_DIR, "memory_db.py")
    if not os.path.exists(db_module):
        print("记忆数据库未安装")
        return
    import importlib.util
    spec = importlib.util.spec_from_file_location("memory_db", db_module)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    db = mod.MemoryDB()
    stats = db.get_stats()
    lines = []
    lines.append("=" * 60)
    lines.append(f"记忆数据库统计 | {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    lines.append("=" * 60)
    for k, v in stats.items():
        lines.append(f"  {k}: {v}")
    lines.append(f"\n数据库位置: {MEMORY_DB_DIR}")
    # --- 任务状态自动检查 ---
    lines.append("\n--- 任务状态 ---")
    ts_path = TASK_STATUS_FILE
    if os.path.exists(ts_path):
        try:
            ts_data = json.loads(read_file(ts_path) or "{}")
            projects_list = ts_data.get("projects", [])
            active_proj = [p for p in projects_list if p.get("status") == "working"]
            total_active = len(active_proj)
            total_working_tasks = 0
            timeout_warnings = []
            unmarked_warnings = []

            now = datetime.now()
            for proj in active_proj:
                proj_name = proj.get("project_name", "?")
                tasks = proj.get("tasks", [])
                working_tasks = [t for t in tasks if t.get("status") == "working"]
                total_working_tasks += len(working_tasks)
                completed_tasks = [t for t in tasks if t.get("status") == "completed"]

                if not tasks:
                    # 项目无子任务，检查项目本身是否超时
                    started = proj.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] 进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                for t in working_tasks:
                    started = t.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] {t.get('task_name','')} "
                                    f"进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                # 所有子任务完成但项目未标记 completed
                if tasks and all(t.get("status") == "completed" for t in tasks) \
                        and proj.get("status") == "working":
                    unmarked_warnings.append(
                        f"  [{proj_name}] 所有子任务已完成，但项目未标记 completed")

            lines.append(f"活跃 {total_active} 个项目，{total_working_tasks} 个进行中子任务")

            if active_proj:
                for proj in active_proj:
                    proj_name = proj.get("project_name", "?")
                    started = proj.get("started_at", "")
                    started_str = ""
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            started_str = start_dt.strftime("%H:%M")
                        except (ValueError, TypeError):
                            started_str = started[:5] if started else ""
                    lines.append(f"\n  [{proj_name}] working（开始于 {started_str}）")
                    for t in proj.get("tasks", []):
                        tname = t.get("task_name", "?")
                        tstatus = t.get("status", "?")
                        tstarted = t.get("started_at", "")
                        tcompleted = t.get("completed_at", "")
                        ts_str = ""
                        if tstarted:
                            try:
                                ts_str = datetime.fromisoformat(tstarted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                ts_str = tstarted[:5] if tstarted else ""
                        tc_str = ""
                        if tcompleted:
                            try:
                                tc_str = datetime.fromisoformat(tcompleted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                tc_str = tcompleted[:5] if tcompleted else ""
                        if tstatus == "completed":
                            lines.append(f"    ├─ [{tname}] completed（{ts_str}-{tc_str}）")
                        elif tstatus == "working":
                            elapsed = ""
                            if tstarted:
                                try:
                                    start_dt = datetime.fromisoformat(tstarted)
                                    mins = int((now - start_dt).total_seconds() / 60)
                                    elapsed = f"，已 {mins} 分钟"
                                except (ValueError, TypeError):
                                    pass
                            lines.append(f"    ├─ [{tname}] working（{ts_str} 至今{elapsed}）")
                        else:
                            lines.append(f"    └─ [{tname}] {tstatus}")

            if timeout_warnings:
                lines.append("\n⚠ 超时警告：")
                for w in timeout_warnings:
                    lines.append(w)

            if unmarked_warnings:
                lines.append("\n⚠ 未标记完成：")
                for w in unmarked_warnings:
                    lines.append(w)

            if active_proj or timeout_warnings or unmarked_warnings:
                lines.append("\n灵犀：上述项目仍在进行中，继续执行前请先更新任务标记。")
                lines.append("  子任务完成 → python sys_ops.py task-end --name \"...\" --task \"...\"")
                lines.append("  项目完成 → python sys_ops.py task-end --name \"...\"")
            else:
                lines.append("无活跃项目。")

        except (json.JSONDecodeError, KeyError) as e:
            lines.append(f"状态文件解析异常: {e}")
    else:
        lines.append("状态文件不存在（_task_status.json）")

    report = "\n".join(lines)
    print(report)
    return report

def cmd_memory_search(query=""):
    """搜索 L2 经验库"""
    if not query:
        print("用法: python sys_ops.py memory-search '查询词'")
        return
    search_module = os.path.join(MEMORY_DB_DIR, "smart_search.py")
    if not os.path.exists(search_module):
        print("智能检索模块未安装")
        return
    import importlib.util
    spec = importlib.util.spec_from_file_location("smart_search", search_module)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    results = mod.smart_search(query, limit=10)
    print(mod.format_search_results(results, verbose=True))
    return


def cmd_skill_save(message=None):
    """保存系统层当前状态到 Git"""
    lines = []
    lines.append("=" * 60)
    lines.append(f"Git Save | {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    lines.append("=" * 60)

    # 检查是否在 git 仓库内
    rc, out, err = _git("rev-parse", "--git-dir")
    if rc != 0:
        lines.append("ERROR: 系统/ 目录不是 Git 仓库")
        print("\n".join(lines))
        return "\n".join(lines)

    # 检查是否有变更
    has_changes, status_msg = _git_has_changes()
    if not has_changes:
        lines.append("工作区干净，无需提交")
        print("\n".join(lines))
        return "\n".join(lines)

    lines.append(f"变更: {status_msg}")

    # 自动生成提交信息
    if not message:
        rc, out, _ = _git("diff", "--cached", "--name-only")
        rc2, out2, _ = _git("diff", "--name-only")
        changed_files = set(out.splitlines() + out2.splitlines())
        changed_files = {f.strip() for f in changed_files if f.strip()}

        skills = [f for f in changed_files if "技能备份" in f]
        memory = [f for f in changed_files if "记忆" in f]
        scripts = [f for f in changed_files if f.endswith(".py")]
        templates = [f for f in changed_files if "模板" in f]

        parts = []
        if skills:
            parts.append(f"技能({len(skills)})")
        if memory:
            parts.append(f"记忆({len(memory)})")
        if scripts:
            parts.append(f"脚本({len(scripts)})")
        if templates:
            parts.append(f"模板({len(templates)})")
        message = "更新: " + "+".join(parts) if parts else "杂项更新"

    _git("add", "-A")
    rc, out, err = _git("commit", "-m", message)
    if rc == 0:
        rc2, out2, _ = _git("log", "--oneline", "-1")
        lines.append(f"已提交: {out2.strip()}")
        lines.append(f"信息: {message}")
    else:
        lines.append(f"提交失败: {err}")

    # --- 任务状态自动检查 ---
    lines.append("\n--- 任务状态 ---")
    ts_path = TASK_STATUS_FILE
    if os.path.exists(ts_path):
        try:
            ts_data = json.loads(read_file(ts_path) or "{}")
            projects_list = ts_data.get("projects", [])
            active_proj = [p for p in projects_list if p.get("status") == "working"]
            total_active = len(active_proj)
            total_working_tasks = 0
            timeout_warnings = []
            unmarked_warnings = []

            now = datetime.now()
            for proj in active_proj:
                proj_name = proj.get("project_name", "?")
                tasks = proj.get("tasks", [])
                working_tasks = [t for t in tasks if t.get("status") == "working"]
                total_working_tasks += len(working_tasks)
                completed_tasks = [t for t in tasks if t.get("status") == "completed"]

                if not tasks:
                    # 项目无子任务，检查项目本身是否超时
                    started = proj.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] 进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                for t in working_tasks:
                    started = t.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] {t.get('task_name','')} "
                                    f"进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                # 所有子任务完成但项目未标记 completed
                if tasks and all(t.get("status") == "completed" for t in tasks) \
                        and proj.get("status") == "working":
                    unmarked_warnings.append(
                        f"  [{proj_name}] 所有子任务已完成，但项目未标记 completed")

            lines.append(f"活跃 {total_active} 个项目，{total_working_tasks} 个进行中子任务")

            if active_proj:
                for proj in active_proj:
                    proj_name = proj.get("project_name", "?")
                    started = proj.get("started_at", "")
                    started_str = ""
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            started_str = start_dt.strftime("%H:%M")
                        except (ValueError, TypeError):
                            started_str = started[:5] if started else ""
                    lines.append(f"\n  [{proj_name}] working（开始于 {started_str}）")
                    for t in proj.get("tasks", []):
                        tname = t.get("task_name", "?")
                        tstatus = t.get("status", "?")
                        tstarted = t.get("started_at", "")
                        tcompleted = t.get("completed_at", "")
                        ts_str = ""
                        if tstarted:
                            try:
                                ts_str = datetime.fromisoformat(tstarted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                ts_str = tstarted[:5] if tstarted else ""
                        tc_str = ""
                        if tcompleted:
                            try:
                                tc_str = datetime.fromisoformat(tcompleted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                tc_str = tcompleted[:5] if tcompleted else ""
                        if tstatus == "completed":
                            lines.append(f"    ├─ [{tname}] completed（{ts_str}-{tc_str}）")
                        elif tstatus == "working":
                            elapsed = ""
                            if tstarted:
                                try:
                                    start_dt = datetime.fromisoformat(tstarted)
                                    mins = int((now - start_dt).total_seconds() / 60)
                                    elapsed = f"，已 {mins} 分钟"
                                except (ValueError, TypeError):
                                    pass
                            lines.append(f"    ├─ [{tname}] working（{ts_str} 至今{elapsed}）")
                        else:
                            lines.append(f"    └─ [{tname}] {tstatus}")

            if timeout_warnings:
                lines.append("\n⚠ 超时警告：")
                for w in timeout_warnings:
                    lines.append(w)

            if unmarked_warnings:
                lines.append("\n⚠ 未标记完成：")
                for w in unmarked_warnings:
                    lines.append(w)

            if active_proj or timeout_warnings or unmarked_warnings:
                lines.append("\n灵犀：上述项目仍在进行中，继续执行前请先更新任务标记。")
                lines.append("  子任务完成 → python sys_ops.py task-end --name \"...\" --task \"...\"")
                lines.append("  项目完成 → python sys_ops.py task-end --name \"...\"")
            else:
                lines.append("无活跃项目。")

        except (json.JSONDecodeError, KeyError) as e:
            lines.append(f"状态文件解析异常: {e}")
    else:
        lines.append("状态文件不存在（_task_status.json）")

    report = "\n".join(lines)
    print(report)
    return report


def cmd_skill_history(count=10):
    """查看系统层 Git 提交历史"""
    lines = []
    lines.append("=" * 60)
    lines.append(f"Git 历史 | 最近 {count} 次提交")
    lines.append("=" * 60)

    rc, out, err = _git("log", f"-{count}", "--format=%h %ai %s")
    if rc != 0:
        lines.append(f"ERROR: {err}")
    elif not out:
        lines.append("暂无提交记录")
    else:
        for line in out.splitlines():
            lines.append(f"  {line}")

    has_changes, status_msg = _git_has_changes()
    if has_changes:
        lines.append(f"\n未提交变更: {status_msg}")
    else:
        lines.append("\n工作区干净")

    # --- 任务状态自动检查 ---
    lines.append("\n--- 任务状态 ---")
    ts_path = TASK_STATUS_FILE
    if os.path.exists(ts_path):
        try:
            ts_data = json.loads(read_file(ts_path) or "{}")
            projects_list = ts_data.get("projects", [])
            active_proj = [p for p in projects_list if p.get("status") == "working"]
            total_active = len(active_proj)
            total_working_tasks = 0
            timeout_warnings = []
            unmarked_warnings = []

            now = datetime.now()
            for proj in active_proj:
                proj_name = proj.get("project_name", "?")
                tasks = proj.get("tasks", [])
                working_tasks = [t for t in tasks if t.get("status") == "working"]
                total_working_tasks += len(working_tasks)
                completed_tasks = [t for t in tasks if t.get("status") == "completed"]

                if not tasks:
                    # 项目无子任务，检查项目本身是否超时
                    started = proj.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] 进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                for t in working_tasks:
                    started = t.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] {t.get('task_name','')} "
                                    f"进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                # 所有子任务完成但项目未标记 completed
                if tasks and all(t.get("status") == "completed" for t in tasks) \
                        and proj.get("status") == "working":
                    unmarked_warnings.append(
                        f"  [{proj_name}] 所有子任务已完成，但项目未标记 completed")

            lines.append(f"活跃 {total_active} 个项目，{total_working_tasks} 个进行中子任务")

            if active_proj:
                for proj in active_proj:
                    proj_name = proj.get("project_name", "?")
                    started = proj.get("started_at", "")
                    started_str = ""
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            started_str = start_dt.strftime("%H:%M")
                        except (ValueError, TypeError):
                            started_str = started[:5] if started else ""
                    lines.append(f"\n  [{proj_name}] working（开始于 {started_str}）")
                    for t in proj.get("tasks", []):
                        tname = t.get("task_name", "?")
                        tstatus = t.get("status", "?")
                        tstarted = t.get("started_at", "")
                        tcompleted = t.get("completed_at", "")
                        ts_str = ""
                        if tstarted:
                            try:
                                ts_str = datetime.fromisoformat(tstarted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                ts_str = tstarted[:5] if tstarted else ""
                        tc_str = ""
                        if tcompleted:
                            try:
                                tc_str = datetime.fromisoformat(tcompleted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                tc_str = tcompleted[:5] if tcompleted else ""
                        if tstatus == "completed":
                            lines.append(f"    ├─ [{tname}] completed（{ts_str}-{tc_str}）")
                        elif tstatus == "working":
                            elapsed = ""
                            if tstarted:
                                try:
                                    start_dt = datetime.fromisoformat(tstarted)
                                    mins = int((now - start_dt).total_seconds() / 60)
                                    elapsed = f"，已 {mins} 分钟"
                                except (ValueError, TypeError):
                                    pass
                            lines.append(f"    ├─ [{tname}] working（{ts_str} 至今{elapsed}）")
                        else:
                            lines.append(f"    └─ [{tname}] {tstatus}")

            if timeout_warnings:
                lines.append("\n⚠ 超时警告：")
                for w in timeout_warnings:
                    lines.append(w)

            if unmarked_warnings:
                lines.append("\n⚠ 未标记完成：")
                for w in unmarked_warnings:
                    lines.append(w)

            if active_proj or timeout_warnings or unmarked_warnings:
                lines.append("\n灵犀：上述项目仍在进行中，继续执行前请先更新任务标记。")
                lines.append("  子任务完成 → python sys_ops.py task-end --name \"...\" --task \"...\"")
                lines.append("  项目完成 → python sys_ops.py task-end --name \"...\"")
            else:
                lines.append("无活跃项目。")

        except (json.JSONDecodeError, KeyError) as e:
            lines.append(f"状态文件解析异常: {e}")
    else:
        lines.append("状态文件不存在（_task_status.json）")

    report = "\n".join(lines)
    print(report)
    return report


def cmd_skill_rollback(target=None):
    """回退系统层到指定版本"""
    lines = []
    lines.append("=" * 60)
    lines.append(f"Git 回退 | {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    lines.append("=" * 60)

    if not target:
        target = "HEAD~1"

    rc, out, err = _git("log", "--oneline", "-5", "--format=%h %ai %s")
    if rc != 0:
        lines.append(f"ERROR: {err}")
        print("\n".join(lines))
        return "\n".join(lines)

    lines.append("当前提交历史:")
    for line in out.splitlines():
        lines.append(f"  {line}")

    rc, out, err = _git("log", "--oneline", "-1", "--format=%h %ai %s", target)
    if rc != 0:
        lines.append(f"ERROR: 目标 '{target}' 不存在: {err}")
        print("\n".join(lines))
        return "\n".join(lines)

    lines.append(f"\n将回退到: {out.strip()}")

    rc, out, err = _git("reset", "--hard", target)
    if rc == 0:
        lines.append("回退成功")
        rc2, out2, _ = _git("log", "--oneline", "-1")
        lines.append(f"当前版本: {out2.strip()}")
    else:
        lines.append(f"回退失败: {err}")

    # --- 任务状态自动检查 ---
    lines.append("\n--- 任务状态 ---")
    ts_path = TASK_STATUS_FILE
    if os.path.exists(ts_path):
        try:
            ts_data = json.loads(read_file(ts_path) or "{}")
            projects_list = ts_data.get("projects", [])
            active_proj = [p for p in projects_list if p.get("status") == "working"]
            total_active = len(active_proj)
            total_working_tasks = 0
            timeout_warnings = []
            unmarked_warnings = []

            now = datetime.now()
            for proj in active_proj:
                proj_name = proj.get("project_name", "?")
                tasks = proj.get("tasks", [])
                working_tasks = [t for t in tasks if t.get("status") == "working"]
                total_working_tasks += len(working_tasks)
                completed_tasks = [t for t in tasks if t.get("status") == "completed"]

                if not tasks:
                    # 项目无子任务，检查项目本身是否超时
                    started = proj.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] 进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                for t in working_tasks:
                    started = t.get("started_at", "")
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            hours = (now - start_dt).total_seconds() / 3600
                            if hours > TASK_TIMEOUT_HOURS:
                                timeout_warnings.append(
                                    f"  [{proj_name}] {t.get('task_name','')} "
                                    f"进行中已 {int(hours)} 小时，可能超时")
                        except (ValueError, TypeError):
                            pass

                # 所有子任务完成但项目未标记 completed
                if tasks and all(t.get("status") == "completed" for t in tasks) \
                        and proj.get("status") == "working":
                    unmarked_warnings.append(
                        f"  [{proj_name}] 所有子任务已完成，但项目未标记 completed")

            lines.append(f"活跃 {total_active} 个项目，{total_working_tasks} 个进行中子任务")

            if active_proj:
                for proj in active_proj:
                    proj_name = proj.get("project_name", "?")
                    started = proj.get("started_at", "")
                    started_str = ""
                    if started:
                        try:
                            start_dt = datetime.fromisoformat(started)
                            started_str = start_dt.strftime("%H:%M")
                        except (ValueError, TypeError):
                            started_str = started[:5] if started else ""
                    lines.append(f"\n  [{proj_name}] working（开始于 {started_str}）")
                    for t in proj.get("tasks", []):
                        tname = t.get("task_name", "?")
                        tstatus = t.get("status", "?")
                        tstarted = t.get("started_at", "")
                        tcompleted = t.get("completed_at", "")
                        ts_str = ""
                        if tstarted:
                            try:
                                ts_str = datetime.fromisoformat(tstarted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                ts_str = tstarted[:5] if tstarted else ""
                        tc_str = ""
                        if tcompleted:
                            try:
                                tc_str = datetime.fromisoformat(tcompleted).strftime("%H:%M")
                            except (ValueError, TypeError):
                                tc_str = tcompleted[:5] if tcompleted else ""
                        if tstatus == "completed":
                            lines.append(f"    ├─ [{tname}] completed（{ts_str}-{tc_str}）")
                        elif tstatus == "working":
                            elapsed = ""
                            if tstarted:
                                try:
                                    start_dt = datetime.fromisoformat(tstarted)
                                    mins = int((now - start_dt).total_seconds() / 60)
                                    elapsed = f"，已 {mins} 分钟"
                                except (ValueError, TypeError):
                                    pass
                            lines.append(f"    ├─ [{tname}] working（{ts_str} 至今{elapsed}）")
                        else:
                            lines.append(f"    └─ [{tname}] {tstatus}")

            if timeout_warnings:
                lines.append("\n⚠ 超时警告：")
                for w in timeout_warnings:
                    lines.append(w)

            if unmarked_warnings:
                lines.append("\n⚠ 未标记完成：")
                for w in unmarked_warnings:
                    lines.append(w)

            if active_proj or timeout_warnings or unmarked_warnings:
                lines.append("\n灵犀：上述项目仍在进行中，继续执行前请先更新任务标记。")
                lines.append("  子任务完成 → python sys_ops.py task-end --name \"...\" --task \"...\"")
                lines.append("  项目完成 → python sys_ops.py task-end --name \"...\"")
            else:
                lines.append("无活跃项目。")

        except (json.JSONDecodeError, KeyError) as e:
            lines.append(f"状态文件解析异常: {e}")
    else:
        lines.append("状态文件不存在（_task_status.json）")

    report = "\n".join(lines)
    print(report)
    return report


# ============================================================
# CLI 入口
# ============================================================
def main():
    parser = argparse.ArgumentParser(description="系统运维工具集 v1.2.0")
    sub = parser.add_subparsers(dest="cmd")

    p = sub.add_parser("load-context", help="冷记忆加载")
    p.add_argument("--project", "-p", help="指定项目名(部分匹配)")

    p = sub.add_parser("auto-filing", help="定时归档")
    p.add_argument("--dry-run", action="store_true", help="模拟执行")

    p = sub.add_parser("skill-save", help="保存系统层到Git")
    p.add_argument("--message", "-m", help="提交信息")

    p = sub.add_parser("skill-history", help="查看Git历史")
    p.add_argument("--count", "-n", type=int, default=10, help="显示条数")

    p = sub.add_parser("skill-rollback", help="回退到指定版本")
    p.add_argument("target", nargs="?", help="目标版本(默认上一个)")

    sub.add_parser("health-check", help="系统健康巡检")

    p = sub.add_parser("sync-index", help="索引日期同步")
    p.add_argument("--project", "-p", help="指定项目名")

    p = sub.add_parser("validate-paths", help="文件索引路径校验")
    p.add_argument("--project", "-p", help="指定项目名")

    sub.add_parser("restore-skills", help="灾备恢复技能")
    sub.add_parser("backup-skills", help="备份技能")

    sub.add_parser("memory-stats", help="记忆数据库统计")

    p = sub.add_parser("memory-search", help="搜索L2经验库")
    p.add_argument("query", nargs="?", help="搜索查询词")

    sub.add_parser("disaster-backup", help="统一灾备（技能+记忆+打包）")

    p = sub.add_parser("memory-prune", help="记忆遗忘扫描")
    p.add_argument("--days", type=int, default=90, help="过期天数阈值（默认90）")
    p.add_argument("--execute", action="store_true", help="执行标记清理（默认dry-run）")
    p.add_argument("--all", action="store_true", help="包含已晋升条目")


    p = sub.add_parser("task-begin", help="任务开始")
    p.add_argument("--name", "-n", required=True, help="项目名称")
    p.add_argument("--task", "-t", help="子任务名称")
    p.add_argument("--desc", "-d", default="", help="描述")

    p = sub.add_parser("task-end", help="任务完成")
    p.add_argument("--name", "-n", required=True, help="项目名称")
    p.add_argument("--task", "-t", help="子任务名称（不指定则标记项目完成）")

    sub.add_parser("task-status", help="查看任务状态")

    args = parser.parse_args()

    if args.cmd == "load-context":
        cmd_load_context(getattr(args, 'project', None))
    elif args.cmd == "auto-filing":
        cmd_auto_filing(getattr(args, 'dry_run', False))
    elif args.cmd == "skill-save":
        cmd_skill_save(getattr(args, 'message', None))
    elif args.cmd == "skill-history":
        cmd_skill_history(getattr(args, 'count', 10))
    elif args.cmd == "skill-rollback":
        cmd_skill_rollback(getattr(args, 'target', None))
    elif args.cmd == "health-check":
        cmd_health_check()
    elif args.cmd == "sync-index":
        cmd_sync_index()
    elif args.cmd == "validate-paths":
        cmd_validate_paths(getattr(args, 'project', None))
    elif args.cmd == "restore-skills":
        cmd_restore_skills()
    elif args.cmd == "backup-skills":
        cmd_backup_skills()
    elif args.cmd == "memory-stats":
        cmd_memory_stats()
    elif args.cmd == "memory-search":
        cmd_memory_search(getattr(args, 'query', ''))
    elif args.cmd == "memory-prune":
        cmd_memory_prune(getattr(args, "days", 90), not getattr(args, "execute", False), getattr(args, "all", False))
    elif args.cmd == "disaster-backup":
        cmd_disaster_backup()
    elif args.cmd == "task-begin":
        cmd_task_begin(getattr(args, 'name', ''), getattr(args, 'task', None), getattr(args, 'desc', ''))
    elif args.cmd == "task-end":
        cmd_task_end(getattr(args, 'name', ''), getattr(args, 'task', None))
    elif args.cmd == "task-status":
        cmd_task_status()
    else:
        parser.print_help()

if __name__ == "__main__":
    main()
