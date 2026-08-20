#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SQLite Cache — 持久化缓存层

缓存租户、项目、任务目录、数据源等 MySQL 查询结果，
避免重复查询打挂远程 MySQL。
"""

import sqlite3
import json
import time
from pathlib import Path

DB_PATH = Path(__file__).parent.parent / "webui" / "cache.db"


def _conn():
    c = sqlite3.connect(str(DB_PATH))
    c.execute("PRAGMA journal_mode=WAL")
    return c


def init_db():
    """创建缓存表（如果不存在）"""
    conn = _conn()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS cache (
            key TEXT PRIMARY KEY,
            data_json TEXT NOT NULL,
            updated_at REAL NOT NULL
        )
    """)
    conn.commit()
    conn.close()


def get_cache(key: str, ttl: float = 3600) -> list | dict | None:
    """
    从缓存读取数据。
    ttl: 过期时间（秒），默认 1 小时。0 表示永不过期。
    返回 None 表示未命中或已过期。
    """
    conn = _conn()
    try:
        row = conn.execute(
            "SELECT data_json, updated_at FROM cache WHERE key=?",
            (key,),
        ).fetchone()
        if not row:
            return None
        data_json, updated_at = row
        if ttl > 0 and (time.time() - updated_at) > ttl:
            return None
        return json.loads(data_json)
    finally:
        conn.close()


def set_cache(key: str, data: list | dict):
    """写入缓存"""
    conn = _conn()
    conn.execute(
        "INSERT OR REPLACE INTO cache (key, data_json, updated_at) VALUES (?, ?, ?)",
        (key, json.dumps(data, ensure_ascii=False), time.time()),
    )
    conn.commit()
    conn.close()


def invalidate(key: str):
    """删除指定缓存"""
    conn = _conn()
    conn.execute("DELETE FROM cache WHERE key=?", (key,))
    conn.commit()
    conn.close()
