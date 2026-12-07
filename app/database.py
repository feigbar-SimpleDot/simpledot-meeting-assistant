"""
数据库模块 - 使用 SQLite 管理任务
"""
import sqlite3
import json
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, List, Any
from contextlib import contextmanager


# 数据库文件路径（在 app 目录下，通过 ./app:/app/app 挂载持久化）
DB_PATH = Path(__file__).parent / "simpledot_meeting_assistant.db"


def get_db_path() -> Path:
    """获取数据库文件路径"""
    return DB_PATH


@contextmanager
def get_db_connection():
    """获取数据库连接的上下文管理器"""
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def init_db():
    """初始化数据库，创建表结构"""
    conn = sqlite3.connect(str(DB_PATH))
    cursor = conn.cursor()

    # 创建任务表
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS tasks (
            file_id TEXT PRIMARY KEY,
            status TEXT NOT NULL DEFAULT 'new',
            metadata TEXT,
            transcript TEXT,
            meeting_summary TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            last_heartbeat_at DATETIME,
            extra_data TEXT
        )
    ''')
    # 兼容已有数据库：补充新增列
    for col_sql in [
        "ALTER TABLE tasks ADD COLUMN last_heartbeat_at DATETIME",
        "ALTER TABLE tasks ADD COLUMN extra_data TEXT"
    ]:
        try:
            cursor.execute(col_sql)
        except:
            pass

    # 创建任务日志表
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS task_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_id TEXT NOT NULL,
            level TEXT NOT NULL DEFAULT 'INFO',
            message TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (file_id) REFERENCES tasks(file_id) ON DELETE CASCADE
        )
    ''')

    # 创建索引
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_task_logs_file_id ON task_logs(file_id)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status)')

    conn.commit()
    conn.close()
    print(f"✅ 数据库初始化完成: {DB_PATH}")


# 任务状态常量
class TaskStatus:
    NEW = "new"           # 新建（收到音频文件）
    RECOGNIZING = "recognizing"      # 识别中（提交语音识别）
    RECOGNIZED = "recognized"        # 已识别（获得语音文本）
    GENERATING = "generating"        # 生成中（提交会议纪要接口）
    COMPLETED = "completed"          # 已完成（获得会议纪要）
    FAILED = "failed"              # 失败（需要手动重试）
    INVALID = "invalid"            # 无效（未识别到有效语音，不能重试）


# 日志级别常量
class LogLevel:
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


def create_task(file_id: str, metadata: Optional[Dict] = None, num_speakers: Optional[int] = None, meeting_overview: Optional[str] = None) -> None:
    """创建新任务"""
    extra = None
    if num_speakers or meeting_overview:
        extra_dict = {}
        if num_speakers:
            extra_dict["num_speakers"] = num_speakers
        if meeting_overview:
            extra_dict["meeting_overview"] = meeting_overview
        extra = json.dumps(extra_dict)

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            '''
            INSERT INTO tasks (file_id, status, metadata, created_at, updated_at, last_heartbeat_at, extra_data)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ''',
            (
                file_id,
                TaskStatus.NEW,
                json.dumps(metadata) if metadata else None,
                datetime.now().isoformat(),
                datetime.now().isoformat(),
                datetime.now().isoformat(),
                extra
            )
        )
        conn.commit()

    msg_parts = [f"任务已创建: {file_id}"]
    if num_speakers:
        msg_parts.append(f"说话人数: {num_speakers}")
    if meeting_overview:
        msg_parts.append(f"概述: {meeting_overview[:50]}...")
    add_log(file_id, LogLevel.INFO, " | ".join(msg_parts))


def get_task(file_id: str) -> Optional[Dict[str, Any]]:
    """获取任务信息"""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute('SELECT * FROM tasks WHERE file_id = ?', (file_id,))
        row = cursor.fetchone()

        if row:
            return dict(row)
        return None


def update_task_status(file_id: str, status: str) -> None:
    """更新任务状态"""
    # 状态描述映射
    status_descriptions = {
        TaskStatus.NEW: "任务已创建（收到音频文件）",
        TaskStatus.RECOGNIZING: "已提交语音识别（识别中）",
        TaskStatus.RECOGNIZED: "已获得语音文本（已识别）",
        TaskStatus.GENERATING: "已提交会议纪要接口（生成中）",
        TaskStatus.COMPLETED: "已获得会议纪要（已完成）",
        TaskStatus.INVALID: "任务无效（未识别到有效语音）",
    }

    description = status_descriptions.get(status, f"状态更新为: {status}")

    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            '''
            UPDATE tasks SET status = ?, updated_at = ? WHERE file_id = ?
            ''',
            (status, datetime.now().isoformat(), file_id)
        )
        conn.commit()

    # 添加日志
    add_log(file_id, LogLevel.INFO, description)


def update_task_metadata(file_id: str, metadata: Dict) -> None:
    """更新任务辅助信息"""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            '''
            UPDATE tasks SET metadata = ?, updated_at = ? WHERE file_id = ?
            ''',
            (json.dumps(metadata), datetime.now().isoformat(), file_id)
        )
        conn.commit()


def update_task_transcript(file_id: str, transcript: Dict) -> None:
    """更新任务语音文本"""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            '''
            UPDATE tasks SET transcript = ?, updated_at = ? WHERE file_id = ?
            ''',
            (json.dumps(transcript), datetime.now().isoformat(), file_id)
        )
        conn.commit()

    add_log(file_id, LogLevel.INFO, "语音文本已更新")


def update_task_meeting_summary(file_id: str, meeting_summary: str) -> None:
    """更新任务会议纪要"""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            '''
            UPDATE tasks SET meeting_summary = ?, status = ?, updated_at = ? WHERE file_id = ?
            ''',
            (meeting_summary, TaskStatus.COMPLETED, datetime.now().isoformat(), file_id)
        )
        conn.commit()

    add_log(file_id, LogLevel.INFO, "会议纪要已更新，任务完成")


def get_task_meeting_summary(file_id: str) -> Optional[str]:
    """获取任务会议纪要"""
    task = get_task(file_id)
    if task:
        return task.get('meeting_summary')
    return None


def delete_task(file_id: str) -> bool:
    """删除任务"""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute('DELETE FROM tasks WHERE file_id = ?', (file_id,))
        conn.commit()
        return cursor.rowcount > 0


def update_heartbeat(file_id: str) -> None:
    """更新任务心跳时间"""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE tasks SET last_heartbeat_at = ?, updated_at = ? WHERE file_id = ?",
            (datetime.now().isoformat(), datetime.now().isoformat(), file_id)
        )
        conn.commit()


def update_task_status_with_heartbeat(file_id: str, status: str) -> None:
    """更新任务状态并刷新心跳"""
    update_task_status(file_id, status)
    update_heartbeat(file_id)


def mark_task_failed(file_id: str, reason: str = None) -> None:
    """标记任务为失败"""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE tasks SET status = ?, updated_at = ? WHERE file_id = ?",
            (TaskStatus.FAILED, datetime.now().isoformat(), file_id)
        )
        conn.commit()
    msg = "任务失败"
    if reason:
        msg += f": {reason}"
    add_log(file_id, LogLevel.ERROR, msg)


def mark_task_invalid(file_id: str, reason: str) -> None:
    """标记任务为无效，不允许重试。"""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE tasks SET status = ?, updated_at = ? WHERE file_id = ?",
            (TaskStatus.INVALID, datetime.now().isoformat(), file_id)
        )
        conn.commit()

    add_log(file_id, LogLevel.WARNING, f"任务无效: {reason}")


def get_pending_tasks() -> List[Dict[str, Any]]:
    """获取所有处于中间状态（需要心跳监控）的任务"""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM tasks WHERE status IN (?, ?, ?) ORDER BY created_at ASC",
            (TaskStatus.NEW, TaskStatus.RECOGNIZING, TaskStatus.GENERATING)
        )
        return [dict(row) for row in cursor.fetchall()]


def get_task_extra(file_id: str) -> Optional[Dict]:
    """获取任务辅助信息（num_speakers, meeting_overview）"""
    task = get_task(file_id)
    if task and task.get('extra_data'):
        return json.loads(task['extra_data'])
    return None


def add_log(file_id: str, level: str, message: str) -> None:
    """添加任务日志"""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            '''
            INSERT INTO task_logs (file_id, level, message, created_at)
            VALUES (?, ?, ?, ?)
            ''',
            (file_id, level, message, datetime.now().isoformat())
        )
        conn.commit()


def get_task_logs(file_id: str) -> List[Dict[str, Any]]:
    """获取任务日志列表"""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            'SELECT * FROM task_logs WHERE file_id = ? ORDER BY created_at ASC',
            (file_id,)
        )
        return [dict(row) for row in cursor.fetchall()]


def get_all_tasks(status: Optional[str] = None) -> List[Dict[str, Any]]:
    """获取所有任务（可选按状态过滤）"""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        if status:
            cursor.execute('SELECT * FROM tasks WHERE status = ? ORDER BY created_at DESC', (status,))
        else:
            cursor.execute('SELECT * FROM tasks ORDER BY created_at DESC')
        return [dict(row) for row in cursor.fetchall()]

