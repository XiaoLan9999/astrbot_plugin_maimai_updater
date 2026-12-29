from __future__ import annotations

import asyncio
import json
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from .utils import now_ts, safe_int


@dataclass(slots=True)
class UserRecord:
    rating: int = 0
    divingfish_import_token: str = ""
    bound_at: int = 0
    last_sync_at: int = 0
    last_sync_result: str = ""

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "UserRecord":
        if not isinstance(raw, dict):
            return cls()
        return cls(
            rating=safe_int(raw.get("rating"), 0),
            divingfish_import_token=str(raw.get("divingfish_import_token") or ""),
            bound_at=safe_int(raw.get("bound_at"), 0),
            last_sync_at=safe_int(raw.get("last_sync_at"), 0),
            last_sync_result=str(raw.get("last_sync_result") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class UserStore:
    def __init__(self, data_dir: str | Path):
        self.data_dir = Path(data_dir)
        self.path = self.data_dir / "users.json"
        self._lock = asyncio.Lock()
        self._users: dict[str, UserRecord] = {}
        self._load()

    def _load(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return
        except (ValueError, OSError):
            # Never allow a later save to replace an unreadable store with an empty one.
            raise RuntimeError("无法读取 users.json，请检查权限和文件内容，恢复后重载插件。") from None
        if not isinstance(raw, dict) or not all(isinstance(item, dict) for item in raw.values()):
            raise RuntimeError("users.json 结构异常，请恢复文件后重载插件。")
        self._users = {
            str(user_key): UserRecord.from_dict(record)
            for user_key, record in raw.items()
        }

    @staticmethod
    def _write_json(path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp_path.replace(path)

    async def save(self) -> None:
        payload = {
            user_key: record.to_dict()
            for user_key, record in sorted(self._users.items())
        }
        await asyncio.to_thread(self._write_json, self.path, payload)

    def get(self, user_key: str) -> UserRecord:
        return self._users.get(user_key, UserRecord())

    async def set_import_token(self, user_key: str, token: str) -> UserRecord:
        async with self._lock:
            # Each binding has a new identity, even if the user reuses the same token.
            record = replace(self.get(user_key), divingfish_import_token=token)
            self._users[user_key] = record
            await self.save()
            return record

    async def set_sync_result(
        self,
        user_key: str,
        *,
        rating: int,
        result: str,
        expected: UserRecord | None = None,
    ) -> UserRecord | None:
        async with self._lock:
            if expected is not None and self._users.get(user_key) is not expected:
                return None
            record = self.get(user_key)
            record.rating = int(rating or record.rating or 0)
            record.last_sync_at = now_ts()
            record.last_sync_result = result
            self._users[user_key] = record
            await self.save()
            return record

    async def clear_local_profile(
        self, user_key: str, *, result: str, expected: UserRecord | None = None,
    ) -> UserRecord | None:
        async with self._lock:
            if expected is not None and self._users.get(user_key) is not expected:
                return None
            record = self.get(user_key)
            record.rating = 0
            record.last_sync_at = now_ts()
            record.last_sync_result = result
            self._users[user_key] = record
            await self.save()
            return record

    async def remove(self, user_key: str) -> bool:
        async with self._lock:
            existed = user_key in self._users
            self._users.pop(user_key, None)
            await self.save()
            return existed
