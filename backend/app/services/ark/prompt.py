"""Prompt composition (design doc §9.2).

The final prompt is exactly what is in the selected template - no additional content is added.
The default prompt template already includes all necessary instructions including output format.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

DEFAULT_PROMPT_PATH = Path(__file__).resolve().parents[2] / "data" / "default_prompt.md"


@dataclass
class FileMetadata:
    filename: str
    sequence: int
    duration_ms: int | None = None


def load_default_prompt() -> str:
    return DEFAULT_PROMPT_PATH.read_text(encoding="utf-8").strip()


def build_prompt(
    template_content: str,
    file_meta: FileMetadata,
) -> str:
    """Render the template with filename, sequence, and duration placeholders."""
    duration_text = (
        f"{file_meta.duration_ms} 毫秒"
        if file_meta.duration_ms
        else "未知"
    )

    prompt = template_content.strip() or load_default_prompt()

    # Simple placeholder substitution - replace common template variables
    replacements = {
        "{filename}": file_meta.filename,
        "{sequence}": f"{file_meta.sequence:03d}",
        "{duration}": duration_text,
        "{video_filename}": file_meta.filename,
    }

    for key, value in replacements.items():
        prompt = prompt.replace(key, value)

    return prompt


def build_repair_prompt(raw_response: str, errors: list[str]) -> str:
    """Prompt for a structure-only repair retry (design doc §9.4 rule 4).

    Plan D: since the narrative fallback already handles most non-JSON outputs,
    repair is only triggered when both JSON and narrative parsing fail. We ask
    the model to convert its previous output into the exact JSON schema, without
    adding or inventing events.
    """
    err_text = "\n".join(f"- {e}" for e in errors[:8])
    return (
        "你上一次的输出未能通过结构化解析。请基于上一次输出的内容，"
        "重新整理为符合下面 schema 的单个 JSON 对象，"
        "不要新增、删除或臆测事件，不要修改事件语义。"
        "时间戳为相对视频起点的毫秒整数；无法判断的字段填 UNKNOWN。\n\n"
        "JSON schema：\n"
        "{\n"
        "  \"video_filename\": \"文件名\",\n"
        "  \"events\": [\n"
        "    {\n"
        "      \"event_code\": \"GOAL/SHOT/FOUL/...\",\n"
        "      \"start_time_ms\": 0,\n"
        "      \"key_moment_ms\": 0,\n"
        "      \"end_time_ms\": 0,\n"
        "      \"confidence\": 0.0,\n"
        "      \"description\": \"画面证据简述\",\n"
        "      \"replay\": false\n"
        "    }\n"
        "  ]\n"
        "}\n\n"
        "只输出 JSON 代码块，不要其他说明。\n\n"
        f"解析错误：\n{err_text}\n\n"
        f"原始输出（可能被截断）：\n{raw_response[:8000]}"
    )
