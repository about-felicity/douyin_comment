"""评论 Agent 上下文管理（借鉴 agent.py 的 microcompact / auto_compact）。"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from project_paths import DOUYIN_SCRAPER_OUTPUT_DIR

TOKEN_THRESHOLD = 120_000
TRANSCRIPT_DIR = DOUYIN_SCRAPER_OUTPUT_DIR / "agent_sessions"


def estimate_tokens(messages: list) -> int:
    return len(json.dumps(messages, default=str, ensure_ascii=False)) // 4


def microcompact(messages: list) -> None:
    """清理较早的 tool_result，保留最近 3 条。"""
    parts: list[dict] = []
    for msg in messages:
        if msg.get("role") != "user":
            continue
        content = msg.get("content")
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and part.get("type") == "tool_result":
                    parts.append(part)
    if len(parts) <= 3:
        return
    for part in parts[:-3]:
        if isinstance(part.get("content"), str) and len(part["content"]) > 120:
            part["content"] = "[cleared]"


class CommentContextManager:
    """跨批次维持 Agent 会话：已回复文案、批次摘要、压缩历史。"""

    def __init__(
        self,
        *,
        client: Any,
        model: str,
        system: str,
        session_name: str = "comment_reply",
    ):
        self.client = client
        self.model = model
        self.system = system
        self.messages: list[dict] = []
        self.used_replies: list[str] = []
        self.replied_cids: list[str] = []
        self.batch_summaries: list[str] = []
        self.total_analyzed = 0
        self.compact_count = 0
        TRANSCRIPT_DIR.mkdir(parents=True, exist_ok=True)
        self.session_path = TRANSCRIPT_DIR / f"{session_name}_{int(time.time())}.jsonl"

    def _persist(self, event: dict) -> None:
        with self.session_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")

    def continuity_block(self) -> str:
        """注入跨批次上下文，避免重复回复、保持口吻一致。"""
        lines = [
            "<session-context>",
            f"已分析评论: {self.total_analyzed} 条",
            f"已生成回复文案 {len(self.used_replies)} 条（禁止重复）:",
        ]
        for txt in self.used_replies[-8:]:
            lines.append(f"  - {txt}")
        if self.batch_summaries:
            lines.append("最近批次摘要:")
            for s in self.batch_summaries[-3:]:
                lines.append(f"  - {s}")
        lines.append("</session-context>")
        return "\n".join(lines)

    def prepare_before_call(self, *, allow_compact: bool = True) -> None:
        microcompact(self.messages)
        if allow_compact and len(self.messages) > 4 and estimate_tokens(self.messages) > TOKEN_THRESHOLD:
            self._auto_compact()

    def append_user(self, content: str) -> None:
        block = content
        if self.total_analyzed > 0:
            block = f"{self.continuity_block()}\n\n{content}"
        self.messages.append({"role": "user", "content": block})
        self._persist({"type": "user", "content": block[:2000]})

    def append_assistant(self, content: str) -> None:
        self.messages.append({"role": "assistant", "content": content})
        self._persist({"type": "assistant", "content": content[:2000]})

    def record_batch(self, batch_results: list[dict], *, batch_no: int, batch_size: int) -> None:
        self.total_analyzed += batch_size
        should = [r for r in batch_results if r.get("should_reply") and r.get("reply_text")]
        for r in should:
            txt = (r.get("reply_text") or "").strip()
            if txt and txt not in self.used_replies:
                self.used_replies.append(txt)
            cid = str(r.get("cid", ""))
            if cid:
                self.replied_cids.append(cid)
        summary = (
            f"批次{batch_no}: {batch_size}条, 建议回复{len(should)}条, "
            f"类型={','.join(sorted({str(r.get('intent_type','')) for r in should if r.get('intent_type')}))}"
        )
        self.batch_summaries.append(summary)
        self._persist({"type": "batch_summary", "summary": summary})

    def _auto_compact(self) -> None:
        self.compact_count += 1
        print(f"  [上下文压缩 #{self.compact_count}] tokens≈{estimate_tokens(self.messages)}")
        conv_text = json.dumps(self.messages, default=str, ensure_ascii=False)[-60_000:]
        summary_prompt = (
            "你是评论分析 Agent 的上下文压缩器。请用中文总结以下对话，"
            "必须保留：主推品牌、备选品牌、已用过的回复文案（不可重复）、"
            "已判定为应回复/不应回复的评论特征、口吻要求。简洁条目化。"
            f"\n\n{conv_text}"
        )
        with self.client.messages.stream(
            model=self.model,
            max_tokens=1500,
            messages=[{"role": "user", "content": summary_prompt}],
        ) as stream:
            summary = "".join(stream.text_stream)
        self.messages = [
            {
                "role": "user",
                "content": (
                    f"[上下文已压缩 transcript={self.session_path.name}]\n"
                    f"{summary}\n\n{self.continuity_block()}"
                ),
            },
            {"role": "assistant", "content": "已接收压缩上下文，继续按既有规则分析评论。"},
        ]
        self._persist({"type": "compact", "summary": summary})

    def call(self, *, max_tokens: int = 4096, allow_compact: bool = True) -> str:
        self.prepare_before_call(allow_compact=allow_compact)
        print(f"  等待模型响应（max_tokens={max_tokens}）…", flush=True)
        kwargs = {
            "model": self.model,
            "system": self.system,
            "messages": self.messages,
            "max_tokens": max_tokens,
        }
        # max_tokens 较大时 SDK 要求 streaming，否则直接报错
        if max_tokens >= 8192:
            raw = ""
            with self.client.messages.stream(**kwargs) as stream:
                for text in stream.text_stream:
                    raw += text
        else:
            resp = self.client.messages.create(**kwargs)
            raw = "".join(b.text for b in resp.content if hasattr(b, "text"))
        self.append_assistant(raw)
        return raw
