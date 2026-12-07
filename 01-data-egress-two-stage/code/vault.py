"""对照表 Vault：SQLite 存储 + HMAC 指纹（不出域）。

对应设计：D3 引用一致性 / D6 指纹不出域 / D5 vault_version 绑定。
demo 简化：密钥落 data/ 目录文件；正式版进系统凭据库（见 README §11-密钥生命周期）。
"""
import hashlib
import hmac
import json
import os
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS entities (
  fingerprint  TEXT PRIMARY KEY,      -- HMAC(密钥, 归一化真值)，不出域的去重主键/盲索引
  placeholder  TEXT UNIQUE NOT NULL,  -- [PROJ_001] / [CUST_002]
  etype        TEXT NOT NULL,         -- project | customer
  true_value   TEXT NOT NULL,         -- 真值，永不出域
  aliases      TEXT NOT NULL DEFAULT '[]',
  created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
"""

PREFIX = {"project": "PROJ", "customer": "CUST"}


ZERO_WIDTH = "​‌‍﻿"


def normalize(text: str) -> str:
    """匹配用温和归一化（D7）：去零宽 + 全角字母数字转半角。

    刻意不做全量 NFKC——NFKC 会把全角标点（，：（））改成半角，破坏往返幂等。
    繁简兼容二期。"""
    out = []
    for c in text:
        if c in ZERO_WIDTH:
            continue
        o = ord(c)
        if 0xFF10 <= o <= 0xFF19 or 0xFF21 <= o <= 0xFF3A or 0xFF41 <= o <= 0xFF5A:
            c = chr(o - 0xFEE0)
        out.append(c)
    return "".join(out)


def normalize_map(text: str):
    """同 normalize，但返回 (归一化文本, 归一化下标->原文下标 映射)。
    用于在原文坐标系做替换，保证未命中部分（含全角标点）原样保留。"""
    out, idx = [], []
    for i, c in enumerate(text):
        if c in ZERO_WIDTH:
            continue
        o = ord(c)
        if 0xFF10 <= o <= 0xFF19 or 0xFF21 <= o <= 0xFF3A or 0xFF41 <= o <= 0xFF5A:
            c = chr(o - 0xFEE0)
        out.append(c)
        idx.append(i)
    return "".join(out), idx


class Vault:
    def __init__(self, db_path: str, key_path: str):
        # check_same_thread=False：FastAPI 线程池/多智能体并发调用需要；WAL + 短事务下安全，
        # 正式版写路径加锁（demo 量级下省略）
        self.db = sqlite3.connect(db_path, check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        self.key = self._load_key(key_path)
        if self.db.execute("SELECT v FROM meta WHERE k='version'").fetchone() is None:
            self.db.execute("INSERT INTO meta(k,v) VALUES('version','1')")
            self.db.commit()

    @staticmethod
    def _load_key(key_path: str) -> bytes:
        if os.path.exists(key_path):
            with open(key_path, encoding="utf-8") as f:
                return bytes.fromhex(f.read().strip())
        key = os.urandom(32)
        with open(key_path, "w", encoding="utf-8") as f:
            f.write(key.hex())
        return key

    def fingerprint(self, true_value: str) -> str:
        """HMAC-SHA256(密钥, 归一化真值)。密钥不落表；指纹只做本地主键，不出域。"""
        return hmac.new(self.key, normalize(true_value).encode("utf-8"), hashlib.sha256).hexdigest()

    @property
    def version(self) -> int:
        return int(self.db.execute("SELECT v FROM meta WHERE k='version'").fetchone()[0])

    def _bump(self):
        self.db.execute("UPDATE meta SET v = CAST(v AS INTEGER) + 1 WHERE k='version'")

    def add(self, etype: str, true_value: str, aliases=()) -> str:
        """登记实体，返回占位符。同一真值重复登记返回原占位符（D3 引用一致性）。"""
        fp = self.fingerprint(true_value)
        row = self.db.execute("SELECT placeholder FROM entities WHERE fingerprint=?", (fp,)).fetchone()
        if row:
            return row[0]
        n = self.db.execute("SELECT COUNT(*) FROM entities WHERE etype=?", (etype,)).fetchone()[0] + 1
        ph = f"[{PREFIX[etype]}_{n:03d}]"
        self.db.execute(
            "INSERT INTO entities(fingerprint,placeholder,etype,true_value,aliases) VALUES(?,?,?,?,?)",
            (fp, ph, etype, true_value, json.dumps(list(aliases), ensure_ascii=False)))
        self._bump()
        self.db.commit()
        return ph

    def patterns(self) -> dict:
        """归一化变体 -> 占位符（含真值本体与全部别名）。"""
        out = {}
        for ph, tv, al in self.db.execute("SELECT placeholder, true_value, aliases FROM entities"):
            for v in {tv, *json.loads(al)}:
                out[normalize(v)] = ph
        return out

    def resolve(self, placeholder: str):
        row = self.db.execute("SELECT true_value FROM entities WHERE placeholder=?", (placeholder,)).fetchone()
        return row[0] if row else None

    def count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM entities").fetchone()[0]

    def close(self):
        self.db.close()
