class PipelineError(Exception):
    pass


class SkillNotFoundError(PipelineError):
    def __init__(self, skill_id: str):
        self.skill_id = skill_id
        super().__init__(f"Skill not found: {skill_id}")


class StepExecutionError(PipelineError):
    def __init__(self, step_id: str, original_error: Exception):
        self.step_id = step_id
        self.original_error = original_error
        super().__init__(f"Step '{step_id}' failed: {original_error}")


class PipelineAbortedError(PipelineError):
    def __init__(self, step_id: str, reason: str):
        self.step_id = step_id
        super().__init__(f"Pipeline aborted at step '{step_id}': {reason}")


class TaskCancelledError(PipelineError):
    """任务被用户取消（协作式中断信号）：Skill/LLM 流中检测到取消后抛出。

    执行器捕获后将节点标记为 cancelled，不按失败处理、不触发重试。
    """

    def __init__(self, message: str = "任务已被用户取消"):
        super().__init__(message)
