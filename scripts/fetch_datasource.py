#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fetch_datasource — 从源 MySQL 获取数据源配置

通过 tenant_id + project_id 查询 ide.rdos_batch_data_source_center +
dt_pub_service.dsc_info，解析 Base64 data_json 并组装为标准数据源格式。
"""

import json
import base64
import pymysql

# DTStack 标准 dataSourceType 编码（与 type_registry.json / references/model 模板一致）
TYPE_CODE_MAP = {
    1: "MySQL", 2: "Oracle", 3: "SQLServer", 4: "PostgreSQL", 45: "HDFS",
    21: "GaussDB", 25: "ClickHouse", 118: "StarRocks", 119: "Doris",
}


def fetch_datasources(tenant_id: int, project_id: int,
                      host: str, port: int, user: str, password: str) -> list:
    """
    根据 tenant_id / project_id 获取数据源配置。
    返回: [{name, type, raw: {dataSourceName, dataSourceType, ...}}]
    """
    conn = pymysql.connect(
        host=host, port=port, user=user, password=password,
        charset="utf8mb4", connect_timeout=10,
    )

    # Step 1: ide.rdos_batch_data_source_center — 获取 sourceIds 映射
    source_map = {}
    with conn.cursor() as c:
        c.execute(
            "SELECT id, dt_center_source_id FROM ide.rdos_batch_data_source_center "
            "WHERE tenant_id=%s AND project_id=%s",
            (tenant_id, project_id),
        )
        for row in c.fetchall():
            source_map[row[1]] = row[0]

    if not source_map:
        conn.close()
        return []

    ids = list(source_map.keys())

    # Step 2: dt_pub_service.dsc_info — 获取数据源详细信息
    with conn.cursor() as c:
        placeholders = ",".join(["%s"] * len(ids))
        c.execute(
            f"SELECT data_name, data_type_code, id, data_json "
            f"FROM dt_pub_service.dsc_info WHERE id IN ({placeholders})",
            ids,
        )
        rows = c.fetchall()

    conn.close()

    # Step 3: 组装结果
    result = []
    for row in rows:
        data_name = row[0]
        data_type_code = row[1]
        dt_center_source_id = row[2]
        data_json_b64 = row[3] or ""

        try:
            binary = base64.b64decode(data_json_b64 if isinstance(data_json_b64, str) else data_json_b64)
            extra = json.loads(binary.decode("utf-8"))
        except Exception:
            extra = {}

        type_label = TYPE_CODE_MAP.get(data_type_code, "MySQL")

        ds = {
            "dataSourceName": data_name or "",
            "dataSourceType": data_type_code,
            "dtCenterSourceId": dt_center_source_id,
            "sourceIds": source_map.get(dt_center_source_id, 0),
            "jdbc": extra.get("jdbcUrl", extra.get("jdbc", "")),
            "username": extra.get("username", ""),
            "password": extra.get("password", ""),
            "defaultFS": extra.get("defaultFS", ""),
            "hadoopConfig": extra.get("hadoopConfig", "{}"),
            "path": extra.get("path", ""),
            "fileType": extra.get("fileType", ""),
        }
        result.append({"name": data_name, "type": data_type_code, "type_label": type_label, "raw": ds})

    return result
