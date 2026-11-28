from unittest.mock import MagicMock, patch

from tools.web_search import WebSearchTool


class TestWebSearchTool:
    def test_init_exposes_has_paid_api(self):
        tool = WebSearchTool(api_key="test-key")
        assert tool.has_paid_api is True
        empty_tool = WebSearchTool(api_key="")
        assert empty_tool.has_paid_api is False

    @patch("tools.web_search.settings")
    @patch("tools.web_search.requests.post")
    def test_search_deepseek_success(self, mock_post, mock_settings):
        mock_settings.deepseek_api_key = "ds-key"
        mock_settings.deepseek_base_url = "https://api.deepseek.com/v1"

        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "results": [
                {
                    "title": "DeepSeek Docs",
                    "url": "https://api-docs.deepseek.com/",
                    "snippet": "Official docs",
                    "summary": "Long summary",
                    "rerank_score": 2.4,
                }
            ]
        }
        mock_resp.raise_for_status = MagicMock()
        mock_post.return_value = mock_resp

        tool = WebSearchTool()
        results = tool.search("DeepSeek API", num_results=3, ori_question="What is DeepSeek?")

        assert len(results) == 1
        assert results[0]["title"] == "DeepSeek Docs"
        assert results[0]["link"] == "https://api-docs.deepseek.com/"
        assert results[0]["rerank_score"] == 2.4

        call_kwargs = mock_post.call_args
        assert call_kwargs.args[0] == "https://api.deepseek.com/v1/tools/search"
        assert call_kwargs.kwargs["headers"]["Authorization"] == "Bearer ds-key"
        assert call_kwargs.kwargs["json"]["query"] == "DeepSeek API"
        assert call_kwargs.kwargs["json"]["count"] == 3
        assert call_kwargs.kwargs["json"]["ori_question"] == "What is DeepSeek?"
