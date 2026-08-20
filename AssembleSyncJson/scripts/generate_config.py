#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AssembleSyncJson - 整合型数据同步任务配置生成脚本

将 MysqlReader、HdfsWriter、Parser、ParseSqlText、ParseScriptBase64 的功能整合，
直接从 Excel 配置文件生成完整的 DTStack 数据同步任务 JSON 配置。

重构说明：
- parser 配置构建逻辑重构
- 从 task_info 中源表类型和目标表类型判断 sourceMap 和 targetMap
- 根据表类型从 dataSource_info 中读取对应数据源配置进行填充
- 字段映射通过 task_info 解析，支持分区字段处理
- keymap 根据"是否映射"字段判断是否加入映射
- 支持从 taskSchedule_info 读取调度时间和调度类型，生成对应的 scheduleConf
"""

import zipfile
import xml.etree.ElementTree as ET
import json
import base64
import copy
import os
import random
import re
import sys
from datetime import datetime
from typing import Dict, List, Any, Optional, Tuple

# 输入文件路径 — 优先从最新时间戳 publicService_info.xlsx 读取，回退到独立文件
SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INPUT_DIR = os.path.join(SKILL_DIR, '..', '输入文件')

def _find_latest_public_service():
    """找到输入文件/下最新时间戳的 *_publicService_info.xlsx，回退到无时间戳版本"""
    import glob
    pattern = os.path.join(INPUT_DIR, '*_publicService_info.xlsx')
    # 过滤 Excel 打开时生成的临时锁文件（~$ 开头）
    files = [f for f in glob.glob(pattern) if not os.path.basename(f).startswith('~$')]
    files = sorted(files, key=lambda f: os.path.getmtime(f), reverse=True)
    return files[0] if files else os.path.join(INPUT_DIR, 'publicService_info.xlsx')

PUBLIC_SERVICE_FILE = _find_latest_public_service()
DATA_SOURCE_FILE = os.path.join(INPUT_DIR, 'dataSource_info.xlsx')
TASK_INFO_FILE = os.path.join(INPUT_DIR, 'task_info.xlsx')
TASK_SCHEDULE_FILE = os.path.join(INPUT_DIR, 'taskSchedule_info.xlsx')
PUBLIC_INFO_FILE = os.path.join(INPUT_DIR, 'public_info.xlsx')

# 导入统一读取模块
TRANSFER_SCRIPTS_DIR = os.path.join(SKILL_DIR, '..', 'scripts')
if TRANSFER_SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, TRANSFER_SCRIPTS_DIR)
from public_service_reader import PublicServiceReader

# 参考文件路径 — 统一从 TransferData2/AssembleSyncJson/references/ 目录读取
REFERENCES_DIR = os.path.join(SKILL_DIR, 'references')
SCHEDULE_TEMPLATE_FILE = os.path.join(REFERENCES_DIR, 'schedule_info.json')
TASK_TYPE_FILE = os.path.join(REFERENCES_DIR, 'task_type.xlsx')
VIRTUAL_NODE_TEMPLATE = os.path.join(REFERENCES_DIR, 'virtual_node_template.json')
MODEL_DIR = os.path.join(REFERENCES_DIR, 'model')

# 输出目录
OUTPUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'resoult')

# 脚本类格式集合（与 webui type_registry.json / public_service_reader 精确化后的 format 一致）
SCRIPT_FORMAT_SET = {'sql', 'Shell', 'Python', 'PySpark', 'SparkSql', 'HiveSql', 'FlinkSql', 'MySQL', 'Spark', 'Flink'}

def is_script_format(fmt: str) -> bool:
    """判断是否为脚本类格式（共用 sqlText 结构）"""
    return fmt in SCRIPT_FORMAT_SET

# 模板加载与合并工具
def load_template(path: str) -> dict:
    """加载 JSON 模板文件"""
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)

def deep_merge(base: dict, override: dict) -> dict:
    """深度合并两个字典，override 中的值覆盖 base"""
    result = base.copy()
    for key, val in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(val, dict):
            result[key] = deep_merge(result[key], val)
        else:
            result[key] = val
    return result

# 默认配置
DEFAULT_CONFIG = {
    'nodePid': 33357,
    'projectId': 695,
    'tenantId': 10719,
    'projectAlias': 'zy_test',
    'partition_value': '${bdp.system.bizdate}',
    'writeMode': 'overwrite',
}


def _normalize_ds_type(ds_type: str) -> str:
    """数据源类型归一化：把 Excel/字段/label 里的类型名统一到模板 key"""
    t = (ds_type or '').strip().lower()
    aliases = {
        'hdfs': 'hive', 'hive': 'hive',
        'postgres': 'postgresql', 'postgre': 'postgresql', 'pg': 'postgresql', 'postgresql': 'postgresql',
        'gaussdb': 'gaussdb', 'gauss': 'gaussdb',
        'mysql': 'mysql', 'oracle': 'oracle', 'sqlserver': 'sqlserver',
        'clickhouse': 'clickhouse', 'doris': 'doris', 'starrocks': 'starrocks',
    }
    if t in aliases:
        return aliases[t]
    # label 形式（如 'hdfs / hive'）：按空格/斜杠拆分，逐个 token 归一化
    for token in re.split(r'[\s/]+', t):
        if token in aliases:
            return aliases[token]
    return t


class ExcelReader:
    """Excel 文件读取器（无需外部依赖）"""
    
    @staticmethod
    def get_sheet_names(filepath: str) -> List[str]:
        """获取 xlsx 文件中的所有 sheet 名称"""
        with zipfile.ZipFile(filepath, 'r') as zip_ref:
            wb_xml = zip_ref.read('xl/workbook.xml')
            root = ET.fromstring(wb_xml)
            
            ns = ''
            for elem in root.iter():
                if '}' in elem.tag:
                    ns = elem.tag.split('}')[0] + '}'
                    break
            
            sheets = []
            for sheet in root.iter(f'{ns}sheet'):
                name = sheet.get('name')
                if name:
                    sheets.append(name)
            return sheets
    
    @staticmethod
    def read_sheet_data(filepath: str, sheet_name: str) -> List[List[str]]:
        """读取指定 sheet 的数据"""
        with zipfile.ZipFile(filepath, 'r') as zip_ref:
            wb_xml = zip_ref.read('xl/workbook.xml')
            root = ET.fromstring(wb_xml)
            
            ns = ''
            for elem in root.iter():
                if '}' in elem.tag:
                    ns = elem.tag.split('}')[0] + '}'
                    break
            
            sheet_map = {}
            for sheet in root.iter(f'{ns}sheet'):
                name = sheet.get('name')
                rid = sheet.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
                if name and rid:
                    sheet_map[name] = f'xl/worksheets/{rid.replace("rId", "sheet")}.xml'
            
            if sheet_name not in sheet_map:
                return []
            
            sheet_file = sheet_map[sheet_name]
            sheet_xml = zip_ref.read(sheet_file)
            root = ET.fromstring(sheet_xml)
            
            ns = ''
            for elem in root.iter():
                if '}' in elem.tag:
                    ns = elem.tag.split('}')[0] + '}'
                    break
            
            strings = {}
            try:
                st_xml = zip_ref.read('xl/sharedStrings.xml')
                st_root = ET.fromstring(st_xml)
                for i, si in enumerate(st_root.iter(f'{ns}si')):
                    text = ''
                    for t in si.iter(f'{ns}t'):
                        if t.text:
                            text += t.text
                    strings[i] = text
            except:
                pass
            
            rows = []
            for row in root.iter(f'{ns}row'):
                row_data = []
                cells = sorted(row.findall(f'{ns}c'), 
                              key=lambda c: int(c.get('r')[1:]) if c.get('r') and c.get('r')[1:].isdigit() else 0)
                for cell in cells:
                    cell_type = cell.get('t')
                    value_elem = cell.find(f'{ns}v')
                    value = value_elem.text if value_elem is not None else ''
                    
                    if cell_type == 's':
                        value = strings.get(int(value), value) if value else ''
                    
                    row_data.append(value if value else '')
                if row_data:
                    rows.append(row_data)
            
            return rows
    
    @staticmethod
    def read_to_dict(filepath: str, sheet_name: str) -> Dict[str, str]:
        """将 sheet 读取为键值对字典（第一列是 key，第二列是 value）"""
        data = ExcelReader.read_sheet_data(filepath, sheet_name)
        if not data:
            return {}
        return {row[0]: row[1] if len(row) > 1 else '' for row in data}


class PublicInfoConfig:
    """公共信息配置——从 public_info.xlsx 读取全局参数，动态注入 JSON"""
    
    def __init__(self):
        self._data: Dict[str, str] = {}
    
    def load_from_excel(self, filepath: str):
        """从 public_info.xlsx 读取 key-value 对（第一列 key，第二列 value）"""
        if not os.path.exists(filepath):
            print(f"  Warning: 公共信息文件不存在：{filepath}")
            return
        
        sheet_names = ExcelReader.get_sheet_names(filepath)
        for sheet_name in sheet_names:
            data = ExcelReader.read_sheet_data(filepath, sheet_name)
            for row in data:
                if len(row) >= 2 and row[0]:
                    self._data[row[0]] = row[1]
        
        print(f"  加载公共信息：{len(self._data)} 项 — {list(self._data.keys())}")
    
    def get(self, key: str, default: Any = None) -> str:
        """获取指定 key 的值"""
        return self._data.get(key, default)
    
    def to_dict(self) -> Dict[str, str]:
        """返回所有 key-value 的字典"""
        return dict(self._data)


class DataSourceConfig:
    """数据源配置管理"""
    
    def __init__(self):
        self.sources: Dict[str, Dict[str, Any]] = {}
    
    def load_from_excel(self, filepath: str):
        """从 dataSource_info.xlsx 加载数据源配置"""
        sheet_names = ExcelReader.get_sheet_names(filepath)
        
        for sheet_name in sheet_names:
            config = ExcelReader.read_to_dict(filepath, sheet_name)
            if config:
                source_type = config.get('数据源类型', '').lower()
                self.sources[sheet_name] = {
                    'sheet_name': sheet_name,
                    'name': config.get('dataSourceName', sheet_name),
                    'type': source_type,
                    'dataSourceType': int(config.get('dataSourceType', 0)),
                    'sourceIds': int(config.get('sourceIds', 0)),
                    'dtCenterSourceId': int(config.get('dtCenterSourceId', 0)),
                    'jdbc': config.get('jdbc', ''),
                    'username': config.get('username', ''),
                    'password': config.get('password', ''),
                    'path': config.get('path', ''),
                    'partition': config.get('partition', ''),
                    'hadoopConfig': config.get('hadoopConfig', ''),
                    'raw': config
                }
    
    def get_source_by_type(self, source_type: str) -> Optional[Dict[str, Any]]:
        """根据数据源类型获取配置（归一化匹配，兼容 label/key）"""
        normalized = _normalize_ds_type(source_type)
        for name, config in self.sources.items():
            if _normalize_ds_type(config['type']) == normalized:
                return config
        return None
    
    def get_source_by_name(self, name: str) -> Optional[Dict[str, Any]]:
        """根据数据源名称获取配置（大小写不敏感）"""
        name_lower = name.lower() if name else ''
        for sheet_name, config in self.sources.items():
            if (config['name'].lower() if config['name'] else '') == name_lower or sheet_name.lower() == name_lower:
                return config
        return None


class TaskInfo:
    """任务信息管理"""
    
    def __init__(self):
        self.tasks: Dict[str, Dict[str, Any]] = {}
        self.sql_tasks: Dict[str, str] = {}  # Store SQL content for non-data-sync tasks
        self.target_projects: Dict[str, str] = {}  # 任务名 → 目标项目（含所有类型任务，供跨类型依赖查 projectAlias）
    
    def load_from_excel(self, filepath: str):
        """从 task_info.xlsx 加载任务信息"""
        sheet_names = ExcelReader.get_sheet_names(filepath)
        
        for sheet_name in sheet_names:
            data = ExcelReader.read_sheet_data(filepath, sheet_name)
            if not data:
                continue
            
            # Check if this is a SQL task sheet (has sqlText column or doesn't have standard columns)
            headers = data[0] if data else []
            
            # If first row looks like SQL content (starts with -- or SELECT), treat as SQL task
            first_cell = data[0][0] if data and data[0] else ''
            if first_cell.startswith('--') or first_cell.upper().startswith('SELECT') or first_cell.upper().startswith('WITH') or first_cell.upper().startswith('INSERT') or first_cell.upper().startswith('UPDATE') or first_cell.upper().startswith('DELETE') or first_cell.upper().startswith('CREATE'):
                # This is a SQL task sheet, store the SQL content
                sql_content = '\n'.join([row[0] if row else '' for row in data])
                self.sql_tasks[sheet_name] = sql_content
                print(f"  [SQL Task] {sheet_name}: {len(sql_content)} chars")
                continue
            
            # Standard data sync task sheet
            # 检测新旧格式：新格式有 "源名称" 和 "目标名称" 列（11列），旧格式为9列
            is_new_format = ('源名称' in headers) if headers else False
            rows = data[1:] if len(data) > 1 else []
            
            fields = []
            partition_field = None
            source_table = None
            source_name = None
            source_type = None
            target_table = None
            target_name = None
            target_type = None
            
            for row in rows:
                if row[0] == '分区字段':
                    if is_new_format:
                        # 新格式分区行: ['分区字段', 'zy_test_HADOOP', 'hdfs', 'students', 'pt', 'string']
                        # col 1: 目标数据源名称, col 2: 类型, col 3: 表名, col 4: 分区字段名, col 5: 分区字段类型
                        partition_field = {
                            'name': row[4] if len(row) > 4 else 'pt',
                            'type': row[5] if len(row) > 5 else 'string',
                            'source_table': row[3] if len(row) > 3 else '',
                            'target_table': row[3] if len(row) > 3 else ''
                        }
                        if not target_name and len(row) > 1 and row[1] != '':
                            target_name = row[1]
                        if not target_type and len(row) > 2:
                            target_type = row[2]
                    else:
                        # 旧格式分区行: ['分区字段', 'students_zwq', 'hdfs', 'pt', 'string']
                        # col 1: 表名, col 2: 类型, col 3: 分区字段名, col 4: 分区字段类型
                        partition_field = {
                            'name': row[3] if len(row) > 3 else 'pt',
                            'type': row[4] if len(row) > 4 else 'string',
                            'source_table': row[1] if len(row) > 1 else '',
                            'target_table': row[1] if len(row) > 1 else ''
                        }
                        if not target_type and len(row) > 2:
                            target_type = row[2]
                    continue
                
                if is_new_format:
                    # 新格式: 源名称(0), 源表类型(1), 源表表名(2), 源表字段(3), 源表字段类型(4), 是否映射(5),
                    #         目标名称(6), 目标表类型(7), 目标表表名(8), 目标表字段(9), 目标表字段类型(10)
                    field = {
                        'source_name': row[0] if len(row) > 0 else '',
                        'source_type': row[1] if len(row) > 1 else '',
                        'source_table': row[2] if len(row) > 2 else '',
                        'source_field': row[3] if len(row) > 3 else None,
                        'source_field_type': row[4] if len(row) > 4 else '',
                        'is_mapped': row[5] if len(row) > 5 else '是',
                        'target_name': row[6] if len(row) > 6 else '',
                        'target_type': row[7] if len(row) > 7 else '',
                        'target_table': row[8] if len(row) > 8 else '',
                        'target_field': row[9] if len(row) > 9 else None,
                        'target_field_type': row[10] if len(row) > 10 else ''
                    }
                else:
                    # 旧格式: 源表表名(0), 源表类型(1), 源表字段(2), 源表字段类型(3), 是否映射(4),
                    #         目标表表名(5), 目标表类型(6), 目标表字段(7), 目标表字段类型(8)
                    field = {
                        'source_name': '',
                        'source_type': row[1] if len(row) > 1 else '',
                        'source_table': row[0] if len(row) > 0 else '',
                        'source_field': row[2] if len(row) > 2 else None,
                        'source_field_type': row[3] if len(row) > 3 else '',
                        'is_mapped': row[4] if len(row) > 4 else '是',
                        'target_name': '',
                        'target_type': row[6] if len(row) > 6 else '',
                        'target_table': row[5] if len(row) > 5 else '',
                        'target_field': row[7] if len(row) > 7 else None,
                        'target_field_type': row[8] if len(row) > 8 else ''
                    }
                fields.append(field)
                
                if not source_table and field['source_table']:
                    source_table = field['source_table']
                    source_type = field['source_type']
                    source_name = field.get('source_name', '')
                if not target_table and field['target_table']:
                    target_table = field['target_table']
                    target_type = field['target_type']
                    target_name = field.get('target_name', '')
            
            self.tasks[sheet_name] = {
                'fields': fields,
                'partition': partition_field,
                'source_table': source_table,
                'source_type': source_type,
                'source_name': source_name or '',
                'target_table': target_table,
                'target_type': target_type,
                'target_name': target_name or ''
            }
    
    def get_sql_content(self, task_name: str) -> str:
        """获取 SQL 任务的 SQL 内容"""
        return self.sql_tasks.get(task_name, '')


class TaskScheduleConfig:
    """任务调度配置管理"""
    
    def __init__(self):
        self.schedules: Dict[str, Dict[str, str]] = {}
        self.schedule_templates: Dict[str, Dict[str, Any]] = {}
    
    def load_schedule_templates(self, filepath: str):
        """加载调度类型模板"""
        if os.path.exists(filepath):
            with open(filepath, 'r', encoding='utf-8') as f:
                self.schedule_templates = json.load(f)
            print(f"  加载调度模板：{len(self.schedule_templates)} 种类型")
        else:
            print(f"  Warning: 调度模板文件不存在：{filepath}")
    
    def load_from_excel(self, filepath: str):
        """从 taskSchedule_info.xlsx 加载调度配置"""
        sheet_names = ExcelReader.get_sheet_names(filepath)
        
        for sheet_name in sheet_names:
            data = ExcelReader.read_sheet_data(filepath, sheet_name)
            if not data or len(data) < 2:
                continue
            
            for row in data[1:]:
                if len(row) >= 1:
                    task_name = row[0]
                    task_type = row[1] if len(row) > 1 else '数据同步'
                    dependency = row[2] if len(row) > 2 else '无'
                    schedule_time = row[3] if len(row) > 3 else '00:00'
                    schedule_type = row[4] if len(row) > 4 else '天'
                    
                    self.schedules[task_name] = {
                        'task_type': task_type,
                        'dependency': dependency,
                        'schedule_time': schedule_time,
                        'schedule_type': schedule_type
                    }
    
    def build_schedule_conf(self, task_name: str) -> Dict[str, Any]:
        """
        根据调度类型构建 scheduleConf
        
        Args:
            task_name: 任务名称
        
        Returns:
            scheduleConf 字典
        """
        schedule_info = self.schedules.get(task_name, {})
        schedule_type = schedule_info.get('schedule_type', '天')
        schedule_time = schedule_info.get('schedule_time', '00:00')
        
        # 获取对应调度类型的模板
        template = self.schedule_templates.get(schedule_type, self.schedule_templates.get('天', {}))
        
        # 根据调度类型填充具体值
        if schedule_type == '天':
            # 天调度：调度时间拆分为 hour 和 min
            hour, minute = self._parse_time(schedule_time)
            schedule_conf = template.copy()
            schedule_conf['hour'] = hour
            schedule_conf['min'] = minute
            schedule_conf['periodType'] = '2'
        
        elif schedule_type == '周':
            # 周调度：调度时间对应 weekDay，默认 00:00
            hour, minute = self._parse_time(schedule_time)
            schedule_conf = template.copy()
            schedule_conf['weekDay'] = schedule_time if schedule_time.isdigit() else '1'
            schedule_conf['hour'] = str(hour)
            schedule_conf['min'] = str(minute)
            schedule_conf['periodType'] = '3'
        
        elif schedule_type == '月':
            # 月调度：调度时间对应 day，默认 00:00
            hour, minute = self._parse_time(schedule_time)
            schedule_conf = template.copy()
            schedule_conf['day'] = schedule_time if schedule_time.isdigit() else '5'
            schedule_conf['hour'] = str(hour)
            schedule_conf['min'] = str(minute)
            schedule_conf['periodType'] = '4'
        
        elif schedule_type == '小时':
            # 小时调度：调度时间对应 gapHour
            schedule_conf = template.copy()
            gap_hour = schedule_time if schedule_time.isdigit() else '1'
            # 如果调度时间包含范围（如 "0-23"），则解析
            if '-' in schedule_time:
                parts = schedule_time.split('-')
                schedule_conf['beginHour'] = parts[0]
                schedule_conf['endHour'] = parts[1] if len(parts) > 1 else '23'
            schedule_conf['gapHour'] = gap_hour
            schedule_conf['periodType'] = '1'
        
        elif schedule_type == '分钟':
            # 分钟调度：调度时间对应 gapMin
            schedule_conf = template.copy()
            gap_min = schedule_time if schedule_time.isdigit() else '15'
            # 如果调度时间包含范围
            if '-' in schedule_time:
                parts = schedule_time.split('-')
                schedule_conf['beginHour'] = parts[0]
                schedule_conf['endHour'] = parts[1] if len(parts) > 1 else '23'
            schedule_conf['gapMin'] = gap_min
            schedule_conf['periodType'] = '0'
        
        elif schedule_type == 'corn 表达式' or schedule_type == 'cron':
            # cron 表达式调度
            schedule_conf = template.copy()
            schedule_conf['cron'] = schedule_time
            schedule_conf['periodType'] = '5'
        
        else:
            # 默认使用天调度模板
            hour, minute = self._parse_time(schedule_time)
            schedule_conf = self.schedule_templates.get('天', {}).copy()
            schedule_conf['hour'] = hour
            schedule_conf['min'] = minute
            schedule_conf['periodType'] = '2'
        
        return schedule_conf
    
    def _parse_time(self, time_str: str) -> Tuple[int, int]:
        """
        解析时间字符串为 hour 和 minute
        
        Args:
            time_str: 时间字符串，如 "00:00", "01:30"
        
        Returns:
            (hour, minute) 元组
        """
        if ':' in time_str:
            parts = time_str.split(':')
            try:
                hour = int(parts[0])
                minute = int(parts[1]) if len(parts) > 1 else 0
            except:
                hour, minute = 0, 0
        else:
            try:
                hour = int(time_str)
                minute = 0
            except:
                hour, minute = 0, 0
        
        return hour, minute


class AssembleSyncJson:
    """AssembleSyncJson 主类"""
    
    def __init__(self):
        self.data_source_config = DataSourceConfig()
        self.task_info = TaskInfo()
        self.task_schedule = TaskScheduleConfig()
        self.public_info = PublicInfoConfig()
        # 合并：默认配置为基础，public_info.xlsx 中的同名参数优先覆盖
        self.config = DEFAULT_CONFIG.copy()
        self._task_type_mapping: Dict[str, str] = {}  # description -> task type ID
        # 数据源读写模板注册表：{归一化类型: reader/writer 模板 dict}
        self._reader_templates: Dict[str, dict] = {}
        self._writer_templates: Dict[str, dict] = {}
    
    def load_task_type_mapping(self):
        """
        从 references/task_type.xlsx 读取任务类型映射
        返回: {描述: 任务类型ID} 字典
        """
        if not os.path.exists(TASK_TYPE_FILE):
            print(f"  Warning: 找不到任务类型文件 {TASK_TYPE_FILE}")
            return
        
        sheet_names = ExcelReader.get_sheet_names(TASK_TYPE_FILE)
        if not sheet_names:
            return
        
        data = ExcelReader.read_sheet_data(TASK_TYPE_FILE, sheet_names[0])
        if not data or len(data) < 2:
            return
        
        # 列：任务类型 ID | 描述
        for row in data[1:]:
            if len(row) >= 2:
                type_id = row[0].strip()
                description = row[1].strip()
                if type_id and description:
                    self._task_type_mapping[description] = type_id
        
        # 添加中文别名
        aliases = {'虚节点': 'VIRTUAL'}
        for cn, en in aliases.items():
            if en in self._task_type_mapping and cn not in self._task_type_mapping:
                self._task_type_mapping[cn] = self._task_type_mapping[en]
        
        print(f"  加载任务类型映射：{len(self._task_type_mapping)} 条")
    
    def get_task_type_id(self, task_type_desc: str) -> str:
        """
        根据任务类型描述获取任务类型 ID
        
        使用内置完整映射表（权威来源，覆盖用户确认的平台定义）。
        Excel task_type.xlsx 映射仅用于兼容已有配置。
        
        Args:
            task_type_desc: 任务类型描述（如 '数据同步', '虚节点', 'SparkSql', 'HiveSql'）
        
        Returns:
            任务类型 ID（如 '2', '-1', '0'）
        """
        # 内置完整映射表（权威来源）
        type_map = {
            '虚节点': '-1',
            'SparkSql': '0',
            'Spark': '1',
            '数据同步': '2',
            'PySpark': '3',
            'R': '4',
            '深度学习': '5',
            'Python': '6',
            'Shell': '7',
            '机器学习': '8',
            'HadoopMR': '9',
            '工作流': '10',
            'CarbonSQL': '12',
            'Notebook': '13',
            '算法实验': '14',
            'GaussDBSql': '15',
            'GaussDB SQL': '15',
            'HiveSql': '17',
            'Hive SQL': '17',
            'ImpalaSql': '18',
            'Impala SQL': '18',
            'TiDBSql': '19',
            'TiDB SQL': '19',
            'OracleSql': '20',
            'Oracle SQL': '20',
            'GreenplumSql': '21',
            'Greenplum SQL': '21',
            'TensorFlow1.x': '22',
            'TensorFlow 1.x': '22',
            'Keras': '23',
            'Presto': '24',
            'PyTorch': '25',
            'kingbase': '26',
            '空任务': '27',
            'InceptorSql': '28',
            'Inceptor SQL': '28',
            'ShelloAgent': '29',
            'Shell on Agent': '29',
            'AnalyticDBPostgreSQL': '30',
            'AnalyticDB PostgreSQL': '30',
            'FlinkSql': '31',
            'Flink SQL': '31',
            'MySQL': '32',
            'SQLServer': '33',
            'SQL Server': '33',
            'DB2': '34',
            'OceanBaseMySQL': '35',
            'OceanBase for MySQL': '35',
            'OceanBaseOracle': '48',
            'OceanBase for Oracle': '48',
            'TrinoSql': '36',
            'Trino SQL': '36',
            'DATA_COLLECTION': '37',
            'TensorFlow2.x': '38',
            'TensorFlow 2.x': '38',
            'Flink': '39',
            '事件任务': '41',
            '条件分支': '42',
            'FileCopy': '99',
            'HANASql': '43',
            'HANA SQL': '43',
            'StarRocks': '44',
            'HashData': '45',
            'OushuDB': '46',
            'DorisSql': '47',
            'Doris SQL': '47',
            'PythononAgent': '100',
            'Python on Agent': '100',
            'DMDBforMySQL': '49',
            'DMDB for MySQL': '49',
            'Seabox': '50',
            'DMDBforOracle': '51',
            'DMDB for Oracle': '51',
        }
        
        result = type_map.get(task_type_desc)
        if result is not None:
            return result
        
        # Excel 映射作为补充（兼容中文别名）
        if self._task_type_mapping:
            return self._task_type_mapping.get(task_type_desc)
        
        # 最终兜底
        if task_type_desc in ['虚节点']:
            return '-1'
        elif task_type_desc in ['数据同步']:
            return '2'
        return '0'
    
    def load_all(self):
        """加载所有输入文件（优先统一文件，回退独立文件）"""
        if os.path.exists(PUBLIC_SERVICE_FILE):
            self._load_from_public_service()
        else:
            self._load_from_separate_files()
        
        print(f"加载调度模板：{SCHEDULE_TEMPLATE_FILE}")
        self.task_schedule.load_schedule_templates(SCHEDULE_TEMPLATE_FILE)
        
        print(f"加载任务类型映射：{TASK_TYPE_FILE}")
        self.load_task_type_mapping()
        
        print(f"加载数据源读写模板：{MODEL_DIR}")
        self.load_model_templates()

    def load_model_templates(self):
        """
        加载 references/model/ 下的数据源读写模板

        每个文件命名规则：{源}2{目标}.json（如 mysql2mysql.json、hive2hive.json）
        从中提取 reader（对应源类型）和 writer（对应目标类型），建立：
          - self._reader_templates[源类型] = reader 模板
          - self._writer_templates[目标类型] = writer 模板
        """
        if not os.path.isdir(MODEL_DIR):
            print(f"  Warning: 找不到数据源模板目录 {MODEL_DIR}")
            return

        for fname in sorted(os.listdir(MODEL_DIR)):
            if not fname.endswith('.json'):
                continue
            # 从文件名解析源/目标类型
            stem = fname[:-5]  # 去掉 .json
            if '2' not in stem:
                print(f"  Warning: 跳过无法解析源/目标类型的模板 {fname}")
                continue
            src_type, tgt_type = stem.split('2', 1)
            src_key = _normalize_ds_type(src_type)
            tgt_key = _normalize_ds_type(tgt_type)

            path = os.path.join(MODEL_DIR, fname)
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                content = data.get('job', {}).get('content', [])
                if not content:
                    print(f"  Warning: 模板 {fname} 无 job.content，跳过")
                    continue
                entry = content[0]
                reader = entry.get('reader')
                writer = entry.get('writer')
                if reader is not None:
                    self._reader_templates[src_key] = reader
                if writer is not None:
                    self._writer_templates[tgt_key] = writer
            except (json.JSONDecodeError, OSError) as e:
                print(f"  Warning: 模板 {fname} 解析失败: {e}")

        print(f"  已加载 reader 模板: {list(self._reader_templates.keys())}")
        print(f"  已加载 writer 模板: {list(self._writer_templates.keys())}")
    
    def _load_from_public_service(self):
        """从 publicService_info.xlsx 统一读取所有配置"""
        print(f"📋 统一读取：{PUBLIC_SERVICE_FILE}")
        reader = PublicServiceReader(PUBLIC_SERVICE_FILE)
        
        # 1. 公共参数
        pub_info = reader.read_public_info()
        self.public_info._data = pub_info
        self.config.update(pub_info)
        
        # 2. 数据源配置
        sources = reader.read_data_sources()
        self.data_source_config.sources = sources
        print(f"  找到 {len(sources)} 个数据源")
        
        # 3. 调度配置
        schedules = reader.read_task_schedules()
        self.task_schedule.schedules = schedules
        print(f"  找到 {len(schedules)} 条调度配置")
        
        # 4. 任务脚本
        scripts = reader.read_task_scripts()
        self._populate_tasks_from_scripts(scripts)
        print(f"  找到 {len(self.task_info.tasks)} 个数据同步任务")
    
    def _populate_tasks_from_scripts(self, scripts: Dict[str, Any]):
        """将 PublicServiceReader 读取的任务脚本转换为 TaskInfo 格式"""
        for task_name, data in scripts.items():
            # 目标项目：所有类型任务都存，供跨类型依赖查询 projectAlias
            self.task_info.target_projects[task_name] = data.get('target_project', '')
            if is_script_format(data.get('format', '')):
                # SQL 任务存入 sql_tasks（含 Shell/Python/SparkSql/HiveSql 等脚本类格式）
                self.task_info.sql_tasks[task_name] = data.get('sqlText', '')
                print(f"  [SQL Task] {task_name}: sqlText={len(data.get('sqlText', ''))} chars")
            elif data.get('format') == 'data_sync':
                # 数据同步任务
                fields_raw = data.get('mappings', data.get('fields', []))
                partition_raw = data.get('partition', {})
                is_new = data.get('is_new_format', False)
                
                source_name = None
                source_type = None
                source_table = None
                target_name = None
                target_type = None
                target_table = None
                
                fields = []
                for f in fields_raw:
                    field = {}
                    if is_new:
                        field['source_name'] = f.get('源名称', '')
                        field['source_type'] = f.get('源表类型', '')
                        field['source_table'] = f.get('源表表名', '')
                        field['source_field'] = f.get('源表字段', '')
                        field['source_field_type'] = f.get('源表字段类型', '')
                        field['is_mapped'] = f.get('是否映射', '否').strip() == '是'
                        field['target_name'] = f.get('目标名称', '')
                        field['target_type'] = f.get('目标表类型', '')
                        field['target_table'] = f.get('目标表表名', '')
                        field['target_field'] = f.get('目标表字段', '')
                        field['target_field_type'] = f.get('目标表字段类型', '')
                        
                        if not source_name and field['source_name']:
                            source_name = field['source_name']
                        if not source_type and field['source_type']:
                            source_type = field['source_type']
                        if not source_table and field['source_table']:
                            source_table = field['source_table']
                        if not target_name and field['target_name']:
                            target_name = field['target_name']
                        if not target_type and field['target_type']:
                            target_type = field['target_type']
                        if not target_table and field['target_table']:
                            target_table = field['target_table']
                    else:
                        # 旧格式字段映射
                        field['source_name'] = None
                        field['source_type'] = f.get('源表类型', '')
                        field['source_table'] = f.get('源表表名', '')
                        field['source_field'] = f.get('源表字段', '')
                        field['source_field_type'] = f.get('源表字段类型', '')
                        field['is_mapped'] = f.get('是否映射', '否').strip() == '是'
                        field['target_name'] = None
                        field['target_type'] = f.get('目标表类型', '')
                        field['target_table'] = f.get('目标表表名', '')
                        field['target_field'] = f.get('目标表字段', '')
                        field['target_field_type'] = f.get('目标表字段类型', '')
                        
                        if not source_type and field['source_type']:
                            source_type = field['source_type']
                        if not source_table and field['source_table']:
                            source_table = field['source_table']
                        if not target_type and field['target_type']:
                            target_type = field['target_type']
                        if not target_table and field['target_table']:
                            target_table = field['target_table']
                    
                    fields.append(field)
                
                # 分区字段
                partition_field = None
                if partition_raw:
                    if is_new:
                        partition_field = {
                            'name': partition_raw.get('分区字段名', 'pt'),
                            'type': partition_raw.get('分区字段类型', 'string'),
                            'source_table': partition_raw.get('目标表表名', ''),
                            'target_table': partition_raw.get('目标表表名', ''),
                        }
                    else:
                        partition_field = {
                            'name': partition_raw.get('分区字段名', 'pt'),
                            'type': partition_raw.get('分区字段类型', 'string'),
                            'source_table': partition_raw.get('目标表表名', ''),
                            'target_table': partition_raw.get('目标表表名', ''),
                        }
                
                self.task_info.tasks[task_name] = {
                    'source_name': source_name,
                    'source_type': source_type,
                    'source_table': source_table,
                    'target_name': target_name,
                    'target_type': target_type,
                    'target_table': target_table,
                    'fields': fields,
                    'partition_field': partition_field,
                    'target_project': data.get('target_project', ''),
                }
    
    def _load_from_separate_files(self):
        """从独立 Excel 文件读取（兼容旧格式）"""
        print(f"加载公共信息：{PUBLIC_INFO_FILE}")
        self.public_info.load_from_excel(PUBLIC_INFO_FILE)
        self.config.update(self.public_info.to_dict())
        
        print(f"加载数据源配置：{DATA_SOURCE_FILE}")
        self.data_source_config.load_from_excel(DATA_SOURCE_FILE)
        print(f"  找到 {len(self.data_source_config.sources)} 个数据源")
        
        print(f"加载任务信息：{TASK_INFO_FILE}")
        self.task_info.load_from_excel(TASK_INFO_FILE)
        print(f"  找到 {len(self.task_info.tasks)} 个任务")
        
        print(f"加载调度配置：{TASK_SCHEDULE_FILE}")
        self.task_schedule.load_from_excel(TASK_SCHEDULE_FILE)
        print(f"  找到 {len(self.task_schedule.schedules)} 条调度配置")
    
    def map_mysql_type_to_pg(self, mysql_type: str) -> str:
        """MySQL 类型映射到 PostgreSQL 类型"""
        mysql_type = mysql_type.upper().strip()
        base_type = mysql_type.split('(')[0]

        type_mapping = {
            'INT': 'int4', 'INTEGER': 'int4', 'BIGINT': 'int8',
            'SMALLINT': 'int2', 'TINYINT': 'int2',
            'VARCHAR': 'varchar', 'CHAR': 'bpchar',
            'TEXT': 'text', 'LONGTEXT': 'text', 'MEDIUMTEXT': 'text',
            'DATETIME': 'timestamp', 'TIMESTAMP': 'timestamp',
            'DATE': 'date', 'TIME': 'time',
            'DECIMAL': 'numeric', 'NUMERIC': 'numeric',
            'FLOAT': 'float8', 'DOUBLE': 'float8',
            'BOOLEAN': 'bool', 'BOOL': 'bool',
            'BLOB': 'bytea', 'JSON': 'jsonb',
        }
        return type_mapping.get(base_type, 'varchar')

    def _is_postgresql_target(self, task_data: Dict[str, Any]) -> bool:
        """判断目标数据源是否为 PostgreSQL"""
        target_name = task_data.get('target_name', '')
        target_type = task_data.get('target_type', '').lower()
        if target_name:
            cfg = self.data_source_config.get_source_by_name(target_name)
        else:
            cfg = self.data_source_config.get_source_by_type(target_type)
        if cfg:
            ds_type = int(cfg.get('dataSourceType', 0))
            if ds_type == 4:
                return True
            jdbc = cfg.get('jdbc', '').lower()
            return jdbc.startswith('jdbc:postgresql')
        return target_type in ['postgresql', 'postgres', 'pg']

    def map_mysql_type_to_hive(self, mysql_type: str) -> str:
        """MySQL 类型映射到 Hive 类型"""
        mysql_type = mysql_type.upper().strip()
        
        type_mapping = {
            'INT': 'int',
            'INTEGER': 'int',
            'BIGINT': 'bigint',
            'SMALLINT': 'int',
            'TINYINT': 'int',
            'VARCHAR': 'string',
            'CHAR': 'string',
            'TEXT': 'string',
            'LONGTEXT': 'string',
            'MEDIUMTEXT': 'string',
            'DATETIME': 'string',
            'TIMESTAMP': 'string',
            'DATE': 'string',
            'TIME': 'string',
            'DECIMAL': 'decimal',
            'NUMERIC': 'decimal',
            'FLOAT': 'float',
            'DOUBLE': 'double',
            'BOOLEAN': 'boolean',
            'BOOL': 'boolean',
        }
        
        base_type = mysql_type.split('(')[0]
        return type_mapping.get(base_type, 'string')
    
    def _extract_schema(self, jdbc_url: str) -> str:
        """从 JDBC URL 中提取 schema/database 名称"""
        try:
            if '?' in jdbc_url:
                jdbc_url = jdbc_url.split('?')[0]
            parts = jdbc_url.rstrip('/').split('/')
            return parts[-1] if parts else 'default'
        except:
            return 'default'
    
    @staticmethod
    def _get_schema_from_fields(fields: List[Dict], key: str) -> str:
        """从 fields 列表中提取 源库/目标库"""
        for f in fields:
            v = f.get(key, '')
            if v:
                return v
        return ''

    @staticmethod
    def _get_task_params(task_type: str) -> str:
        """返回任务类型的默认 taskParams"""
        return '''## 任务运行方式：
## per_job:单独为任务创建 flink yarn session，适用于低频率，大数据量同步
## session：多个任务共用一个 flink yarn session，适用于高频率、小数据量同步，默认 session
## flinkTaskRunMode=per_job
## per_job 模式下 jobManager 配置的内存大小，默认 1024（单位 M)
## jobmanager.memory.mb=1024
## per_job 模式下 taskManager 配置的内存大小，默认 1024（单位 M）
## taskmanager.memory.mb=1024
## per_job 模式下每个 taskManager 对应 slot 的数量
## slots=1

## checkpoint 保存时间间隔
## flink.checkpoint.interval=300000
## 任务优先级，范围:1-1000
## 
pipeline.operator-chaining = false'''
        for f in fields:
            v = f.get(key, '')
            if v:
                return v
        return ''
    
    def _build_source_map(self, task_name: str, task_data: Dict[str, Any], 
                          source_config: Dict[str, Any]) -> Dict[str, Any]:
        """构建 sourceMap 配置"""
        fields = task_data.get('mappings', task_data.get('fields', []))
        source_table = task_data.get('source_table', 'unknown')
        source_type_str = task_data.get('source_type', 'mysql')
        
        source_type_str = source_config.get('type', task_data.get('source_type', 'mysql'))
        
        source_id = int(source_config['sourceIds'])
        type_type = int(source_config['dataSourceType'])
        
        source_columns = []
        for field in fields:
            source_field = field.get('source_field', '')
            source_field_type = field.get('source_field_type', '')
            
            if not source_field or source_field.lower() == 'null':
                continue
            
            source_col = {
                'part': False,
                'comment': '',
                'isPart': False,
                'type': source_field_type.upper() if source_field_type else 'VARCHAR',
                'key': source_field
            }
            
            if 'VARCHAR' in source_field_type.upper():
                try:
                    precision = int(source_field_type.split('(')[1].split(')')[0])
                    source_col['precision'] = precision
                except:
                    source_col['precision'] = 100
            
            source_columns.append(source_col)
        
        source_type_config = {
            'type': type_type,
            'table': [source_table]
        }
        
        partition_field = task_data.get('partition_field') or task_data.get('partition')
        if partition_field and source_type_str.lower() in ['hdfs', 'hive']:
            source_type_config['partition'] = f"{partition_field['name']}={self.config['partition_value']}"
            source_type_config['writeMode'] = self.config['writeMode']
        
        source_map = {
            'sourceId': source_id,
            'schema': self._get_schema_from_fields(fields, '源库') or self._extract_schema(source_config['jdbc']),
            'sourceList': [{
                'sourceId': source_id,
                'schema': self._get_schema_from_fields(fields, '源库') or self._extract_schema(source_config['jdbc']),
                'tables': [source_table],
                'name': source_config['name'],
                'type': type_type,
                'key': 'main'
            }],
            'name': source_config['name'],
            'column': source_columns,
            'type': source_type_config,
            'extralConfig': ''
        }
        
        return source_map
    
    def _build_target_map(self, task_name: str, task_data: Dict[str, Any],
                          target_config: Dict[str, Any]) -> Dict[str, Any]:
        """构建 targetMap 配置"""
        fields = task_data.get('mappings', task_data.get('fields', []))
        target_table = task_data.get('target_table', 'unknown')
        target_type_str = target_config.get('type', task_data.get('target_type', 'hdfs'))
        partition_field = task_data.get('partition_field') or task_data.get('partition')
        
        target_id = int(target_config['sourceIds'])
        target_type = int(target_config['dataSourceType'])
        
        target_columns = []
        for field in fields:
            target_field = field.get('target_field', '')
            target_field_type = field.get('target_field_type', '')
            
            if not target_field or target_field.lower() == 'null':
                continue
            
            target_col = {
                'part': False,
                'comment': '',
                'isPart': False,
                'type': target_field_type.lower() if target_field_type else 'string',
                'key': target_field
            }
            target_columns.append(target_col)
        
        if partition_field:
            partition_col = {
                'part': True,
                'comment': '',
                'isPart': True,
                'type': partition_field['type'],
                'key': partition_field['name']
            }
            target_columns.append(partition_col)
        
        target_type_config = {
            'type': target_type,
            'table': target_table
        }
        
        if partition_field and target_type_str.lower() in ['hdfs', 'hive']:
            target_type_config['partition'] = f"{partition_field['name']}={self.config['partition_value']}"
            target_type_config['writeMode'] = self.config['writeMode']
        
        target_map = {
            'sourceId': target_id,
            'name': target_config['name'],
            'column': target_columns,
            'schema': self._get_schema_from_fields(fields, '目标库') or self._extract_schema(target_config['jdbc']),
            'type': target_type_config,
            'extralConfig': ''
        }
        
        return target_map
    
    def _build_keymap(self, task_data: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
        """构建 keymap 配置"""
        fields = task_data.get('mappings', task_data.get('fields', []))
        
        keymap_source = []
        keymap_target = []
        
        for field in fields:
            # is_mapped 可能是布尔值或字符串，统一处理
            is_mapped = field.get('is_mapped')
            if is_mapped is True or is_mapped is False:
                if not is_mapped:
                    continue
            elif is_mapped != '是':
                continue
            
            source_field = field.get('source_field')
            target_field = field.get('target_field')
            
            if not source_field or not target_field:
                continue
            
            source_field_type = field.get('source_field_type', '')
            target_field_type = field.get('target_field_type', '')
            
            source_col = {
                'comment': '',
                'isPart': False,
                'type': source_field_type.upper() if source_field_type else 'VARCHAR',
                'key': source_field
            }
            
            if 'VARCHAR' in (source_field_type or '').upper():
                try:
                    precision = int(source_field_type.split('(')[1].split(')')[0])
                    source_col['precision'] = precision
                except:
                    source_col['precision'] = 100
            
            keymap_source.append(source_col)
            
            target_col = {
                'comment': '',
                'isPart': False,
                'type': target_field_type.lower() if target_field_type else 'string',
                'key': target_field
            }
            keymap_target.append(target_col)
        
        return {
            'source': keymap_source,
            'target': keymap_target
        }
    
    def _build_parser_config(self, task_name: str, task_data: Dict[str, Any]) -> Dict[str, Any]:
        """构建 parser 配置"""
        source_name = task_data.get('source_name', '')
        target_name = task_data.get('target_name', '')
        source_type_str = task_data.get('source_type', 'mysql').lower()
        target_type_str = task_data.get('target_type', 'hdfs').lower()
        
        # 优先使用源名称/目标名称匹配 dataSource_info 的 sheet 页名称（dataSourceName）
        if source_name:
            source_config = self.data_source_config.get_source_by_name(source_name)
        else:
            source_config = self.data_source_config.get_source_by_type(source_type_str)
        
        if target_name:
            target_config = self.data_source_config.get_source_by_name(target_name)
        else:
            target_config = self.data_source_config.get_source_by_type(target_type_str)
        
        if not source_config:
            raise ValueError(f"任务 {task_name}: 找不到源数据源配置（名称：{source_name}，类型：{source_type_str}）")
        if not target_config:
            raise ValueError(f"任务 {task_name}: 找不到目标数据源配置（名称：{target_name}，类型：{target_type_str}）")
        
        source_map = self._build_source_map(task_name, task_data, source_config)
        target_map = self._build_target_map(task_name, task_data, target_config)
        keymap = self._build_keymap(task_data)
        
        parser_config = {
            'targetMap': target_map,
            'keymap': keymap,
            'sourceMap': source_map,
            'setting': {
                'readerChannel': 1,
                'init': False,
                'writerChannel': 1,
                'record': 100,
                'restoreColumnIndex': 0,
                'speed': '-1',
                'isSaveDirty': 0
            }
        }
        
        return parser_config
    
    def _fill_datasource_fields(self, template_param: dict, ds_config: Dict[str, Any],
                                schema: str, table: str, columns: List[Dict],
                                full_columns: Optional[List[Dict]] = None) -> dict:
        """
        用数据源真实配置填充 reader/writer 模板参数

        - 模板提供「结构骨架 + 数据源特有字段默认值」
        - 用 ds_config（Sheet2 数据源）的真实连接信息覆盖动态字段
        - column 从 keymap 动态生成
        """
        param = copy.deepcopy(template_param)

        # 字段映射列
        if 'column' in param and columns is not None:
            param['column'] = columns

        # 通用连接字段
        if 'username' in param:
            param['username'] = ds_config.get('username', '')
        if 'password' in param:
            param['password'] = ds_config.get('password', '')
        if 'sourceIds' in param:
            param['sourceIds'] = [int(ds_config.get('sourceIds', 0))]
        if 'dtCenterSourceId' in param:
            param['dtCenterSourceId'] = ds_config.get('dtCenterSourceId', 0)
        if 'dtCenterSourceIds' in param:
            param['dtCenterSourceIds'] = [ds_config.get('dtCenterSourceId', 0)]
        if 'schema' in param:
            param['schema'] = schema
        if 'table' in param:
            param['table'] = table
        if 'dataSourceInfo' in param:
            param['dataSourceInfo'] = {
                'dataSourceName': ds_config.get('name', ''),
                'dataSourceType': int(ds_config.get('dataSourceType', 0))
            }

        # connection 数组（jdbcUrl/table/schema/username/password/sourceId/type）
        if 'connection' in param and isinstance(param['connection'], list):
            for conn in param['connection']:
                if not isinstance(conn, dict):
                    continue
                if 'jdbcUrl' in conn:
                    if isinstance(conn['jdbcUrl'], list):
                        conn['jdbcUrl'] = [ds_config.get('jdbc', '')]
                    else:
                        conn['jdbcUrl'] = ds_config.get('jdbc', '')
                if 'table' in conn:
                    conn['table'] = [table]
                if 'schema' in conn:
                    conn['schema'] = schema
                if 'username' in conn:
                    conn['username'] = ds_config.get('username', '')
                if 'password' in conn:
                    conn['password'] = ds_config.get('password', '')
                if 'sourceId' in conn:
                    conn['sourceId'] = int(ds_config.get('sourceIds', 0))
                if 'type' in conn:
                    conn['type'] = int(ds_config.get('dataSourceType', 0))

        # Hive/HDFS 特有字段
        if 'path' in param:
            if ds_config.get('path'):
                param['path'] = ds_config['path']
            else:
                # path 为空时按目标 schema/table 兜底生成（参考 hive2hive.json 模板路径结构）
                default_fs = ds_config.get('defaultFS') or param.get('defaultFS', 'hdfs://ns1')
                param['path'] = f"{default_fs}/dtInsight/hive/warehouse/{schema}.db/{table}"
        if 'defaultFS' in param and ds_config.get('defaultFS'):
            param['defaultFS'] = ds_config['defaultFS']
        if 'hadoopConfig' in param and ds_config.get('hadoopConfig'):
            param['hadoopConfig'] = self._parse_hadoop_config(ds_config['hadoopConfig'])
        if 'fileType' in param and ds_config.get('fileType'):
            param['fileType'] = ds_config['fileType']

        # Hive writer 的 fullColumnName / fullColumnType
        if full_columns is not None:
            if 'fullColumnName' in param:
                param['fullColumnName'] = [c['key'] for c in full_columns]
            if 'fullColumnType' in param:
                param['fullColumnType'] = [c['type'] for c in full_columns]

        # Doris/StarRocks 等特有字段（从 raw 配置的扩展字段取，回退 schema）
        raw = ds_config.get('raw', {}) or {}
        if 'database' in param:
            param['database'] = raw.get('database', schema)
        for special in ('feNodes', 'url'):
            if special in param and raw.get(special):
                param[special] = raw[special]

        return param

    def _build_reader_side(self, source_config: Dict[str, Any], src_key: str,
                           source_schema: str, source_table: str,
                           keymap_source: List[Dict]) -> Dict[str, Any]:
        """根据源数据源类型从模板构建 reader，无模板回退 mysqlreader"""
        reader_columns = []
        for col in keymap_source:
            reader_columns.append({
                'customConverterType': col['type'].upper().split('(')[0],
                'name': col['key'], 'isPart': False,
                'type': col['type'], 'key': col['key']
            })

        template = self._reader_templates.get(src_key)
        if template:
            reader = copy.deepcopy(template)
            reader['parameter'] = self._fill_datasource_fields(
                template.get('parameter', {}), source_config,
                source_schema, source_table, reader_columns)
            return reader

        # 回退：硬编码 mysqlreader
        return {
            'name': 'mysqlreader',
            'parameter': {
                'password': source_config.get('password', ''),
                'customSql': '', 'startLocation': '',
                'dtCenterSourceId': source_config.get('dtCenterSourceId', 0),
                'increColumn': '',
                'column': reader_columns,
                'dtCenterSourceIds': [int(source_config.get('dataSourceType', 0))],
                'connection': [{
                    'schema': source_schema,
                    'sourceId': int(source_config.get('sourceIds', 0)),
                    'password': source_config.get('password', ''),
                    'jdbcUrl': [source_config.get('jdbc', '')],
                    'type': int(source_config.get('dataSourceType', 0)),
                    'table': [source_table],
                    'username': source_config.get('username', '')
                }],
                'sourceIds': [int(source_config.get('sourceIds', 0))],
                'username': source_config.get('username', ''),
                'dataSourceInfo': {
                    'dataSourceName': source_config.get('name', ''),
                    'dataSourceType': int(source_config.get('dataSourceType', 0))
                }
            }
        }

    def _build_writer_side(self, task_data: Dict[str, Any], target_config: Dict[str, Any],
                           tgt_key: str, target_schema: str, target_table: str,
                           keymap_target: List[Dict], partition_value: str) -> Dict[str, Any]:
        """根据目标数据源类型从模板构建 writer，无模板回退旧逻辑"""
        writer_columns = []
        for idx, col in enumerate(keymap_target):
            writer_columns.append({
                'customConverterType': col['type'].lower(),
                'name': col['key'], 'index': idx,
                'isPart': False, 'type': col['type'], 'key': col['key']
            })

        template = self._writer_templates.get(tgt_key)
        if template:
            writer = copy.deepcopy(template)
            writer['parameter'] = self._fill_datasource_fields(
                template.get('parameter', {}), target_config,
                target_schema, target_table, writer_columns, full_columns=keymap_target)
            return writer

        # 回退：旧硬编码逻辑（postgresqlwriter / hdfswriter）
        return self._build_writer_parameter(
            task_data, writer_columns, keymap_target,
            target_config, target_table, partition_value)

    def _build_job_config(self, task_name: str, task_data: Dict[str, Any],
                         parser_config: Dict[str, Any]) -> Dict[str, Any]:
        """构建 job 配置（支持多数据源随机组合：按源类型取 reader 模板、目标类型取 writer 模板）"""
        source_name = task_data.get('source_name', '')
        target_name = task_data.get('target_name', '')
        source_type_str = task_data.get('source_type', 'mysql').lower()
        target_type_str = task_data.get('target_type', 'hdfs').lower()

        # 优先使用源名称/目标名称匹配 dataSource_info 的 sheet 页名称
        if source_name:
            source_config = self.data_source_config.get_source_by_name(source_name)
        else:
            source_config = self.data_source_config.get_source_by_type(source_type_str)

        if target_name:
            target_config = self.data_source_config.get_source_by_name(target_name)
        else:
            target_config = self.data_source_config.get_source_by_type(target_type_str)

        if not source_config:
            raise ValueError(f"任务 {task_name}: 找不到源数据源配置（名称：{source_name}，类型：{source_type_str}）")
        if not target_config:
            raise ValueError(f"任务 {task_name}: 找不到目标数据源配置（名称：{target_name}，类型：{target_type_str}）")

        source_table = task_data.get('source_table', 'unknown')
        target_table = task_data.get('target_table', 'unknown')
        partition_value = self.config['partition_value']

        # 从映射数据获取源库/目标库 schema
        fields = task_data.get('mappings', task_data.get('fields', []))
        source_schema = self._get_schema_from_fields(fields, '源库') or self._extract_schema(source_config['jdbc'])
        target_schema = self._get_schema_from_fields(fields, '目标库') or self._extract_schema(target_config['jdbc'])

        keymap = parser_config.get('keymap', {})
        keymap_source = keymap.get('source', [])
        keymap_target = keymap.get('target', [])

        # 归一化数据源类型，用于匹配模板
        src_key = _normalize_ds_type(source_config.get('type', source_type_str))
        tgt_key = _normalize_ds_type(target_config.get('type', target_type_str))

        reader = self._build_reader_side(source_config, src_key, source_schema, source_table, keymap_source)
        writer = self._build_writer_side(task_data, target_config, tgt_key, target_schema, target_table, keymap_target, partition_value)

        job_config = {
            'job': {
                'content': [{
                    'reader': reader,
                    'writer': writer,
                }],
                'setting': {
                    'restore': {
                        'maxRowNumForCheckpoint': 0,
                        'isRestore': False,
                        'restoreColumnName': '',
                        'restoreColumnIndex': 0
                    },
                    'errorLimit': {
                        'record': 100
                    },
                    'speed': {
                        'readerChannel': 1,
                        'writerChannel': 1,
                        'bytes': 0,
                        'channel': 1
                    }
                }
            }
        }

        return job_config
    
    def _parse_hadoop_config(self, hadoop_config_str) -> Dict[str, str]:
        """解析 Hadoop 配置为字典（兼容 dict 或 JSON 字符串）"""
        if not hadoop_config_str:
            return {
                'dfs.replication': '3',
                'yarn.resourcemanager.ha.enabled': 'true',
                'hive.exec.dynamic.partition': 'true',
                'hive.exec.dynamic.partition.mode': 'nonstrict'
            }

        # 已是 dict 直接返回（read_data_sources 已将 JSON 字符串解析为 dict）
        if isinstance(hadoop_config_str, dict):
            return hadoop_config_str

        try:
            return json.loads(hadoop_config_str)
        except (TypeError, ValueError):
            return {
                'dfs.replication': '3',
                'yarn.resourcemanager.ha.enabled': 'true',
                'hive.exec.dynamic.partition': 'true',
                'hive.exec.dynamic.partition.mode': 'nonstrict'
            }
    
    def _build_task_task_info(self, task_name: str, task_type: str = '数据同步', task_data: Dict[str, Any] = None) -> List[Dict[str, Any]]:
        """
        构建 taskTaskInfo 配置

        projectAlias 取值规则：
          - 依赖某个具体任务：用「依赖任务」自己在 Sheet4 任务脚本清单里的「目标项目」字段（回退当前任务的目标项目）
          - 无上游依赖：返回空列表，不默认挂 root 虚节点（严格按 Sheet3「上游依赖」列解析）
        """
        # 当前任务的目标项目（依赖任务 projectAlias 兜底时使用）
        cur_project = (task_data or {}).get('target_project', '') or self.config['projectAlias']
        task_task_info = []
        
        schedule_info = self.task_schedule.schedules.get(task_name, {})
        dependency = schedule_info.get('dependency', '无') if isinstance(schedule_info, dict) else schedule_info
        
        if not dependency or dependency == '无':
            # 无上游依赖：保持原样，不默认填充 root 虚节点依赖
            return task_task_info
        else:
            # 支持多个依赖，按逗号分隔
            dependencies = [d.strip() for d in dependency.split(',')]
            
            for dep_task_name in dependencies:
                if not dep_task_name or dep_task_name == '无':
                    continue
                
                # 从 taskSchedule_info.xlsx 获取依赖任务的任务类型描述
                dep_schedule = self.task_schedule.schedules.get(dep_task_name, {})
                dep_task_type_desc = dep_schedule.get('task_type', '数据同步')
                
                # 从 task_type.xlsx 查询对应的任务类型 ID
                dep_task_type_id = int(self.get_task_type_id(dep_task_type_desc))
                
                # 依赖任务的 projectAlias = 依赖任务自己的目标项目（Sheet4「目标项目」列）
                dep_project = self._get_task_project(dep_task_name) or cur_project
                
                task_info = {
                    'customOffset': 0,
                    'forwardDirection': 1,
                    'isCurrentProject': True,
                    'projectAlias': dep_project,
                    'taskName': dep_task_name,
                    'taskType': dep_task_type_id,
                    'upDownRelyType': 0
                }
                task_task_info.append(task_info)
        
        return task_task_info
    
    def _get_task_project(self, task_name: str) -> str:
        """从任务脚本清单（Sheet4）查该任务的目标项目（含所有类型任务）"""
        return self.task_info.target_projects.get(task_name, '')
    
    def _build_schedule_conf(self, task_name: str) -> Tuple[str, int]:
        """
        构建 scheduleConf JSON 字符串
        
        Args:
            task_name: 任务名称
        
        Returns:
            (scheduleConf JSON 字符串, periodType int 值)
        """
        schedule_conf = self.task_schedule.build_schedule_conf(task_name)
        period_type = int(schedule_conf.get('periodType', 2))
        return json.dumps(schedule_conf, ensure_ascii=False, separators=(',', ':')), period_type

    def _build_writer_parameter(self, task_data, writer_columns, keymap_target, target_config, target_table, partition_value):
        """根据目标数据源类型构建 writer 配置（HDFS / PostgreSQL）"""
        fields = task_data.get('mappings', task_data.get('fields', []))
        target_schema = self._get_schema_from_fields(fields, '目标库') or self._extract_schema(target_config['jdbc'])
        is_pg = self._is_postgresql_target(task_data)
        if is_pg:
            return {
                'parameter': {
                    'schema': target_schema,
                    'postSql': [],
                    'dtCenterSourceId': target_config['dtCenterSourceId'],
                    'session': [],
                    'column': writer_columns,
                    'dtCenterSourceIds': [int(target_config['dataSourceType'])],
                    'writeMode': 'insert',
                    'dataSourceInfo': {
                        'dataSourceName': target_config['name'],
                        'dataSourceType': int(target_config['dataSourceType'])
                    },
                    'password': target_config.get('password', ''),
                    'connection': [{
                        'schema': target_schema,
                        'jdbcUrl': target_config['jdbc'],
                        'table': [target_table]
                    }],
                    'sourceIds': [int(target_config['sourceIds'])],
                    'username': target_config.get('username', ''),
                    'preSql': []
                },
                'name': 'postgresqlwriter'
            }
        else:
            return {
                'parameter': {
                    'schema': target_schema,
                    'fileName': partition_value,
                    'dtCenterSourceId': target_config['dtCenterSourceId'],
                    'column': writer_columns,
                    'dtCenterSourceIds': [int(target_config['dataSourceType'])],
                    'writeMode': self.config['writeMode'],
                    'encoding': 'utf-8',
                    'fullColumnName': [col['key'] for col in keymap_target],
                    'dataSourceInfo': {
                        'dataSourceName': target_config['name'],
                        'dataSourceType': int(target_config['dataSourceType'])
                    },
                    'path': target_config.get('path', f'/user/hive/warehouse/{target_schema}.db/{target_table}'),
                    'password': target_config.get('password', ''),
                    'partition': partition_value,
                    'hadoopConfig': self._parse_hadoop_config(target_config.get('hadoopConfig', '')),
                    'defaultFS': 'hdfs://ns1',
                    'connection': [{
                        'jdbcUrl': target_config['jdbc'],
                        'table': [target_table]
                    }],
                    'table': target_table,
                    'fileType': 'orc',
                    'sourceIds': [int(target_config['sourceIds'])],
                    'username': target_config.get('username', ''),
                    'fullColumnType': [col['type'] for col in keymap_target]
                },
                'name': 'hdfswriter'
            }

    def build_virtual_node_config(self, task_name: str, schedule_info: Dict[str, str]) -> Dict[str, Any]:
        """构建虚节点任务配置（基于 virtual_node_template.json）"""
        schedule_conf_str, period_type = self._build_schedule_conf(task_name)
        
        # 从模板加载基础结构
        template = load_template(VIRTUAL_NODE_TEMPLATE) if os.path.exists(VIRTUAL_NODE_TEMPLATE) else {'taskInfo': {}}
        
        # 动态覆盖字段
        overrides = {
            'taskInfo': {
                'name': task_name,
                'nodePid': int(self.config['nodePid']),
                'projectId': int(self.config['projectId']),
                'tenantId': int(self.config['tenantId']),
                'scheduleConf': schedule_conf_str,
                'periodType': period_type,
                'taskType': int(self.get_task_type_id('虚节点')),
                'taskId': random.randint(1000000, 9999999),
                'ownerUserName': 'admin@dtstack.com',
                'yarnResourceName': self.config.get('yarnResourceName', 'default'),
                'sqlText': '',
                'taskParams': '',
            }
        }
        return deep_merge(template, overrides)
    

    @staticmethod
    def _process_task_info(task_data: Dict[str, Any]) -> Dict[str, Any]:
        """处理任务信息，提取实际字段值"""
        fields = task_data.get('mappings', task_data.get('fields', []))

        # 字段名映射：中文 → 英文
        for f in fields:
            for zh, en in [('源名称', 'source_name'), ('源表类型', 'source_type'), ('源表表名', 'source_table'),
                           ('目标名称', 'target_name'), ('目标表类型', 'target_type'), ('目标表表名', 'target_table'),
                           ('源表字段', 'source_field'), ('目标表字段', 'target_field'),
                           ('源表字段类型', 'source_field_type'), ('目标表字段类型', 'target_field_type'),
                           ('是否映射', 'is_mapped')]:
                if zh in f and en not in f:
                    f[en] = f[zh]

        # 提取 source/target 名称
        source_name = task_data.get('source_name', ''
            ) or (fields[0].get('source_name', '') if fields else ''
            ) or (fields[0].get('源名称', '') if fields else '')
        source_type = task_data.get('source_type', ''
            ) or (fields[0].get('source_type', '') if fields else ''
            ) or (fields[0].get('源表类型', '') if fields else '')
        source_table = task_data.get('source_table', ''
            ) or (fields[0].get('source_table', '') if fields else ''
            ) or (fields[0].get('源表表名', '') if fields else '')
        target_name = task_data.get('target_name', ''
            ) or (fields[0].get('target_name', '') if fields else ''
            ) or (fields[0].get('目标名称', '') if fields else '')
        target_type = task_data.get('target_type', ''
            ) or (fields[0].get('target_type', '') if fields else ''
            ) or (fields[0].get('目标表类型', '') if fields else '')
        target_table = task_data.get('target_table', ''
            ) or (fields[0].get('target_table', '') if fields else ''
            ) or (fields[0].get('目标表表名', '') if fields else '')

        task_data['source_name'] = source_name
        task_data['source_type'] = source_type
        task_data['source_table'] = source_table
        task_data['target_name'] = target_name
        task_data['target_type'] = target_type
        task_data['target_table'] = target_table
        task_data['fields'] = fields

    def build_task_config(self, task_name: str, task_data: Dict[str, Any]) -> Dict[str, Any]:
        """构建单个任务的完整配置（基于 virtual_node_template.json 作为 wrapper）"""
        self._process_task_info(task_data)  # 统一字段名
        parser_config = self._build_parser_config(task_name, task_data)
        job_config = self._build_job_config(task_name, task_data, parser_config)
        
        sql_text_dict = {
            'parser': json.dumps(parser_config, ensure_ascii=False, separators=(',', ':')),
            'syncModel': 0,
            'createModel': 0,
            'job': json.dumps(job_config, ensure_ascii=False, separators=(',', ':'))
        }
        sql_text = json.dumps(sql_text_dict, ensure_ascii=False, separators=(',', ':'))
        sql_text_base64 = base64.b64encode(sql_text.encode('utf-8')).decode('utf-8')

        # taskType 动态查询
        sync_task_type = self.task_schedule.schedules.get(task_name, {}).get('task_type', '数据同步')
        
        task_task_info = self._build_task_task_info(task_name, task_type=sync_task_type, task_data=task_data)
        
        schedule_conf_str, period_type = self._build_schedule_conf(task_name)
        
        # 从 virtual_node_template 加载基础结构
        template = load_template(VIRTUAL_NODE_TEMPLATE) if os.path.exists(VIRTUAL_NODE_TEMPLATE) else {'taskInfo': {}}
        
        overrides = {
            'taskInfo': {
                'name': task_name,
                'nodePid': int(self.config['nodePid']),
                'projectId': int(self.config['projectId']),
                'tenantId': int(self.config['tenantId']),
                'scheduleConf': schedule_conf_str,
                'periodType': period_type,
                'sqlText': sql_text_base64,
                'taskType': int(self.get_task_type_id(sync_task_type)),
                # engineType 动态赋值: 0=flink(数据同步), 1=spark(sparksql), 其他待接入默认0
                'engineType': 0 if sync_task_type == '数据同步' else (1 if 'Spark' in sync_task_type else 0),
                'taskId': random.randint(1000000, 9999999),
                'ownerUserName': 'admin@dtstack.com',
                'yarnResourceName': self.config.get('yarnResourceName', 'default'),
                'taskParams': self._get_task_params('数据同步'),
            },
        }
        if task_task_info:
            overrides['taskTaskInfo'] = task_task_info
        
        result = deep_merge(template, overrides)
        if not task_task_info:
            # 无上游依赖：不保留 taskTaskInfo 字段（连空数组也不输出，并清除模板可能带入的示例值）
            result.pop('taskTaskInfo', None)
        return result
    
    def generate_all(self):
        """生成所有任务的配置文件"""
        # 清除上次生成的残留文件
        if os.path.exists(OUTPUT_DIR):
            for f in os.listdir(OUTPUT_DIR):
                if f.endswith('.json'):
                    os.remove(os.path.join(OUTPUT_DIR, f))
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        
        generated_tasks = set()
        
        # 处理 taskSchedule_info 中的所有任务
        for task_name, schedule_info in self.task_schedule.schedules.items():
            task_type = schedule_info.get('task_type', '数据同步')
            
            if task_name in generated_tasks:
                continue
            
            print(f"\n生成任务配置：{task_name} (类型：{task_type})")
            
            try:
                if task_type == '虚节点':
                    # 虚节点配置
                    config = self.build_virtual_node_config(task_name, schedule_info)
                
                elif task_type == '数据同步':
                    # 数据同步任务配置
                    if task_name not in self.task_info.tasks:
                        print(f"  ✗ 错误：找不到任务 {task_name} 的配置信息")
                        continue
                    task_data = self.task_info.tasks[task_name]
                    config = self.build_task_config(task_name, task_data)
                
                else:
                    # SQL 类任务（SparkSql、FlinkSql 等）已转由 AssembleScriptJson 独立处理
                    print(f"  ⊘ 跳过 SQL 任务（请使用 AssembleScriptJson 技能处理）")
                    continue
                
                output_file = os.path.join(OUTPUT_DIR, f'{task_name}.json')
                with open(output_file, 'w', encoding='utf-8') as f:
                    json.dump(config, f, ensure_ascii=False, indent=4)
                
                print(f"  ✓ 输出：{output_file}")
                generated_tasks.add(task_name)
            
            except Exception as e:
                print(f"  ✗ 错误：{e}")
                raise
        
        print(f"\n{'='*60}")
        print(f"完成！共生成 {len(generated_tasks)} 个任务配置文件")
        print(f"输出目录：{OUTPUT_DIR}")
        print(f"{'='*60}")


def main():
    """主函数"""
    print("="*60)
    print("       AssembleSyncJson - 数据同步任务配置生成")
    print("="*60)
    
    assembler = AssembleSyncJson()
    assembler.load_all()
    assembler.generate_all()


if __name__ == '__main__':
    main()
