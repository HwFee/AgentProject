from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str
    secret_key: str
    debug: bool = False
    allowed_hosts: str
    refresh_token_expire_days: int = 7
    access_token_expire_minutes: int = 15

    # LLM Provider: "deepseek"（默认）或 "tokenrhythm"
    llm_provider: str = "deepseek"

    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com/v1"
    deepseek_model_pro: str = "deepseek-v4-pro"
    deepseek_model_flash: str = "deepseek-v4-flash"

    tokenrhythm_api_key: str = ""
    tokenrhythm_base_url: str = "https://tokenrhythm.studio/v1"
    tokenrhythm_model_pro: str = "deepseek-v4-pro-0813"
    tokenrhythm_model_flash: str = "deepseek-v4-flash-0731"

    redis_url: str = "redis://localhost:6379/0"

    # Search APIs
    serpapi_key: str = ""
    bing_api_key: str = ""

    # Development fallback: when True, run reports inline if Celery/Redis is unavailable
    run_reports_inline_when_celery_unavailable: bool = True

    # 附件单文件大小上限（MB）
    max_upload_file_size_mb: int = 20

    # 代码执行沙箱
    code_exec_backend: str = "docker"
    code_exec_docker_image: str = "report-agent-code-runner:latest"

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    @property
    def active_llm_provider(self) -> str:
        if self.llm_provider.strip().lower() == "tokenrhythm":
            return "tokenrhythm"
        if not self.deepseek_api_key and self.tokenrhythm_api_key:
            return "tokenrhythm"
        return "deepseek"

    @property
    def active_llm_api_key(self) -> str:
        if self.active_llm_provider == "tokenrhythm":
            return self.tokenrhythm_api_key
        return self.deepseek_api_key

    @property
    def active_llm_base_url(self) -> str:
        if self.active_llm_provider == "tokenrhythm":
            return self.tokenrhythm_base_url
        return self.deepseek_base_url

    @property
    def active_llm_model_pro(self) -> str:
        if self.active_llm_provider == "tokenrhythm":
            return self.tokenrhythm_model_pro
        return self.deepseek_model_pro

    @property
    def active_llm_model_flash(self) -> str:
        if self.active_llm_provider == "tokenrhythm":
            return self.tokenrhythm_model_flash
        return self.deepseek_model_flash


settings = Settings()
