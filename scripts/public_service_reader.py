#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PublicServiceReader — 统一从 publicService_info.xlsx 读取所有配置

替代原有的 4 个独立 Excel 文件：
  dataSource_info.xlsx → Sheet "2-数据源初始化"
  task_info.xlsx        → Sheet "4-任务脚本清单"
  taskSchedule_info.xlsx → Sheet "3-任务列表清单"
  public_info.xlsx      → Sheet "1-数栈初始化"

提供与原有 Config 类兼容的数据接口。
"""

import json
import zipfile
import xml.etree.ElementTree as ET
from typing import Dict, List, Any, Optional


class PublicServiceReader:
    """统一配置读取器——从 publicService_info.xlsx 读取所有配置"""
    
    # Sheet 名称常量
    SHEET_INIT = '1-数栈初始化'
    SHEET_DATASOURCE = '2-数据源初始化'
    SHEET_TASKS = '3-任务列表清单'
    SHEET_SCRIPTS = '4-任务脚本清单'
    
    def __init__(self, filepath: str):
        self.filepath = filepath
        self._strings: Dict[int, str] = {}
        self._ns = ''
        self._sheet_map: Dict[str, str] = {}
        
        if not self._file_exists():
            raise FileNotFoundError(f"找不到配置文件：{filepath}")
        
        self._load_metadata()
    
    def _file_exists(self) -> bool:
        import os
        return os.path.exists(self.filepath)
    
    def _load_metadata(self):
        """加载 shared strings 和 sheet 映射"""
        with zipfile.ZipFile(self.filepath, 'r') as z:
            wb_xml = z.read('xl/workbook.xml')
            root = ET.fromstring(wb_xml)
            
            for elem in root.iter():
                if '}' in elem.tag:
                    self._ns = elem.tag.split('}')[0] + '}'
                    break
            
            for sheet in root.iter(f'{self._ns}sheet'):
                name = sheet.get('name')
                rid = sheet.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
                if name and rid:
                    self._sheet_map[name] = f'xl/worksheets/{rid.replace("rId", "sheet")}.xml'
            
            try:
                st_xml = z.read('xl/sharedStrings.xml')
                st_root = ET.fromstring(st_xml)
                for i, si in enumerate(st_root.iter(f'{self._ns}si')):
                    text = ''
                    for t in si.iter(f'{self._ns}t'):
                        text += t.text or ''
                    self._strings[i] = text
            except:
                pass
    
    def _read_sheet_data(self, sheet_name: str) -> List[List[str]]:
        """读取指定 sheet 的所有数据"""
        if sheet_name not in self._sheet_map:
            return []
        
        with zipfile.ZipFile(self.filepath, 'r') as z:
            sheet_xml = z.read(self._sheet_map[sheet_name])
            root = ET.fromstring(sheet_xml)
            
            ns = self._ns
            
            rows = []
            for row in root.iter(f'{ns}row'):
                row_data = []
                cells = sorted(
                    row.findall(f'{ns}c'),
                    key=lambda c: self._cell_col_index(c.get('r', ''))
                )
                for cell in cells:
                    cell_type = cell.get('t')
                    value = ''
                    
                    if cell_type == 'inlineStr':
                        # openpyxl 生成的 inlineStr：值在 <is><t>xxx</t></is> 中
                        is_elem = cell.find(f'{ns}is')
                        if is_elem is not None:
                            t_elem = is_elem.find(f'{ns}t')
                            value = t_elem.text if t_elem is not None else ''
                    else:
                        value_elem = cell.find(f'{ns}v')
                        value = value_elem.text if value_elem is not None else ''
                        
                        if cell_type == 's':
                            value = self._strings.get(int(value), value) if value else ''
                    
                    row_data.append(value if value else '')
                
                # 去除尾部空列，但保留中间空列
                while row_data and row_data[-1] == '':
                    row_data.pop()
                
                if row_data:
                    rows.append(row_data)
            
            return rows
    
    @staticmethod
    def _cell_col_index(cell_ref: str) -> int:
        """获取单元格引用的列索引（如 'A1'→0, 'B1'→1）"""
        col = ''
        for c in cell_ref:
            if c.isalpha():
                col += c
            else:
                break
        idx = 0
        for c in col:
            idx = idx * 26 + (ord(c.upper()) - ord('A') + 1)
        return idx - 1
    
    # ============================================================
    # Sheet 1: 数栈初始化 → 公共参数（替代 public_info.xlsx）
    # ============================================================
    
    def read_public_info(self) -> Dict[str, str]:
        """
        读取公共初始化参数
        
        Returns:
            {'tenantId': '10719', 'projectId': '695', 'nodePid': '33357', 'yarnResourceName': 'saas'}
        """
        rows = self._read_sheet_data(self.SHEET_INIT)
        result = {}
        
        for row in rows:
            # 查找 header→value 对的行
            # 行0 是表头注释行 (tenantId, projectId, nodePid, yarnResourceName, ...)
            # 行1 是值行 (10719, 695, 33357, saas, ...)
            # 识别：如果第一列包含字母，可能是 header 行或注释行
            pass
        
        # 简化：取第一行作为 keys，第二行作为 values
        if len(rows) >= 2:
            headers = rows[0]
            values = rows[1]
            for i, key in enumerate(headers):
                if key and i < len(values) and values[i]:
                    result[key] = values[i]
        
        print(f"  加载公共信息：{len(result)} 项 — {list(result.keys())}")
        return result
    
    # ============================================================
    # Sheet 2: 数据源初始化 → 数据源配置（替代 dataSource_info.xlsx）
    # ============================================================
    
    def read_data_sources(self) -> Dict[str, Dict[str, Any]]:
        """
        读取数据源配置
        
        Returns:
            {数据源名称: {sheet_name, name, type, dataSourceType, jdbc, ...}}
            兼容原 DataSourceConfig.sources 格式
        """
        rows = self._read_sheet_data(self.SHEET_DATASOURCE)
        sources = {}
        
        # 跳过表头行 (数据源名称, 数据源类型, 内容)
        data_rows = []
        for row in rows[1:]:
            if len(row) >= 3 and row[0] and row[0] != '数据源名称':
                data_rows.append(row)
        
        for row in data_rows:
            ds_name = row[0].strip()  # 数据源名称
            ds_type = row[1].strip()  # 数据源类型
            content_str = str(row[2]).strip() if row[2] else ''  # JSON 内容
            
            if not content_str:
                continue
            
            try:
                config = json.loads(content_str)
            except json.JSONDecodeError:
                # 尝试修复常见 JSON 格式错误
                import re
                fixed = re.sub(r'"\s*"(\w)', r'"\1', content_str)  # 双引号键修复
                fixed = re.sub(r'"dataSourceTyp":', '"dataSourceType":', fixed)  # 拼写修复
                try:
                    config = json.loads(fixed)
                    print(f"  Info: 数据源 {ds_name} JSON 已自动修复")
                except json.JSONDecodeError:
                    print(f"  Warning: 数据源 {ds_name} JSON 解析失败")
                    continue
            
            source_type = config.get('数据源类型', ds_type).lower()
            
            sources[ds_name] = {
                'sheet_name': ds_name,
                'name': config.get('dataSourceName', ds_name),
                'type': source_type,
                'dataSourceType': int(config.get('dataSourceType', 0)),
                'sourceIds': int(config.get('sourceIds', 0)),
                'dtCenterSourceId': int(config.get('dtCenterSourceId', 0)),
                'jdbc': config.get('jdbc', ''),
                'username': config.get('username', ''),
                'password': config.get('password', ''),
                'path': config.get('path', ''),
                'fileType': config.get('fileType', ''),
                'partition': config.get('partition', ''),
                'defaultFS': config.get('defaultFS', ''),
                'hadoopConfig': config.get('hadoopConfig', ''),
                'raw': config,
            }
        
        print(f"  加载数据源：{len(sources)} 个 — {list(sources.keys())}")
        return sources
    
    # ============================================================
    # Sheet 3: 任务列表清单 → 调度配置（替代 taskSchedule_info.xlsx）
    # ============================================================
    
    def read_task_schedules(self) -> Dict[str, Dict[str, str]]:
        """
        读取任务调度配置
        
        Returns:
            {任务名: {task_type, dependency, schedule_time, schedule_type}}
        """
        rows = self._read_sheet_data(self.SHEET_TASKS)
        schedules = {}
        
        # 跳过表头行
        for row in rows[1:]:
            if len(row) >= 1 and row[0]:
                task_name = row[0].strip()
                task_type = row[1].strip() if len(row) > 1 else '数据同步'
                dependency = row[2].strip() if len(row) > 2 else '无'
                schedule_time = row[3].strip() if len(row) > 3 else '00:00'
                schedule_type = row[4].strip() if len(row) > 4 else '天'
                
                if task_name:
                    schedules[task_name] = {
                        'task_type': task_type,
                        'dependency': dependency,
                        'schedule_time': schedule_time,
                        'schedule_type': schedule_type,
                    }
        
        print(f"  加载任务调度：{len(schedules)} 个 — {list(schedules.keys())}")
        return schedules
    
    # ============================================================
    # Sheet 4: 任务脚本清单 → 任务配置（替代 task_info.xlsx）
    # ============================================================
    
    def read_task_scripts(self) -> Dict[str, Dict[str, Any]]:
        """
        读取任务脚本配置
        支持两种格式：
          - 新格式（11列）：源名称, 源表类型, 源表表名, 源表字段, 源表字段类型,
                           是否映射, 目标名称, 目标表类型, 目标表表名, 目标表字段, 目标表字段类型
          - 旧格式（3列）：任务名称, 目标项目, 脚本内容 (JSON)
        """
        rows = self._read_sheet_data(self.SHEET_SCRIPTS)
        tasks = {}
        
        if not rows or len(rows) < 2:
            print(f"  加载任务脚本：{len(tasks)} 个 — []")
            return tasks
        
        header = [str(h).strip() for h in rows[0]] if rows[0] else []
        
        # 判断格式：新格式有 "源名称" 列
        if '源名称' in header or '源表表名' in header:
            tasks = self._read_task_scripts_new_fmt(rows, header, tasks)
        else:
            # 旧格式兼容
            for row in rows[1:]:
                if len(row) < 3 or not row[0]:
                    continue
                task_name = str(row[0]).strip()
                target_project = str(row[1]).strip() if len(row) > 1 else ''
                content_str = row[2] if len(row) > 2 else ''
                if not content_str:
                    continue
                try:
                    content = json.loads(content_str)
                except json.JSONDecodeError:
                    print(f"  Warning: 任务 {task_name} JSON 解析失败")
                    continue
                
                if 'mappings' in content:
                    tasks[task_name] = {
                        'format': 'data_sync', 'is_new_format': True,
                        'mappings': content.get('mappings', []),
                        'partition': content.get('分区字段', {}),
                        'target_project': target_project,
                    }
                elif 'sqlText' in content:
                    tasks[task_name] = {
                        'format': 'sql',
                        'sqlText': content.get('sqlText', ''),
                        'taskParams': content.get('taskParams', ''),
                        'target_project': target_project,
                    }
                elif 'fields' in content:
                    fields = content.get('fields', [])
                    tasks[task_name] = {
                        'format': 'data_sync',
                        'is_new_format': bool(fields and '源名称' in fields[0]) if fields else False,
                        'fields': fields,
                        'partition': content.get('分区字段', {}),
                        'target_project': target_project,
                    }

        # 从调度中补充虚节点（调度中有记录但脚本中无内容的视为虚节点）
        self._inject_virtual_nodes(tasks)
        print(f"  加载任务脚本：{len(tasks)} 个 — {list(tasks.keys())}")
        return tasks

    def _inject_virtual_nodes(self, tasks):
        """从调度表同步任务信息：
        1. 调度表有记录但脚本无内容的 → 补充为虚节点
        2. 脚本 format='sql' 但调度表 task_type 为具体脚本类型（Shell/Python/SparkSql...）
           的 → 修正为精确格式，保证前端"任务脚本"tab 显示正确的任务格式
        """
        # 从已有任务中获取 target_project（取第一个非空值）
        default_project = ''
        for t in tasks.values():
            tp = t.get('target_project', '')
            if tp:
                default_project = tp
                break
        schedules = self.read_task_schedules()
        # 脚本类 task_type → 精确 format（与 adapter/canonical_model.py get_format 保持一致）
        script_type_to_format = {
            'Shell': 'Shell', 'Python': 'Python', 'PySpark': 'PySpark',
            'SparkSql': 'SparkSql', 'HiveSql': 'HiveSql', 'FlinkSql': 'FlinkSql',
            'MySQL': 'MySQL', 'Spark': 'SparkSql', 'Flink': 'SparkSql',
        }
        for sched_name, sched_info in schedules.items():
            if sched_name not in tasks and sched_info.get('task_type', '') == '虚节点':
                tasks[sched_name] = {
                    'format': 'virtual_node',
                    'target_project': default_project,
                }
                continue
            # 已有脚本且 format 为通用 'sql' 时，用调度表的 task_type 精确化
            if sched_name in tasks:
                task_cfg = tasks[sched_name]
                if task_cfg.get('format') == 'sql':
                    sched_type = sched_info.get('task_type', '')
                    precise = script_type_to_format.get(sched_type)
                    if precise:
                        task_cfg['format'] = precise

    def _read_task_scripts_new_fmt(self, rows, header, tasks):
        """解析11列新格式：按源表+目标表分组"""
        col = {}
        for i, h in enumerate(header):
            col[h] = i

        def _val(r, key):
            idx = col.get(key, -1)
            if idx < 0 or idx >= len(r):
                return ''
            v = r[idx]
            return '' if v is None else str(v).strip()

        # 按 (源表名, 目标表名) 分组
        groups = {}
        sql_rows = []
        for row in rows[1:]:
            if not row or not any(c for c in row if c):
                continue
            src = _val(row, '源表表名')
            tgt = _val(row, '目标表表名')
            if not src:
                # SQL 任务行：源表为空，使用 目标表表名 存任务名
                sql_rows.append({
                    'task_name': tgt or _val(row, '源名称'),  # 目标表表名存任务名
                    'sqlText': _val(row, '目标表字段'),       # 目标表字段存 sqlText
                    'target_project': _val(row, '目标名称'),  # 目标名称 = target_project
                })
                continue
            key = (src, tgt)
            groups.setdefault(key, []).append({
                '源名称': _val(row, '源名称'),
                '源表类型': _val(row, '源表类型'),
                '源表表名': _val(row, '源表表名'),
                '源表字段': _val(row, '源表字段'),
                '源表字段类型': _val(row, '源表字段类型'),
                '是否映射': _val(row, '是否映射'),
                '目标名称': _val(row, '目标名称'),
                '目标表类型': _val(row, '目标表类型'),
                '目标表表名': _val(row, '目标表表名'),
                '目标表字段': _val(row, '目标表字段'),
                '目标表字段类型': _val(row, '目标表字段类型'),
            })

        schedules = self.read_task_schedules()

        # 任务名匹配：从调度中找匹配项，按顺序映射
        sched_names = [s for s in schedules if schedules[s].get('task_type', '') not in ('虚节点', 'SQL', 'SparkSql', 'FlinkSql', 'HiveSql', 'ODPS SQL')]
        idx = 0
        for (src_table, tgt_table), mappings in groups.items():
            # 尝试按索引匹配调度中的同步任务名
            task_name = sched_names[idx] if idx < len(sched_names) else f'mysql2pg_{idx + 1}'
            idx += 1

            # 判断类型：postgresql/mysql/hdfs 等是数据同步，spark/flink/hive/odps 是 SQL
            fmt = 'data_sync'

            if fmt == 'sql':
                tasks[task_name] = {
                    'format': 'sql',
                    'sqlText': mappings[0].get('目标表字段', ''),
                    'taskParams': '',
                }
            else:
                tasks[task_name] = {
                    'format': 'data_sync',
                    'is_new_format': True,
                    'mappings': mappings,
                    'target_project': mappings[0].get('目标名称', '') if mappings else '',
                }

        # 追加 SQL 任务（源表为空的行）
        for sr in sql_rows:
            tn = sr['task_name']
            if tn and tn not in tasks:
                tasks[tn] = {
                    'format': 'sql',
                    'sqlText': sr['sqlText'],
                    'taskParams': '',
                    'target_project': sr['target_project'],
                }

        return tasks
