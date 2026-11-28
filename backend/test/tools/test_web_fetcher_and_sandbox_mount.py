import os
import subprocess
from unittest.mock import MagicMock, patch

from services.export import ExportService
from tools.code_executor import CodeExecutor
import tools.code_executor as code_executor_module
from tools.web_fetcher import fetch_page_excerpt, validate_fetch_url


class TestWebFetcher:
    def test_rejects_private_and_invalid_urls(self):
        for bad in (
            "http://localhost:8000/secret",
            "http://127.0.0.1/admin",
            "http://192.168.1.10/data",
            "http://10.0.0.1/internal",
            "http://169.254.169.254/latest/meta-data",
            "ftp://example.com/file",
            "https://user:pass@example.com/",
        ):
            ok, _, err = validate_fetch_url(bad)
            assert ok is False, f"Expected rejection for {bad}, got ok=True"
            assert err

    @patch("tools.web_fetcher.settings")
    @patch("tools.web_fetcher.requests.post")
    def test_fetch_page_excerpt_uses_deepseek_fetch(self, mock_post, mock_settings):
        mock_settings.deepseek_api_key = "ds-key"
        mock_settings.deepseek_base_url = "https://api.deepseek.com/v1"
        mock_resp = MagicMock()
        mock_resp.json.return_value = {
            "title": "DeepSeek Article",
            "content": "# Heading\n\nBody text from DeepSeek fetch.",
        }
        mock_resp.raise_for_status = MagicMock()
        mock_post.return_value = mock_resp

        res = fetch_page_excerpt("https://example.com/post")
        assert res["ok"] is True
        assert res["title"] == "DeepSeek Article"
        assert "Body text from DeepSeek fetch" in res["excerpt"]
        assert res["domain"] == "example.com"
        assert mock_post.call_args.args[0] == "https://api.deepseek.com/v1/tools/fetch"


class TestSandboxMountAndExportImages:
    def test_docker_mounts_input_dir_readonly_and_collects_charts(self, monkeypatch, tmp_path):
        input_dir = tmp_path / "uploads"
        input_dir.mkdir()
        (input_dir / "sales.csv").write_text("a,b\n1,2\n", encoding="utf-8")
        chart_dest = tmp_path / "charts"

        calls = []

        def fake_run(argv, **kwargs):
            calls.append(argv)
            if argv[:2] == ["docker", "info"]:
                return subprocess.CompletedProcess(argv, 0, stdout="ok", stderr="")
            if argv[:3] == ["docker", "image", "inspect"]:
                return subprocess.CompletedProcess(argv, 0, stdout="[]", stderr="")
            if argv[:2] == ["docker", "run"]:
                # 模拟容器内写入图表到 /workspace (即挂载的 workdir)
                vol = argv[argv.index("-v") + 1]
                host_workdir = vol.split(":/workspace")[0]
                with open(os.path.join(host_workdir, "chart1.png"), "wb") as f:
                    f.write(b"\x89PNG\r\n\x1a\n")
                return subprocess.CompletedProcess(argv, 0, stdout="chart1.png\n", stderr="")
            raise AssertionError(f"unexpected argv: {argv}")

        monkeypatch.setattr(subprocess, "run", fake_run)
        monkeypatch.setattr(code_executor_module, "_docker_daemon_ok", None)

        executor = CodeExecutor(backend="docker")
        result = executor.run("print('ok')", input_dir=str(input_dir), chart_output_dir=str(chart_dest))

        assert result["success"] is True
        assert len(result["chart_files"]) == 1
        assert (chart_dest / "chart1.png").is_file()

        run_argv = next(a for a in calls if a[:2] == ["docker", "run"])
        # 第一个 -v 必须是 :/workspace，第二个 -v 必须是 :/inputs:ro
        v_indices = [i for i, tok in enumerate(run_argv) if tok == "-v"]
        assert len(v_indices) == 2
        assert run_argv[v_indices[0] + 1].endswith(":/workspace")
        assert run_argv[v_indices[1] + 1].endswith(":/inputs:ro")

    def test_resolve_local_image_maps_static_to_images(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        img_dir = tmp_path / "images" / "reports" / "5"
        img_dir.mkdir(parents=True)
        img_file = img_dir / "trend.png"
        img_file.write_bytes(b"fake")

        resolved = ExportService._resolve_local_image("/static/reports/5/trend.png")
        assert resolved is not None
        assert resolved.endswith(os.path.join("images", "reports", "5", "trend.png"))
