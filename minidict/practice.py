"""本地单词卡片复习记录与轻量复习间隔。"""
from __future__ import annotations

import json
import os
import random
import time
from datetime import datetime, timedelta, timezone
from typing import Iterable


RATINGS = ("known", "unsure", "unknown")
RATING_LABELS = {
    "known": "认识",
    "unsure": "模糊",
    "unknown": "不认识",
}
MAX_EVENTS = 5000


def _word_key(word: str) -> str:
    return str(word).strip().casefold()


def _as_utc(value: datetime | None = None) -> datetime:
    value = value or datetime.now(timezone.utc)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _format_time(value: datetime) -> str:
    return _as_utc(value).isoformat(timespec="seconds")


def _parse_time(value) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return _as_utc(datetime.fromisoformat(value.strip().replace("Z", "+00:00")))
    except (TypeError, ValueError, OverflowError):
        return None


class PracticeBook:
    """按词保存熟悉度摘要，并保留最近 5000 次逐次复习记录。

    独立 JSON 文件，不改变现有 mywords.json 字符串列表格式。
    """

    def __init__(self, path: str):
        self.path = path
        self._data = {"version": 1, "words": {}, "events": []}
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if not isinstance(raw, dict) or not isinstance(raw.get("words", {}), dict):
                raise ValueError("invalid practice data")
            words = {}
            for key, item in raw.get("words", {}).items():
                if not isinstance(key, str) or not isinstance(item, dict):
                    continue
                rating = item.get("familiarity")
                if rating not in RATINGS:
                    continue
                word = str(item.get("word", "")).strip()
                if not word:
                    continue
                try:
                    count = max(0, int(item.get("review_count", 0)))
                    interval = max(0.0, float(item.get("interval_days", 0)))
                except (TypeError, ValueError, OverflowError):
                    continue
                words[key] = {
                    "word": word,
                    "review_count": count,
                    "familiarity": rating,
                    "last_reviewed_at": item.get("last_reviewed_at"),
                    "interval_days": interval,
                    "due_at": item.get("due_at"),
                }
            events = raw.get("events", [])
            if not isinstance(events, list):
                events = []
            clean_events = [e for e in events[-MAX_EVENTS:]
                            if isinstance(e, dict)
                            and isinstance(e.get("word"), str)
                            and e.get("rating") in RATINGS]
            self._data = {"version": 1, "words": words, "events": clean_events}
        except Exception:
            # 保留损坏文件，避免静默覆盖个人记录。
            try:
                os.replace(self.path, f"{self.path}.corrupt-{int(time.time() * 1000)}")
            except Exception:
                pass

    def _save_to(self, path: str) -> None:
        parent = os.path.dirname(os.path.abspath(path))
        os.makedirs(parent, exist_ok=True)
        tmp = path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        except Exception:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass
            raise

    def _save(self) -> None:
        self._save_to(self.path)

    def get(self, word: str) -> dict | None:
        """返回一个词的练习摘要副本；从未练习时返回 None。"""
        item = self._data["words"].get(_word_key(word))
        return dict(item) if item else None

    def all(self) -> dict[str, dict]:
        """返回按规范化词头索引的练习摘要副本。"""
        return {key: dict(value) for key, value in self._data["words"].items()}

    def events(self, word: str | None = None, limit: int = 100) -> list[dict]:
        """按时间倒序返回最近练习事件，可选按单词筛选。"""
        limit = int(limit)
        if limit <= 0:
            return []
        key = _word_key(word) if word else None
        items = [dict(e) for e in self._data["events"]
                 if key is None or _word_key(e.get("word", "")) == key]
        return list(reversed(items[-limit:]))

    def review(self, word: str, rating: str, now: datetime | None = None) -> dict:
        """记录一次评分并返回更新后的摘要。"""
        word = str(word).strip()
        if not word:
            raise ValueError("word must not be empty")
        if rating not in RATINGS:
            raise ValueError(f"rating must be one of {RATINGS!r}")

        now_utc = _as_utc(now)
        key = _word_key(word)
        previous = self._data["words"].get(key, {})
        previous_interval = float(previous.get("interval_days", 0) or 0)
        if rating == "known":
            interval_days = min(90.0, max(2.0, previous_interval * 2.0)) \
                if previous.get("familiarity") == "known" else 2.0
            due = now_utc + timedelta(days=interval_days)
        elif rating == "unsure":
            interval_days = 1.0
            due = now_utc + timedelta(days=1)
        else:
            interval_days = 10.0 / 1440.0
            due = now_utc + timedelta(minutes=10)

        item = {
            "word": word,
            "review_count": int(previous.get("review_count", 0)) + 1,
            "familiarity": rating,
            "last_reviewed_at": _format_time(now_utc),
            "interval_days": round(interval_days, 6),
            "due_at": _format_time(due),
        }
        self._data["words"][key] = item
        self._data["events"].append({
            "word": word,
            "time": item["last_reviewed_at"],
            "rating": rating,
            "due_at": item["due_at"],
        })
        if len(self._data["events"]) > MAX_EVENTS:
            self._data["events"] = self._data["events"][-MAX_EVENTS:]
        self._save()
        return dict(item)

    def select_words(self, words: Iterable[str], mode: str = "due", limit: int = 20,
                     now: datetime | None = None) -> list[str]:
        """选择一轮卡片：due=未练/已到期，weak=未练/模糊/不认识，random=全部随机。"""
        if mode not in ("due", "weak", "random"):
            raise ValueError("mode must be 'due', 'weak', or 'random'")
        cap = max(0, int(limit))
        now_utc = _as_utc(now)
        unique = []
        seen = set()
        for raw in words:
            word = str(raw).strip()
            key = _word_key(word)
            if word and key not in seen:
                seen.add(key)
                unique.append(word)

        if mode == "random":
            selected = list(unique)
            random.shuffle(selected)
        elif mode == "weak":
            selected = [word for word in unique
                        if (self.get(word) is None
                            or self.get(word).get("familiarity") != "known")]
            selected.sort(key=lambda word: {
                "unknown": 0, "unsure": 1, None: 2,
            }.get((self.get(word) or {}).get("familiarity"), 2))
        else:
            selected = []
            due_items = []
            for index, word in enumerate(unique):
                item = self.get(word)
                due = _parse_time(item.get("due_at")) if item else None
                if item is None or due is None or due <= now_utc:
                    due_items.append((due or datetime.min.replace(tzinfo=timezone.utc),
                                     index, word))
            due_items.sort(key=lambda row: (row[0], row[1]))
            selected = [word for _, _, word in due_items]
        return selected[:cap]

    def counts(self, words: Iterable[str], now: datetime | None = None) -> dict[str, int]:
        """汇总收藏词总数、练习数、到期数和不熟悉数。"""
        unique = []
        seen = set()
        for word in words:
            key = _word_key(word)
            if key and key not in seen:
                seen.add(key)
                unique.append(str(word).strip())
        due = self.select_words(unique, "due", len(unique), now)
        weak = self.select_words(unique, "weak", len(unique), now)
        reviewed = sum(1 for word in unique if self.get(word))
        return {"total": len(unique), "reviewed": reviewed,
                "due": len(due), "weak": len(weak)}

    def export_to(self, path: str) -> None:
        """将当前复习记录导出为独立 JSON 备份。"""
        if os.path.abspath(path) == os.path.abspath(self.path):
            return
        self._save_to(path)
