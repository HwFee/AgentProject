from config.settings import Settings


class TestProviderRouting:
    def test_tokenrhythm_provider_selected_explicitly(self):
        s = Settings(
            database_url="sqlite:///test.db",
            secret_key="k",
            allowed_hosts="localhost",
            llm_provider="tokenrhythm",
            tokenrhythm_api_key="sk_tr_abc",
            tokenrhythm_base_url="https://tokenrhythm.studio/v1",
            tokenrhythm_model_pro="deepseek-v4-pro-0813",
            tokenrhythm_model_flash="deepseek-v4-flash-0731",
            deepseek_api_key="ds_abc",
        )
        assert s.active_llm_provider == "tokenrhythm"
        assert s.active_llm_api_key == "sk_tr_abc"
        assert s.active_llm_base_url == "https://tokenrhythm.studio/v1"
        assert s.active_llm_model_pro == "deepseek-v4-pro-0813"
        assert s.active_llm_model_flash == "deepseek-v4-flash-0731"

    def test_tokenrhythm_fallback_when_deepseek_empty(self):
        s = Settings(
            database_url="sqlite:///test.db",
            secret_key="k",
            allowed_hosts="localhost",
            llm_provider="deepseek",
            deepseek_api_key="",
            tokenrhythm_api_key="sk_tr_only",
        )
        assert s.active_llm_provider == "tokenrhythm"
        assert s.active_llm_api_key == "sk_tr_only"

    def test_deepseek_provider_default(self):
        s = Settings(
            database_url="sqlite:///test.db",
            secret_key="k",
            allowed_hosts="localhost",
            llm_provider="deepseek",
            deepseek_api_key="ds_key",
            tokenrhythm_api_key="sk_tr_key",
        )
        assert s.active_llm_provider == "deepseek"
        assert s.active_llm_api_key == "ds_key"
        assert s.active_llm_model_pro == "deepseek-v4-pro"
