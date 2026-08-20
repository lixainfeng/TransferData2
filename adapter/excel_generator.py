#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Excel Generator — Canonical Task Model → publicService_info.xlsx

将 CanonicalProject (IR) 转换为 TransferData2 可直接消费的 4 Sheet Excel 文件。

Sheet 结构：
  1-数栈初始化   — 全局参数（key-value 两行）
  2-数据源初始化 — 数据源名称、类型、连接 JSON
  3-任务列表清单 — 任务名称、类型、上游依赖、调度时间、调度类型
  4-任务脚本清单 — 任务名称、目标项目、脚本内容 JSON（3列旧格式兼容）
"""

import json
import os
from typing import Optional

from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side

from adapter.canonical_model import CanonicalProject, TaskDef, DataSyncContent, SqlContent, FieldMapping


class ExcelGenerator:
    """IR → Excel 生成器"""

    # 样式常量
    HEADER_FONT = Font(name='微软雅黑', size=11, bold=True, color='FFFFFF')
    HEADER_FILL = PatternFill(start_color='4472C4', end_color='4472C4', fill_type='solid')
    HEADER_ALIGN = Alignment(horizontal='center', vertical='center', wrap_text=True)
    CELL_ALIGN = Alignment(vertical='top', wrap_text=True)
    THIN_BORDER = Border(
        left=Side(style='thin', color='D9D9D9'),
        right=Side(style='thin', color='D9D9D9'),
        top=Side(style='thin', color='D9D9D9'),
        bottom=Side(style='thin', color='D9D9D9'),
    )

    def __init__(self, project: CanonicalProject):
        self.project = project
        self.wb = Workbook()

    def generate(self, output_path: str) -> str:
        """
        生成 Excel 文件

        Args:
            output_path: 输出文件路径（绝对路径）

        Returns:
            生成的文件路径
        """
        # 删除默认空白 sheet
        self.wb.remove(self.wb.active)

        self._build_sheet_init()
        self._build_sheet_datasource()
        self._build_sheet_tasks()
        self._build_sheet_scripts()

        # 确保输出目录存在
        output_dir = os.path.dirname(output_path)
        if output_dir:
            os.makedirs(output_dir, exist_ok=True)

        self.wb.save(output_path)
        print(f"[ExcelGenerator] 已生成: {output_path}")
        print(f"  - Sheet 1: 数栈初始化 ({len(self.project.global_config.__dict__)} 项)")
        print(f"  - Sheet 2: 数据源 ({len(self.project.datasources)} 个)")
        print(f"  - Sheet 3: 任务列表 ({len(self.project.tasks)} 个)")
        print(f"  - Sheet 4: 任务脚本 ({len([t for t in self.project.tasks if not t.is_virtual])} 个非虚节点)")

        return output_path

    # ================================================================
    # Sheet 1: 数栈初始化
    # ================================================================

    def _build_sheet_init(self):
        ws = self.wb.create_sheet(title='1-数栈初始化')
        gc = self.project.global_config

        # 表头行
        headers = ['tenantId', 'projectId', 'nodePid', 'yarnResourceName']
        self._write_header_row(ws, headers)

        # 值行
        values = [
            gc.tenant_id,
            gc.project_id,
            gc.node_pid,
            gc.yarn_resource,
        ]
        self._write_row(ws, 2, values)

        self._auto_width(ws, headers)

    # ================================================================
    # Sheet 2: 数据源初始化
    # ================================================================

    def _build_sheet_datasource(self):
        ws = self.wb.create_sheet(title='2-数据源初始化')
        headers = ['数据源名称', '数据源类型', '内容']
        self._write_header_row(ws, headers)

        for i, ds in enumerate(self.project.datasources, start=2):
            conn_json = json.dumps(ds.to_connection_json(), ensure_ascii=False, indent=2)
            row = [ds.name, ds.ds_type, conn_json]
            self._write_row(ws, i, row)

        self._auto_width(ws, headers)
        # 内容列需要更宽
        ws.column_dimensions['C'].width = 60

    # ================================================================
    # Sheet 3: 任务列表清单
    # ================================================================

    def _build_sheet_tasks(self):
        ws = self.wb.create_sheet(title='3-任务列表清单')
        headers = ['任务名称', '任务类型', '上游依赖', '调度时间', '调度类型']
        self._write_header_row(ws, headers)

        for i, task in enumerate(self.project.tasks, start=2):
            row = [
                task.name,
                task.task_type,
                task.get_dependency_str(),
                task.schedule.time,
                task.schedule.sched_type,
            ]
            self._write_row(ws, i, row)

        self._auto_width(ws, headers)

    # ================================================================
    # Sheet 4: 任务脚本清单（3列旧格式 — 通用兼容）
    # ================================================================

    def _build_sheet_scripts(self):
        ws = self.wb.create_sheet(title='4-任务脚本清单')
        headers = ['任务名称', '目标项目', '脚本内容']
        self._write_header_row(ws, headers)

        row_idx = 2
        for task in self.project.tasks:
            if task.is_virtual:
                continue  # 虚节点不需要脚本内容，run_transfer_data2 自动注入

            content_json = task_to_content_json(task)
            if content_json is None:
                continue

            row = [
                task.name,
                task.target_project,  # 目标项目从目标端获取，适配器留空
                json.dumps(content_json, ensure_ascii=False),
            ]
            self._write_row(ws, row_idx, row)
            row_idx += 1

        self._auto_width(ws, headers)
        ws.column_dimensions['C'].width = 80

    # ================================================================
    # 写入辅助方法
    # ================================================================

    def _write_header_row(self, ws, headers: list):
        """写表头行（第1行）"""
        for col_idx, header in enumerate(headers, start=1):
            cell = ws.cell(row=1, column=col_idx, value=header)
            cell.font = self.HEADER_FONT
            cell.fill = self.HEADER_FILL
            cell.alignment = self.HEADER_ALIGN
            cell.border = self.THIN_BORDER

    def _write_row(self, ws, row_idx: int, values: list):
        """写一个数据行"""
        for col_idx, value in enumerate(values, start=1):
            cell = ws.cell(row=row_idx, column=col_idx, value=value)
            cell.alignment = self.CELL_ALIGN
            cell.border = self.THIN_BORDER

    def _auto_width(self, ws, headers: list):
        """根据表头自动设置列宽"""
        for col_idx, header in enumerate(headers, start=1):
            col_letter = self._col_letter(col_idx)
            width = max(len(str(header)) * 1.8 + 2, 12)
            ws.column_dimensions[col_letter].width = min(width, 40)

    @staticmethod
    def _col_letter(col_idx: int) -> str:
        """列号 → 列字母: 1→A, 2→B, ..."""
        result = ''
        while col_idx > 0:
            col_idx -= 1
            result = chr(col_idx % 26 + 65) + result
            col_idx //= 26
        return result


# ================================================================
# 便捷函数
# ================================================================

def ir_to_excel(project: CanonicalProject, output_path: str) -> str:
    """便捷函数：一步完成 IR → Excel"""
    return ExcelGenerator(project).generate(output_path)


def task_to_content_json(task: TaskDef) -> Optional[dict]:
    """将单个任务内容转换为脚本内容 JSON（供 Excel Sheet4 与前端 STATE 复用）"""
    if task.sync_content:
        sc = task.sync_content
        result: dict = {
            "fields": [
                {
                    "源名称": f.source_name,
                    "源表类型": f.source_type,
                    "源表表名": f.source_table,
                    "源表字段": f.source_column,
                    "源表字段类型": f.source_column_type,
                    "是否映射": f.is_mapped,
                    "目标名称": f.target_name,
                    "目标表类型": f.target_type,
                    "目标表表名": f.target_table,
                    "目标表字段": f.target_column,
                    "目标表字段类型": f.target_column_type,
                }
                for f in sc.fields
            ]
        }
        if sc.partition_field:
            result["分区字段"] = sc.partition_field
        return result

    if task.sql_content:
        result = {
            "sqlText": task.sql_content.sql_text,
        }
        if task.sql_content.task_params:
            result["taskParams"] = task.sql_content.task_params
        return result

    return None


def ir_to_state(project: CanonicalProject) -> dict:
    """
    IR → 前端 Web UI STATE 格式 JSON

    输出结构与 webui/app.py 的 /api/load 返回（_serialize_all）完全一致：
      public_info / data_sources / task_schedules / task_scripts

    适配器只产出任务调度（Sheet3）+ 任务脚本（Sheet4）；数栈初始化、数据源、
    目标项目均从目标端获取，故此处留空。
    """
    gc = project.global_config

    # Sheet1 数栈初始化（key 与下游 PublicServiceReader 期望一致，值留空待目标端填）
    public_info = {
        'tenantId': gc.tenant_id,
        'projectId': gc.project_id,
        'nodePid': gc.node_pid,
        'yarnResourceName': gc.yarn_resource or 'default',
    }

    # Sheet2 数据源
    data_sources = [
        {
            'name': ds.name,
            'type': ds.data_source_type_id,
            'type_label': ds.ds_type,
            'raw': ds.to_connection_json(),
        }
        for ds in project.datasources
    ]

    # Sheet3 任务调度 + Sheet4 任务脚本
    task_schedules = []
    task_scripts = []
    for task in project.tasks:
        task_schedules.append({
            'task_name': task.name,
            'task_type': task.task_type,
            'dependency': task.get_dependency_str(),
            'schedule_time': task.schedule.time,
            'schedule_type': task.schedule.sched_type,
        })

        fmt = task.get_format()
        if fmt in ('virtual_node', 'unknown'):
            continue  # 虚节点无脚本内容，由流水线自动注入

        content = task_to_content_json(task)
        if content is None:
            continue

        entry = {
            'task_name': task.name,
            'target_project': task.target_project,
            'format': fmt,
        }
        # 脚本类格式（sql / Shell / Python / SparkSql / HiveSql / FlinkSql / MySQL...）
        # 内容结构相同：sqlText + taskParams
        if fmt != 'data_sync':
            entry['sqlText'] = content.get('sqlText', '')
            entry['taskParams'] = content.get('taskParams', '')
        else:
            entry['mappings'] = content.get('fields', [])
            entry['is_new_format'] = True
            if '分区字段' in content:
                entry['partition'] = content['分区字段']
        task_scripts.append(entry)

    return {
        'public_info': public_info,
        'data_sources': data_sources,
        'task_schedules': task_schedules,
        'task_scripts': task_scripts,
    }


# ================================================================
# 验证函数
# ================================================================

def verify_excel_readable(excel_path: str) -> bool:
    """
    用 PublicServiceReader 回读生成的 Excel，验证数据的完整性

    Returns:
        True 如果所有数据正确解析
    """
    import sys
    import os
    # 确保能找到 public_service_reader
    scripts_dir = os.path.join(os.path.dirname(__file__), '..', 'scripts')
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)

    from public_service_reader import PublicServiceReader

    print(f"\n[验证] 回读 Excel: {excel_path}")
    print("=" * 60)

    reader = PublicServiceReader(excel_path)

    # Sheet 1: 公共参数
    public_info = reader.read_public_info()
    print(f"\n  Sheet 1 - 数栈初始化:")
    for k, v in public_info.items():
        print(f"    {k} = {v}")

    # Sheet 2: 数据源
    sources = reader.read_data_sources()
    print(f"\n  Sheet 2 - 数据源初始化: {len(sources)} 个")
    for name, cfg in sources.items():
        print(f"    {name}: type={cfg['type']}, jdbc={cfg.get('jdbc', cfg.get('path', ''))[:50]}...")

    # Sheet 3: 调度
    schedules = reader.read_task_schedules()
    print(f"\n  Sheet 3 - 任务列表清单: {len(schedules)} 个")
    for name, sched in schedules.items():
        print(f"    {name}: {sched['task_type']} | {sched['schedule_time']} | 依赖={sched['dependency']}")

    # Sheet 4: 脚本
    scripts = reader.read_task_scripts()
    print(f"\n  Sheet 4 - 任务脚本清单: {len(scripts)} 个")
    for name, script in scripts.items():
        fmt = script.get('format', '?')
        if fmt == 'data_sync':
            n_fields = len(script.get('fields', script.get('mappings', [])))
            print(f"    {name}: format={fmt}, fields={n_fields}")
        elif fmt == 'sql':
            sql_len = len(script.get('sqlText', ''))
            print(f"    {name}: format={fmt}, sql_len={sql_len}")
        elif fmt == 'virtual_node':
            print(f"    {name}: format={fmt}")

    # 完整性检查
    # Sheet1（数栈初始化）/ Sheet2（数据源）从目标端获取，适配器可为空（警告）
    # Sheet3（任务调度）/ Sheet4（任务脚本）是适配器核心产出，必须非空（失败）
    passed = True
    if not public_info:
        print("\n  [WARN] Sheet 1（数栈初始化）为空 — 需从目标端获取后填充")
    if not sources:
        print("  [WARN] Sheet 2（数据源）为空 — 需从目标端获取后填充")
    if not schedules:
        print("\n  [FAIL] Sheet 3 为空!")
        passed = False
    if not scripts:
        print("\n  [FAIL] Sheet 4 为空!")
        passed = False

    if passed:
        print("\n" + "=" * 60)
        print("[PASS] Excel 验证通过 — PublicServiceReader 正确解析了所有数据")
        print("=" * 60)
    else:
        print("\n" + "=" * 60)
        print("[FAIL] Excel 验证失败 — 部分数据未能正确解析")
        print("=" * 60)

    return passed


# ================================================================
# 主入口（用于直接运行测试）
# ================================================================

if __name__ == "__main__":
    from adapter.canonical_model import create_sample_project

    # 生成示例 IR
    project = create_sample_project()

    # 生成 Excel
    output_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '输入文件')
    output_file = os.path.join(output_dir, 'ir_generated_publicService_info.xlsx')

    print("=" * 60)
    print("  Excel Generator — IR → Excel 验证")
    print("=" * 60)
    print(f"\n[1/2] 生成 Excel...")
    ir_to_excel(project, output_file)

    print(f"\n[2/2] 回读验证...")
    verify_excel_readable(output_file)

    # 也输出一份 IR JSON 方便检查
    ir_file = output_file.replace('.xlsx', '.ir.json')
    with open(ir_file, 'w', encoding='utf-8') as f:
        f.write(project.to_json())
    print(f"\nIR JSON 已保存: {ir_file}")
