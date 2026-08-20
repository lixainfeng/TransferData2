# TransferData2 Web UI — 使用说明

## 概述

Web UI 是一个基于 Flask 的本地 Web 配置编辑器，用于可视化配置 DTStack 批量任务发布包所需的 4 类信息，
一键生成 `publicService_info.xlsx` 并执行完整流水线（AssembleSyncJson → AssembleScriptJson → AssembleSyncReleasePackage）。

## 目录结构

```
webui/
├── app.py                        # Flask 后端（API 路由、Excel 生成、流水线执行）
├── requirements.txt              # Python 依赖（flask, openpyxl）
├── templates/
│   └── index.html                # 主页面（4 Tab + 预览弹窗 + 日志面板）
├── static/
│   ├── css/style.css             # 统一样式（含 Handsontable、预览弹窗样式）
│   └── js/app.js                 # 前端逻辑（Tab 切换、Handsontable、预览、API 通信）
├── scripts/
│   ├── auto_fetch_params/        # [预留] 数栈参数自动获取脚本
│   │   └── README.md
│   └── auto_fetch_datasource/    # [预留] 数据源 JSON 自动获取脚本
│       └── README.md
└── README.md                     # 本文档
```

## 启动方式

```bash
# 1. 进入项目目录
cd /path/to/TransferData2

# 2. 安装依赖（首次）
pip install flask openpyxl

# 3. 启动 Web UI
python webui/app.py

# 4. 打开浏览器访问
# http://localhost:5000
```

## 4 个 Tab 页说明

### Tab 1 — 数栈初始化

配置 DTStack 全局公共参数（tenantId、projectId、nodePid 等）。

- **编辑方式**：动态 Key-Value 表单，点击 `+ Add Parameter` 新增键值对
- **后续计划**：通过 `scripts/auto_fetch_params/` 脚本自动获取，目录已预留
- **输出映射**：对应 `publicService_info.xlsx` 的 Sheet `1-数栈初始化`

### Tab 2 — 数据源

配置数据源连接信息（MySQL、HDFS 等）。

- **编辑方式**：左侧列表选择已有数据源，右侧编辑名称/类型/JSON 内容
- **模板按钮**：提供 MySQL 和 HDFS 模板，快速填充 JSON 骨架
- **获取数据源**：选择租户/项目后点击「获取数据源」按钮，通过 `/api/fetch/datasource` 从源数据库（`rdos_datasource`）拉取真实数据源配置
- **获取 JSON**：填写名称+类型后点击「获取 JSON」按钮，根据类型模板生成 JSON 骨架（`autoFetchDsContent()`，本地模板生成）
- **输出映射**：对应 Sheet `2-数据源初始化` 的「数据源名称」「数据源类型」「内容」三列

### Tab 3 — 任务调度

配置每个任务的类型、上游依赖和调度时间。

- **编辑方式**：**Handsontable 类 Excel 编辑器**
  - 双击单元格直接编辑
  - 任务类型、调度类型支持下拉选择（autocomplete）
  - 支持 Ctrl+C/V 复制粘贴
  - 右键菜单「删除此行」
  - 空行输入自动新增任务
  - 点击 `+ Add Row` 追加新行
- **数据同步**：修改后自动同步到 STATE，无需手动保存
- **输出映射**：对应 Sheet `3-任务列表清单`

### Tab 4 — 任务脚本

配置每个任务的执行脚本（数据同步的字段映射 或 SQL 语句）。

- **编辑方式**：左侧列表选择任务，右侧编辑名称/项目/格式/内容
- **两种格式**：
  - **数据同步**：填写 fields 字段映射 JSON、分区配置、新/旧格式切换
  - **SQL 任务**：填写 sqlText 和 taskParams
- **模板按钮**：提供「Data Sync 新格式」「Data Sync 旧格式」「SQL Template」三种
- **输出映射**：对应 Sheet `4-任务脚本清单`

## 操作流程

```
┌─────────────────────────────────────────────────────────────┐
│  1. 在 4 个 Tab 中编辑配置                                    │
│  2. 可选：点击「Preview」查看即将打包的配置预览                  │
│  3. 点击「Generate xlsx」→ 弹出预览确认 → 生成 Excel          │
│     → 产物写入 输入文件/{timestamp}_publicService_info.xlsx   │
│  4. 点击「Execute Pipeline」→ 弹出预览确认 → 执行完整流水线    │
│     → 发布包整理到 output/{timestamp}/ 目录下                 │
│  5. 底部日志面板实时显示执行进度                                │
└─────────────────────────────────────────────────────────────┘
```

## 输出目录结构

**Excel 配置**：`Generate xlsx` 生成的配置文件写入 `输入文件/{timestamp}_publicService_info.xlsx`（供下游脚本读取）。

**发布包**：`Execute Pipeline` 执行后，发布包先输出到桌面 `C:/Users/67461/Desktop/sync_package_*`（桌面不可达时回退到 TransferData2/ 目录），再被整理到 `TransferData2/output/` 下每批次一个时间戳子目录：

```
output/
├── 20260612_143000/
│   └── sync_package_20260612_143000/     # DTStack 发布包
│       ├── package.json
│       ├── task_catalogue.json
│       ├── task.xls
│       └── tasks/*.json
├── 20260612_153000/
│   └── sync_package_20260612_153000/
└── ...
```

> **兼容说明**：`输入文件/publicService_info.xlsx`（或带时间戳版本）为配置文件主产物，供 AssembleSyncJson / AssembleScriptJson / AssembleSyncReleasePackage 读取。

## 预留功能说明

### auto_fetch_params — 数栈参数自动获取

- **位置**：`webui/scripts/auto_fetch_params/`
- **用途**：自动从 DTStack 平台获取 tenantId、projectId 等初始化参数
- **当前状态**：目录已创建，README 已写好接口约定，待后续开发
- **集成方式**：Tab 1 页面将增加「自动获取」按钮，点击后调用脚本回填参数

### auto_fetch_datasource — 数据源 JSON 自动获取

- **位置**：`webui/scripts/auto_fetch_datasource/`
- **用途**：从源数据库拉取数据源完整连接 JSON
- **当前状态**：已实现两条路径——①「获取数据源」按钮调用 `/api/fetch/datasource` 从 `rdos_datasource` 表按租户/项目拉取真实数据源；②「获取 JSON」按钮（`autoFetchDsContent()`）根据类型模板本地生成 JSON 骨架
- **集成方式**：Tab 2 页面可直接使用，无需手动对接

## 注意事项

### Excel 兼容性

1. **openpyxl vs PublicServiceReader**：openpyxl 生成的 xlsx 使用 `inlineStr` 单元格格式，而原始 xlsx 使用 `sharedStrings`。`scripts/public_service_reader.py` 已做兼容处理（2026-06-12 修复），两种格式均可正确解析。

2. **数据源名称大小写**：Sheet 4 中的 `源名称`/`目标名称` 与 Sheet 2 中的「数据源名称」通过大小写不敏感匹配。为减少潜在问题，建议保持名称大小写一致。

3. **Sheet 操作指南列**：原始 `publicService_info.xlsx` 在末尾列嵌入了 Markdown 操作指南，Web UI 生成的 xlsx 不包含此列（指南已通过 tooltip 内嵌在页面中）。

### 流水线执行

1. **前置条件**：执行流水线前必须先点击「Generate xlsx」生成配置文件（或通过预览确认后的自动生成）
2. **日志实时性**：执行日志通过 SSE（Server-Sent Events）流式推送，底部日志面板实时显示
3. **产物整理（步骤 5）**：执行完成后，自动将 `AssembleSyncReleasePackage` 生成的 `sync_package_*` 目录**复制**到 `output/{timestamp}/` 下。发布包可能生成在项目目录或桌面（`assemble_sync_package.py` 的 `OUTPUT_BASE` 跨平台逻辑），步骤 5 会同时扫描两个位置：
   - 使用 `shutil.copytree` 复制（跨盘安全，避免 `shutil.move` 删除源目录触发环境安全删除限制）
   - 源目录清理失败仅告警不中断（桌面包保留，不影响发布）
   - 目标目录已存在时改名为 `.old` 备份（避免 `rmtree`）

### 配置编辑

1. **Handsontable 数据同步**：Tab 3 使用 Handsontable 编辑，修改后自动同步到内存 STATE。预览/生成/执行前会自动同步一次。
2. **数据源/脚本编辑**：Tab 2 和 Tab 4 需要手动点击 `Save` 保存编辑内容。
3. **默认数据**：首次打开页面会加载示例数据，可通过 Upload 导入已有 xlsx 覆盖。

## API 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/` | 主页面 |
| `GET` | `/api/load/default` | 自动加载最新 publicService_info.xlsx |
| `POST` | `/api/load` | 上传 xlsx 并解析为 JSON（保存到 输入文件/） |
| `POST` | `/api/migrate` | 外部中台导入（上传 DataWorks/海豚导出 JSON → 适配器 → 前端 STATE） |
| `POST` | `/api/preview` | 接收当前配置返回结构化预览 |
| `POST` | `/api/generate` | 接收 JSON 生成 xlsx 到 输入文件/ |
| `POST` | `/api/run` | 执行完整流水线（SSE 流式返回日志，产物整理到 output/{ts}/） |
| `GET` | `/api/download/<path>` | 下载产物文件 |
| `GET` | `/api/list-outputs` | 列出所有批次输出 |
| `GET` | `/api/template/download` | 下载标准模板 xlsx |
| `POST` | `/api/template/upload` | 上传模板 xlsx |
| `GET` | `/api/registry` | 类型注册表（数据源类型 + 脚本格式） |
| `POST/DELETE/PUT` | `/api/registry/ds-types[/<id>]` | 数据源类型管理 |
| `POST/DELETE/PUT` | `/api/registry/script-formats[/<id>]` | 脚本格式管理 |
| `GET` | `/api/fetch/tenants` | 拉取租户列表（缓存） |
| `GET` | `/api/fetch/projects` | 拉取项目列表（缓存） |
| `GET` | `/api/fetch/catalogue` | 拉取任务目录（按 租户+项目） |
| `POST` | `/api/fetch/datasource` | 从源数据库拉取数据源配置 |
| `POST` | `/api/fetch/columns` | 获取源平台脚本信息 → 字段列 |
| `GET/POST` | `/api/db-config` | 数据库连接配置读写 |
| `GET` | `/api/versions` | 输入文件版本列表 |
| `POST` | `/api/versions/compare` | 版本对比 |
| `POST` | `/api/versions/delete` | 删除版本 |

## 技术栈

- **后端**：Flask + openpyxl
- **前端**：原生 HTML/CSS/JS + Handsontable 15.0（CDN）
- **表格**：Handsontable（non-commercial-and-evaluation license）
- **日志**：SSE（Server-Sent Events）
- **Excel**：openpyxl（生成）+ PublicServiceReader（解析）
