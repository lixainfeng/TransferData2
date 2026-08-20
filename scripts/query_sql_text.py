"""
查询 rdos_batch_task.sql_text，解析为字段映射格式并打印
"""
import pymysql
import base64
import json

config = {
    "host": "192.168.59.11",
    "port": 3306,
    "user": "root",
    "password": "Sf@123456",
    "database": "test",
}

# 类型映射
TYPE_MAP = {
    "HIVE": "hive",
    "POSTGRE_SQL": "postgresql",
}

try:
    conn = pymysql.connect(**config)
    cursor = conn.cursor()

    cursor.execute("""
        SELECT CAST(sql_text AS BINARY)
        FROM rdos_batch_task
        WHERE name='Hive同步CDM测点信息到PostgreSQL'
    """)
    row = cursor.fetchone()
    raw_bytes = row[0]

    # Base64 → JSON
    decoded_bytes = base64.b64decode(raw_bytes)
    obj = json.loads(decoded_bytes.decode("utf-8"))

    steps = obj.get("steps", [])

    # 找 reader 和 writer
    reader = writer = None
    for s in steps:
        if s.get("category") == "reader":
            reader = s
        elif s.get("category") == "writer":
            writer = s

    if not reader or not writer:
        print("未找到 reader/writer")
        cursor.close()
        conn.close()
        exit(1)

    rp = reader["parameter"]
    wp = writer["parameter"]

    # 解析源信息
    src_name = rp.get("dsName", "")
    src_table = rp.get("connection", [{}])[0].get("table", "")
    src_type = TYPE_MAP.get(rp.get("dsType", ""), rp.get("dsType", "").lower())
    src_db = rp.get("path", [""])[0].split("/")[-2].replace(".db", "") if rp.get("path") else ""

    # 解析目标信息
    dst_name = wp.get("dsName", "")
    dst_table_conn = wp.get("connection", [{}])[0].get("table", "")
    if isinstance(dst_table_conn, list):
        dst_table = dst_table_conn[0].strip('"') if dst_table_conn else ""
    else:
        dst_table = str(dst_table_conn).strip('"')
    dst_type = TYPE_MAP.get(wp.get("dsType", ""), wp.get("dsType", "").lower())
    dst_db = wp.get("dsName", "")  # 目标库信息

    # 解析字段映射
    src_columns = rp.get("column", [])
    col_mapping = writer.get("columnMapping", [])

    print("=" * 80)
    print(f"任务: Hive同步CDM测点信息到PostgreSQL")
    print(f"源: {src_name} ({src_type})  ->  目标: {dst_name} ({dst_type})")
    print(f"源表: {src_table}  ->  目标表: {dst_table}")
    print("=" * 80)

    results = []

    if col_mapping:
        # 有显式字段映射
        for cm in col_mapping:
            src_col_name = cm.get("sourceColName", "")
            dst_col_name = cm.get("dstColName", "")

            # 找源字段类型
            src_col_type = ""
            for sc in src_columns:
                if sc.get("name") == src_col_name:
                    src_col_type = sc.get("type", "")
                    break

            item = {
                "是否映射": "是",
                "源名称": src_name,
                "源库": src_db,
                "源表字段": src_col_name,
                "源表字段类型": src_col_type,
                "源表类型": src_type,
                "源表表名": src_table,
                "目标名称": dst_name,
                "目标库": dst_db,
                "目标表字段": dst_col_name,
                "目标表字段类型": src_col_type,
                "目标表类型": dst_type,
                "目标表表名": dst_table,
            }
            results.append(item)
    else:
        # 无显式映射，从 writer column 取
        dst_columns = wp.get("column", [])
        for i, dc in enumerate(dst_columns):
            src_col = src_columns[i] if i < len(src_columns) else {}

            item = {
                "是否映射": "是",
                "源名称": src_name,
                "源库": src_db,
                "源表字段": src_col.get("name", dc),
                "源表字段类型": src_col.get("type", ""),
                "源表类型": src_type,
                "源表表名": src_table,
                "目标名称": dst_name,
                "目标库": dst_db,
                "目标表字段": dc,
                "目标表字段类型": src_col.get("type", ""),
                "目标表类型": dst_type,
                "目标表表名": dst_table,
            }
            results.append(item)

    # 打印
    print(f"\n共 {len(results)} 个字段映射:\n")
    print(json.dumps(results, ensure_ascii=False, indent=2))

    # 保存
    with open("E:/WorkBuddy/2026-06-13-23-40-39/field_mapping.json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print("\n已保存到 field_mapping.json")

    cursor.close()
    conn.close()

except Exception as e:
    print(f"异常: {type(e).__name__}: {e}")
