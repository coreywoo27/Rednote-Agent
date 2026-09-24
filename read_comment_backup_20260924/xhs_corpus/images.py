"""图片下载:CDN 图片落盘到 <images_dir>/<note_id>/,幂等可续传。"""

from __future__ import annotations

import logging
import re
import time
import urllib.request
from pathlib import Path

from .meta import _EXT_RE  # 复用扩展名识别

log = logging.getLogger("xhs_corpus")

_REFERER = "https://www.rednote.com/"
_FALLBACK_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


def _ext(url: str) -> str:
    m = _EXT_RE.search(url)
    ext = (m.group(1).lower() if m else "jpg")
    return "jpg" if ext == "jpeg" else ext


def _fetch(url: str, path: Path, user_agent: str, timeout: float = 20.0) -> bool:
    """单次下载;CDN 要求 Referer,缺失会 403。半截文件一律删除。"""
    request = urllib.request.Request(
        url, headers={"User-Agent": user_agent, "Referer": _REFERER}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp, path.open("wb") as f:
            f.write(resp.read())
    except Exception as e:
        log.debug("下载失败 %s: %s", url, e)
        try:
            path.unlink()
        except OSError:
            pass
        return False
    if path.stat().st_size == 0:
        try:
            path.unlink()
        except OSError:
            pass
        return False
    return True


def download_images(
    note_id: str, urls: list[str], images_dir: str | Path, user_agent: str = ""
) -> list[str]:
    """下载某篇笔记的全部图片,返回已落盘文件的路径列表。

    幂等:已存在的非空文件直接跳过(重跑不重复下载);单图失败重试一次,
    仍失败则跳过并记 warning,不中断其余图片。
    """
    out_dir = Path(images_dir) / note_id
    out_dir.mkdir(parents=True, exist_ok=True)
    ua = user_agent or _FALLBACK_UA
    saved: list[str] = []
    # 去重且保序
    for i, url in enumerate(dict.fromkeys(u for u in urls if isinstance(u, str) and u), 1):
        path = out_dir / f"{i:02d}.{_ext(url)}"
        if path.exists() and path.stat().st_size > 0:
            saved.append(str(path))
            continue
        if not _fetch(url, path, ua):
            time.sleep(1.0)  # 简单退避后重试一次
            if not _fetch(url, path, ua):
                log.warning("图片下载失败,已跳过 %s(笔记 %s 第 %d 张)", url, note_id, i)
                continue
        saved.append(str(path))
    log.info("笔记 %s 图片:%d/%d 张落盘 → %s", note_id, len(saved), len(urls), out_dir)
    return saved
