#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Canonical Task Model — 平台无关的任务中间表示 (IR)

这是 TransferData2 适配层的核心数据结构。
任何数据中台的任务都可以映射到这个模型，然后由 Excel Generator 生成
TransferData2 可消费的 publicService_info.xlsx。

设计原则：
- 平台无关：不含任何 DataWorks/DolphinScheduler/DataArts 原生字段
- 覆盖完整：数据同步、SQL、虚节点、调度、数据源全部覆盖
- 可序列化：纯 JSON，可存文件、可入数据库、可 diff
"""

from dataclasses import dataclass, field, asdict
from typing import Dict, List, Any, Optional
import json


# ============================================================
# 子模型
# ============================================================

@dataclass
class GlobalConfig:
    """全局参数 — 映射到 Sheet 1-数栈初始化"""
    tenant_id: str = "10719"
    tenant_name: str = "default"
    project_id: str = "695"
    project_name: str = "zy_test"
    node_pid: str = "33357"
    yarn_resource: str = "saas"


@dataclass
class DataSourceDef:
    """数据源定义 — 映射到 Sheet 2-数据源初始化"""
    name: str                              # 数据源名称
    ds_type: str                           # 数据源类型: mysql, hdfs, postgresql, hive...
    data_source_type_id: int = 0           # DTStack 内部 dataSourceType
    source_ids: int = 0                    # DTStack 内部 sourceIds
    dt_center_source_id: int = 0           # DTStack 内部 dtCenterSourceId
    jdbc: str = ""                         # JDBC URL
    username: str = ""
    password: str = ""
    path: str = ""                         # HDFS path
    file_type: str = ""                    # 文件类型: orc, parquet, text...
    partition: str = ""                    # 分区字段
    default_fs: str = ""                   # HDFS defaultFS
    hadoop_config: str = ""                # Hadoop 配置 JSON
    extra: Dict[str, Any] = field(default_factory=dict)  # 扩展字段

    def to_connection_json(self) -> dict:
        """生成 Sheet 2 第3列的完整 JSON 内容"""
        base = {
            "dataSourceName": self.name,
            "数据源类型": self.ds_type,
            "dataSourceType": self.data_source_type_id,
            "sourceIds": self.source_ids,
            "dtCenterSourceId": self.dt_center_source_id,
        }
        if self.jdbc:
            base["jdbc"] = self.jdbc
        if self.username:
            base["username"] = self.username
        if self.password:
            base["password"] = self.password
        if self.path:
            base["path"] = self.path
        if self.file_type:
            base["fileType"] = self.file_type
        if self.partition:
            base["partition"] = self.partition
        if self.default_fs:
            base["defaultFS"] = self.default_fs
        if self.hadoop_config:
            base["hadoopConfig"] = self.hadoop_config
        base.update(self.extra)
        return base


@dataclass
class ScheduleDef:
    """调度配置"""
    time: str = "00:00"          # 调度时间
    sched_type: str = "天"       # 调度类型: 天/周/月/小时/分钟/cron
    cron_expr: str = ""          # cron 表达式（sched_type=cron 时使用）


@dataclass
class FieldMapping:
    """字段映射 — 数据同步任务的核心"""
    source_name: str = ""        # 源数据源名称
    source_type: str = ""        # 源表类型: mysql, hdfs...
    source_table: str = ""       # 源表表名
    source_column: str = ""      # 源表字段
    source_column_type: str = "" # 源表字段类型
    is_mapped: str = "是"        # 是否映射: 是/否
    target_name: str = ""        # 目标数据源名称
    target_type: str = ""        # 目标表类型
    target_table: str = ""       # 目标表表名
    target_column: str = ""      # 目标表字段
    target_column_type: str = "" # 目标表字段类型


@dataclass
class DataSyncContent:
    """数据同步任务的脚本内容"""
    fields: List[FieldMapping] = field(default_factory=list)
    partition_field: Optional[Dict[str, str]] = None  # 分区字段配置


@dataclass
class SqlContent:
    """SQL 任务的脚本内容"""
    sql_text: str = ""
    task_params: str = ""        # 引擎参数，多行


@dataclass
class VirtualNodeContent:
    """虚节点 — 仅调度占位，无脚本内容"""
    pass


# ============================================================
# 任务模型
# ============================================================

@dataclass
class TaskDef:
    """统一任务定义"""
    name: str                              # 任务名称（唯一标识）
    task_type: str                         # 任务类型: 数据同步, SparkSql, HiveSql, Python, Shell, 虚节点
    schedule: ScheduleDef = field(default_factory=ScheduleDef)
    dependencies: List[str] = field(default_factory=list)  # 上游依赖任务名列表
    target_project: str = ""               # 目标项目（从目标端获取，适配器留空）

    # 任务内容互斥：数据同步 / SQL / 虚节点 三选一
    sync_content: Optional[DataSyncContent] = None
    sql_content: Optional[SqlContent] = None
    is_virtual: bool = False

    def get_format(self) -> str:
        """
        返回任务格式类型

        优先根据 task_type 返回精确格式（Shell/Python/SparkSql/HiveSql/FlinkSql...），
        保证前端"任务脚本"tab 能匹配已配置的对应任务模板；
        仅当 task_type 无法确定时回退到内容推断（sql/data_sync/virtual_node）。
        """
        if self.is_virtual or self.task_type == '虚节点':
            return 'virtual_node'
        if self.sync_content is not None:
            return 'data_sync'
        if self.sql_content is not None:
            # 脚本类任务：task_type 即格式（前端 type_registry 已注册）
            known_script_types = {
                'Shell', 'Python', 'PySpark', 'SparkSql', 'HiveSql', 'FlinkSql',
                'MySQL', 'Spark', 'Flink', '虚节点',
            }
            if self.task_type in known_script_types:
                return self.task_type
            return 'sql'
        return 'unknown'

    def get_dependency_str(self) -> str:
        """上游依赖 → 逗号分隔字符串"""
        return ','.join(self.dependencies) if self.dependencies else '无'


# ============================================================
# 顶层模型
# ============================================================

@dataclass
class CanonicalProject:
    """
    完整的 Canonical Task Model — 一个项目中的所有配置

    对应 TransferData2 的 publicService_info.xlsx 四个 Sheet
    """
    meta: Dict[str, str] = field(default_factory=dict)   # 元信息（来源平台、导出时间等）
    global_config: GlobalConfig = field(default_factory=GlobalConfig)
    datasources: List[DataSourceDef] = field(default_factory=list)
    tasks: List[TaskDef] = field(default_factory=list)

    def to_dict(self) -> dict:
        """序列化为字典"""
        return {
            'meta': self.meta,
            'global_config': asdict(self.global_config),
            'datasources': [asdict(ds) for ds in self.datasources],
            'tasks': [asdict(t) for t in self.tasks],
        }

    def to_json(self, indent: int = 2) -> str:
        """序列化为 JSON 字符串"""
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    @classmethod
    def from_dict(cls, data: dict) -> 'CanonicalProject':
        """从字典反序列化"""
        global_cfg = GlobalConfig(**data['global_config'])
        dss = [DataSourceDef(**ds) for ds in data.get('datasources', [])]

        tasks = []
        for t in data.get('tasks', []):
            sched = ScheduleDef(**t.get('schedule', {}))
            task = TaskDef(
                name=t['name'],
                task_type=t['task_type'],
                schedule=sched,
                dependencies=t.get('dependencies', []),
                target_project=t.get('target_project', ''),
            )
            # Sync content
            if 'sync_content' in t and t['sync_content']:
                sc = t['sync_content']
                fields = [FieldMapping(**f) for f in sc.get('fields', [])]
                task.sync_content = DataSyncContent(
                    fields=fields,
                    partition_field=sc.get('partition_field'),
                )
            # SQL content
            if 'sql_content' in t and t['sql_content']:
                sc = t['sql_content']
                task.sql_content = SqlContent(
                    sql_text=sc.get('sql_text', ''),
                    task_params=sc.get('task_params', ''),
                )
            # Virtual node
            if t.get('is_virtual', False):
                task.is_virtual = True

            tasks.append(task)

        return cls(
            meta=data.get('meta', {}),
            global_config=global_cfg,
            datasources=dss,
            tasks=tasks,
        )

    @classmethod
    def from_json(cls, json_str: str) -> 'CanonicalProject':
        """从 JSON 字符串反序列化"""
        return cls.from_dict(json.loads(json_str))


# ============================================================
# 工厂方法：生成示例 IR（用于测试验证）
# ============================================================

def create_sample_project() -> CanonicalProject:
    """
    创建一个包含多种任务类型的示例项目：
    - 1 个数据同步任务：MySQL → HDFS
    - 1 个数据同步任务：MySQL → PostgreSQL
    - 1 个 SparkSql 任务
    - 1 个虚节点（做 DAG 根节点）
    """
    return CanonicalProject(
        meta={
            "source_platform": "sample",
            "source_version": "1.0",
            "exported_at": "2026-08-12T16:00:00",
        },
        global_config=GlobalConfig(
            tenant_id="10719",
            tenant_name="default",
            project_id="695",
            project_name="zy_test",
            node_pid="33357",
            yarn_resource="saas",
        ),
        datasources=[
            DataSourceDef(
                name="zy_test_MYSQL",
                ds_type="mysql",
                jdbc="jdbc:mysql://172.16.122.28:3306/drpeco",
                username="drpeco",
                password="DT@Stack#123",
                data_source_type_id=1,
                source_ids=0,
                dt_center_source_id=0,
            ),
            DataSourceDef(
                name="zy_test_HADOOP",
                ds_type="hdfs",
                default_fs="hdfs://172.16.122.28:8020",
                path="/user/hive/warehouse/zy_test",
                file_type="orc",
                partition="pt",
                hadoop_config='{"hive.metastore.uris":"thrift://172.16.122.28:9083"}',
                data_source_type_id=45,
                source_ids=0,
                dt_center_source_id=0,
            ),
            DataSourceDef(
                name="zy_test_POSTGRESQL",
                ds_type="postgresql",
                jdbc="jdbc:postgresql://172.16.122.28:5432/drpeco",
                username="drpeco",
                password="DT@Stack#123",
                data_source_type_id=5,
                source_ids=0,
                dt_center_source_id=0,
            ),
        ],
        tasks=[
            # 1. 虚节点 - 作为 DAG 的根节点
            TaskDef(
                name="root",
                task_type="虚节点",
                schedule=ScheduleDef(time="00:00", sched_type="天"),
                dependencies=[],
                is_virtual=True,
            ),
            # 2. MySQL → HDFS 数据同步
            TaskDef(
                name="mysql2hdfs_students",
                task_type="数据同步",
                schedule=ScheduleDef(time="00:30", sched_type="天"),
                dependencies=["root"],
                target_project="zy_test",
                sync_content=DataSyncContent(
                    fields=[
                        FieldMapping(
                            source_name="zy_test_MYSQL", source_type="mysql",
                            source_table="students", source_column="id",
                            source_column_type="int", is_mapped="是",
                            target_name="zy_test_HADOOP", target_type="hdfs",
                            target_table="students", target_column="id",
                            target_column_type="int",
                        ),
                        FieldMapping(
                            source_name="zy_test_MYSQL", source_type="mysql",
                            source_table="students", source_column="name",
                            source_column_type="varchar", is_mapped="是",
                            target_name="zy_test_HADOOP", target_type="hdfs",
                            target_table="students", target_column="name",
                            target_column_type="string",
                        ),
                        FieldMapping(
                            source_name="zy_test_MYSQL", source_type="mysql",
                            source_table="students", source_column="age",
                            source_column_type="int", is_mapped="是",
                            target_name="zy_test_HADOOP", target_type="hdfs",
                            target_table="students", target_column="age",
                            target_column_type="int",
                        ),
                        FieldMapping(
                            source_name="zy_test_MYSQL", source_type="mysql",
                            source_table="students", source_column="score",
                            source_column_type="decimal", is_mapped="是",
                            target_name="zy_test_HADOOP", target_type="hdfs",
                            target_table="students", target_column="score",
                            target_column_type="double",
                        ),
                    ],
                    partition_field={"分区字段名": "pt", "分区字段类型": "string", "目标表表名": "students"},
                ),
            ),
            # 3. MySQL → PostgreSQL 数据同步
            TaskDef(
                name="mysql2pg_orders",
                task_type="数据同步",
                schedule=ScheduleDef(time="01:00", sched_type="天"),
                dependencies=["root"],
                target_project="zy_test",
                sync_content=DataSyncContent(
                    fields=[
                        FieldMapping(
                            source_name="zy_test_MYSQL", source_type="mysql",
                            source_table="orders", source_column="order_id",
                            source_column_type="int", is_mapped="是",
                            target_name="zy_test_POSTGRESQL", target_type="postgresql",
                            target_table="orders", target_column="order_id",
                            target_column_type="int",
                        ),
                        FieldMapping(
                            source_name="zy_test_MYSQL", source_type="mysql",
                            source_table="orders", source_column="amount",
                            source_column_type="decimal", is_mapped="是",
                            target_name="zy_test_POSTGRESQL", target_type="postgresql",
                            target_table="orders", target_column="amount",
                            target_column_type="decimal",
                        ),
                    ],
                ),
            ),
            # 4. SparkSql ETL 任务
            TaskDef(
                name="etl_daily_report",
                task_type="SparkSql",
                schedule=ScheduleDef(time="02:00", sched_type="天"),
                dependencies=["mysql2hdfs_students", "mysql2pg_orders"],
                target_project="zy_test",
                sql_content=SqlContent(
                    sql_text=(
                        "INSERT OVERWRITE TABLE daily_report PARTITION (pt='${bdp.system.bizdate}')\n"
                        "SELECT\n"
                        "  s.id,\n"
                        "  s.name,\n"
                        "  s.age,\n"
                        "  COALESCE(SUM(o.amount), 0) AS total_amount\n"
                        "FROM students s\n"
                        "LEFT JOIN orders o ON s.id = o.order_id\n"
                        "GROUP BY s.id, s.name, s.age"
                    ),
                    task_params=(
                        "spark.executor.cores=2\n"
                        "spark.executor.memory=2g\n"
                        "spark.executor.instances=2"
                    ),
                ),
            ),
        ],
    )


if __name__ == "__main__":
    # 测试：生成示例 IR 并打印
    project = create_sample_project()
    print(project.to_json())
