#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
FetchSourceColumns — 通过 MySQL JDBC 获取源平台任务脚本并解析字段映射

用法（从 app.py 调用）:
    from fetch_source_columns import fetch
    result = fetch(host, user, password, database, port, sql)

用法（CLI）:
    python fetch_source_columns.py <host> <user> <password> <db> <port> "<sql>"

默认连接配置 charset=utf8mb4，解析顺序：Base64 → gzip 解压（如有）→ JSON。
"""

import json
import base64
import gzip
import sys

MYSQL_CHARSET = "utf8mb4"   # MySQL 连接字符集
PY_CHARSET    = "utf-8"    # Python decode 编码


def _decode_script(raw_data) -> dict:
    """
    解码源平台任务脚本 — 参照 query_sql_text.py 的方式。

    存储: json_str → gzip → base64 → MySQL TEXT 列
    pymysql 返回 str 时已按 charset 转换，需用 latin-1 还原原始字节。
    """
    # pymysql 返回 str（已按连接 charset 转换），用 latin-1 还原原始字节
    if isinstance(raw_data, str):
        raw_bytes = raw_data.encode('latin-1')
    elif isinstance(raw_data, bytes):
        raw_bytes = raw_data
    else:
        raw_bytes = str(raw_data).encode('latin-1')

    # Base64 解码
    decoded_bytes = base64.b64decode(raw_bytes)

    # 检测 gzip 并解压
    idx = decoded_bytes.find(b'\x1f\x8b')
    if idx >= 0:
        try:
            decoded_bytes = gzip.decompress(decoded_bytes[idx:])
        except (gzip.BadGzipFile, OSError):
            pass

    # UTF-8 解码 → JSON
    text = decoded_bytes.decode('utf-8')
    return json.loads(text)


def fetch(host: str, user: str, password: str, database: str, port: int, sql: str) -> dict:
    """
    连接 MySQL 执行 SQL，解析 Base64 任务脚本，返回字段映射。

    返回值:
        {"columns": [...], "sourceTable": "...", "targetTable": "..."}
    """
    import pymysql

    conn = None
    try:
        conn = pymysql.connect(
            host=host, port=port, user=user, password=password,
            database=database, charset=MYSQL_CHARSET, connect_timeout=10,
        )
        cursor = conn.cursor()
        cursor.execute(sql)
        row = cursor.fetchone()
        cursor.close()

        if not row or not row[0]:
            raise ValueError("SQL 未返回任何结果，或第一列为空")

        raw_data = row[0]
        script = _decode_script(raw_data)

        # ── 根据 JSON 结构分派：新格式 (parser/job) vs 旧格式 (steps) ──
        if "steps" in script:
            columns, src_table, tgt_table = _parse_steps_format(script)
        else:
            columns, src_table, tgt_table = _parse_parser_job_format(script)

        return {"columns": columns, "sourceTable": src_table, "targetTable": tgt_table}

    finally:
        if conn:
            conn.close()


def _parse_steps_format(script: dict):
    """解析旧格式 {steps: [{columnMapping, parameter:{column,connection}}]}"""
    steps = script.get("steps", [])
    reader_cols = []   # [{name, type}]
    writer_cols = []   # [name string]
    column_mapping = []  # [{sourceColName, dstColName}]
    src_table = ""
    tgt_table = ""

    for step in steps:
        param = step.get("parameter", {})

        # columnMapping 列表
        cm = step.get("columnMapping")
        if isinstance(cm, list) and cm:
            column_mapping = cm

        # 读取 column
        cols = param.get("column", [])
        if cols and isinstance(cols[0], dict) and "type" in cols[0]:
            # 这是 reader（column 是 {name, index, type} 对象）
            reader_cols = [{"name": c.get("name", ""), "type": c.get("type", "")} for c in cols]
            conn = param.get("connection", [{}])
            src_table = (conn[0].get("table", [""]) or [""])[0] if conn else ""
        elif cols and isinstance(cols[0], str):
            # 这是 writer（column 是字符串数组）
            writer_cols = cols
            conn = param.get("connection", [{}])
            tgt_table = (conn[0].get("table", [""]) or [""])[0] if conn else ""

    # 构建 columns: 优先用 columnMapping，回退到 reader/writer 列直接匹配
    columns = []
    if column_mapping:
        for cm in column_mapping:
            src_name = cm.get("sourceColName", "")
            dst_name = cm.get("dstColName", "")
            # 从 reader_cols 匹配类型
            src_type = next((rc["type"] for rc in reader_cols if rc["name"] == src_name), "")
            columns.append({
                "columnMapping": {
                    "source": {"field": src_name, "type": src_type},
                    "target": {"field": dst_name, "type": ""},
                },
                "parameter": {
                    "source": {"name": src_name, "type": src_type},
                    "target": {"name": dst_name, "type": ""},
                }
            })
    else:
        # 无 columnMapping，按位置匹配
        for i, rc in enumerate(reader_cols):
            wc = writer_cols[i] if i < len(writer_cols) else ""
            columns.append({
                "columnMapping": {
                    "source": {"field": rc["name"], "type": rc["type"]},
                    "target": {"field": wc, "type": ""},
                },
                "parameter": {
                    "source": {"name": rc["name"], "type": rc["type"]},
                    "target": {"name": wc, "type": ""},
                }
            })

    return columns, src_table, tgt_table


def _parse_parser_job_format(script: dict):
    """解析新格式 {parser: "...", job: "..."}"""
    # 解析 job
    job_str = script.get("job", "{}")
    job_obj = json.loads(job_str) if isinstance(job_str, str) else job_str
    content = (
        job_obj.get("job", {}).get("content", [])
        or job_obj.get("content", [])
    )
    if not content:
        raise ValueError("job.content 为空，无法解析字段")

    item = content[0]
    reader_param = item.get("reader", {}).get("parameter", {})
    writer_param = item.get("writer", {}).get("parameter", {})
    reader_cols = reader_param.get("column", [])
    writer_cols = writer_param.get("column", [])

    # 解析 parser
    parser_str = script.get("parser", "{}")
    parser_obj = json.loads(parser_str) if isinstance(parser_str, str) else parser_str
    keymap = parser_obj.get("keymap", {})
    src_keys = keymap.get("source", [])
    tgt_keys = keymap.get("target", [])

    columns = []
    for i, sk in enumerate(src_keys):
        tk = tgt_keys[i] if i < len(tgt_keys) else {}
        rp = reader_cols[i] if i < len(reader_cols) else {}
        wp = writer_cols[i] if i < len(writer_cols) else {}
        columns.append({
            "columnMapping": {
                "source": {"field": sk.get("key", ""), "type": sk.get("type", "")},
                "target": {"field": tk.get("key", ""), "type": tk.get("type", "")},
            },
            "parameter": {
                "source": {"name": rp.get("name", rp.get("key", "")), "type": rp.get("type", "")},
                "target": {"name": wp.get("name", wp.get("key", "")), "type": wp.get("type", "")},
            }
        })

    # 提取表名
    rconn = reader_param.get("connection", [{}])
    wconn = writer_param.get("connection", [{}])
    src_table = (rconn[0].get("table", [""]) or [""])[0] if rconn else ""
    tgt_table = (wconn[0].get("table", [""]) or [""])[0] if wconn else ""

    return columns, src_table, tgt_table


# ============================================================
# CLI
# ============================================================
if __name__ == "__main__":
    if len(sys.argv) < 7:
        print("Usage: fetch_source_columns.py <host> <user> <password> <db> <port> <sql>", file=sys.stderr)
        sys.exit(1)

    h, u, p, d = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
    port, query = int(sys.argv[5]), sys.argv[6]

    try:
        result = fetch(h, u, p, d, port, query)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except Exception as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
