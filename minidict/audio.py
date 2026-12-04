# -*- coding: utf-8 -*-
"""词条音频播放（零依赖）：MDD 资源字节 -> Windows 本地播放。

- .wav：winsound.PlaySound 内存播放（SND_ASYNC 不阻塞 UI 线程）；
- .mp3/.m4a 等：MCI（mciSendString）需临时文件，播放句柄用完即收；
- 非 Windows 或失败返回 False，调用方静默（状态栏可提示）。

MCI 的 alias 采用「一次一 alias、新开先关旧」策略：播放完成时机无法
可靠感知，堆积别名会让 MCI 拒绝新会话，收旧即可保持可用。
"""
import os
import sys

_ALIAS = "minidict_audio_1"


def play(data: bytes, ext: str = "") -> bool:
    """播放资源字节。data 为 MDD 记录的原始文件字节；ext 影响解码通道。"""
    if not data or sys.platform != "win32":
        return False
    ext = (ext or "").lower().lstrip(".")
    if ext == "wav" or data[:4] == b"RIFF":
        try:
            import winsound
            winsound.PlaySound(data, winsound.SND_MEMORY | winsound.SND_ASYNC)
            return True
        except Exception:
            return False
    return _play_mci(data, ext or "mp3")


def _play_mci(data: bytes, ext: str) -> bool:
    """MCI 播放 mp3/m4a 等：写临时文件 -> open/play -> 异步。"""
    try:
        import ctypes
        import tempfile
        import time

        safe_ext = "".join(c for c in ext if c.isalnum())[:5] or "mp3"
        cache = os.environ.get("WB_CACHE_DIR",
                               os.path.join(tempfile.gettempdir(), "minidict-audio"))
        os.makedirs(cache, exist_ok=True)
        path = os.path.join(cache, f"mci-{os.getpid()}-{int(time.time()*1000)}.{safe_ext}")
        with open(path, "wb") as f:
            f.write(data)
        mci = ctypes.windll.winmm.mciSendStringW

        def send(cmd: str) -> int:
            return mci(cmd.replace('"', "'"), None, 0, 0)

        send(f"close {_ALIAS}")                 # 旧会话先收（幂等）
        if send(f'open "{path}" type mpegvideo alias {_ALIAS}') != 0:
            os.remove(path)
            return False
        send(f"play {_ALIAS}")
        # 文件已 open 进 MCI，立即删盘失败也无妨；下轮同路径覆盖
        try:
            os.remove(path)
        except OSError:
            pass
        return True
    except Exception:
        return False
