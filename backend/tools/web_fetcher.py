import ipaddress
import socket
from typing import Dict, Optional
from urllib.parse import urlparse

import requests

from config.settings import settings


def _is_disallowed_host(hostname: str) -> bool:
    if not hostname:
        return True
    lowered = hostname.strip().lower()
    if lowered in ("localhost", "127.0.0.1", "::1", "0.0.0.0"):
        return True
    try:
        ip = ipaddress.ip_address(lowered)
        return (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        )
    except ValueError:
        pass

    try:
        for info in socket.getaddrinfo(lowered, None):
            addr = info[4][0]
            ip = ipaddress.ip_address(addr)
            if (
                ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_multicast
                or ip.is_reserved
                or ip.is_unspecified
            ):
                return True
    except OSError:
        # 无法解析时允许交给远端 DeepSeek Fetch 判断，仅拦截明确内网 IP/localhost
        return False
    return False


def validate_fetch_url(url: str) -> tuple[bool, str, str]:
    """校验待抓取 URL（仅允许 http/https、长度<=8192、无内嵌凭据、非内网地址）。"""
    if not url or len(url) > 8192:
        return False, "", "URL 为空或超过长度限制"
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return False, "", "URL 解析失败"
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False, "", "仅支持 http/https URL"
    if parsed.username or parsed.password:
        return False, "", "URL 不允许包含用户名或密码"
    hostname = parsed.hostname or ""
    if _is_disallowed_host(hostname):
        return False, "", "禁止访问内网或本地地址"
    return True, hostname, ""


def fetch_page_excerpt(
    url: str,
    timeout: float = 15.0,
    max_chars: int = 2500,
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
) -> Dict:
    """使用 DeepSeek Fetch API (/tools/fetch) 抓取目标网页正文 Markdown 摘录。"""
    ok, domain, err = validate_fetch_url(url)
    if not ok:
        return {"ok": False, "title": "", "excerpt": "", "domain": domain, "error": err}

    resolved_key = api_key if api_key is not None else (getattr(settings, "deepseek_api_key", "") or "")
    resolved_base = (
        base_url
        if base_url is not None
        else (getattr(settings, "deepseek_base_url", "https://api.deepseek.com/v1") or "https://api.deepseek.com/v1")
    ).rstrip("/")

    if not resolved_key:
        return {
            "ok": False,
            "title": "",
            "excerpt": "",
            "domain": domain,
            "error": "DeepSeek API key 未配置",
        }

    endpoint = f"{resolved_base}/tools/fetch"
    headers = {
        "Authorization": f"Bearer {resolved_key}",
        "Content-Type": "application/json",
    }
    try:
        resp = requests.post(
            endpoint,
            headers=headers,
            json={"url": url.strip()},
            timeout=timeout,
        )
        resp.raise_for_status()
        data = resp.json() or {}
        title = str(data.get("title") or "").strip()
        content = str(data.get("content") or "").strip()
        return {
            "ok": bool(content),
            "title": title,
            "excerpt": content[:max_chars],
            "domain": domain,
            "error": "" if content else "抓取返回空内容",
        }
    except Exception as e:
        return {
            "ok": False,
            "title": "",
            "excerpt": "",
            "domain": domain,
            "error": str(e),
        }
