#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DolphinScheduler Adapter — 海豚调度导出工作流 → CanonicalTaskModel

将海豚调度（DolphinScheduler）导出的工作流 JSON 映射到 TransferData2 的 Canonical IR。

职责边界：适配器只解析「任务脚本 + 任务调度」（对应 publicService_info 的 Sheet3/Sheet4）。
数栈初始化（Sheet1）和数据源（Sheet2）从目标端 DTStack 获取，适配器不生成——
源平台导出里只有数字 ID 引用，不含目标环境的连接信息。

支持的导出格式（DolphinScheduler 工作流导出 JSON 数组）：
  [
    {
      "workflowDefinition":        { name, projectCode, executionType, schedule, ... },
      "workflowTaskRelationList":  [ { preTaskCode, postTaskCode, conditionType }, ... ],
      "taskDefinitionList":        [ { code, name, taskType, taskParams, ... }, ... ],
      "schedule":                  null | {...}
    },
    ...
  ]

核心映射（taskType → DTStack）：
  SQL + type=HIVE        →  HiveSql
  SQL + type=其他        →  SparkSql（MYSQL/POSTGRESQL/SPARK...）
  SQOOP                  →  数据同步（sourceType → targetType 数据搬运）
  SHELL                  →  Shell
  PYTHON                 →  Python
  SPARK / FLINK          →  SparkSql
  未知类型               →  虚节点（告警，兜底）

依赖解析：
  preTaskCode=0 表示无上游依赖（DAG 起点），否则按 code 映射到任务名。
"""

import json
import re
import os
import sys
from typing import Dict, List, Any, Optional, Tuple

# 导入 Canonical Model
_adapter_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _adapter_dir not in sys.path:
    sys.path.insert(0, _adapter_dir)
# TransferData2 根目录（供 `from adapter.excel_generator import ...` 使用）
_transfer_dir = os.path.dirname(_adapter_dir)
if _transfer_dir not in sys.path:
    sys.path.insert(0, _transfer_dir)
from canonical_model import (
    CanonicalProject, GlobalConfig, TaskDef,
    ScheduleDef, DataSyncContent, SqlContent, FieldMapping,
)


# ============================================================
# 常量：任务类型映射
# ============================================================

# SQL 任务的 type 子类型 → DTStack task_type
DOLPHIN_SQL_TYPE_MAP: Dict[str, str] = {
    'HIVE':        'HiveSql',
    'SPARK':       'SparkSql',
    'MYSQL':       'SparkSql',
    'POSTGRESQL':  'SparkSql',
    'CLICKHOUSE':  'SparkSql',
    'DORIS':       'SparkSql',
    'STARROCKS':   'SparkSql',
    'ORACLE':      'SparkSql',
    'SQLSERVER':   'SparkSql',
}

# 顶层 taskType → (DTStack task_type, format)
DOLPHIN_TASK_TYPE_MAP: Dict[str, Tuple[str, str]] = {
    'SQL':        (None, 'sql'),          # 需结合 taskParams.type 二次判断
    'SQOOP':      ('数据同步', 'data_sync'),
    'SHELL':      ('Shell', 'sql'),
    'PYTHON':     ('Python', 'sql'),
    'SPARK':      ('SparkSql', 'sql'),
    'FLINK':      ('SparkSql', 'sql'),
    'SEATUNNEL':  ('数据同步', 'data_sync'),
    'DATAX':      ('数据同步', 'data_sync'),
    'PROCEDURE':  ('SparkSql', 'sql'),
}

# 海豚数据源类型 → DTStack 数据源类型 key（归一化）
DOLPHIN_DS_TYPE_MAP: Dict[str, str] = {
    'MYSQL':      'mysql',
    'HDFS':       'hive',
    'HIVE':       'hive',
    'POSTGRESQL': 'postgresql',
    'ORACLE':     'oracle',
    'SQLSERVER':  'sqlserver',
    'CLICKHOUSE': 'clickhouse',
    'DORIS':      'doris',
    'STARROCKS':  'starrocks',
    'GAUSSDB':    'gaussdb',
}


class DolphinSchedulerAdapter:
    """
    DolphinScheduler → CanonicalTaskModel 适配器

    用法:
        adapter = DolphinSchedulerAdapter()
        project = adapter.convert(dolphinscheduler_export_json)
        # 然后 project → ExcelGenerator → publicService_info.xlsx
    """

    def __init__(self):
        self.warnings: List[str] = []
        self.unmapped_tasks: List[dict] = []

    # ================================================================
    # 主转换入口
    # ================================================================

    def convert(self, ds_data: Any) -> CanonicalProject:
        """
        主转换入口

        Args:
            ds_data: 海豚调度导出的 JSON（数组或单个工作流对象）

        Returns:
            CanonicalProject — 可喂给 ExcelGenerator
        """
        self.warnings = []
        self.unmapped_tasks = []

        # 兼容：数组 or 单个对象
        workflows = ds_data if isinstance(ds_data, list) else [ds_data]

        all_tasks: List[TaskDef] = []
        meta: Dict[str, str] = {}
        global_cfg: Optional[GlobalConfig] = None

        for wf in workflows:
            wf_def = wf.get('workflowDefinition', {}) or {}
            relations = wf.get('workflowTaskRelationList', []) or []
            task_list = wf.get('taskDefinitionList', []) or []
            schedule_cfg = wf.get('schedule')  # 工作流级调度配置

            if global_cfg is None:
                global_cfg = self._convert_global(wf_def)
                meta = {
                    'source_platform': 'dolphinscheduler',
                    'source_project_code': str(wf_def.get('projectCode', '')),
                    'source_project_name': wf_def.get('name', ''),
                    'exported_at': '',
                    'adapter_version': '1.0',
                }

            # 任务（只解析任务脚本 + 任务调度；数栈初始化、数据源从目标端获取）
            schedule = self._parse_schedule(schedule_cfg)
            tasks, code_to_name = self._convert_tasks(task_list, schedule)
            tasks = self._resolve_dependencies(tasks, relations, code_to_name)
            all_tasks.extend(tasks)

        # 报告
        if self.warnings:
            print(f"\n[DolphinScheduler Adapter] {len(self.warnings)} 条警告:")
            for w in self.warnings:
                print(f"  ! {w}")

        if self.unmapped_tasks:
            print(f"\n[DolphinScheduler Adapter] {len(self.unmapped_tasks)} 个未映射的任务:")
            for u in self.unmapped_tasks:
                print(f"  ? {u.get('name', '?')} (taskType={u.get('taskType', '?')})")

        return CanonicalProject(
            meta=meta,
            global_config=global_cfg or GlobalConfig(),
            datasources=[],   # 数据源从目标端获取，适配器不生成
            tasks=all_tasks,
        )

    # ================================================================
    # 全局参数
    # ================================================================

    def _convert_global(self, wf_def: dict) -> GlobalConfig:
        """工作流定义 → GlobalConfig（数栈初始化从目标端获取，适配器全部留空）"""
        return GlobalConfig(
            tenant_id="",
            tenant_name="",
            project_id="",
            project_name="",
            node_pid="",
            yarn_resource="",
        )

    # ================================================================
    # 调度解析
    # ================================================================

    def _parse_schedule(self, schedule_cfg: Any) -> ScheduleDef:
        """解析海豚 schedule 配置 → ScheduleDef"""
        if not schedule_cfg or not isinstance(schedule_cfg, dict):
            return ScheduleDef(time='00:00', sched_type='天')
        cron = schedule_cfg.get('crontab', '')
        return self._parse_cron(cron)

    def _parse_cron(self, cron: str) -> ScheduleDef:
        """
        解析海豚 Quartz cron → DTStack ScheduleDef

        海豚使用 Quartz cron（7 段）: sec min hour day month week year
        例如 "0 0 0 * * ? *" → 每天 00:00
        """
        if not cron:
            return ScheduleDef(time="00:00", sched_type="天")

        parts = cron.strip().split()
        if len(parts) < 6:
            self.warnings.append(f"Cron 表达式格式异常: {cron}，使用默认调度")
            return ScheduleDef(time="00:00", sched_type="天")

        # Quartz cron 前 6 段: sec min hour day month week
        minute = parts[1]
        hour = parts[2]
        day = parts[3]
        month = parts[4]
        week = parts[5]

        # 分钟调度：minute 含 "/"（如 */30 → 每30分钟）
        if "/" in minute and hour in ("*", "0-23"):
            gap = minute.split("/", 1)[1]
            return ScheduleDef(time=gap or "15", sched_type="分钟")

        # 小时调度：hour 含 "/"（如 */2 → 每2小时）
        if minute in ("0", "00") and "/" in hour and day in ("*", "?") and week in ("?", "*"):
            gap = hour.split("/", 1)[1]
            return ScheduleDef(time=gap or "1", sched_type="小时")

        time_str = f"{self._pad(hour)}:{self._pad(minute)}"

        # 周调度：week 非 "?"/"*" 且 day 为 "?"
        if week != "?" and week != "*" and day == "?":
            return ScheduleDef(time=time_str, sched_type="周")

        # 月调度：day 有具体值
        if day != "*" and day != "?" and month == "*":
            return ScheduleDef(time=time_str, sched_type="月")

        # 默认天调度
        return ScheduleDef(time=time_str, sched_type="天")

    @staticmethod
    def _pad(val: str) -> str:
        """补零: '5' → '05'"""
        val = (val or '').strip()
        if val.isdigit() and len(val) == 1:
            return '0' + val
        return val or '00'

    # ================================================================
    # 任务节点映射
    # ================================================================

    def _convert_tasks(self, task_list: list, schedule: ScheduleDef) -> Tuple[List[TaskDef], Dict[str, str]]:
        """转换任务列表，返回 (tasks, code→name 映射)"""
        tasks: List[TaskDef] = []
        code_to_name: Dict[str, str] = {}

        for t in task_list:
            code = str(t.get('code', ''))
            name = t.get('name', '')
            task_type = (t.get('taskType') or '').upper()
            params = t.get('taskParams', {}) or {}

            if not name:
                continue

            code_to_name[code] = name

            # 任务类型映射
            dtstack_type, task_format = self._resolve_task_type(task_type, params, t)

            task = TaskDef(
                name=name,
                task_type=dtstack_type,
                schedule=schedule,
                dependencies=[],  # 稍后解析
                target_project='',  # 目标项目从目标端获取，适配器留空
            )

            if task_format == 'data_sync':
                task.sync_content = self._build_sync_content_from_sqoop(t)
            elif task_format == 'sql':
                task.sql_content = self._build_sql_content(t, params, task_type)
            elif task_format == 'virtual_node':
                task.is_virtual = True

            tasks.append(task)

        return tasks, code_to_name

    def _resolve_task_type(self, task_type: str, params: dict, task: dict) -> Tuple[str, str]:
        """解析海豚 taskType → DTStack task_type + format"""
        # SQL 任务需二次判断 type 子类型
        if task_type == 'SQL':
            sql_type = (params.get('type') or '').upper()
            mapped = DOLPHIN_SQL_TYPE_MAP.get(sql_type, 'SparkSql')
            return mapped, 'sql'

        mapped = DOLPHIN_TASK_TYPE_MAP.get(task_type)
        if mapped is None:
            self.unmapped_tasks.append(task)
            self.warnings.append(f"未知任务类型 {task_type}（任务 {task.get('name', '?')}），将作为虚节点处理")
            return '虚节点', 'virtual_node'

        return mapped

    def _build_sql_content(self, task: dict, params: dict, original_task_type: str = '') -> SqlContent:
        """
        SQL 任务 → SqlContent
        
        注意: SHELL/PYTHON 任务虽然 format='sql',但脚本内容在 rawScript/pythonScript 字段,
        而非 sql 字段。需要根据原始 taskType 区分。
        """
        # SHELL 任务的脚本在 rawScript 字段
        if original_task_type == 'SHELL':
            return SqlContent(
                sql_text=params.get('rawScript', ''),
                task_params='',
            )
        # PYTHON 任务的脚本在 pythonScript 或 rawScript 字段
        elif original_task_type == 'PYTHON':
            script = params.get('pythonScript', '') or params.get('rawScript', '')
            return SqlContent(
                sql_text=script,
                task_params='',
            )
        # SQL 任务的脚本在 sql 字段
        else:
            return SqlContent(
                sql_text=params.get('sql', ''),
                task_params='',
            )

    def _build_sync_content_from_sqoop(self, task: dict) -> DataSyncContent:
        """
        SQOOP 任务 → DataSyncContent

        海豚 SQOOP 的 taskParams:
          sourceType/targetType           源/目标数据源类型（MYSQL/HIVE/HDFS...）
          sourceParams（JSON 字符串）:
            srcTable / srcColumns         源表名 / 源字段（逗号分隔）
            srcQuerySql                   查询语句（旧格式，无 srcTable 时回退）
            mapColumnHive                 [ {prop:源类型, value:目标类型} ] 类型映射
          targetParams（JSON 字符串）:
            hiveDatabase / hiveTable      目标库 / 目标表（Hive 目标）
            hivePartitionKey / Value      分区字段名 / 分区值
            targetPath                    目标路径（旧格式，无 hiveTable 时回退）
        """
        params = task.get('taskParams', {}) or {}
        src_type_raw = (params.get('sourceType') or '').upper()
        tgt_type_raw = (params.get('targetType') or '').upper()
        src_type = DOLPHIN_DS_TYPE_MAP.get(src_type_raw, src_type_raw.lower())
        tgt_type = DOLPHIN_DS_TYPE_MAP.get(tgt_type_raw, tgt_type_raw.lower())

        # 解析 sourceParams / targetParams（可能是 JSON 字符串）
        src_params = self._parse_json_str(params.get('sourceParams', ''))
        tgt_params = self._parse_json_str(params.get('targetParams', ''))

        # 源表名：srcTable 优先，回退 srcQuerySql 的 "from xxx" 提取
        src_table = src_params.get('srcTable', '')
        src_query = src_params.get('srcQuerySql', '')
        if not src_table and src_query:
            m = re.search(r'\bfrom\s+([\w.]+)', src_query, re.IGNORECASE)
            if m:
                src_table = m.group(1)

        # 目标表名：hiveTable 优先，回退 targetPath 最后一段
        tgt_table = tgt_params.get('hiveTable', '')
        if not tgt_table:
            tgt_path = tgt_params.get('targetPath', '')
            if tgt_path:
                tgt_table = tgt_path.rstrip('/').rsplit('/', 1)[-1]

        # 字段映射：srcColumns（逗号分隔）→ 同名字段，类型从 mapColumnHive 推断
        src_columns = src_params.get('srcColumns', '')
        map_column_hive = src_params.get('mapColumnHive', []) or []
        col_names = [c.strip() for c in src_columns.split(',') if c.strip()] if src_columns else []

        fields: List[FieldMapping] = []
        for i, col in enumerate(col_names):
            src_col_type = 'string'
            tgt_col_type = 'string'
            if len(map_column_hive) == 1:
                # 单个类型映射，应用到所有字段
                src_col_type = map_column_hive[0].get('prop', 'string')
                tgt_col_type = map_column_hive[0].get('value', 'string')
            elif i < len(map_column_hive):
                src_col_type = map_column_hive[i].get('prop', 'string')
                tgt_col_type = map_column_hive[i].get('value', 'string')

            fields.append(FieldMapping(
                source_name="", source_type=src_type,
                source_table=src_table, source_column=col,
                source_column_type=src_col_type, is_mapped='是',
                target_name="", target_type=tgt_type,
                target_table=tgt_table, target_column=col,
                target_column_type=tgt_col_type,
            ))

        if not fields:
            self.warnings.append(
                f"SQOOP 任务 {task.get('name', '?')} 无显式字段映射（srcColumns 为空），"
                f"请手动在 Excel 中补充字段映射"
            )

        # 分区字段（Hive 目标）
        partition_field = None
        part_key = tgt_params.get('hivePartitionKey', '')
        if part_key:
            partition_field = {
                '分区字段名': part_key,
                '分区字段类型': 'string',
                '目标表表名': tgt_table,
            }

        return DataSyncContent(fields=fields, partition_field=partition_field)

    def _parse_json_str(self, s: Any) -> dict:
        """解析可能是 JSON 字符串的参数"""
        if isinstance(s, dict):
            return s
        if not s:
            return {}
        try:
            return json.loads(s)
        except (json.JSONDecodeError, TypeError):
            return {}

    # ================================================================
    # 依赖解析
    # ================================================================

    def _resolve_dependencies(
        self,
        tasks: List[TaskDef],
        relations: list,
        code_to_name: Dict[str, str],
    ) -> List[TaskDef]:
        """
        解析上下游依赖（preTaskCode → postTaskCode）

        preTaskCode=0 表示无上游依赖（DAG 起点）
        """
        # 构建 postTaskCode → [preTaskCode, ...] 映射
        post_to_pres: Dict[str, List[str]] = {}
        for rel in relations:
            pre = str(rel.get('preTaskCode', 0))
            post = str(rel.get('postTaskCode', ''))
            if not post:
                continue
            if pre == '0':  # 无依赖，跳过
                continue
            post_to_pres.setdefault(post, []).append(pre)

        # TaskDef 只存 name，这里用 name→code 反查来定位依赖
        name_to_code = {v: k for k, v in code_to_name.items()}

        for task in tasks:
            task_code = name_to_code.get(task.name, '')
            pres = post_to_pres.get(task_code, [])
            dep_names = []
            for p in pres:
                pn = code_to_name.get(p, '')
                if pn and pn != task.name:
                    dep_names.append(pn)
            task.dependencies = dep_names

        return tasks


# ============================================================
# 便捷函数
# ============================================================

def convert_dolphinscheduler_file(file_path: str) -> CanonicalProject:
    """从文件读取海豚导出 JSON 并转换"""
    with open(file_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    return DolphinSchedulerAdapter().convert(data)


# ============================================================
# 端到端测试
# ============================================================

def test_dolphinscheduler_adapter(json_path: str, output_dir: str):
    """端到端测试：海豚 JSON → CanonicalProject → Excel → 回读验证"""
    print("=" * 60)
    print("  DolphinScheduler Adapter — 端到端测试")
    print("=" * 60)

    # 1. 读取海豚导出
    with open(json_path, 'r', encoding='utf-8') as f:
        ds_data = json.load(f)
    wf_count = len(ds_data) if isinstance(ds_data, list) else 1
    print(f"\n[1/4] 读取海豚导出: {wf_count} 个工作流")

    # 2. 适配器转换
    adapter = DolphinSchedulerAdapter()
    project = adapter.convert(ds_data)

    print(f"\n[2/4] 转换结果:")
    print(f"  数据源: {len(project.datasources)} 个")
    for ds in project.datasources:
        print(f"    - {ds.name} ({ds.ds_type})")
    print(f"  任务: {len(project.tasks)} 个")
    for t in project.tasks:
        fmt = t.get_format()
        deps = t.get_dependency_str()
        print(f"    - {t.name} | {t.task_type} | deps={deps}")

    # 3. IR JSON
    ir_json = project.to_json()
    print(f"\n[3/4] IR JSON 大小: {len(ir_json)} 字符")

    # 4. IR → Excel → 回读验证
    from adapter.excel_generator import ir_to_excel, verify_excel_readable

    output_file = os.path.join(output_dir, 'dolphinscheduler_publicService_info.xlsx')
    ir_to_excel(project, output_file)

    print(f"\n[4/4] 回读验证...")
    passed = verify_excel_readable(output_file)

    # 总结
    print(f"\n{'=' * 60}")
    if passed:
        print("  [PASS] DolphinScheduler Adapter 端到端验证通过！")
    else:
        print("  [FAIL] DolphinScheduler Adapter 端到端验证失败")

    if adapter.unmapped_tasks:
        print(f"\n  未映射任务: {len(adapter.unmapped_tasks)} 个")
    if adapter.warnings:
        print(f"  警告数: {len(adapter.warnings)} 条")
    print("=" * 60)

    return passed, project


if __name__ == "__main__":
    # 自动扫描海豚导出目录，取最新的 workflow_*.json
    ds_dir = r"C:\Users\67461\Desktop\迁移工作流\dolphinscheduler"
    default_out = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), '输入文件')

    candidates = []
    if os.path.isdir(ds_dir):
        for f in os.listdir(ds_dir):
            if f.endswith('.json'):
                candidates.append(os.path.join(ds_dir, f))

    if not candidates:
        print(f"[ERROR] 海豚导出目录为空: {ds_dir}")
        sys.exit(1)

    # 按修改时间取最新
    default_json = max(candidates, key=os.path.getmtime)
    print(f"[INFO] 使用海豚导出文件: {default_json}\n")

    ok, _ = test_dolphinscheduler_adapter(default_json, default_out)
    sys.exit(0 if ok else 1)
