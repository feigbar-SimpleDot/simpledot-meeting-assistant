"""OpenClaw 会议纪要生成封装。"""

import os
import shlex
import subprocess
from typing import Dict, Optional

from app import OUTPUT_DIR


def _get_env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    if not value:
        return default
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(f"环境变量 {name} 必须是整数") from exc


def _build_command(task_content: str) -> list[str]:
    template = os.getenv(
        "OPENCLAW_AGENT_COMMAND",
        "openclaw agent --agent meeting-assistant --message {message} --timeout 300",
    )
    try:
        rendered = template.format(message=shlex.quote(task_content))
    except KeyError as exc:
        raise ValueError("OPENCLAW_AGENT_COMMAND 仅支持使用 {message} 占位符") from exc
    return shlex.split(rendered)


def generate_meeting_summary(
    file_id: str,
    markdown_content: str,
    meeting_overview: Optional[str] = None,
    num_speakers: Optional[int] = None,
) -> Dict[str, str]:
    """调用本机 OpenClaw Agent 生成会议纪要并落库到输出目录。"""
    output_dir = OUTPUT_DIR / "meeting_summaries"
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{file_id}.md"

    task_parts = [
        f"处理会议记录文件：{file_id}",
        "",
        f"会议ID：{file_id}",
    ]

    if num_speakers:
        task_parts.extend(["", f"说话人数：{num_speakers}"])

    if meeting_overview:
        task_parts.extend(["", "【会议概述】（重点参考）:", meeting_overview])

    task_parts.extend([
        "",
        "文件内容：",
        "---",
        markdown_content,
        "---",
        "",
        "请完成以下工作：",
        "1. 整理会议纪要，按标准模板输出",
        "2. 识别所有 TODO 项，按优先级分类（高/中/低）",
        "3. 提取需求，包含技术要点和实现方案",
        f"4. 将最终会议纪要完整输出到标准输出，并保存到 {output_path}",
        "5. 返回完整 markdown，不要省略任何内容，不要截断",
    ])
    task_content = "\n".join(task_parts)

    cmd = _build_command(task_content)
    timeout = _get_env_int("OPENCLAW_AGENT_RUN_TIMEOUT", 200)
    command_timeout = str(_get_env_int("OPENCLAW_AGENT_TASK_TIMEOUT", 300))

    if "--timeout" not in cmd:
        cmd.extend(["--timeout", command_timeout])

    env = os.environ.copy()
    extra_path = os.getenv("OPENCLAW_BIN_DIR")
    if extra_path:
        env["PATH"] = extra_path + os.pathsep + env.get("PATH", "")

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        env=env,
    )

    if result.returncode != 0:
        error = (result.stderr or "Unknown error").strip()
        raise RuntimeError(f"会议助手处理失败: {error[:500]}")

    summary = (result.stdout or "").strip()
    if not summary:
        raise RuntimeError("会议助手未返回任何纪要内容")

    output_path.write_text(summary, encoding="utf-8")
    return {
        "meeting_summary": summary,
        "output_path": str(output_path),
        "agent_output": summary[:800],
    }
