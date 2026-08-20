#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TransferData2 Web UI — Flask Backend

提供配置编辑、Excel 生成、流水线执行三大能力。
输出统一存放在 output/{timestamp}/ 目录下。
"""

import sys
import os
import json
import io
import subprocess
import shutil
import tempfile
import traceback
from pathlib import Path
from datetime import datetime

from flask import Flask, render_template, request, jsonify, send_file, Response

# ============================================================
# Path Setup
# ============================================================
WEBUI_DIR = Path(__file__).parent.resolve()
TRANSFER_DIR = WEBUI_DIR.parent
SCRIPTS_DIR = TRANSFER_DIR / "scripts"
INPUT_DIR = TRANSFER_DIR / "输入文件"
OUTPUT_ROOT = TRANSFER_DIR / "output"


def _desktop_dir() -> Path:
    """
    跨平台获取桌面目录（与 AssembleSyncReleasePackage 的 OUTPUT_BASE 保持一致）：
    Windows USERPROFILE/Desktop → Unix HOME/Desktop → WSL 挂载兜底
    """
    candidates = []
    up = os.environ.get('USERPROFILE', '')
    if up:
        candidates.append(Path(up) / 'Desktop')
    home = os.environ.get('HOME', '')
    if home:
        candidates.append(Path(home) / 'Desktop')
    candidates.append(Path('/mnt/c/Users/67461/Desktop'))  # WSL 挂载（兼容旧环境）
    for p in candidates:
        if p.exists() and p.is_dir():
            return p
    return TRANSFER_DIR


def _find_latest_xlsx():
    """找到输入文件/下最新修改时间的 publicService_info.xlsx，回退到无时间戳版本"""
    files = [f for f in INPUT_DIR.glob('*_publicService_info.xlsx')
             if not f.name.startswith('~$')]  # 过滤 Excel 打开时的临时锁文件
    files.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    if files:
        return files[0]
    legacy = INPUT_DIR / 'publicService_info.xlsx'
    return legacy if legacy.exists() else None


# 确保可以 import 父级 scripts 模块
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from public_service_reader import PublicServiceReader

# ============================================================
# Flask App
# ============================================================
app = Flask(__name__, template_folder=str(WEBUI_DIR / "templates"),
            static_folder=str(WEBUI_DIR / "static"))
app.config['MAX_CONTENT_LENGTH'] = 50 * 1024 * 1024  # 50 MB

# 强制不缓存静态文件（前端改动立即生效）
@app.after_request
def _add_cache_busting(response):
    if request.path.startswith('/static/'):
        response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate'
        response.headers['Pragma'] = 'no-cache'
        response.headers['Expires'] = '0'
    return response

# 当前批次的时间戳（generate 时设定，run 时使用）
_current_batch_ts = None


# ============================================================
# Version Management
# ============================================================

def _list_versions():
    """列出所有 *_publicService_info.xlsx 文件（按修改时间倒序）"""
    files = [f for f in INPUT_DIR.glob('*_publicService_info.xlsx')
             if not f.name.startswith('~$')]  # 过滤 Excel 打开时的临时锁文件
    files.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    result = []
    for f in files:
        stat = f.stat()
        name = f.name
        ts_str = name.replace('_publicService_info.xlsx', '')
        try:
            reader = PublicServiceReader(str(f))
            pub = reader.read_public_info()
            schedules = reader.read_task_schedules()
            sources = reader.read_data_sources()
            task_count = len(schedules)
            source_count = len(sources)
        except Exception:
            pub = {}
            task_count = source_count = 0
        result.append({
            'filename': name,
            'timestamp': ts_str,
            'size': stat.st_size,
            'mtime': stat.st_mtime,
            'tenantId': pub.get('tenantId', ''),
            'projectId': pub.get('projectId', ''),
            'taskCount': task_count,
            'sourceCount': source_count,
        })
    return result


def _compare_versions(f1_name, f2_name):
    """对比两个版本的差异"""
    f1 = INPUT_DIR / f1_name
    f2 = INPUT_DIR / f2_name
    if not f1.exists() or not f2.exists():
        return {'error': '文件不存在'}

    r1 = PublicServiceReader(str(f1))
    r2 = PublicServiceReader(str(f2))

    p1 = r1.read_public_info()
    p2 = r2.read_public_info()
    s1 = r1.read_data_sources()
    s2 = r2.read_data_sources()
    t1 = r1.read_task_schedules()
    t2 = r2.read_task_schedules()
    c1 = r1.read_task_scripts()
    c2 = r2.read_task_scripts()

    def diff_dict(d1, d2):
        added = {k: v for k, v in d2.items() if k not in d1}
        removed = {k: v for k, v in d1.items() if k not in d2}
        changed = {k: (d1[k], d2[k]) for k in d1 if k in d2 and d1[k] != d2[k]}
        return {'added': added, 'removed': removed, 'changed': changed}

    def diff_task_list(l1, l2):
        n1 = {t.get('task_name',''): t for t in l1}
        n2 = {t.get('task_name',''): t for t in l2}
        return diff_dict(n1, n2)

    return {
        'publicInfo': diff_dict(p1, p2),
        'dataSources': diff_dict(dict(s1), dict(s2)),
        'taskSchedules': diff_dict(t1, t2),
        'taskScripts': diff_dict(c1, c2),
    }


@app.route('/api/versions', methods=['GET'])
def api_list_versions():
    try:
        return jsonify(_list_versions())
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/versions/compare', methods=['POST'])
def api_compare_versions():
    body = request.get_json() or {}
    f1 = body.get('file1', '')
    f2 = body.get('file2', '')
    if not f1 or not f2:
        return jsonify({'error': '请选择两个版本'}), 400
    try:
        return jsonify(_compare_versions(f1, f2))
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/versions/delete', methods=['POST'])
def api_delete_version():
    body = request.get_json() or {}
    filename = body.get('filename', '')
    if not filename:
        return jsonify({'error': '请指定文件名'}), 400
    f = INPUT_DIR / filename
    if not f.exists():
        return jsonify({'error': '文件不存在'}), 404
    try:
        f.unlink()
        return jsonify({'success': True, 'message': f'已删除 {filename}'})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ============================================================
# Routes — Page
# ============================================================

@app.route('/')
def index():
    return render_template('index.html')


# ============================================================
# Type Registries — 从 type_registry.json 加载，支持前端 UI 配置
# ============================================================

REGISTRY_FILE = WEBUI_DIR / 'type_registry.json'

# 内容构建器（lambda 不能序列化到 JSON，保留在此）
_SCRIPT_CONTENT_BUILDERS = {
    'data_sync': lambda sc: {
        'mappings': sc.get('mappings', sc.get('fields', [])),
    },
    'sql': lambda sc: {
        'sqlText': sc.get('sqlText', ''),
        'taskParams': sc.get('taskParams', ''),
    },
    'virtual_node': lambda sc: {},
}


def _load_registry():
    """从 JSON 文件加载类型注册表"""
    if REGISTRY_FILE.exists():
        with open(REGISTRY_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    # 默认值（首次运行时 JSON 不存在）
    return {
        'ds_types': {
            '1':  {'label': 'MySQL',      'template': {'dataSourceName': '', 'dataSourceType': 1,  'sourceIds': 1, 'dtCenterSourceId': 1, 'jdbc': 'jdbc:mysql://HOST:3306/DB?useUnicode=true&characterEncoding=utf8', 'username': 'root', 'password': ''}},
            '45': {'label': 'HDFS',       'template': {'dataSourceName': '', 'dataSourceType': 45, 'sourceIds': 1, 'dtCenterSourceId': 1, 'defaultFS': 'hdfs://ns1', 'hadoopConfig': '{}', 'path': '/user/hive/warehouse', 'fileType': 'orc'}},
            '3':  {'label': 'Oracle',     'template': {'dataSourceName': '', 'dataSourceType': 3,  'sourceIds': 1, 'dtCenterSourceId': 1, 'jdbc': 'jdbc:oracle:thin:@//HOST:1521/SERVICE', 'username': 'system', 'password': ''}},
            '4':  {'label': 'SQLServer',  'template': {'dataSourceName': '', 'dataSourceType': 4,  'sourceIds': 1, 'dtCenterSourceId': 1, 'jdbc': 'jdbc:sqlserver://HOST:1433;DatabaseName=DB', 'username': 'sa', 'password': ''}},
            '5':  {'label': 'PostgreSQL', 'template': {'dataSourceName': '', 'dataSourceType': 5,  'sourceIds': 1, 'dtCenterSourceId': 1, 'jdbc': 'jdbc:postgresql://HOST:5432/DB', 'username': 'postgres', 'password': ''}},
        },
        'script_formats': {
            'data_sync':    {'label': '数据同步', 'sections': ['script-datasync-section']},
            'sql':          {'label': 'SQL 任务', 'sections': ['script-sql-section']},
            'virtual_node': {'label': '虚节点',   'sections': ['script-virtual-section']},
        },
    }


def _save_registry(data):
    """保存注册表到 JSON 文件"""
    with open(REGISTRY_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

# ============================================================
# Helpers
# ============================================================

def _batch_dir(timestamp_str=None):
    """获取批次输出目录"""
    ts = timestamp_str or _current_batch_ts or datetime.now().strftime('%Y%m%d_%H%M%S')
    d = OUTPUT_ROOT / ts
    d.mkdir(parents=True, exist_ok=True)
    return d


def _ds_type_label(dt):
    registry = _load_registry()
    ds_types = registry.get('ds_types', {})
    try:
        entry = ds_types.get(str(int(dt)))
    except (ValueError, TypeError):
        # dt 非数字（异常数据），直接返回原值，避免 int() 崩溃
        return str(dt)
    return entry['label'] if entry else f'Type-{dt}'


def _script_format_label(fmt):
    registry = _load_registry()
    fmts = registry.get('script_formats', {})
    entry = fmts.get(fmt)
    return entry['label'] if entry else fmt


def _build_script_content(script):
    """根据脚本格式构建 content JSON（镜像前端 __SCRIPT_BUILDERS）"""
    fmt = script.get('format', 'empty')
    builder = _SCRIPT_CONTENT_BUILDERS.get(fmt)
    if builder:
        return builder(script)
    return {}


def _log_line(level, message):
    return f"data: {json.dumps({'level': level, 'message': message})}\n\n"


def _sse_stream(generator):
    for chunk in generator:
        yield chunk


def _run_subprocess(script_path, cwd):
    """Run a Python script and yield its stdout lines"""
    try:
        proc = subprocess.Popen(
            [sys.executable, script_path],
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        for line in proc.stdout:
            line = line.rstrip('\n')
            if line:
                yield line
        proc.wait()
        if proc.returncode != 0:
            yield f'[exit code: {proc.returncode}]'
    except Exception as e:
        yield f'执行异常: {str(e)}'




# ============================================================
# Routes — API: Load xlsx
# ============================================================

@app.route('/api/load/default', methods=['GET'])
def api_load_default():
    """页面初始化时自动加载输入文件/下最新的 *_publicService_info.xlsx"""
    xlsx = _find_latest_xlsx()
    if not xlsx:
        return jsonify({'error': '输入文件不存在，请先生成或上传'}), 404
    try:
        reader = PublicServiceReader(str(xlsx))
        return jsonify(_serialize_all(reader))
    except Exception as e:
        return jsonify({'error': f'解析失败: {str(e)}'}), 500

@app.route('/api/load', methods=['POST'])
def api_load():
    """
    上传 publicService_info.xlsx，解析 4 个 Sheet 返回 JSON
    """
    if 'file' not in request.files:
        return jsonify({'error': '未选择文件'}), 400

    file = request.files['file']
    if file.filename == '':
        return jsonify({'error': '文件名为空'}), 400

    if not file.filename.endswith('.xlsx'):
        return jsonify({'error': '仅支持 .xlsx 文件'}), 400

    try:
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix='.xlsx')
        file.save(tmp.name)
        tmp.close()

        reader = PublicServiceReader(tmp.name)
        result = _serialize_all(reader)

        # 保存到 输入文件/（带时间戳，失败不阻塞上传）
        try:
            INPUT_DIR.mkdir(parents=True, exist_ok=True)
            ts = datetime.now().strftime('%Y%m%d_%H%M%S')
            dest = INPUT_DIR / f'{ts}_publicService_info.xlsx'
            shutil.copyfile(tmp.name, str(dest))
        except PermissionError:
            print(f"Warning: 无法写入 {dest}（文件可能被 Excel 占用），请关闭 Excel 后重试")

        os.unlink(tmp.name)
        return jsonify(result)

    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': f'解析失败: {str(e)}'}), 500


def _serialize_all(reader):
    """将 PublicServiceReader 读取结果全部序列化"""
    return {
        'public_info': reader.read_public_info(),
        'data_sources': _serialize_data_sources(reader.read_data_sources()),
        'task_schedules': _serialize_schedules(reader.read_task_schedules()),
        'task_scripts': _serialize_scripts(reader.read_task_scripts()),
    }


def _serialize_data_sources(sources):
    result = []
    for name, ds in sources.items():
        result.append({
            'name': name,
            'type': ds.get('dataSourceType', 0),
            'type_label': _ds_type_label(ds.get('dataSourceType', 0)),
            'raw': ds.get('raw', {}),
        })
    return result


def _serialize_schedules(schedules):
    return [
        {
            'task_name': name,
            'task_type': cfg.get('task_type', '数据同步'),
            'dependency': cfg.get('dependency', '无'),
            'schedule_time': cfg.get('schedule_time', '00:00'),
            'schedule_type': cfg.get('schedule_type', '天'),
        }
        for name, cfg in schedules.items()
    ]


def _serialize_scripts(scripts):
    result = []
    for name, cfg in scripts.items():
        entry = {
            'task_name': name,
            'target_project': cfg.get('target_project', ''),
            'format': cfg.get('format', 'empty'),
        }
        if cfg['format'] == 'data_sync':
            entry['mappings'] = cfg.get('mappings', cfg.get('fields', []))
            entry['partition'] = cfg.get('partition', {})
            entry['is_new_format'] = cfg.get('is_new_format', False)
        elif cfg['format'] == 'virtual_node':
            pass  # 虚节点无脚本内容
        else:
            # 脚本类格式（sql / Shell / Python / SparkSql / HiveSql / FlinkSql / MySQL...）
            entry['sqlText'] = cfg.get('sqlText', '')
            entry['taskParams'] = cfg.get('taskParams', '')
        result.append(entry)
    return result


# ============================================================
# Routes — API: Migrate (外部中台迁移导入)
# ============================================================

def _detect_platform(raw):
    """根据原始导出 JSON 结构自动识别源平台"""
    # 海豚调度：数组（每元素含 taskDefinitionList）或对象含 workflowDefinition/taskDefinitionList
    if isinstance(raw, list):
        if raw and isinstance(raw[0], dict) and (
            'taskDefinitionList' in raw[0] or 'workflowDefinition' in raw[0]
        ):
            return 'dolphinscheduler'
    if isinstance(raw, dict):
        if 'taskDefinitionList' in raw or 'workflowDefinition' in raw:
            return 'dolphinscheduler'
        if 'nodes' in raw or 'project' in raw:
            return 'dataworks'
    return 'dolphinscheduler'  # 默认按海豚处理


@app.route('/api/migrate', methods=['POST'])
def api_migrate():
    """
    外部中台迁移入口：接收源平台导出 JSON，调用适配器转换为前端 STATE 格式。

    body: { "platform": "auto"|"dolphinscheduler"|"dataworks", "data": {...} }

    返回: { success, platform, meta, state: {public_info, data_sources,
            task_schedules, task_scripts}, warnings }
    """
    data = request.get_json(silent=True)
    if not data:
        return jsonify({'error': '请求体为空'}), 400

    raw = data.get('data')
    platform = (data.get('platform') or 'auto').lower()

    if not raw:
        return jsonify({'error': '缺少 data 字段（源平台导出 JSON）'}), 400

    try:
        # 确保能 import adapter 模块（惰性导入，避免影响启动）
        if str(TRANSFER_DIR) not in sys.path:
            sys.path.insert(0, str(TRANSFER_DIR))

        from adapter.adapters.dolphinscheduler_adapter import DolphinSchedulerAdapter
        from adapter.adapters.dataworks_adapter import DataWorksAdapter
        from adapter.excel_generator import ir_to_state

        if platform == 'auto':
            platform = _detect_platform(raw)

        if platform == 'dolphinscheduler':
            adapter = DolphinSchedulerAdapter()
        elif platform == 'dataworks':
            adapter = DataWorksAdapter()
        else:
            return jsonify({'error': f'不支持的平台: {platform}（可选 dolphinscheduler / dataworks）'}), 400

        project = adapter.convert(raw)
        state = ir_to_state(project)

        return jsonify({
            'success': True,
            'platform': platform,
            'meta': project.meta,
            'state': state,
            'warnings': getattr(adapter, 'warnings', []),
        })

    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': f'迁移失败: {str(e)}'}), 500


# ============================================================
# Routes — API: Preview (配置预览)
# ============================================================

@app.route('/api/preview', methods=['POST'])
def api_preview():
    """
    接收前端当前的配置 JSON，返回结构化的预览摘要
    """
    data = request.get_json()
    if not data:
        return jsonify({'error': '请求体为空'}), 400

    preview = {
        'public_info': _preview_public_info(data.get('public_info', {})),
        'data_sources': _preview_data_sources(data.get('data_sources', [])),
        'task_schedules': _preview_task_schedules(data.get('task_schedules', [])),
        'task_scripts': _preview_task_scripts(data.get('task_scripts', [])),
        'summary': {},
    }

    # 汇总统计
    preview['summary'] = {
        '参数数量': len(data.get('public_info', {})),
        '数据源数量': len(data.get('data_sources', [])),
        '任务数量': len(data.get('task_schedules', [])),
        '脚本数量': len(data.get('task_scripts', [])),
        '数据同步任务数': sum(1 for s in data.get('task_schedules', []) if s.get('task_type') == '数据同步'),
        '虚节点数': sum(1 for s in data.get('task_schedules', []) if s.get('task_type') == '虚节点'),
        'SQL任务数': sum(1 for s in data.get('task_schedules', []) if s.get('task_type') not in ['数据同步', '虚节点']),
    }

    return jsonify(preview)


def _preview_public_info(pub_info):
    return [
        {'key': k, 'value': v}
        for k, v in pub_info.items()
    ]


def _preview_data_sources(data_sources):
    return [
        {
            '名称': ds.get('name', ''),
            '类型': _ds_type_label(ds.get('type', 1)),
            'JSON字段数': len(ds.get('raw', {})),
            '关键字段': list(ds.get('raw', {}).keys())[:8],
        }
        for ds in data_sources
    ]


def _preview_task_schedules(schedules):
    return [
        {
            '任务名称': s.get('task_name', ''),
            '任务类型': s.get('task_type', ''),
            '上游依赖': s.get('dependency', '无'),
            '调度': f"{s.get('schedule_type', '天')} / {s.get('schedule_time', '00:00')}",
        }
        for s in schedules
    ]


def _preview_task_scripts(scripts):
    result = []
    for s in scripts:
        entry = {
            '任务名称': s.get('task_name', ''),
            '目标项目': s.get('target_project', ''),
            '格式': _script_format_label(s.get('format')),
        }
        if s.get('format') == 'data_sync':
            entry['字段数'] = len(s.get('fields', []))
            entry['新格式'] = s.get('is_new_format', False)
        elif s.get('format') == 'sql':
            entry['SQL长度'] = len(s.get('sqlText', ''))
        result.append(entry)
    return result


# ============================================================
# Routes — API: Generate xlsx
# ============================================================

@app.route('/api/generate', methods=['POST'])
def api_generate():
    """
    接收 4 个 Sheet 的 JSON 数据，生成 publicService_info.xlsx
    输出到 输入文件/publicService_info.xlsx（供后续脚本使用，不打包）
    """

    data = request.get_json()
    if not data:
        return jsonify({'error': '请求体为空'}), 400

    try:
        import openpyxl
        from openpyxl.utils import get_column_letter

        wb = openpyxl.Workbook()
        wb.remove(wb.active)

        # --- Sheet 1: 数栈初始化 ---
        ws1 = wb.create_sheet('1-数栈初始化')
        public_info = data.get('public_info', {})
        if public_info:
            headers = list(public_info.keys())
            ws1.append(headers)
            ws1.append([public_info.get(h, '') for h in headers])
        else:
            ws1.append(['tenantId', 'projectId', 'nodePid', 'yarnResourceName'])
            ws1.append(['', '', '', ''])

        # --- Sheet 2: 数据源初始化 ---
        ws2 = wb.create_sheet('2-数据源初始化')
        ws2.append(['数据源名称', '数据源类型', '内容'])
        for ds in data.get('data_sources', []):
            raw = ds.get('raw', {})
            ds_type_str = _ds_type_label(ds.get('type', 1))
            ws2.append([ds.get('name', ''), ds_type_str, json.dumps(raw, ensure_ascii=False)])

        # --- Sheet 3: 任务列表清单 ---
        ws3 = wb.create_sheet('3-任务列表清单')
        ws3.append(['任务名称', '任务类型', '上游依赖', '调度时间', '调度类型'])
        for sched in data.get('task_schedules', []):
            ws3.append([
                sched.get('task_name', ''),
                sched.get('task_type', '数据同步'),
                sched.get('dependency', '无'),
                sched.get('schedule_time', '00:00'),
                sched.get('schedule_type', '天'),
            ])

        # --- Sheet 4: 任务脚本清单 ---
        ws4 = wb.create_sheet('4-任务脚本清单')
        # 3列格式（与桌面版一致）：任务名称 | 目标项目 | 脚本内容
        ws4.append(['任务名称', '目标项目', '脚本内容'])
        
        # 构建数据源名称 → schema 映射（从 JDBC URL 提取库名）
        ds_schema_map = {}
        for ds in data.get('data_sources', []):
            raw = ds.get('raw', {})
            jdbc = raw.get('jdbc', '')
            if jdbc and '://' in jdbc:
                schema = jdbc.rstrip('/').split('/')[-1].split('?')[0]
            else:
                schema = ds.get('name', '')
            ds_schema_map[ds.get('name', '')] = schema
        
        for script in data.get('task_scripts', []):
            fmt = script.get('format', '')
            content = {}
            if fmt == 'data_sync':
                mappings = script.get('mappings', script.get('fields', []))
                # 为每条 mapping 补充 源库/目标库
                for m in mappings:
                    if '源库' not in m:
                        m['源库'] = ds_schema_map.get(m.get('源名称', ''), '')
                    if '目标库' not in m:
                        m['目标库'] = ds_schema_map.get(m.get('目标名称', ''), '')
                content = {'mappings': mappings} if script.get('is_new_format', True) else {'fields': mappings}
                # 分区字段（Hive/HDFS 目标，与 read_task_scripts 约定 key=分区字段）
                if script.get('partition'):
                    content['分区字段'] = script.get('partition')
            elif fmt == 'sql' or fmt in ('Shell', 'Python', 'PySpark', 'SparkSql', 'HiveSql', 'FlinkSql', 'MySQL', 'Spark', 'Flink'):
                # 脚本类格式（sql / Shell / Python / SparkSql / HiveSql / FlinkSql / MySQL...）共用 sqlText 结构
                content = {
                    'sqlText': script.get('sqlText', ''),
                    'taskParams': script.get('taskParams', ''),
                }
            elif fmt == 'virtual_node':
                content = {}
            ws4.append([
                script.get('task_name', ''),
                script.get('target_project', ''),
                json.dumps(content, ensure_ascii=False) if content else '{}',
            ])

        # 设置列宽
        for ws in [ws1, ws2, ws3, ws4]:
            for col_idx, col_cells in enumerate(ws.columns, 1):
                max_len = 0
                for cell in col_cells:
                    val = str(cell.value or '')
                    if col_idx == 3 and ws.title in ['2-数据源初始化', '4-任务脚本清单']:
                        max_len = 80
                        break
                    max_len = max(max_len, min(len(val), 60))
                ws.column_dimensions[get_column_letter(col_idx)].width = max_len + 4


        # 保存到 输入文件/ 供脚本读取（带时间戳）
        INPUT_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f'{ts}_publicService_info.xlsx'
        latest_path = INPUT_DIR / filename
        try:
            wb.save(str(latest_path))
        except PermissionError:
            return jsonify({
                'error': '文件被 Excel 占用，请关闭 Excel 后重试',
                'path': str(latest_path),
            }), 423

        return jsonify({
            'success': True,
            'path': str(latest_path),
            'filename': filename,
            'message': f'Excel 已生成到 输入文件/{filename}',
        })

    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': f'生成失败: {str(e)}'}), 500


# ============================================================
# Routes — API: Fetch Tenants / Projects (from query_mysql.py logic)
# ============================================================

import pymysql
from sqlite_cache import init_db, get_cache, set_cache, invalidate as cache_invalidate

def _mysql_connect(database):
    """统一从 db_config.json 创建 MySQL 连接"""
    cfg = _load_db_config()
    return pymysql.connect(
        host=cfg.get('host', '127.0.0.1'), port=cfg.get('port', 3306),
        user=cfg.get('user', 'root'), password=cfg.get('password', ''),
        database=database, charset="utf8mb4",
    )


def _fetch_tenants_from_db():
    """从 dt_pub_service.uic_tenant 获取租户列表"""
    conn = _mysql_connect("dt_pub_service")
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT id, tenant_name FROM uic_tenant WHERE is_deleted='N'")
        rows = cursor.fetchall()
        return [{"tenantId": r[0], "tenantName": r[1]} for r in rows]
    finally:
        conn.close()


def _fetch_projects_from_mysql(tenant_id=None):
    """从 MySQL ide.rdos_project 表获取项目列表"""
    conn = _mysql_connect("ide")
    try:
        cursor = conn.cursor()
        if tenant_id:
            cursor.execute(
                "SELECT id, tenant_id, project_name FROM rdos_project WHERE is_deleted=0 AND tenant_id=%s",
                (tenant_id,),
            )
        else:
            cursor.execute("SELECT id, tenant_id, project_name FROM rdos_project WHERE is_deleted=0")
        rows = cursor.fetchall()
        return [
            {"projectId": r[0], "tenantId": r[1], "projectName": r[2]}
            for r in rows
        ]
    finally:
        conn.close()


def _fetch_catalogue_from_mysql(tenant_id, project_id):
    """从 ide.rdos_batch_catalogue 获取任务目录列表"""
    conn = _mysql_connect("ide")
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id, node_name, node_pid FROM rdos_batch_catalogue "
            "WHERE is_deleted=0 AND catalogue_type=0 "
            "AND tenant_id=%s AND project_id=%s "
            "AND node_pid IN (SELECT id FROM rdos_batch_catalogue WHERE node_name='任务开发')",
            (tenant_id, project_id),
        )
        rows = cursor.fetchall()
        return [{"id": r[0], "nodeName": r[1], "nodePid": r[2]} for r in rows]
    finally:
        conn.close()



# ============================================================
# DB Config — 可配置的数据库连接信息
# ============================================================
DB_CONFIG_FILE = WEBUI_DIR / 'db_config.json'


def _load_db_config() -> dict:
    if DB_CONFIG_FILE.exists():
        with open(DB_CONFIG_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {"host": "", "port": 3306, "user": "", "password": ""}


@app.route('/api/db-config', methods=['GET'])
def api_get_db_config():
    return jsonify(_load_db_config())


@app.route('/api/db-config', methods=['POST'])
def api_save_db_config():
    config = request.get_json() or {}
    with open(DB_CONFIG_FILE, 'w', encoding='utf-8') as f:
        json.dump({
            "host": config.get('host', ''),
            "port": int(config.get('port', 3306)),
            "user": config.get('user', ''),
            "password": config.get('password', ''),
        }, f, ensure_ascii=False, indent=2)
    return jsonify({'success': True, 'message': '数据库配置已保存'})


@app.route('/api/fetch/datasource', methods=['POST'])
def api_fetch_datasource():
    """根据 tenantId/projectId 从源 MySQL 获取数据源配置"""
    from fetch_datasource import fetch_datasources

    body = request.get_json() or {}
    tenant_id = int(body.get('tenantId', 0))
    project_id = int(body.get('projectId', 0))
    cfg = _load_db_config()

    if not tenant_id or not project_id:
        return jsonify({'error': 'tenantId 和 projectId 不能为空'}), 400
    if not cfg.get('host'):
        return jsonify({'error': '请先配置数据库连接信息'}), 400

    try:
        sources = fetch_datasources(tenant_id, project_id, cfg['host'], cfg['port'],
                                    cfg['user'], cfg['password'])
        return jsonify({'data_sources': sources})
    except Exception as e:
        import traceback; traceback.print_exc()
        return jsonify({'error': str(e)}), 500

@app.route('/api/fetch/tenants', methods=['GET'])
def api_fetch_tenants():
    try:
        refresh = request.args.get('refresh', '') == '1'
        if refresh:
            cache_invalidate('tenants')
        tenants = get_cache('tenants')
        if tenants is None:
            tenants = _fetch_tenants_from_db()
            set_cache('tenants', tenants)
        return jsonify(tenants)
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': f'获取租户失败: {str(e)}'}), 500


@app.route('/api/fetch/projects', methods=['GET'])
def api_fetch_projects():
    try:
        tenant_id = request.args.get('tenantId') or request.args.get('tenant_id', '')
        cache_key = 'projects_' + (tenant_id or 'all')
        projects = get_cache(cache_key)
        if projects is None:
            projects = _fetch_projects_from_mysql(tenant_id) if tenant_id else _fetch_projects_from_mysql()
            set_cache(cache_key, projects)
        return jsonify(projects)
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': f'获取项目失败: {str(e)}'}), 500


@app.route('/api/fetch/catalogue', methods=['GET'])
def api_fetch_catalogue():
    try:
        tenant_id = request.args.get('tenantId', '')
        project_id = request.args.get('projectId', '')
        if not tenant_id or not project_id:
            return jsonify({'error': 'tenantId 和 projectId 不能为空'}), 400
        cache_key = f'catalogue_{tenant_id}_{project_id}'
        catalogues = get_cache(cache_key)
        if catalogues is None:
            catalogues = _fetch_catalogue_from_mysql(tenant_id, project_id)
            set_cache(cache_key, catalogues)
        return jsonify(catalogues)
    except Exception as e:
        traceback.print_exc()
        return jsonify({'error': f'获取任务目录失败: {str(e)}'}), 500


# ============================================================
# Routes — API: Run Pipeline
# ============================================================

@app.route('/api/fetch/columns', methods=['POST'])
def api_fetch_columns():
    """获取源平台脚本信息 → 委托 fetch_source_columns.py"""
    from fetch_source_columns import fetch

    body = request.get_json() or {}
    host = body.get('host', '').strip()
    user = body.get('user', '').strip()
    password = body.get('password', '')
    database = body.get('database', '').strip()
    port = int(body.get('port', 3306))
    sql = body.get('sql', '').strip()

    if not all([host, user, database, sql]):
        return jsonify({'error': 'host/user/database/sql 不能为空'}), 400

    try:
        result = fetch(host, user, password, database, port, sql)
        return jsonify(result)
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/run', methods=['POST'])
def api_run():
    """
    执行完整流水线：generate_config → generate_sql_config → assemble_sync_package
    支持前端通过 batch_name 指定目录名，version_file 指定版本文件
    返回 SSE 日志流
    """
    global _current_batch_ts

    body = request.get_json(silent=True) or {}
    custom_batch = body.get('batch_name', '').strip()
    version_file = body.get('version_file', '').strip()

    def generate():
        nonlocal custom_batch
        try:
            yield _log_line('info', '========== TransferData2 流水线开始执行 ==========\n')

            # 版本文件优先，否则取最新
            if version_file:
                xlsx_path = INPUT_DIR / version_file
                if not xlsx_path.exists():
                    yield _log_line('error', f'指定的版本文件不存在: {version_file}\n')
                    return
                yield _log_line('info', f'使用指定版本: {version_file}\n')
            else:
                xlsx_path = _find_latest_xlsx()
                if not xlsx_path:
                    yield _log_line('error', '输入文件不存在，请先生成或上传\n')
                    return
                yield _log_line('info', f'读取输入文件: {xlsx_path.name}\n')

            # 确定批次目录
            if custom_batch:
                batch_ts = custom_batch
            else:
                batch_ts = _current_batch_ts or datetime.now().strftime('%Y%m%d_%H%M%S')
            batch_dir = _batch_dir(batch_ts)
            yield _log_line('info', f'输出目录: output/{batch_ts}/\n')

            # Step 1: 读取调度配置
            yield _log_line('info', '步骤 1: 读取任务调度配置...\n')
            reader = PublicServiceReader(str(xlsx_path))
            schedules = reader.read_task_schedules()
            task_scripts = reader.read_task_scripts()

            if not schedules:
                yield _log_line('error', '错误: 未读取到任何任务配置\n')
                return

            sync_tasks = []
            sql_tasks = []
            for tname, cfg in schedules.items():
                tt = cfg.get('task_type', '')
                # 与 scripts/run_transfer_data2.py classify_tasks 保持一致：
                # 数据同步/虚节点 → sync；脚本类（spark/flink/odps/hive/sql/python/shell）→ script
                if tt in ['数据同步', '虚节点']:
                    sync_tasks.append(tname)
                elif any(k in tt.lower() for k in ['spark', 'flink', 'odps', 'hive', 'sql', 'python', 'shell']):
                    sql_tasks.append(tname)
                else:
                    sync_tasks.append(tname)

            yield _log_line('info', f'  数据同步+虚节点: {len(sync_tasks)} 个 — {sync_tasks}\n')
            yield _log_line('info', f'  SQL 任务: {len(sql_tasks)} 个 — {sql_tasks}\n')

            # Step 2: AssembleSyncJson
            sync_script = TRANSFER_DIR / 'AssembleSyncJson' / 'scripts' / 'generate_config.py'
            if sync_tasks and sync_script.exists():
                yield _log_line('info', '\n步骤 2: 执行 AssembleSyncJson...\n')
                for line in _run_subprocess(str(sync_script), TRANSFER_DIR):
                    yield _log_line('output', line)
            elif sync_tasks:
                yield _log_line('warning', f'跳过: 找不到 {sync_script}\n')

            # Step 3: AssembleScriptJson
            sql_script = TRANSFER_DIR / 'AssembleScriptJson' / 'scripts' / 'generate_sql_config.py'
            if sql_tasks and sql_script.exists():
                yield _log_line('info', '\n步骤 3: 执行 AssembleScriptJson...\n')
                for line in _run_subprocess(str(sql_script), TRANSFER_DIR):
                    yield _log_line('output', line)
            elif sql_tasks:
                yield _log_line('warning', f'跳过: 找不到 {sql_script}\n')

            # Step 4: AssembleSyncReleasePackage
            pkg_script = TRANSFER_DIR / 'AssembleSyncReleasePackage' / 'scripts' / 'assemble_sync_package.py'
            if pkg_script.exists():
                yield _log_line('info', '\n步骤 4: 执行 AssembleSyncReleasePackage...\n')
                for line in _run_subprocess(str(pkg_script), TRANSFER_DIR):
                    yield _log_line('output', line)
            else:
                yield _log_line('error', f'找不到: {pkg_script}\n')

            # Step 5: 移动发布包到 output/{timestamp}/
            # 发布包可能生成在项目目录或桌面（AssembleSyncReleasePackage 的 OUTPUT_BASE 跨平台逻辑），两个位置都扫描
            # 注意：跨盘（C: 桌面 → E: output）shutil.move 内部会删除源目录，可能触发环境安全删除限制，
            #       故改用 copytree 复制 + 源目录容错清理（清理失败仅告警，不中断流水线）
            yield _log_line('info', '\n步骤 5: 整理输出产物...\n')
            moved = 0
            candidates = [TRANSFER_DIR, _desktop_dir()]
            seen_dirs = set()
            for base in candidates:
                if not base.exists():
                    continue
                for d in sorted(base.iterdir()):
                    if d.is_dir() and d.name.startswith('sync_package_') and str(d) not in seen_dirs:
                        seen_dirs.add(str(d))
                        dest = batch_dir / d.name
                        try:
                            if dest.exists():
                                # 避免 rmtree（可能触发安全删除限制）：将旧目录改名为备份
                                backup = batch_dir / (d.name + '.old')
                                if backup.exists():
                                    backup = batch_dir / (d.name + f'.old.{datetime.now().strftime("%H%M%S")}')
                                os.rename(str(dest), str(backup))
                            shutil.copytree(str(d), str(dest))
                            yield _log_line('info', f'  已复制: {d.name} → output/{batch_ts}/{d.name}\n')
                            moved += 1
                            # 源目录容错清理：删除失败仅告警（桌面可能因安全限制无法删除，保留不中断）
                            try:
                                shutil.rmtree(str(d))
                                yield _log_line('info', f'  已清理源目录: {d.name}\n')
                            except Exception as e:
                                yield _log_line('warning', f'  源目录保留（清理失败）: {d.name} — {str(e)[:120]}\n')
                        except Exception as e:
                            yield _log_line('warning', f'  复制 {d.name} 失败: {str(e)[:150]}\n')

            if moved == 0:
                yield _log_line('warning', '  未找到发布包目录 (sync_package_*)\n')

            # 列出最终产物
            yield _log_line('info', '\n--- 产物清单 ---\n')
            for f in sorted(batch_dir.rglob('*')):
                if f.is_file():
                    rel = f.relative_to(batch_dir)
                    size = f.stat().st_size
                    yield _log_line('output', f'  {rel}  ({size:,} bytes)\n')

            yield _log_line('success', f'\n========== 流水线执行完成 → output/{batch_ts}/ ==========\n')

        except Exception as e:
            yield _log_line('error', f'\n流水线执行异常: {str(e)}\n')
            traceback.print_exc()

    return Response(
        _sse_stream(generate()),
        mimetype='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'Connection': 'keep-alive',
            'X-Accel-Buffering': 'no',
        }
    )


# ============================================================
# Routes — API: Download & List
# ============================================================

@app.route('/api/download')
def api_download_query():
    """通过 query string 下载指定路径的文件"""
    file_path_str = request.args.get('path', '')
    if not file_path_str:
        return jsonify({'error': '缺少 path 参数'}), 400
    file_path = Path(file_path_str)
    if not file_path.exists():
        return jsonify({'error': '文件不存在'}), 404
    return send_file(str(file_path), as_attachment=True, download_name=file_path.name)

@app.route('/api/download/<path:filename>')
def api_download(filename):
    """下载生成的文件（支持 output/ 子路径）"""
    # 先尝试 output/ 下的批次目录
    for batch_dir in sorted(OUTPUT_ROOT.iterdir(), reverse=True):
        if not batch_dir.is_dir():
            continue
        file_path = batch_dir / filename
        if file_path.exists():
            return send_file(str(file_path), as_attachment=True)
        # 也尝试子目录
        for sub in batch_dir.rglob(filename):
            if sub.is_file():
                return send_file(str(sub), as_attachment=True)

    # 回退到 输入文件/
    file_path = INPUT_DIR / filename
    if file_path.exists():
        return send_file(str(file_path), as_attachment=True)

    return jsonify({'error': f'文件不存在: {filename}'}), 404


@app.route('/api/list-outputs')
def api_list_outputs():
    """列出所有批次输出目录及其内容"""
    batches = []

    if OUTPUT_ROOT.exists():
        for batch_dir in sorted(OUTPUT_ROOT.iterdir(), reverse=True):
            if not batch_dir.is_dir():
                continue
            files = []
            for f in sorted(batch_dir.rglob('*')):
                if f.is_file():
                    files.append({
                        'name': str(f.relative_to(batch_dir)),
                        'size': f.stat().st_size,
                    })
            batches.append({
                'batch': batch_dir.name,
                'files': files,
            })

    # 也列出 输入文件/ 中的文件
    legacy_files = []
    if INPUT_DIR.exists():
        for f in sorted(INPUT_DIR.iterdir()):
            if f.is_file():
                legacy_files.append({
                    'name': f'输入文件/{f.name}',
                    'size': f.stat().st_size,
                })

    return jsonify({
        'batches': batches,
        'legacy_files': legacy_files,
    })


# ============================================================
# Routes — API: 远程数据获取（代理 DTStack 接口）
# ============================================================
# Routes — API: 模板文件下载 & 上传（输入文件目录）
# ============================================================

@app.route('/api/template/download', methods=['GET'])
def api_template_download():
    """下载 publicService_info.xlsx 模板"""
    file_path = INPUT_DIR / 'publicService_info.xlsx'
    if not file_path.exists():
        return jsonify({'error': '模板文件不存在，请先生成或上传'}), 404
    return send_file(str(file_path), as_attachment=True, download_name='publicService_info.xlsx')

@app.route('/api/template/upload', methods=['POST'])
def api_template_upload():
    """上传新模板：先删除旧的 publicService_info.xlsx，再保存新的"""
    if 'file' not in request.files:
        return jsonify({'error': '未选择文件'}), 400
    file = request.files['file']
    if not file.filename or not file.filename.endswith('.xlsx'):
        return jsonify({'error': '请上传 .xlsx 文件'}), 400

    INPUT_DIR.mkdir(parents=True, exist_ok=True)
    target = INPUT_DIR / 'publicService_info.xlsx'

    # 删除旧文件
    if target.exists():
        target.unlink()

    file.save(str(target))
    return jsonify({'success': True, 'filename': 'publicService_info.xlsx'})


# ============================================================
# Routes — API: Type Registry CRUD (类型注册表管理)
# ============================================================

@app.route('/api/registry', methods=['GET'])
def api_get_registry():
    """获取完整类型注册表(供前端初始化)"""
    try:
        return jsonify(_load_registry())
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/registry/ds-types', methods=['POST'])
def api_add_ds_type():
    """新增数据源类型 { id: int, label: str, template: dict }"""
    data = request.get_json()
    if not data:
        return jsonify({'error': '请求体为空'}), 400

    type_id = str(data.get('id', ''))
    label = data.get('label', '').strip()
    template = data.get('template', {})

    if not type_id or not label:
        return jsonify({'error': 'id 和 label 不能为空'}), 400

    registry = _load_registry()
    ds_types = registry.setdefault('ds_types', {})

    if type_id in ds_types:
        return jsonify({'error': f'类型 ID {type_id} 已存在，请先删除再添加'}), 409

    ds_types[type_id] = {'label': label, 'template': template}
    _save_registry(registry)
    return jsonify({'success': True, 'message': f'已添加数据源类型 {type_id}: {label}'})


@app.route('/api/registry/ds-types/<type_id>', methods=['DELETE'])
def api_delete_ds_type(type_id):
    """删除数据源类型"""
    registry = _load_registry()
    ds_types = registry.get('ds_types', {})

    if type_id not in ds_types:
        return jsonify({'error': f'类型 ID {type_id} 不存在'}), 404

    label = ds_types[type_id]['label']
    del ds_types[type_id]
    _save_registry(registry)
    return jsonify({'success': True, 'message': f'已删除数据源类型 {type_id}: {label}'})


@app.route('/api/registry/ds-types/<type_id>', methods=['PUT'])
def api_update_ds_type(type_id):
    """更新数据源类型 { label: str, template: dict }"""
    data = request.get_json()
    if not data:
        return jsonify({'error': '请求体为空'}), 400

    registry = _load_registry()
    ds_types = registry.get('ds_types', {})

    if type_id not in ds_types:
        return jsonify({'error': f'类型 ID {type_id} 不存在'}), 404

    label = data.get('label', '').strip()
    template = data.get('template')

    if not label:
        return jsonify({'error': 'label 不能为空'}), 400

    ds_types[type_id]['label'] = label
    if template is not None:
        ds_types[type_id]['template'] = template

    _save_registry(registry)
    return jsonify({'success': True, 'message': f'已更新数据源类型 {type_id}: {label}'})


@app.route('/api/registry/script-formats', methods=['POST'])
def api_add_script_format():
    """新增任务格式 { id: str, label: str, sections: [str] }"""
    data = request.get_json()
    if not data:
        return jsonify({'error': '请求体为空'}), 400

    fmt_id = data.get('id', '').strip()
    label = data.get('label', '').strip()
    sections = data.get('sections', [])

    if not fmt_id or not label:
        return jsonify({'error': 'id 和 label 不能为空'}), 400
    if not sections:
        return jsonify({'error': 'sections 不能为空（至少需要一个表单分区 ID）'}), 400

    registry = _load_registry()
    fmts = registry.setdefault('script_formats', {})

    if fmt_id in fmts:
        return jsonify({'error': f'格式 ID {fmt_id} 已存在，请先删除再添加'}), 409

    fmts[fmt_id] = {'label': label, 'sections': sections}
    _save_registry(registry)
    return jsonify({'success': True, 'message': f'已添加任务格式 {fmt_id}: {label}'})


@app.route('/api/registry/script-formats/<fmt_id>', methods=['DELETE'])
def api_delete_script_format(fmt_id):
    """删除任务格式"""
    registry = _load_registry()
    fmts = registry.get('script_formats', {})

    if fmt_id not in fmts:
        return jsonify({'error': f'格式 ID {fmt_id} 不存在'}), 404

    label = fmts[fmt_id]['label']
    del fmts[fmt_id]
    _save_registry(registry)
    return jsonify({'success': True, 'message': f'已删除任务格式 {fmt_id}: {label}'})


@app.route('/api/registry/script-formats/<fmt_id>', methods=['PUT'])
def api_update_script_format(fmt_id):
    """更新任务格式 { label: str, sections: [str] }"""
    data = request.get_json()
    if not data:
        return jsonify({'error': '请求体为空'}), 400

    registry = _load_registry()
    fmts = registry.get('script_formats', {})

    if fmt_id not in fmts:
        return jsonify({'error': f'格式 ID {fmt_id} 不存在'}), 404

    label = data.get('label', '').strip()
    sections = data.get('sections')

    if not label:
        return jsonify({'error': 'label 不能为空'}), 400
    if sections is not None and not sections:
        return jsonify({'error': 'sections 不能为空（至少需要一个表单分区 ID）'}), 400

    fmts[fmt_id]['label'] = label
    if sections is not None:
        fmts[fmt_id]['sections'] = sections

    _save_registry(registry)
    return jsonify({'success': True, 'message': f'已更新任务格式 {fmt_id}: {label}'})


# ============================================================
# Main
# ============================================================

if __name__ == '__main__':
    init_db()
    print("=" * 52)
    print("  TransferData2 Web UI")
    print("  http://localhost:5000")
    print("=" * 52)
    app.config['TEMPLATES_AUTO_RELOAD'] = True
    app.run(host='0.0.0.0', port=5000, debug=False)
