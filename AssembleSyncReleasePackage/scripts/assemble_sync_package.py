#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
AssembleSyncReleasePackage - DTStack Multi-Task Sync Package Assembler

Reads generated task scripts from AssembleSyncJson and assembles them into a DTStack deployable package.
Supports multiple tasks in a single package.
Generates task.xls dynamically from taskSchedule_info.xlsx.
Output: C:/Users/67461/Desktop/sync_package_<timestamp>/

Reference: C:\Users\67461\Desktop\sync_model\多任务模板\
"""

import json
import shutil
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Any

# Paths
SCRIPT_DIR = Path(__file__).parent
SKILL_DIR = SCRIPT_DIR.parent
REFERENCES_DIR = SKILL_DIR / "references"
# 输出目录：优先桌面（跨平台检测 Windows / Unix / WSL），不可达则放 TransferData2 目录
import os as _os
_home = Path.home()
_desktop_candidates = [
    Path(_os.environ.get('USERPROFILE', '')) / 'Desktop' if _os.environ.get('USERPROFILE') else None,  # Windows
    Path(_os.environ.get('HOME', '')) / 'Desktop' if _os.environ.get('HOME') else None,                # Unix/WSL
    Path('/mnt/c/Users/67461/Desktop'),                                                                 # WSL 挂载（兼容旧环境）
]
_DESKTOP = next((p for p in _desktop_candidates if p and p.exists() and p.is_dir()), None)
_TRANSFERDATA2_DIR = Path(__file__).parent.parent.parent
OUTPUT_BASE = _DESKTOP if _DESKTOP is not None else _TRANSFERDATA2_DIR

# Input: Task scripts from AssembleSyncJson (sibling directory under TransferData2)
ASSEMBLE_SYNC_JSON_RESOULT = Path(__file__).parent.parent.parent / "AssembleSyncJson" / "resoult"

# Input: Task scripts from AssembleScriptJson (SQL tasks)
ASSEMBLE_SCRIPT_JSON_RESOULT = Path(__file__).parent.parent.parent / "AssembleScriptJson" / "resoult"

# Combined input sources (merged from both skills)
TASK_RESOULT_DIRS = [ASSEMBLE_SYNC_JSON_RESOULT, ASSEMBLE_SCRIPT_JSON_RESOULT]

# Input: Task schedule configuration
LOCAL_INPUT_DIR = Path(__file__).parent.parent.parent / "输入文件"

def _find_latest_public_service():
    """找到输入文件/下最新修改时间的 *_publicService_info.xlsx，回退到无时间戳版本"""
    files = [f for f in LOCAL_INPUT_DIR.glob('*_publicService_info.xlsx')
             if not f.name.startswith('~$')]  # 过滤 Excel 打开时的临时锁文件
    files.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    return files[0] if files else LOCAL_INPUT_DIR / "publicService_info.xlsx"

PUBLIC_SERVICE_FILE = _find_latest_public_service()
LOCAL_TASK_SCHEDULE = LOCAL_INPUT_DIR / "taskSchedule_info.xlsx"
REMOTE_TASK_SCHEDULE = Path("/mnt/c/Users/67461/Desktop/sync_model/model/taskSchedule_info.xlsx")
TASK_SCHEDULE_FILE = LOCAL_TASK_SCHEDULE if LOCAL_TASK_SCHEDULE.exists() else REMOTE_TASK_SCHEDULE

# 导入统一读取模块（可选，独立运行时不依赖）
_ps_reader_available = False
try:
    import sys as _sys
    _TRANSFER_SCRIPTS_DIR = str(Path(__file__).parent.parent.parent / "scripts")
    if _TRANSFER_SCRIPTS_DIR not in _sys.path:
        _sys.path.insert(0, _TRANSFER_SCRIPTS_DIR)
    from public_service_reader import PublicServiceReader
    _ps_reader_available = True
except ImportError:
    pass

# Reference files
REF_PACKAGE_JSON = REFERENCES_DIR / "package.json"
REF_TASK_CATALOGUE = REFERENCES_DIR / "task_catalogue.json"
REF_TASK_XLS_TEMPLATE = REFERENCES_DIR / "task.xls"
REF_TASKS_DIR = REFERENCES_DIR / "tasks"


class ExcelGenerator:
    """Excel 文件生成器"""
    
    # 完整任务类型 → ID 映射表（与 AssembleSyncJson/AssembleScriptJson 保持一致）
    TASK_TYPE_MAP = {
        '虚节点': '-1',
        'SparkSql': '0', 'Spark': '0',
        '数据同步': '2', 'Sqoop': '2',
        'PySpark': '3', 'R': '4',
        '深度学习': '5', 'Python': '6',
        'Shell': '7', '机器学习': '8',
        'HadoopMR': '9', '工作流': '10',
        'CarbonSQL': '12', 'Notebook': '13',
        '算法实验': '14', 'GaussDBSql': '15', 'GaussDB SQL': '15',
        'HiveSql': '17', 'Hive SQL': '17',
        'ImpalaSql': '18', 'Impala SQL': '18',
        'TiDBSql': '19', 'TiDB SQL': '19',
        'OracleSql': '20', 'Oracle SQL': '20',
        'GreenplumSql': '21', 'Greenplum SQL': '21',
        'TensorFlow1.x': '22', 'TensorFlow 1.x': '22',
        'Keras': '23', 'Presto': '24', 'PyTorch': '25',
        'kingbase': '26', '空任务': '27',
        'InceptorSql': '28', 'Inceptor SQL': '28',
        'ShelloAgent': '29', 'Shell on Agent': '29',
        'AnalyticDBPostgreSQL': '30', 'AnalyticDB PostgreSQL': '30',
        'FlinkSql': '31', 'Flink SQL': '31',
        'MySQL': '32', 'SQLServer': '33', 'SQL Server': '33',
        'DB2': '34', 'OceanBaseMySQL': '35', 'OceanBase for MySQL': '35',
        'TrinoSql': '36', 'Trino SQL': '36',
        'DATA_COLLECTION': '37',
        'TensorFlow2.x': '38', 'TensorFlow 2.x': '38',
        'Flink': '39', '事件任务': '41', '条件分支': '42',
        'FileCopy': '99', 'HANASql': '43', 'HANA SQL': '43',
        'StarRocks': '44', 'HashData': '45', 'OushuDB': '46',
        'DorisSql': '47', 'Doris SQL': '47',
        'PythononAgent': '100', 'Python on Agent': '100',
        'DMDBforMySQL': '49', 'DMDB for MySQL': '49',
        'Seabox': '50', 'DMDBforOracle': '51', 'DMDB for Oracle': '51',
        'OceanBaseOracle': '48', 'OceanBase for Oracle': '48',
    }
    
    @staticmethod
    def _get_type_map():
        return ExcelGenerator.TASK_TYPE_MAP
    
    @staticmethod
    def _topological_sort(task_schedules: Dict[str, Dict[str, str]]) -> List[str]:
        """
        对任务做拓扑排序（Kahn 算法）：
        - 根节点（无上游依赖）排在最前
        - 每个任务只出现一次，且出现在其所有上游任务之后
        - 多个下游任务依赖同一上游时，按原顺序排队
        - 循环依赖：无法消解入度的节点按原顺序追加在末尾，并打印告警

        Returns:
            排序后的任务名列表
        """
        # 规范化依赖：'无'/'无依赖'/空 → 无依赖；逗号分隔多个上游
        def _parse_deps(dep_str: str) -> List[str]:
            dep_str = (dep_str or '').strip()
            if not dep_str or dep_str in ('无', '无依赖', '-'):
                return []
            return [d.strip() for d in dep_str.replace('，', ',').split(',') if d.strip()]

        # 构建依赖图
        in_degree: Dict[str, int] = {}
        dependents: Dict[str, List[str]] = {}  # 上游 → [下游, ...]
        for name in task_schedules:
            in_degree[name] = 0
            dependents[name] = []

        for name, cfg in task_schedules.items():
            for dep in _parse_deps(cfg.get('dependency', '')):
                if dep == name:  # 自依赖，忽略
                    continue
                in_degree[name] += 1
                dependents.setdefault(dep, []).append(name)

        # Kahn：入度为 0 的节点入队（保持原顺序：按 task_schedules 的插入顺序）
        queue = [n for n in task_schedules if in_degree[n] == 0]
        result: List[str] = []
        visited = set(queue)

        while queue:
            node = queue.pop(0)  # FIFO，保证同级按原顺序
            result.append(node)
            for child in dependents.get(node, []):
                in_degree[child] -= 1
                if in_degree[child] == 0 and child not in visited:
                    visited.add(child)
                    queue.append(child)

        # 循环依赖或孤立节点：按原顺序追加剩余任务
        remaining = [n for n in task_schedules if n not in visited]
        if remaining:
            print(f"  Warning: {len(remaining)} 个任务存在循环依赖或依赖缺失，按原顺序追加: {remaining}")
            result.extend(remaining)

        return result
    
    @staticmethod
    def _resolve_catalogue_path(node_pid, project_id, tenant_id):
        """从 MySQL rdos_batch_catalogue 向上追溯目录路径"""
        import pymysql
        db_config_path = SCRIPT_DIR.parent.parent / 'webui' / 'db_config.json'
        try:
            with open(db_config_path, 'r', encoding='utf-8') as f:
                db_config = json.load(f)
            conn = pymysql.connect(host=db_config.get('host', 'localhost'),
                port=db_config.get('port', 3306), user=db_config.get('user', 'drpeco'),
                password=db_config.get('password', ''), database='ide', charset='utf8mb4')
            cursor = conn.cursor(pymysql.cursors.DictCursor)
            sql = ("SELECT id, node_name, node_pid FROM rdos_batch_catalogue "
                   "WHERE is_deleted=0 AND catalogue_type=0 "
                   "AND tenant_id=%s AND project_id=%s")
            cursor.execute(sql, (int(tenant_id), int(project_id)))
            rows = cursor.fetchall()
            cursor.close(); conn.close()
            
            if not rows:
                return None
            
            node_map = {r['id']: r['node_name'] for r in rows}
            path_parts = []
            current_id = node_pid
            visited = set()
            while current_id not in (visited | {0}) and current_id in node_map:
                visited.add(current_id)
                path_parts.append(node_map[current_id])
                row_for_id = [r for r in rows if r['id'] == current_id]
                current_id = row_for_id[0]['node_pid'] if row_for_id else 0
            
            return '_'.join(reversed(path_parts)) if path_parts else None
        except Exception as e:
            print(f"  Warning: 解析目录路径失败: {e}")
            return None
    
    @staticmethod
    def create_task_xls(task_schedules: Dict[str, Dict[str, str]], task_catalogue: Dict[str, Any], output_path: Path):
        """
        从任务调度配置和 task_catalogue 生成 task.xls（严格保持参考模板结构）
        列: 目录层级 | 任务名称 | 任务类型(ID) | 上游依赖 | 其他
        - 目录层级: 从 task_catalogue dict 提取 level→nodeName 映射后拼接
        - 任务类型: 通过 TASK_TYPE_MAP 从 Excel 任务类型字符串精确匹配 ID
        - 行顺序: 严格按 Excel 任务列表清单中的顺序（从上到下）
        """
        import xlwt
        
        # Build nodeName → level mapping from task_catalogue dict
        node_level_map = {}  # nodeId → level
        level_node_name_map = {}  # levelIndex → nodeName
        for level_idx in ['0', '1', '2']:
            if level_idx in task_catalogue and task_catalogue[level_idx]:
                node = task_catalogue[level_idx][0]
                nid = node['id']
                nname = node['nodeName']
                node_level_map[nid] = int(level_idx)
                level_node_name_map[int(level_idx)] = nname
        
        # Build full directory path string by traversing up from max level to root
        max_level = max(node_level_map.values()) if node_level_map else 0
        catalog_parts = []
        for lvl in range(max_level + 1):
            if lvl in level_node_name_map:
                catalog_parts.append(level_node_name_map[lvl])
        catalogue_path = '_'.join(catalog_parts) if catalog_parts else '周期任务_任务开发_测试'
        
        wb = xlwt.Workbook(encoding='utf-8')
        ws = wb.add_sheet('Sheet1', cell_overwrite_ok=True)
        
        ws.write(0, 0, '目录层级')
        ws.write(0, 1, '任务名称')
        ws.write(0, 2, '任务类型')
        ws.write(0, 3, '上游依赖')
        ws.write(0, 4, '其他')
        
        # 按依赖拓扑排序（根节点在前，下游依次排队；每行一个任务）
        ordered_keys = ExcelGenerator._topological_sort(task_schedules)
        for idx, task_name in enumerate(ordered_keys):
            row = idx + 1
            sched = task_schedules[task_name]
            task_type_str = sched.get('task_type', '')
            
            ws.write(row, 0, catalogue_path)
            ws.write(row, 1, task_name)
            
            id_val = ExcelGenerator.TASK_TYPE_MAP.get(task_type_str)
            ws.write(row, 2, int(id_val) if id_val else 0)
            # 上游依赖：固定留空（平台靠 task.xls 行顺序识别依赖关系，不需要此列）
            ws.write(row, 3, '')
            ws.write(row, 4, '')
        
        wb.save(str(output_path))
        print(f"  ✓ Created: {output_path} ({len(ordered_keys)} tasks, catalog={catalogue_path})")
    
    @staticmethod
    def _create_basic_xls(task_schedules: Dict[str, str], task_names: List[str], output_path: Path):
        """创建基础的 Excel 文件（无模板时使用）"""
        # 简单创建一个空的 xlsx 文件
        # 实际上需要 openpyxl 或其他库，这里简化处理
        output_path.touch()
        print(f"  ✓ Created: {output_path} (empty)")


def read_task_scripts():
    """Read all task JSON files from both AssembleSyncJson/resoult/ and AssembleScriptJson/resoult/"""
    task_scripts = []
    seen_files = set()
    
    for resoult_dir in TASK_RESOULT_DIRS:
        if not resoult_dir.exists():
            print(f"  ⊘ 目录不存在，跳过：{resoult_dir}")
            continue
        
        json_files = sorted(resoult_dir.glob("*.json"))
        for json_file in json_files:
            if json_file.name in seen_files:
                continue  # 同名文件跳过（优先使用先扫描的目录）
            seen_files.add(json_file.name)
            print(f"  读取任务：{json_file.name}  ({resoult_dir.parent.name})")
            with open(json_file, 'r', encoding='utf-8') as f:
                task_scripts.append({
                    "filename": json_file.name,
                    "data": json.load(f)
                })
    
    if not task_scripts:
        raise FileNotFoundError("所有 resoult 目录中均未找到任何 JSON 文件")
    
    return task_scripts


def read_task_schedule() -> Dict[str, Dict[str, str]]:
    """
    读取任务调度配置（优先 publicService_info.xlsx）
    
    Returns:
        {任务名: {task_type, dependency, schedule_time, schedule_type}} 字典
    """
    schedules = {}
    
    # 优先从统一文件读取
    if _ps_reader_available and PUBLIC_SERVICE_FILE.exists():
        try:
            reader = PublicServiceReader(str(PUBLIC_SERVICE_FILE))
            raw = reader.read_task_schedules()
            schedules = raw  # 直接使用完整数据
            print(f"  从 publicService_info.xlsx 读取调度配置：{len(schedules)} 条")
            return schedules
        except Exception as e:
            print(f"  Warning: 统一文件读取失败：{e}，回退到独立文件")
    
    if not TASK_SCHEDULE_FILE.exists():
        print(f"  Warning: 找不到调度配置文件 {TASK_SCHEDULE_FILE}")
        return {}
    
    try:
        # 读取 Excel 文件
        with zipfile.ZipFile(TASK_SCHEDULE_FILE, 'r') as zip_ref:
            # 获取 workbook.xml
            wb_xml = zip_ref.read('xl/workbook.xml')
            root = ET.fromstring(wb_xml)
            
            # 查找命名空间
            ns = ''
            for elem in root.iter():
                if '}' in elem.tag:
                    ns = elem.tag.split('}')[0] + '}'
                    break
            
            # 获取 sheet 映射
            sheet_map = {}
            for sheet in root.iter(f'{ns}sheet'):
                name = sheet.get('name')
                rid = sheet.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
                if name and rid:
                    sheet_map[name] = f'xl/worksheets/{rid.replace("rId", "sheet")}.xml'
            
            # 读取第一个 sheet
            if sheet_map:
                first_sheet = list(sheet_map.values())[0]
                sheet_xml = zip_ref.read(first_sheet)
                sheet_root = ET.fromstring(sheet_xml)
                
                # 重新查找命名空间
                ns = ''
                for elem in sheet_root.iter():
                    if '}' in elem.tag:
                        ns = elem.tag.split('}')[0] + '}'
                        break
                
                # 读取共享字符串
                strings = {}
                try:
                    st_xml = zip_ref.read('xl/sharedStrings.xml')
                    st_root = ET.fromstring(st_xml)
                    for i, si in enumerate(st_root.iter(f'{ns}si')):
                        text = ''
                        for t in si.iter(f'{ns}t'):
                            text += t.text or ''
                        strings[i] = text
                except:
                    pass
                
                # 读取数据
                rows = []
                for row in sheet_root.iter(f'{ns}row'):
                    row_data = []
                    for cell in row.iter(f'{ns}c'):
                        cell_ref = cell.get('r')
                        cell_type = cell.get('t')
                        value = ''
                        
                        if cell_type == 's':
                            # 共享字符串
                            for v in cell.iter(f'{ns}v'):
                                if v.text:
                                    value = strings.get(int(v.text), '')
                        else:
                            # 直接值
                            for v in cell.iter(f'{ns}v'):
                                value = v.text or ''
                        
                        row_data.append(value)
                    
                    if row_data:
                        rows.append(row_data)
                
                # 解析调度配置（跳过表头）
                for row in rows[1:]:
                    if len(row) >= 2:
                        task_name = row[0].strip()
                        dependency = row[1].strip() if len(row) > 1 else '无'
                        if task_name:
                            schedules[task_name] = dependency
                
                print(f"  读取调度配置：{len(schedules)} 条")
    
    except Exception as e:
        print(f"  Warning: 读取调度配置失败：{e}")
    
    return schedules


def _decode_task_sqltext(sql_text) -> dict:
    """
    解析任务 JSON 中的 sqlText 字段为 dict。
    sqlText 可能是：普通 JSON 字符串 / base64 编码的 JSON / 已是 dict
    """
    if isinstance(sql_text, dict):
        return sql_text
    if not isinstance(sql_text, str) or not sql_text:
        return {}
    # 1. 尝试直接 JSON 解析
    try:
        return json.loads(sql_text)
    except (json.JSONDecodeError, TypeError):
        pass
    # 2. 尝试 base64 解码后再 JSON 解析
    import base64
    try:
        return json.loads(base64.b64decode(sql_text).decode('utf-8'))
    except Exception:
        return {}


def extract_data_sources(task_scripts):
    """Extract unique data sources from all task scripts"""
    data_sources = []
    seen_sources = set()
    
    for task_script in task_scripts:
        try:
            data = task_script["data"]
            sql_text = data.get("taskInfo", {}).get("sqlText", "")
            decoded = _decode_task_sqltext(sql_text)
            if not decoded:
                continue
            
            job_str = decoded.get("job", "{}")
            if isinstance(job_str, str):
                job = json.loads(job_str)
            else:
                job = job_str
            
            content = job.get("job", {}).get("content", [])
            
            for item in content:
                # Reader data source
                reader = item.get("reader", {})
                reader_param = reader.get("parameter", {})
                reader_ds_info = reader_param.get("dataSourceInfo", {})
                ds_name = reader_ds_info.get("dataSourceName")
                ds_type = reader_ds_info.get("dataSourceType")
                if ds_name and ds_name not in seen_sources:
                    data_sources.append({
                        "dataSourceName": ds_name,
                        "dataSourceType": ds_type
                    })
                    seen_sources.add(ds_name)
                
                # Writer data source
                writer = item.get("writer", {})
                writer_param = writer.get("parameter", {})
                writer_ds_info = writer_param.get("dataSourceInfo", {})
                ds_name = writer_ds_info.get("dataSourceName")
                ds_type = writer_ds_info.get("dataSourceType")
                if ds_name and ds_name not in seen_sources:
                    data_sources.append({
                        "dataSourceName": ds_name,
                        "dataSourceType": ds_type
                    })
                    seen_sources.add(ds_name)
        except Exception as e:
            print(f"Warning: Could not extract data sources from {task_script['filename']}: {e}")
    
    return data_sources


def extract_engine_info(task_scripts):
    """Extract engine info from all task scripts"""
    engine_list = []
    seen_engines = set()
    
    for task_script in task_scripts:
        try:
            data = task_script["data"]
            sql_text = data.get("taskInfo", {}).get("sqlText", "")
            decoded = _decode_task_sqltext(sql_text)
            if not decoded:
                continue
            
            job_str = decoded.get("job", "{}")
            if isinstance(job_str, str):
                job = json.loads(job_str)
            else:
                job = job_str
            
            content = job.get("job", {}).get("content", [])
            
            for item in content:
                writer = item.get("writer", {})
                writer_param = writer.get("parameter", {})
                schema = writer_param.get("schema")
                if schema and schema not in seen_engines:
                    engine_list.append({
                        "engineType": 1,
                        "schema": schema
                    })
                    seen_engines.add(schema)
        except:
            pass
    
    if not engine_list:
        # 从 publicService_info 获取项目别名作为默认 schema
        default_schema = "zy_test"
        try:
            if _ps_reader_available and PUBLIC_SERVICE_FILE.exists():
                reader = PublicServiceReader(str(PUBLIC_SERVICE_FILE))
                pi = reader.read_public_info()
                project_id = pi.get('projectId', '')
                if project_id:
                    import pymysql as _pm
                    conn = _pm.connect(
                        host="172.16.122.28", user="drpeco", password="DT@Stack#123",
                        database="ide", charset="utf8mb4",
                    )
                    try:
                        cursor = conn.cursor()
                        cursor.execute(
                            "SELECT project_alias FROM rdos_project WHERE id=%s AND is_deleted=0",
                            (project_id,),
                        )
                        row = cursor.fetchone()
                        if row:
                            default_schema = row[0] or "zy_test"
                    finally:
                        conn.close()
        except Exception:
            pass
        engine_list = [{"engineType": 1, "schema": default_schema}]
    
    return engine_list


def build_package_json(task_scripts, timestamp):
    """Build package.json for multi-task sync package"""
    data_sources = extract_data_sources(task_scripts)
    engine_list = extract_engine_info(task_scripts)
    
    # dataSourceList 回退：从 publicService_info 数据源 sheet 读取
    if not data_sources:
        data_sources = _get_data_sources_from_xlsx()
    
    # 从 publicService_info 获取动态项目/租户名称
    project_name, tenant_name = _get_project_tenant_info()
    
    # Read reference template
    ref_package = {}
    if REF_PACKAGE_JSON.exists():
        with open(REF_PACKAGE_JSON, 'r', encoding='utf-8') as f:
            ref_package = json.load(f)
    
    # Build package.json
    package_json = {
        "createTime": timestamp.strftime("%Y-%m-%d %H:%M:%S"),
        "createUser": ref_package.get("createUser", "admin@dtstack.com"),
        "dataSourceList": data_sources if data_sources else ref_package.get("dataSourceList", []),
        "engineList": engine_list if engine_list else ref_package.get("engineList", []),
        "packageDesc": ref_package.get("packageDesc", "多任务同步发布包"),
        "packageName": f"sync_package_{timestamp.strftime('%Y%m%d_%H%M%S')}",
        "projectName": project_name or ref_package.get("projectName", "zy_test"),
        "tenantName": tenant_name or ref_package.get("tenantName", "培训演示"),
        "userNameList": ref_package.get("userNameList", [])
    }
    
    return package_json


def _get_project_tenant_info():
    """从 publicService_info 获取 projectId/tenantId，查询 MySQL 获取对应名称"""
    project_name = None
    tenant_name = None
    try:
        if _ps_reader_available and PUBLIC_SERVICE_FILE.exists():
            import pymysql as _pm
            reader = PublicServiceReader(str(PUBLIC_SERVICE_FILE))
            pi = reader.read_public_info()
            project_id = pi.get('projectId', '') or pi.get('projectid', '')
            tenant_id = pi.get('tenantId', '') or pi.get('tenantid', '')
            
            if project_id or tenant_id:
                conn = _pm.connect(
                    host="172.16.122.28", user="drpeco", password="DT@Stack#123",
                    database="ide", charset="utf8mb4",
                )
                try:
                    cursor = conn.cursor()
                    if project_id:
                        cursor.execute(
                            "SELECT project_name, project_alias, tenant_id FROM rdos_project WHERE id=%s AND is_deleted=0",
                            (project_id,),
                        )
                        row = cursor.fetchone()
                        if row:
                            project_name = row[1] or row[0]  # alias 优先
                    
                    if tenant_id:
                        # 从 MySQL 获取该租户下某个项目的名称作为租户名近似值
                        cursor.execute(
                            "SELECT tenant_id FROM rdos_project WHERE tenant_id=%s AND is_deleted=0 LIMIT 1",
                            (tenant_id,),
                        )
                    
                    # 通过 API 获取租户名称
                    tenant_name = _get_tenant_name_from_api(tenant_id)
                finally:
                    conn.close()
    except Exception as e:
        print(f"  Warning: 获取项目/租户名称失败: {e}")
    
    return project_name, tenant_name


def _get_tenant_name_from_api(tenant_id: str) -> str:
    """从 DTStack API 获取租户名称"""
    import urllib.request as _ur
    try:
        api_url = "http://172.16.122.28/api/publicService/userCenter/tenant/list"
        req = _ur.Request(api_url, headers={
            "Accept": "application/json, text/plain, */*",
            "X-Custom-Header": "dtuic",
            "Cookie": (
                "dt_user_id=1; dt_username=admin%40dtstack.com; dt_can_redirect=true; "
                "dt_token=eyJ0eXAiOiJKV1QiLCJhbGciOiJIUzI1NiJ9.eyJ0ZW5hbnRfaWQiOiIxIiwidXNlcl9pZCI6IjEiLCJ1c2VyX25hbWUiOiJhZG1pbkBkdHN0YWNrLmNvbSJ9.trhsUFkZs-Ux5JEHawvjnFU78E12GNi64SLQwQFi5cg; "
                "dt_tenant_id=1; dt_tenant_name=DT_demo; dt_is_tenant_admin=true; dt_is_tenant_creator=true; track_rdos=true"
            ),
        })
        with _ur.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for t in data.get("data", {}).get("data", []):
            if str(t.get("tenantId")) == str(tenant_id):
                return t.get("tenantName", "")
    except Exception:
        pass
    return ""


def _get_data_sources_from_xlsx():
    """
    从 publicService_info 数据源 sheet 获取数据源列表（回退路径）。
    仅返回数据同步任务实际引用的数据源，格式与平台版一致（dataSourceName + dataSourceType 两个字段）：
      [{"dataSourceName": "红狼mysql", "dataSourceType": 1}, ...]

    匹配逻辑：任务脚本 mapping 的「源表类型/目标表类型」→ 数据源 sheet 的「数据源类型」映射
    （如 mysql→1, hive/hdfs→45），避免依赖可能为空的「源名称/目标名称」字段。
    """
    ds_list = []
    seen = set()
    try:
        if _ps_reader_available and PUBLIC_SERVICE_FILE.exists():
            reader = PublicServiceReader(str(PUBLIC_SERVICE_FILE))
            # 获取所有数据源配置：{数据源名: {name, dataSourceType, type, ...}}
            ds_config = reader.read_data_sources()
            # 数据源类型名 → dataSourceType ID（与 TASK_TYPE_MAP 中数据源类型映射一致）
            type_name_to_id = {}
            for ds in ds_config.values():
                t = str(ds.get('type', '')).lower()
                tid = ds.get('dataSourceType', 0)
                type_name_to_id[t] = tid
                type_name_to_id[str(tid)] = tid
            # 归一化别名（mysql 可能写成 mysql/hive 等）
            alias_map = {
                'mysql': 1, 'oracle': 2, 'sqlserver': 3, 'postgresql': 4,
                'hive': 45, 'hdfs': 45, 'clickhouse': 25, 'gaussdb': 21,
                'doris': 119, 'starrocks': 118,
            }
            for k, v in alias_map.items():
                type_name_to_id.setdefault(k, v)

            # 获取任务脚本，找出数据同步任务引用的源/目标类型
            scripts = reader.read_task_scripts()
            for name, data in scripts.items():
                if data.get('format') != 'data_sync':
                    continue
                mappings = data.get('mappings', data.get('fields', []))
                if not mappings:
                    continue
                src_type = mappings[0].get('源表类型', '')
                tgt_type = mappings[0].get('目标表类型', '')
                for m_type in [src_type, tgt_type]:
                    if not m_type:
                        continue
                    t_lower = str(m_type).lower()
                    tid = type_name_to_id.get(t_lower)
                    if tid is None:
                        continue
                    # 找到对应 dataSourceType 的数据源
                    for ds_name, ds in ds_config.items():
                        if ds.get('dataSourceType', 0) == tid and ds_name not in seen:
                            ds_list.append({
                                "dataSourceName": ds.get('name', ds_name),
                                "dataSourceType": tid,
                            })
                            seen.add(ds_name)
                            break
    except Exception:
        pass
    return ds_list


def build_task_catalogue(task_scripts):
    """Build task_catalogue.json from MySQL directory tree.
    
    Reads projectId/tenantId/nodePid from Excel '数栈初始化' sheet,
    queries rdos_batch_catalogue for all nodes, then traces upward
    from nodePid to build the full path.
    """
    import pymysql
    
    # 1. Read project config from Excel
    project_id = 695
    tenant_id = 10719
    node_pid = 33357
    
    try:
        if _ps_reader_available and PUBLIC_SERVICE_FILE.exists():
            reader = PublicServiceReader(str(PUBLIC_SERVICE_FILE))
            pi = reader.read_public_info()
            project_id = int(pi.get('projectId', project_id))
            tenant_id = int(pi.get('tenantId', tenant_id))
            node_pid = int(pi.get('nodePid', node_pid))
    except Exception as e:
        print(f"  Warning: 读取 public_info 失败: {e}，使用默认值")
    
    # 2. Query directory tree from MySQL
    db_config_path = SCRIPT_DIR.parent.parent / 'webui' / 'db_config.json'
    if not db_config_path.exists():
        print("  Error: 找不到 webui/db_config.json，无法生成 task_catalogue.json")
        return {}
    
    try:
        with open(db_config_path, 'r', encoding='utf-8') as f:
            db_config = json.load(f)
        
        conn = pymysql.connect(
            host=db_config.get('host', 'localhost'),
            port=db_config.get('port', 3306),
            user=db_config.get('user', 'drpeco'),
            password=db_config.get('password', ''),
            database='ide', charset='utf8mb4'
        )
        cursor = conn.cursor(pymysql.cursors.DictCursor)
        
        sql = (
            "SELECT id, node_name, node_pid FROM rdos_batch_catalogue "
            "WHERE is_deleted=0 AND catalogue_type=0 "
            "AND tenant_id=%s AND project_id=%s"
        )
        cursor.execute(sql, (int(tenant_id), int(project_id)))
        rows = cursor.fetchall()
        cursor.close()
        conn.close()
        
        all_nodes = [{"id": r['id'], "nodeName": r['node_name'], "nodePid": r['node_pid']} for r in rows]
        if not all_nodes:
            print("  Error: MySQL 未返回任何目录数据")
            return {}
        
        # Build lookup map: node_id -> node info
        node_map = {node['id']: node for node in all_nodes}
        
        # 3. Trace upward from nodePid until node_pid=0
        raw_path = []
        visited = set()
        current_id = node_pid
        
        while True:
            if current_id in visited or current_id == 0:
                break
            visited.add(current_id)
            
            if current_id not in node_map:
                break
            
            node = node_map[current_id]
            raw_path.append(node)
            current_id = node["nodePid"]
        
        # Reverse to get root-to-leaf order
        raw_path.reverse()
        
        # Build final nodes with correct level assignment
        path_nodes = []
        for idx, node in enumerate(raw_path):
            entry = {
                "catalogueType": 0,
                "createUserId": 1,
                "engineType": 0,
                "gmtCreate": int(datetime.now().timestamp() * 1000),
                "gmtModified": int(datetime.now().timestamp() * 1000),
                "id": node["id"],
                "isDeleted": 0,
                "level": idx,
                "nodeName": node["nodeName"],
                "nodePid": node["nodePid"],
                "projectId": int(project_id),
                "sort": 0,
                "tenantId": int(tenant_id),
            }
            # Only add orderVal=1 if this is NOT the last (leaf) node
            if idx < len(raw_path) - 1:
                entry["orderVal"] = 1
            path_nodes.append(entry)
        
        if not path_nodes:
            print(f"  Error: 无法解析 nodePid={node_pid} 的路径")
            return {}
        
        # 4. Build catalogue JSON: level_key = index in path
        catalogue = {}
        for idx, node in enumerate(path_nodes):
            catalogue[str(idx)] = [node]
        
        return catalogue
        
    except ImportError:
        print("  Warning: pymysql 未安装，无法生成 task_catalogue.json")
        return {}
    except Exception as e:
        print(f"  Error: 查询 MySQL 失败: {e}")
        return {}


def create_package(task_scripts, output_dir):
    """Create the complete package structure for multi-task sync"""
    timestamp = datetime.now()
    
    # Create output directory
    output_dir.mkdir(parents=True, exist_ok=True)
    tasks_dir = output_dir / "tasks"
    tasks_dir.mkdir(parents=True, exist_ok=True)
    
    # Extract task names
    task_names = [ts["filename"].replace(".json", "") for ts in task_scripts]
    
    # 1. Copy all task JSON files to tasks/ directory
    for task_script in task_scripts:
        task_name = task_script["filename"]
        task_output = tasks_dir / task_name
        with open(task_output, 'w', encoding='utf-8') as f:
            json.dump(task_script["data"], f, ensure_ascii=False, separators=(',', ':'))
        print(f"  ✓ Created: {task_output}")
    
    # 2. Create package.json
    package_json = build_package_json(task_scripts, timestamp)
    package_output = output_dir / "package.json"
    with open(package_output, 'w', encoding='utf-8') as f:
        json.dump(package_json, f, ensure_ascii=False, separators=(',', ':'))
    print(f"  ✓ Created: {package_output}")
    
    # 3. Create task_catalogue.json
    task_catalogue = build_task_catalogue(task_scripts)
    catalogue_output = output_dir / "task_catalogue.json"
    with open(catalogue_output, 'w', encoding='utf-8') as f:
        json.dump(task_catalogue, f, ensure_ascii=False, separators=(',', ':'))
    print(f"  ✓ Created: {catalogue_output}")
    
    # 4. Generate task.xls from taskSchedule_info.xlsx
    print(f"\n生成 task.xls...")
    task_schedules = read_task_schedule()
    xls_output = output_dir / "task.xls"
    ExcelGenerator.create_task_xls(task_schedules, task_catalogue, xls_output)
    
    # 5. Create empty error.log
    error_log = output_dir / "error.log"
    error_log.touch()
    print(f"  ✓ Created: {error_log}")
    
    return package_json["packageName"]


def main():
    print("=" * 60)
    print("AssembleSyncReleasePackage - DTStack Multi-Task Sync Package Assembler")
    print("=" * 60)
    
    # Check input directories (from both skills)
    available_dirs = [d for d in TASK_RESOULT_DIRS if d.exists() and list(d.glob("*.json"))]
    if not available_dirs:
        print(f"\n错误：所有 resoult 目录均不存在或无 JSON 文件")
        for d in TASK_RESOULT_DIRS:
            print(f"  路径：{d}")
        print(f"  请先运行 AssembleSyncJson 和/或 AssembleScriptJson 生成任务配置")
        return 1
    
    # Collect all JSON files from all available directories
    all_json_files = []
    for d in TASK_RESOULT_DIRS:
        if d.exists():
            for f in d.glob("*.json"):
                all_json_files.append(f)
    
    print(f"\n读取任务脚本 ({len(all_json_files)} 个任务)...")
    task_scripts = read_task_scripts()
    
    # Generate package name with timestamp
    timestamp = datetime.now()
    package_name = f"sync_package_{timestamp.strftime('%Y%m%d_%H%M%S')}"
    output_dir = OUTPUT_BASE / package_name
    
    print(f"\n创建发布包：{output_dir}")
    create_package(task_scripts, output_dir)
    
    print(f"\n{'=' * 60}")
    print(f"✅ 发布包生成成功!")
    print(f"   位置：{output_dir}")
    print(f"   名称：{package_name}")
    print(f"   任务数量：{len(task_scripts)}")
    print(f"{'=' * 60}")
    
    return 0


if __name__ == "__main__":
    exit(main())
