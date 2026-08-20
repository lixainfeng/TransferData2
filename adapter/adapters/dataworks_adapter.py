#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DataWorks Adapter — DataWorks 导出 JSON → CanonicalTaskModel

将 DataWorks 迁移助手导出的任务数据映射到 TransferData2 的 Canonical IR。

支持的 DataWorks 导出格式：
  基于 DataWorks GetNode/GetTask API 返回结构的 JSON 格式。
  也支持 LHM (Lakehouse Migration) 调度迁移工具的 ReaderOutput 格式。

核心映射：
  DataWorks 任务类型   →  DTStack 任务类型
  ODPS_SQL            →  SparkSql
  DIDE_SHELL          →  Shell
  DI (数据集成)        →  数据同步
  VIRTUAL             →  虚节点
  EMR_HIVE            →  HiveSql
  EMR_SPARK           →  SparkSql
  ODPS_MR             →  SparkSql
  HOLOGRES_SQL        →  SparkSql
  CDH_SPARK           →  SparkSql
  DIDE_PYTHON         →  Python

参考：
  - https://www.alibabacloud.com/help/zh/dataworks/developer-reference/api-dataworks-public-2020-05-18-getnode
  - https://error-center.aliyun.com/document/dataworks-public/2024-05-18/GetTask
"""

import json
import re
import os
from typing import Dict, List, Any, Optional, Tuple
from dataclasses import dataclass, field

# 导入 Canonical Model
import sys
_adapter_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _adapter_dir not in sys.path:
    sys.path.insert(0, _adapter_dir)
from canonical_model import (
    CanonicalProject, GlobalConfig, DataSourceDef, TaskDef,
    ScheduleDef, DataSyncContent, SqlContent, FieldMapping,
)


# ============================================================
# 常量：任务类型映射
# ============================================================

# DataWorks ProgramType → DTStack task_type + format
DATAWORKS_TO_DTSTACK_TYPE: Dict[str, Tuple[str, str]] = {
    # SQL 类
    'ODPS_SQL':      ('SparkSql', 'sql'),
    'EMR_HIVE':      ('HiveSql', 'sql'),
    'EMR_SPARK':     ('SparkSql', 'sql'),
    'CDH_SPARK':     ('SparkSql', 'sql'),
    'HOLOGRES_SQL':  ('SparkSql', 'sql'),
    'CLICK_SQL':     ('SparkSql', 'sql'),
    'ADB_MYSQL':     ('SparkSql', 'sql'),
    'ADB_PG':        ('SparkSql', 'sql'),
    'ODPS_MR':       ('SparkSql', 'sql'),
    'ODPS_SCRIPT':   ('SparkSql', 'sql'),
    # Shell/Python 类
    'DIDE_SHELL':    ('Shell', 'sql'),
    'DIDE_PYTHON2':  ('Python', 'sql'),
    'DIDE_PYTHON':   ('Python', 'sql'),
    # 数据集成
    'DI':            ('数据同步', 'data_sync'),
    # 虚节点
    'VIRTUAL':       ('虚节点', 'virtual_node'),
}

# DataWorks Cron 参数索引 (Quartz cron: sec min hour day month week year)
# 例如 "00 30 05 * * ?" → 每天05:30
CRON_MINUTE  = 1
CRON_HOUR    = 2
CRON_DAY     = 3
CRON_MONTH   = 4
CRON_WEEK    = 5

# DataWorks SchedulerType
SCHEDULER_NORMAL = 0    # 正常调度
SCHEDULER_MANUAL = 1    # 手动任务
SCHEDULER_PAUSE  = 2    # 冻结
SCHEDULER_SKIP   = 3    # 空跑


# ============================================================
# 适配器
# ============================================================

class DataWorksAdapter:
    """
    DataWorks → CanonicalTaskModel 适配器

    用法:
        adapter = DataWorksAdapter()
        project = adapter.convert(dataworks_export_json)
        # 然后 project → ExcelGenerator → publicService_info.xlsx
    """

    def __init__(self):
        self.warnings: List[str] = []
        self.unmapped_nodes: List[dict] = []

    def convert(self, dw_data: dict) -> CanonicalProject:
        """
        主转换入口

        Args:
            dw_data: DataWorks 导出的 JSON 数据，格式如下:
                {
                  "project": {"id": 1234, "name": "test_project"},
                  "datasources": [{...}, ...],
                  "nodes": [{...}, ...]
                }

        Returns:
            CanonicalProject — 可喂给 ExcelGenerator
        """
        self.warnings = []
        self.unmapped_nodes = []

        meta = {
            "source_platform": "dataworks",
            "source_project_id": str(dw_data.get("project", {}).get("id", "")),
            "source_project_name": dw_data.get("project", {}).get("name", ""),
            "exported_at": dw_data.get("exported_at", ""),
            "adapter_version": "1.0",
        }

        # 1. 全局配置
        global_cfg = self._convert_global(dw_data)

        # 2. 数据源
        datasources = self._convert_datasources(dw_data)

        # 3. 构建数据源名称索引（用于后续依赖解析）
        ds_name_map = {ds.name: ds for ds in datasources}

        # 4. 任务节点
        tasks, node_name_by_id = self._convert_nodes(dw_data, ds_name_map)

        # 5. 解析依赖（节点ID → 节点名）
        tasks = self._resolve_dependencies(tasks, dw_data.get("nodes", []), node_name_by_id)

        # 6. 报告
        if self.warnings:
            print(f"\n[DataWorks Adapter] {len(self.warnings)} 条警告:")
            for w in self.warnings:
                print(f"  ⚠ {w}")

        if self.unmapped_nodes:
            print(f"\n[DataWorks Adapter] {len(self.unmapped_nodes)} 个未映射的任务:")
            for u in self.unmapped_nodes:
                print(f"  ? {u.get('NodeName', u.get('Name', '?'))} (type={u.get('ProgramType', '?')})")

        return CanonicalProject(
            meta=meta,
            global_config=global_cfg,
            datasources=datasources,
            tasks=tasks,
        )

    # ================================================================
    # 全局参数
    # ================================================================

    def _convert_global(self, dw_data: dict) -> GlobalConfig:
        """DataWorks 项目信息 → GlobalConfig"""
        project = dw_data.get("project", {})
        # DTStack 需要用户手动填写 tenantId/projectId/nodePid/yarnResource
        # 这些是 DTStack 平台相关的，DataWorks 中不存在
        # 所以此处用占位值，用户后续在 Excel 中修改
        return GlobalConfig(
            tenant_id="",
            tenant_name=project.get("name", "default"),
            project_id="",
            project_name=project.get("name", ""),
            node_pid="",
            yarn_resource="saas",
        )

    # ================================================================
    # 数据源映射
    # ================================================================

    def _convert_datasources(self, dw_data: dict) -> List[DataSourceDef]:
        """DataWorks 数据源 → DataSourceDef 列表"""
        sources = dw_data.get("datasources", [])
        result = []

        for ds in sources:
            ds_name = ds.get("Name", ds.get("name", ""))
            ds_type = ds.get("Type", ds.get("type", "")).lower()
            connection = ds.get("Connection", ds.get("connection", ""))
            config = ds.get("Config", ds.get("config", {}))

            # DataWorks 的数据源类型名称 → DTStack 类型
            ds_type_map = {
                "odps": "maxcompute",
                "mysql": "mysql",
                "postgresql": "postgresql",
                "hologres": "postgresql",
                "emr": "hive",
                "hive": "hive",
                "oss": "hdfs",
                "adb_mysql": "mysql",
                "adb_pg": "postgresql",
                "drds": "mysql",
                "oracle": "oracle",
                "sqlserver": "sqlserver",
            }
            mapped_type = ds_type_map.get(ds_type, ds_type)

            # 构建 DTStack 数据源连接 JSON
            conn_json = {
                "dataSourceName": ds_name,
                "数据源类型": mapped_type,
                "dataSourceType": 1 if mapped_type in ("mysql", "postgresql") else 45,
                "sourceIds": 0,
                "dtCenterSourceId": 0,
            }

            # 提取连接信息
            jdbc_url = config.get("jdbcUrl", connection)
            if jdbc_url:
                conn_json["jdbc"] = jdbc_url

            username = config.get("username", "")
            if username:
                conn_json["username"] = username
                conn_json["password"] = config.get("password", "")

            # OSS/HDFS 路径
            endpoint = config.get("endpoint", "")
            if endpoint:
                conn_json["defaultFS"] = endpoint
            file_path = config.get("path", "")
            if file_path:
                conn_json["path"] = file_path

            result.append(DataSourceDef(
                name=ds_name,
                ds_type=mapped_type,
                jdbc=jdbc_url or "",
                username=username,
                password=config.get("password", ""),
                default_fs=endpoint,
                path=file_path,
            ))

        if not result:
            self.warnings.append("未找到数据源信息，请手动在 Excel 中补充")

        return result

    # ================================================================
    # 任务节点映射
    # ================================================================

    def _convert_nodes(self, dw_data: dict, ds_name_map: dict) -> Tuple[List[TaskDef], Dict[str, str]]:
        """
        转换任务节点

        Returns:
            (tasks, node_name_by_id) — node_name_by_id 用于解析依赖
        """
        nodes = dw_data.get("nodes", [])
        tasks = []
        node_name_by_id = {}  # node_id → node_name

        for node in nodes:
            # 支持两种字段名：DataWorks 新版 API (Name/Type) 和旧版 (NodeName/ProgramType)
            node_id = str(node.get("NodeId", node.get("FileId", "")))
            node_name = node.get("NodeName", node.get("Name", ""))
            dw_type = node.get("ProgramType", node.get("Type", ""))
            scheduler_type = node.get("SchedulerType", node.get("schedulerType", 0))

            if not node_name:
                continue

            node_name_by_id[node_id] = node_name

            # 跳过手动任务和冻结任务
            if int(scheduler_type) in (SCHEDULER_MANUAL, SCHEDULER_PAUSE):
                self.warnings.append(f"跳过非正常调度任务: {node_name} (schedulerType={scheduler_type})")
                continue

            # 任务类型映射
            dtstack_type, task_format = DATAWORKS_TO_DTSTACK_TYPE.get(
                dw_type, (None, None)
            )

            if dtstack_type is None:
                self.unmapped_nodes.append(node)
                self.warnings.append(f"未知 DataWorks 任务类型: {node_name} ({dw_type})，将作为虚节点处理")
                dtstack_type = "虚节点"
                task_format = "virtual_node"

            # 调度配置
            cron = node.get("CronExpress", node.get("Cron", ""))
            schedule = self._parse_cron(cron)

            # 脚本内容
            script = node.get("Script", {})
            content = script.get("Content", "")
            params = script.get("Parameters", "")

            # 数据源（用于 DI 任务）
            datasource = node.get("DataSource", {})
            ds_name = datasource.get("Name", "")

            # 构建 TaskDef
            task = TaskDef(
                name=node_name,
                task_type=dtstack_type,
                schedule=schedule,
                dependencies=[],  # 稍后解析
                target_project='',  # 目标项目从目标端获取，适配器留空
            )

            # 根据格式填充内容
            if task_format == "data_sync":
                task.sync_content = self._build_sync_content_from_di(node, ds_name_map)
            elif task_format == "sql":
                task.sql_content = SqlContent(
                    sql_text=content,
                    task_params=params,
                )
            elif task_format == "virtual_node":
                task.is_virtual = True

            tasks.append(task)

        return tasks, node_name_by_id

    def _resolve_dependencies(
        self,
        tasks: List[TaskDef],
        nodes: list,
        node_name_by_id: Dict[str, str],
    ) -> List[TaskDef]:
        """解析上下游依赖（node_id → node_name）"""
        # 构建 node_name → (id, dependent_ids) 映射
        node_deps = {}
        for node in nodes:
            node_id = str(node.get("NodeId", node.get("FileId", "")))
            node_name = node.get("NodeName", node.get("Name", ""))
            if not node_name:
                continue

            # 从 API 格式中提取依赖
            # DataWorks 新版 API: Dependencies[].UpstreamTaskId
            # DataWorks 旧版 API: DependentNodeIdList (逗号分隔)
            dep_ids = []
            dependencies = node.get("Dependencies", [])
            if dependencies:
                dep_ids = [str(d.get("UpstreamTaskId", "")) for d in dependencies if d.get("UpstreamTaskId")]
            else:
                dep_list = node.get("DependentNodeIdList", "")
                if dep_list:
                    dep_ids = [x.strip() for x in str(dep_list).split(",") if x.strip()]

            # 也检查 input/output 字段（DataWorks 旧版）
            inputs = node.get("Inputs", node.get("input", {}))
            if isinstance(inputs, dict):
                outputs = inputs.get("TaskOutputs", [])
                for o in outputs:
                    output_name = o.get("Output", "")
                    # output 格式通常是 "project.root_node_name" 或 "root_node_name"
                    if output_name:
                        parts = output_name.rsplit(".", 1) if "." in output_name else (output_name, "")
                        dep_name = parts[-1] if len(parts) == 2 else output_name
                        # 如果 dep_name 是一个节点名，添加它
                        found = any(n.get("NodeName", "") == dep_name for n in nodes)
                        if found and dep_name != node_name:
                            dep_ids.append(dep_name)

            node_deps[node_name] = (node_id, dep_ids)

        # 解析为任务名
        for task in tasks:
            if task.name in node_deps:
                _, dep_ids = node_deps[task.name]
                dep_names = []
                for did in dep_ids:
                    # 优先用 node_name_by_id 映射
                    dep_name = node_name_by_id.get(did, "")
                    if dep_name and dep_name != task.name:
                        dep_names.append(dep_name)
                    elif did and did not in node_name_by_id:
                        # 可能是直接存的节点名
                        dep_names.append(did)

                task.dependencies = dep_names

        return tasks

    # ================================================================
    # Cron 表达式解析
    # ================================================================

    def _parse_cron(self, cron: str) -> ScheduleDef:
        """
        解析 DataWorks Cron → DTStack ScheduleDef

        DataWorks 使用 Quartz cron（7 段）: sec min hour day month week year
        DTStack 使用简化的调度描述
        """
        if not cron:
            return ScheduleDef(time="00:00", sched_type="天")

        parts = cron.strip().split()
        if len(parts) < 6:
            self.warnings.append(f"Cron 表达式格式异常: {cron}，使用默认调度")
            return ScheduleDef(time="00:00", sched_type="天")

        # Quartz cron 前6段: sec min hour day month week
        second  = parts[0]
        minute  = parts[1]
        hour    = parts[2]
        day     = parts[3]
        month   = parts[4]
        week    = parts[5]

        time_str = f"{self._pad(hour)}:{self._pad(minute)}"

        # 判断调度类型
        # 分钟调度: hour 包含范围或 "/"
        if "/" in minute and hour in ("*", "0-23"):
            return ScheduleDef(time=time_str, sched_type="分钟")

        # 小时调度
        if minute == "00" and ("/" in hour or "-" in hour) and day == "*" and week == "?":
            return ScheduleDef(time=time_str, sched_type="小时")

        # 周调度: week 不是 "?" 且 day 是 "?"
        if week != "?" and week != "*" and day == "?":
            return ScheduleDef(time=time_str, sched_type="周")

        # 月调度: day 有具体值
        if day != "*" and day != "?" and month == "*":
            return ScheduleDef(time=time_str, sched_type="月")

        # 默认天调度
        return ScheduleDef(time=time_str, sched_type="天")

    @staticmethod
    def _pad(val: str) -> str:
        """补零: '5' → '05'"""
        val = val.strip()
        if val.isdigit() and len(val) == 1:
            return '0' + val
        return val or '00'

    # ================================================================
    # DI (数据集成) 任务转换
    # ================================================================

    def _build_sync_content_from_di(self, node: dict, ds_name_map: dict) -> DataSyncContent:
        """
        从 DataWorks DI 任务提取数据同步内容

        DataWorks DI 任务的配置通常包含：
        - Reader 配置：源数据源、表、字段
        - Writer 配置：目标数据源、表、字段
        - 字段映射关系
        """
        # DI 配置可能在 Script.Content (JSON) 或 Inputs 中
        script = node.get("Script", {})
        content = script.get("Content", "")

        # DI 配置通常是一个 JSON 字符串
        di_config = {}
        if content:
            try:
                di_config = json.loads(content)
            except json.JSONDecodeError:
                try:
                    # 可能是 XML 或纯文本，记录警告
                    self.warnings.append(f"DI 任务 {node.get('NodeName', '?')} 配置非 JSON 格式，需手动处理")
                except:
                    pass

        # 字段映射提取
        reader = di_config.get("reader", {})
        writer = di_config.get("writer", {})
        mappings = di_config.get("mapping", di_config.get("column", []))

        reader_param = reader.get("parameter", {})
        writer_param = writer.get("parameter", {})

        src_name = self._extract_di_datasource(reader, ds_name_map)
        src_type = self._infer_ds_type(reader_param)
        src_table = reader_param.get("table", reader_param.get("tableName", ""))
        src_columns = reader_param.get("column", [])

        tgt_name = self._extract_di_datasource(writer, ds_name_map)
        tgt_type = self._infer_ds_type(writer_param)
        tgt_table = writer_param.get("table", writer_param.get("tableName", ""))
        tgt_columns = writer_param.get("column", [])

        # 构建字段映射
        fields = []
        if mappings:
            for m in mappings:
                src_col = m.get("srcColumn", m.get("source", ""))
                src_col_type = m.get("srcColumnType", "string")
                tgt_col = m.get("destColumn", m.get("target", ""))
                tgt_col_type = m.get("destColumnType", "string")
                fields.append(FieldMapping(
                    source_name=src_name, source_type=src_type,
                    source_table=src_table, source_column=src_col,
                    source_column_type=src_col_type, is_mapped="是",
                    target_name=tgt_name, target_type=tgt_type,
                    target_table=tgt_table, target_column=tgt_col,
                    target_column_type=tgt_col_type,
                ))
        elif src_columns and tgt_columns:
            # 按位置映射
            for i, sc in enumerate(src_columns):
                sc_name = sc if isinstance(sc, str) else sc.get("name", str(i))
                sc_type = "string" if isinstance(sc, str) else sc.get("type", "string")
                tc = tgt_columns[i] if i < len(tgt_columns) else None
                tc_name = tc if isinstance(tc, str) else (tc.get("name", sc_name) if tc else sc_name)
                tc_type = "string" if isinstance(tc, str) else (tc.get("type", "string") if tc else "string")
                fields.append(FieldMapping(
                    source_name=src_name, source_type=src_type,
                    source_table=src_table, source_column=sc_name,
                    source_column_type=sc_type, is_mapped="是",
                    target_name=tgt_name, target_type=tgt_type,
                    target_table=tgt_table, target_column=tc_name,
                    target_column_type=tc_type,
                ))

        if not fields:
            self.warnings.append(f"DI 任务 {node.get('NodeName', '?')} 无可用字段映射，需手动补充")

        return DataSyncContent(fields=fields)

    def _extract_di_datasource(self, config: dict, ds_name_map: dict) -> str:
        """从 DI reader/writer 配置中提取数据源名称"""
        # 尝试多种路径
        ds_name = config.get("datasource", config.get("name", ""))
        param = config.get("parameter", {})

        if not ds_name:
            ds_name = param.get("datasource", param.get("connection", [{}]))
            if isinstance(ds_name, list):
                ds_name = ds_name[0].get("datasource", "") if ds_name else ""

        # 如果在已知数据源列表中，直接返回
        if ds_name in ds_name_map:
            return ds_name

        return str(ds_name) if ds_name else "unknown"

    @staticmethod
    def _infer_ds_type(config: dict) -> str:
        """从 DI 配置推断数据源类型"""
        ds_type = config.get("datasourceType", config.get("type", "")).lower()
        name = config.get("name", "").lower()

        # 通过 reader/writer name 推断
        if "mysql" in name or "mysql" in ds_type:
            return "mysql"
        if "hdfs" in name or "hive" in name or "hdfs" in ds_type:
            return "hdfs"
        if "odps" in name or "maxcompute" in name or "odps" in ds_type:
            return "maxcompute"
        if "postgres" in name or "hologres" in name or "postgres" in ds_type:
            return "postgresql"
        if "oss" in name or "oss" in ds_type:
            return "hdfs"
        return ds_type or "unknown"


# ============================================================
# 示例数据工厂 + 端到端测试
# ============================================================

def create_sample_dataworks_export() -> dict:
    """
    构造一个模拟的 DataWorks 导出 JSON

    模仿 DataWorks GetNode/GetTask API 返回的格式，
    包含 1 个数据同步任务、1 个 ODPS_SQL 任务、1 个 Shell 任务、1 个虚节点。
    """
    return {
        "exported_at": "2026-08-12T16:00:00",
        "project": {
            "id": 1234,
            "name": "零售数据中台",
        },
        "datasources": [
            {
                "Name": "rds_mysql_retail",
                "Type": "MYSQL",
                "Connection": "rm-xxx.mysql.rds.aliyuncs.com:3306",
                "Config": {
                    "jdbcUrl": "jdbc:mysql://rm-xxx.mysql.rds.aliyuncs.com:3306/retail_db",
                    "username": "retail_user",
                    "password": "******",
                }
            },
            {
                "Name": "odps_retail_ods",
                "Type": "ODPS",
                "Connection": "http://service.odps.aliyun.com/api",
                "Config": {
                    "endpoint": "http://service.odps.aliyun.com/api",
                    "project": "retail_ods",
                }
            },
            {
                "Name": "hologres_retail_dws",
                "Type": "HOLOGRES",
                "Connection": "hgpostcn-xxx.hologres.aliyuncs.com",
                "Config": {
                    "jdbcUrl": "jdbc:postgresql://hgpostcn-xxx.hologres.aliyuncs.com:80/retail_dws",
                    "username": "retail_analyst",
                    "password": "******",
                }
            },
        ],
        "nodes": [
            # 1. 虚节点 — DAG 根节点
            {
                "NodeId": 10001,
                "NodeName": "root",
                "ProgramType": "VIRTUAL",
                "SchedulerType": 0,
                "CronExpress": "00 00 00 * * ?",
                "Dependencies": [],
            },
            # 2. RDS MySQL → ODPS 数据同步
            {
                "NodeId": 10002,
                "NodeName": "sync_orders_to_ods",
                "ProgramType": "DI",
                "SchedulerType": 0,
                "CronExpress": "00 30 01 * * ?",
                "Dependencies": [
                    {"Type": "Normal", "UpstreamTaskId": "10001", "UpstreamOutput": "root"}
                ],
                "Script": {
                    "Content": json.dumps({
                        "reader": {
                            "name": "mysqlreader",
                            "parameter": {
                                "datasource": "rds_mysql_retail",
                                "table": "orders",
                                "column": [
                                    {"name": "order_id", "type": "bigint"},
                                    {"name": "user_id", "type": "bigint"},
                                    {"name": "order_amount", "type": "decimal"},
                                    {"name": "order_time", "type": "datetime"},
                                    {"name": "status", "type": "varchar"},
                                ]
                            }
                        },
                        "writer": {
                            "name": "odpswriter",
                            "parameter": {
                                "datasource": "odps_retail_ods",
                                "table": "ods_orders",
                                "column": [
                                    {"name": "order_id", "type": "bigint"},
                                    {"name": "user_id", "type": "bigint"},
                                    {"name": "order_amount", "type": "decimal"},
                                    {"name": "order_time", "type": "string"},
                                    {"name": "status", "type": "string"},
                                ]
                            }
                        },
                        "column": [
                            {"srcColumn": "order_id", "srcColumnType": "bigint", "destColumn": "order_id", "destColumnType": "bigint"},
                            {"srcColumn": "user_id", "srcColumnType": "bigint", "destColumn": "user_id", "destColumnType": "bigint"},
                            {"srcColumn": "order_amount", "srcColumnType": "decimal", "destColumn": "order_amount", "destColumnType": "decimal"},
                            {"srcColumn": "order_time", "srcColumnType": "datetime", "destColumn": "order_time", "destColumnType": "string"},
                            {"srcColumn": "status", "srcColumnType": "varchar", "destColumn": "status", "destColumnType": "string"},
                        ]
                    }, ensure_ascii=False),
                },
                "DataSource": {"Name": "rds_mysql_retail"},
            },
            # 3. ODPS_SQL ETL 任务
            {
                "NodeId": 10003,
                "NodeName": "etl_dws_order_daily",
                "ProgramType": "ODPS_SQL",
                "SchedulerType": 0,
                "CronExpress": "00 00 03 * * ?",
                "Dependencies": [
                    {"Type": "Normal", "UpstreamTaskId": "10002", "UpstreamOutput": "sync_orders_to_ods"}
                ],
                "Script": {
                    "Content": (
                        "INSERT OVERWRITE TABLE dws_order_daily PARTITION (dt='${bizdate}')\n"
                        "SELECT\n"
                        "  user_id,\n"
                        "  COUNT(DISTINCT order_id) AS order_cnt,\n"
                        "  SUM(order_amount) AS total_amount,\n"
                        "  COUNT(DISTINCT CASE WHEN status='completed' THEN order_id END) AS completed_cnt\n"
                        "FROM ods_orders\n"
                        "WHERE dt='${bizdate}'\n"
                        "GROUP BY user_id"
                    ),
                    "Parameters": (
                        "bizdate=$[yyyy-mm-dd-1]\n"
                        "spark.executor.cores=2\n"
                        "spark.executor.memory=4g\n"
                        "spark.executor.instances=4"
                    ),
                },
            },
            # 4. Shell 数据导出任务
            {
                "NodeId": 10004,
                "NodeName": "export_report_to_hologres",
                "ProgramType": "DIDE_SHELL",
                "SchedulerType": 0,
                "CronExpress": "00 00 05 * * ?",
                "Dependencies": [
                    {"Type": "Normal", "UpstreamTaskId": "10003", "UpstreamOutput": "etl_dws_order_daily"}
                ],
                "Script": {
                    "Content": (
                        "#!/bin/bash\n"
                        "# 导出日报告到 Hologres\n"
                        "echo 'Starting daily report export...'\n"
                        "bizdate=$1\n"
                        "curl -X POST http://internal-api/export?date=${bizdate}"
                    ),
                    "Parameters": "bizdate=$[yyyy-mm-dd-1]",
                },
            },
            # 5. 被标记为空跑 — 应该跳过
            {
                "NodeId": 10005,
                "NodeName": "deprecated_sync_users",
                "ProgramType": "DI",
                "SchedulerType": 2,  # PAUSE — 冻结
                "CronExpress": "00 30 02 * * ?",
                "Dependencies": [],
            },
        ],
    }


def test_dataworks_adapter():
    """端到端测试：DataWorks JSON → CanonicalProject → Excel → 回读验证"""
    import os
    print("=" * 60)
    print("  DataWorks Adapter — 端到端测试")
    print("=" * 60)

    # 1. 构造模拟数据
    dw_data = create_sample_dataworks_export()
    print(f"\n[1/4] 模拟 DataWorks 导出: {len(dw_data['nodes'])} 个节点, {len(dw_data['datasources'])} 个数据源")

    # 2. 适配器转换
    adapter = DataWorksAdapter()
    project = adapter.convert(dw_data)

    print(f"\n[2/4] 转换结果:")
    print(f"  数据源: {len(project.datasources)} 个")
    for ds in project.datasources:
        print(f"    - {ds.name} ({ds.ds_type})")
    print(f"  任务: {len(project.tasks)} 个")
    for t in project.tasks:
        fmt = t.get_format()
        deps = t.get_dependency_str()
        print(f"    - {t.name} | {t.task_type} | {t.schedule.time} {t.schedule.sched_type} | deps={deps}")

    # 3. 转 IR JSON 检查
    ir_json = project.to_json()
    print(f"\n[3/4] IR JSON 大小: {len(ir_json)} 字符")

    # 4. IR → Excel → 回读验证
    from adapter.excel_generator import ir_to_excel, verify_excel_readable

    output_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), '输入文件')
    output_file = os.path.join(output_dir, 'dataworks_adapter_test_publicService_info.xlsx')
    ir_to_excel(project, output_file)

    print(f"\n[4/4] 回读验证...")
    passed = verify_excel_readable(output_file)

    # 总结
    print(f"\n{'='*60}")
    if passed:
        print("  [PASS] DataWorks Adapter 端到端验证通过！")
    else:
        print("  [FAIL] DataWorks Adapter 端到端验证失败")

    # 报告未映射/跳过的节点
    if adapter.unmapped_nodes:
        print(f"\n  未映射节点: {len(adapter.unmapped_nodes)} 个")
    if adapter.warnings:
        print(f"  警告数: {len(adapter.warnings)} 条")
    print("=" * 60)

    return passed


if __name__ == "__main__":
    success = test_dataworks_adapter()
    exit(0 if success else 1)
