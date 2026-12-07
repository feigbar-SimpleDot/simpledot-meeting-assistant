#!/usr/bin/env python3
"""
会议记录上传服务
提供 API 接口上传 markdown 会议记录，并触发会议助手处理
"""

import os
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import JSONResponse

app = FastAPI(title="会议上传服务", version="1.2.0")

# 配置
STORAGE_DIR = Path.home() / ".agent/workspace-meeting/storage"
RAW_DIR = STORAGE_DIR / "raw"
PROCESSED_DIR = STORAGE_DIR / "processed"
TODOS_DIR = STORAGE_DIR / "todos"

# 提交目标 API
SUBMIT_API_BASE = os.getenv("SUBMIT_API_BASE", "http://localhost:8023")

# 确保目录存在
RAW_DIR.mkdir(parents=True, exist_ok=True)
PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
TODOS_DIR.mkdir(parents=True, exist_ok=True)


def get_meeting_dir(date_str: str = None) -> Path:
    """获取当月会议目录"""
    if date_str is None:
        date_str = datetime.now().strftime("%Y-%m")
    month_dir = RAW_DIR / date_str
    month_dir.mkdir(parents=True, exist_ok=True)
    return month_dir


@app.get("/health")
async def health_check():
    return {"status": "ok", "service": "meeting-upload"}


@app.get("/")
async def root():
    return {
        "service": "会议上传服务",
        "version": "1.2.0",
        "endpoints": {
            "upload": "POST /api/v1/meeting/upload",
            "health": "GET /health"
        },
        "params": {
            "required": ["file"],
            "optional": ["title", "meeting_date", "meeting_overview"]
        }
    }


@app.post("/api/v1/meeting/upload")
async def upload_meeting(
    file: UploadFile = File(...),
    title: Optional[str] = Form(None),
    meeting_date: Optional[str] = Form(None),
    meeting_overview: Optional[str] = Form(None)
):
    """上传会议记录 markdown 文件

    参数:
    - file: markdown 文件 (必需)
    - title: 会议标题 (可选)
    - meeting_date: 会议日期 YYYY-MM (可选，默认今天)
    - meeting_overview: 会议概述 (可选，帮助理解会议背景)
    """

    if not file.filename.endswith('.md'):
        raise HTTPException(status_code=400, detail="只支持 markdown 文件")

    import uuid
    meeting_id = str(uuid.uuid4())[:8]
    timestamp = datetime.now()
    date_str = meeting_date or timestamp.strftime("%Y-%m")
    time_str = timestamp.strftime("%Y%m%d-%H%M")

    month_dir = get_meeting_dir(date_str)
    filename = f"meeting-{time_str}.md"
    file_path = month_dir / filename

    content = await file.read()
    with open(file_path, 'wb') as f:
        f.write(content)

    # file_id = 文件名不含后缀，用于 API 提交
    file_id = filename  # e.g. "meeting-20260331-2336"

    # 调用会议助手处理（agent 会负责生成纪要 + 提交到数据库）
    # 尝试从内容中提取原始 file_id
    original_file_id = None
    content_str = content.decode('utf-8', errors='ignore') if isinstance(content, bytes) else str(content)
    import re
    match = re.search(r'([a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12})', content_str)
    if match:
        original_file_id = match.group(1)

    result = await call_meeting_agent(
        file_path,
        meeting_id,
        title or file.filename,
        meeting_overview,
        date_str,
        time_str,
        file_id,
        original_file_id
    )

    return {
        "success": True,
        "meeting_id": meeting_id,
        "filename": filename,
        "file_id": file_id,
        "path": str(file_path),
        "date": date_str,
        "overview": meeting_overview,
        "agent_result": result
    }


async def call_meeting_agent(
    file_path: Path,
    meeting_id: str,
    title: str,
    overview: Optional[str],
    date_str: str,
    time_str: str,
    file_id: str,
    original_file_id: Optional[str] = None
):
    """调用会议助手 Agent 处理会议记录"""

    with open(file_path, 'r') as f:
        content = f.read()

    task_parts = [
        f"处理会议记录文件：{file_path}",
        f"",
        f"会议标题：{title}",
        f"会议ID：{meeting_id}",
    ]

    if overview:
        task_parts.extend([
            f"",
            f"【会议概述】（重点参考）:",
            f"{overview}"
        ])

    task_parts.extend([
        f"",
        f"文件内容：",
        f"---",
        f"{content}",
        f"---",
        f"",
        f"请完成以下工作：",
        f"1. 整理会议纪要，按标准模板输出",
        f"2. 识别所有 TODO 项，按优先级分类（🔴高/🟡中/🟢低）",
        f"3. 提取需求，包含技术要点和实现方案",
        f"4. 将处理后的纪要保存到 {PROCESSED_DIR / date_str} 目录，文件名为 {file_path.name}",
        f"5. 将 TODO 保存到 {TODOS_DIR} 目录",
        f"6. 读取刚才保存的纪要内容，然后调用以下接口提交到数据库：",
        f"",
        f"   重要：必须使用 original_file_id = '{original_file_id or file_id}' 作为任务ID提交",
        f"   POST {SUBMIT_API_BASE}/api/v1/task/{original_file_id or file_id}/meeting-summary",
        f"   Content-Type: application/json",
        f"   Body: {{'meeting_summary': '{{FULL_MARKDOWN}}'}}",
        f"   注意：Body 中的 {{FULL_MARKDOWN}} 需要替换为【完整】的 markdown 格式会议纪要内容，",
        f"        不要省略任何内容，不要截断，要包含完整的讨论详情和所有TODO。",
        f"",
        f"   提交后记录结果（如成功/失败）。",
        f"7. 返回处理结果摘要（包含纪要字数）"
    ])

    task_content = "\n".join(task_parts)

    try:
        cmd = [
            os.getenv("OPENCLAW_BIN", "openclaw"), "agent",
            "--agent", "meeting-assistant",
            "--message", task_content,
            "--timeout", "300"
        ]

        import os
        env = os.environ.copy()
        env['PATH'] = '/opt/homebrew/bin:' + env.get('PATH', '/usr/bin:/bin:/usr/sbin:/sbin')
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=200,
            env=env
        )

        if result.returncode == 0:
            return {
                "status": "completed",
                "message": "会议助手处理完成",
                "agent_output": result.stdout[:800] if result.stdout else ""
            }
        else:
            return {
                "status": "error",
                "message": "会议助手处理失败",
                "error": result.stderr[:500] if result.stderr else "Unknown error"
            }

    except subprocess.TimeoutExpired:
        return {
            "status": "timeout",
            "message": "会议助手处理超时"
        }
    except Exception as e:
        return {
            "status": "error",
            "message": f"调用会议助手失败: {str(e)}"
        }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=50010)
