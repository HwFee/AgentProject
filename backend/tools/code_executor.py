import glob
import logging
import os
import shutil
import subprocess
import tempfile
from typing import Dict, List, Optional

from config.settings import settings

logger = logging.getLogger(__name__)

# Docker 预检超时（秒）：守护进程不可达时快速失败，避免拖慢 data_analyze 步骤
PREFLIGHT_TIMEOUT_SECONDS = 5

# 沙箱资源限制（与 docker run 参数一致）
DOCKER_MEMORY = "512m"
DOCKER_CPUS = "1"
DOCKER_PIDS_LIMIT = 64

# 容器内非 root 用户（与 backend/docker/code-runner.Dockerfile 一致）
DOCKER_RUN_USER = "1000:1000"

# 数据分析代码生成的图表扩展名（skills/adapters/data_analyze.py 按此识别）
CHART_EXTENSIONS = (".png", ".jpg", ".jpeg", ".svg")

_docker_daemon_ok: Optional[bool] = None


class SandboxUnavailable(Exception):
    """代码执行沙箱不可用（Docker 守护进程未运行 / CLI 缺失 / 镜像不存在）。"""


class DockerSandboxExecutor:
    """基于 `docker run` 的代码执行沙箱。"""

    def __init__(self, timeout: int = 60, image: Optional[str] = None):
        self.timeout = timeout
        self.image = image or settings.code_exec_docker_image

    def run(
        self,
        code: str,
        input_dir: Optional[str] = None,
        chart_output_dir: Optional[str] = None,
    ) -> Dict:
        self._ensure_docker_ready()

        workdir = tempfile.mkdtemp(prefix="code-exec-")
        cid_file = os.path.join(workdir, "container.id")
        try:
            script_path = os.path.join(workdir, "main.py")
            with open(script_path, "w", encoding="utf-8") as f:
                f.write(code)

            try:
                os.chmod(workdir, 0o777)
            except OSError:
                pass

            argv = self._build_argv(workdir, cid_file, input_dir=input_dir)
            try:
                result = subprocess.run(
                    argv, capture_output=True, text=True, timeout=self.timeout
                )
            except subprocess.TimeoutExpired:
                self._kill_container(cid_file)
                return {
                    "success": False,
                    "output": "",
                    "error": f"Code execution timed out after {self.timeout}s",
                    "chart_files": [],
                }
            except Exception as e:
                return {
                    "success": False,
                    "output": "",
                    "error": str(e),
                    "chart_files": [],
                }

            stdout = result.stdout or ""
            stderr = result.stderr or ""

            if result.returncode != 0:
                error_msg = stderr or stdout or "Execution failed"
                return {
                    "success": False,
                    "output": "",
                    "error": error_msg.strip(),
                    "chart_files": [],
                }

            chart_files = self._collect_chart_files(workdir, dest_dir=chart_output_dir)
            return {
                "success": True,
                "output": stdout.strip(),
                "error": "",
                "chart_files": chart_files,
            }
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def _build_argv(
        self,
        workdir: str,
        cid_file: str,
        input_dir: Optional[str] = None,
    ) -> List[str]:
        """构造 docker run 参数。确保 -v <workdir>:/workspace 始终为第一个 -v 参数。"""
        volume = f"{workdir.replace(os.sep, '/')}:/workspace"
        argv = [
            "docker", "run",
            "--rm",
            "--network", "none",
            "--memory", DOCKER_MEMORY,
            "--cpus", DOCKER_CPUS,
            "--pids-limit", str(DOCKER_PIDS_LIMIT),
            "--read-only",
            "--tmpfs", "/tmp",
            "--cidfile", cid_file,
            "-v", volume,
        ]
        if input_dir and os.path.isdir(input_dir):
            abs_input = os.path.abspath(input_dir).replace(os.sep, "/")
            argv.extend(["-v", f"{abs_input}:/inputs:ro"])

        argv.extend([
            "-w", "/workspace",
            "-u", DOCKER_RUN_USER,
            "-e", "HOME=/tmp",
            "-e", "MPLCONFIGDIR=/tmp/mplconfig",
            "-e", "PYTHONDONTWRITEBYTECODE=1",
            "-e", "PYTHONUNBUFFERED=1",
            self.image,
            "python", "/workspace/main.py",
        ])
        return argv

    def _ensure_docker_ready(self) -> None:
        global _docker_daemon_ok
        if _docker_daemon_ok is None:
            try:
                probe = subprocess.run(
                    ["docker", "info"],
                    capture_output=True,
                    text=True,
                    timeout=PREFLIGHT_TIMEOUT_SECONDS,
                )
                _docker_daemon_ok = probe.returncode == 0
            except (subprocess.TimeoutExpired, OSError):
                _docker_daemon_ok = False
        if not _docker_daemon_ok:
            raise SandboxUnavailable(
                "代码执行沙箱不可用：Docker 守护进程未运行（请先启动 Docker Desktop）"
            )
        try:
            inspect = subprocess.run(
                ["docker", "image", "inspect", self.image],
                capture_output=True,
                text=True,
                timeout=PREFLIGHT_TIMEOUT_SECONDS,
            )
        except (subprocess.TimeoutExpired, OSError):
            inspect = None
        if inspect is None or inspect.returncode != 0:
            raise SandboxUnavailable(
                f"代码执行沙箱不可用：镜像 {self.image} 不存在"
                "（请先构建，见 backend/README.md「如何启用代码执行沙箱」）"
            )

    def _kill_container(self, cid_file: str) -> None:
        try:
            with open(cid_file, encoding="utf-8") as f:
                cid = f.read().strip()
            if not cid:
                return
            subprocess.run(
                ["docker", "kill", cid],
                capture_output=True,
                text=True,
                timeout=PREFLIGHT_TIMEOUT_SECONDS,
            )
        except Exception:
            logger.exception("Failed to kill container %s", cid_file)

    def _collect_chart_files(
        self, workdir: str, dest_dir: Optional[str] = None
    ) -> List[str]:
        """把容器 /workspace 里生成的图表复制回目标目录（默认进程 CWD）。"""
        target_dir = dest_dir or os.getcwd()
        if dest_dir:
            os.makedirs(target_dir, exist_ok=True)
        collected: List[str] = []
        for ext in CHART_EXTENSIONS:
            for chart in sorted(glob.glob(os.path.join(workdir, f"*{ext}"))):
                try:
                    dest_path = os.path.join(target_dir, os.path.basename(chart))
                    shutil.copy2(chart, dest_path)
                    collected.append(dest_path)
                except OSError:
                    logger.warning("Failed to copy chart %s to %s", chart, target_dir)
        return collected


class CodeExecutor:
    """LLM 生成 Python 代码的执行器。"""

    def __init__(self, timeout: int = 30, backend: Optional[str] = None):
        self.timeout = timeout
        self.backend = backend or settings.code_exec_backend

    def run(
        self,
        code: str,
        input_dir: Optional[str] = None,
        chart_output_dir: Optional[str] = None,
    ) -> Dict:
        backend = self.backend
        if backend == "host":
            logger.warning(
                "!!! code_exec_backend=host：正在宿主机直接执行 LLM 生成的代码，"
                "存在任意代码执行（RCE）风险，仅限本地调试，生产环境严禁使用 !!!"
            )
            return self._run_on_host(code)
        if backend == "docker":
            return DockerSandboxExecutor(
                timeout=self.timeout, image=settings.code_exec_docker_image
            ).run(code, input_dir=input_dir, chart_output_dir=chart_output_dir)
        if backend != "disabled":
            logger.warning(
                "code_exec_backend=%s 未识别，按 disabled 处理（跳过代码执行）", backend
            )
        return {
            "success": False,
            "output": "",
            "error": "代码执行沙箱已禁用（code_exec_backend=disabled）",
            "skipped": True,
            "chart_files": [],
        }

    def _run_on_host(self, code: str) -> Dict:
        """旧宿主子进程执行路径（不安全，仅 code_exec_backend=host 时可达）。"""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".py", delete=False, encoding="utf-8"
        ) as f:
            wrapped_code = (
                "import sys\n"
                "from io import StringIO\n"
                "_stdout = StringIO()\n"
                "_stderr = StringIO()\n"
                "_old_stdout = sys.stdout\n"
                "_old_stderr = sys.stderr\n"
                "sys.stdout = _stdout\n"
                "sys.stderr = _stderr\n"
                f"{code}\n"
                "sys.stdout = _old_stdout\n"
                "sys.stderr = _old_stderr\n"
                "print('__EXEC_RESULT__')\n"
                "print(_stdout.getvalue(), end='')\n"
                "print(_stderr.getvalue(), end='')\n"
            )
            f.write(wrapped_code)
            temp_path = f.name

        try:
            result = subprocess.run(
                ["python", temp_path],
                capture_output=True,
                text=True,
                timeout=self.timeout,
            )
            stdout = result.stdout
            stderr = result.stderr

            if result.returncode != 0:
                error_msg = stderr or stdout or "Execution failed"
                error_msg = error_msg.replace(temp_path, "<script>")
                return {
                    "success": False,
                    "output": "",
                    "error": error_msg,
                    "chart_files": [],
                }

            if "__EXEC_RESULT__" in stdout:
                parts = stdout.split("__EXEC_RESULT__")
                actual_output = parts[0].strip() if parts else stdout.strip()
            else:
                actual_output = stdout.strip()

            return {
                "success": True,
                "output": actual_output,
                "error": "",
                "chart_files": [],
            }

        except subprocess.TimeoutExpired:
            return {
                "success": False,
                "output": "",
                "error": f"Code execution timed out after {self.timeout}s",
                "chart_files": [],
            }
        except Exception as e:
            return {
                "success": False,
                "output": "",
                "error": str(e),
                "chart_files": [],
            }
        finally:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
