from dataclasses import dataclass, field
from typing import Any, Callable, Optional


@dataclass
class PipelineStep:
    id: str
    name: str
    skill_id: str
    input_keys: list[str]
    output_key: str
    depends_on: list[str] = field(default_factory=list)
    config: dict[str, Any] = field(default_factory=dict)


@dataclass
class PipelinePlan:
    id: str
    task_id: int
    steps: list[PipelineStep]


@dataclass
class PipelineContext:
    task_id: int
    requirement: str
    artifacts: dict[str, Any] = field(default_factory=dict)
    tool_events: list[dict[str, Any]] = field(default_factory=list)
    event_callback: Optional[Callable[[str, dict[str, Any]], None]] = None
    delta_callback: Optional[Callable[[dict[str, Any]], None]] = None
    cancel_check: Optional[Callable[[], bool]] = None
    _current_step_id: Optional[str] = None

    def check_cancelled(self) -> None:
        """协作式取消检查点：命中取消信号时抛出 TaskCancelledError 中止当前步骤。"""
        if self.cancel_check is not None and self.cancel_check():
            from pipeline.errors import TaskCancelledError

            raise TaskCancelledError()

    def record_tool_event(self, evt: dict[str, Any], step_id: Optional[str] = None) -> None:
        """记录工具事件并实时触发回调（供实时写库与 SSE 推送）"""
        self.tool_events.append(evt)
        if self.event_callback:
            sid = step_id or self._current_step_id or ""
            try:
                self.event_callback(sid, evt)
            except Exception:
                pass

    def emit_delta(self, payload: dict[str, Any]) -> None:
        """推送 Token 级流式增量文本"""
        if self.delta_callback:
            try:
                self.delta_callback(payload)
            except Exception:
                pass


@dataclass
class SkillResult:
    output: Any
    artifacts: dict[str, Any] = field(default_factory=dict)
    token_usage: dict[str, int] = field(default_factory=dict)


@dataclass
class SkillMetadata:
    skill_id: str
    name: str
    description: str
