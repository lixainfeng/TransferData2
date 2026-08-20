# AssembleSyncReleasePackage Skill

## Description

DTStack 多任务同步发布包组装技能。读取 AssembleSyncJson（数据同步 + 虚节点）和 AssembleScriptJson（脚本任务）两个技能生成的任务脚本，组装成 DTStack 平台可发布的完整目录结构。

与 [AssembleModel](../AssembleModel/SKILL.md) 类似，但支持多任务批量发布。

**更新：** task.xls 现在通过 `build_task_catalogue()` 的目录树 dict + TASK_TYPE_MAP 精确映射动态生成，数据来自统一 `publicService_info.xlsx`。

**更新 v1.1：** task.xls 行顺序改为**按上游依赖拓扑排序**（根节点在前，下游依次排队，每行一个任务，保证每个任务都出现在其所有上游任务之后），**上游依赖列固定留空**（平台靠 task.xls 行顺序识别依赖关系，不需要此列内容）。

**更新 v1.2：** 发布包与平台可识别包对齐修复：
- package.json `dataSourceList` 改为**动态从 Excel"数据源初始化"sheet 填充**（仅含 `dataSourceName` + `dataSourceType` 两字段，与平台版一致）；修复 sqlText 为 base64 编码时 `extract_data_sources` 解析失败回退到模板默认名的问题
- task.xls 行顺序按**工作流内拓扑排序**（多个独立工作流并存时，各自内部依赖顺序一致即可，不同工作流间不强制排序）
- `taskInfo.agentResourceId`/`allPublish` 与参考模板保持一致（无需对齐平台版）；`taskId` 无需关心
- `_find_latest_public_service` 过滤 Excel 锁文件（`~$` 开头），防止误读临时文件

**更新 v1.3：** 脚本内容填充修复：
- 非数据同步任务（SparkSql/HiveSql/Shell/Python/FlinkSql/MySQL 等脚本类格式）的 `sqlText` 从 Excel"任务脚本清单"sheet 正确加载；此前仅 `format == 'sql'` 被加载，精确格式任务回退为模板占位符 `SELECT 1`（修复在 AssembleScriptJson/AssembleSyncJson 的 `is_script_format()`，发布包无需额外处理，resoult JSON 已含正确脚本）
- 前端 `buildPayload` 支持脚本类格式（`SCRIPT_FORMATS[fmt].sections.includes('script-sql-section')`），Shell/SparkSql 等格式保存 Excel 时不再丢失 sqlText

## Capabilities

- 读取 AssembleSyncJson/resoult/ 和 AssembleScriptJson/resoult/ 下的所有 JSON 任务文件
- 自动提取所有任务中的数据源信息（去重）
- 读取 `publicService_info.xlsx` 生成 task.xls（行顺序 = 上游依赖拓扑排序, 目录层级 = MySQL追溯拼接）
- 生成 package.json 包配置
- 生成 task_catalogue.json 任务目录配置
- 创建 tasks 子目录并放置所有任务脚本
- 输出到 Windows Desktop，文件夹命名：sync_package_时间戳

## Input/Output Structure

### Input

**主要输入:**
- `AssembleSyncJson/resoult/*.json` - 数据同步 + 虚节点任务 JSON 文件
- `AssembleScriptJson/resoult/*.json` - 脚本任务（SparkSql/HiveSql/Python/Shell）JSON 文件

**调度配置:**
- `publicService_info.xlsx` - 任务调度配置（Sheet3: 任务列表清单）

**参考模板:**
- `references/package.json` - 包配置模板
- `references/task_catalogue.json` - 任务目录模板
- `references/task.xls` - 任务 Excel 模板（用于结构参考）
- `references/tasks/` - 参考任务 JSON 文件

### Output

```
C:/Users/67461/Desktop/sync_package_YYYYMMDD_HHMMSS/
├── package.json           # 包配置
├── task_catalogue.json    # 任务目录结构
├── task.xls              # 任务 Excel (目录层级=MySQL追溯拼接, 行序=上游依赖拓扑排序)
├── error.log             # 错误日志 (空)
└── tasks/
    ├── mysql2hive_01.json  # 任务脚本 1
    ├── mysql2hive_02.json  # 任务脚本 2
    └── ...
```

## Package Structure

### 目录结构说明

| 文件/目录 | 说明 | 来源 |
|-----------|------|------|
| `package.json` | 包配置信息（数据源、引擎、项目等） | 动态生成 |
| `task_catalogue.json` | 任务目录树结构 | 动态生成 |
| `task.xls` | 任务 Excel (目录层级=MySQL追溯拼接, 行序=上游依赖拓扑排序, 类型=TASK_TYPE_MAP) | **dynamic generate from catalog dict + TASK_TYPE_MAP** |
| `error.log` | 错误日志文件 | 创建空文件 |
| `tasks/` | 任务脚本目录 | 创建 |
| `tasks/*.json` | 所有任务脚本 | 从 AssembleSyncJson + AssembleScriptJson 复制 |

### package.json 结构

```json
{
  "createTime": "2026-05-09 09:29:06",
  "createUser": "admin@dtstack.com",
  "dataSourceList": [
    {"dataSourceName": "zy_test_MYSQL", "dataSourceType": 1},
    {"dataSourceName": "zy_test_HADOOP", "dataSourceType": 45}
  ],
  "engineList": [
    {"engineType": 1, "schema": "zy_test"}
  ],
  "packageDesc": "多任务同步发布包",
  "packageName": "sync_package_20260509_092906",
  "projectName": "zy_test",
  "tenantName": "培训演示",
  "userNameList": []
}
```

### task_catalogue.json 结构（同 build_task_catalogue() 生成）

```json
{
  "0": [{
    "id": 2039,
    "nodeName": "周期任务",
    "nodePid": 0,
    "level": 0,
    "orderVal": 1,
    "catalogueType": 0,
    "createUserId": 1,
    "engineType": 0,
    "gmtCreate": 1780025763000,
    "gmtModified": 1780025763000,
    "isDeleted": 0,
    "projectId": 61,
    "sort": 0,
    "tenantId": 1
  }],
  "1": [{
    "id": 2041,
    "nodeName": "任务开发",
    "nodePid": 2039,
    "level": 1,
    "orderVal": 1,
    "catalogueType": 0,
    "createUserId": 1,
    "engineType": 0,
    "gmtCreate": 1780025763000,
    "gmtModified": 1780025763000,
    "isDeleted": 0,
    "projectId": 61,
    "sort": 0,
    "tenantId": 1
  }],
  "2": [{
    "id": 2479,
    "nodeName": "测试",
    "nodePid": 2041,
    "level": 2,
    "catalogueType": 0,
    "createUserId": 1,
    "engineType": 0,
    "gmtCreate": 1783308419000,
    "gmtModified": 1783308419000,
    "isDeleted": 0,
    "projectId": 61,
    "sort": 0,
    "tenantId": 1
  }]
}
```

**生成逻辑：**
- 从 `build_task_catalogue()` 返回的目录树 dict 中直接提取 `nodeName → level` 映射，向上拼接成如 `周期任务_任务开发_测试` 的路径字符串。
- 列：目录层级 | 任务名称 | 任务类型(ID) | 上游依赖 | 其他
|------|----------|------|
  - **目录层级**: 从 MySQL `rdos_batch_catalogue` 查 nodePid 向上追溯拼接
    | 字段 | 来源/规则 | 说明 |
    |------|----------|------|
  | id | 数据库查询结果 | 目录节点唯一标识 |
  | nodeName | 数据库查询结果 | 目录名称（如：周期任务、任务开发、测试） |
  | nodePid | 数据库查询结果 | 父节点 ID（根节点为 0） |
  | level | 层级索引（根节点从 0 开始） | 当前节点在目录树中的深度 |
  | orderVal | 有子节点的节点填 1，叶子节点不填 | 指示是否有下级目录/任务 |
  | catalogueType | 固定 0 | 目录类型 |
  | createUserId | 固定 1 | 创建用户 ID |
  | engineType | 固定 0 | 引擎类型 |
  | gmtCreate/gmtModified | 发布时时间戳（13位毫秒） | 创建/修改时间 |
  | isDeleted | 固定 0 | 未删除标记 |
  | projectId | 从 public_service_info.xlsx 读取 | 当前项目 ID |
  | sort | 固定 0 | 排序权重 |
  | tenantId | 从 public_service_info.xlsx 读取 | 租户 ID |

### task.xls 结构

列：目录层级 | 任务名称 | 任务类型(ID) | 上游依赖 | 其他

| 字段 | 来源/规则 | 说明 |
|------|----------|------|
| **目录层级** | 从 `task_catalogue` dict 提取 `nodeName → level` 映射后按 level 升序拼接 `_` | 如 `周期任务_任务开发_测试`，与 task_catalogue.json 同源 |
| **任务名称** | 按上游依赖拓扑排序后的任务名（Kahn 算法） | 根节点（无依赖）排最前，每个任务都出现在其所有上游任务之后；每行只写一个任务；多个下游任务依赖同一上游时按原顺序排队 |
| **任务类型** | 通过 TASK_TYPE_MAP 从 Excel task_type 字符串精确匹配 ID | HiveSql→17, SparkSql→0, 数据同步→2, FlinkSql→31 等 |
| **上游依赖** | **固定留空**（v1.1 起） | 平台靠 task.xls 行顺序识别依赖关系，不需要此列内容 |
| **其他** | — | 固定为空 |

**拓扑排序规则（v1.1）：**
- 第一行必须是根节点（无上游依赖的任务）
- 每个任务只出现一次，且必须在其所有上游任务之后
- 多个下游任务依赖同一个上游任务时，按任务列表原始顺序依次排队写入
- 存在循环依赖时，无法消解的剩余任务按原顺序追加在末尾并打印告警

## Usage

### 运行脚本

```bash
python3 skills/TransferData2/AssembleSyncReleasePackage/scripts/assemble_sync_package.py
```

### 输出位置

```
C:/Users/67461/Desktop/sync_package_YYYYMMDD_HHMMSS/
```

### 文件夹命名规则

```
sync_package_当前时间戳
```

示例：`sync_package_20260509_092906`

## Workflow

```
┌─────────────────────────────────────────────────────────────┐
│         AssembleSyncReleasePackage 工作流程                  │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  1. 读取两个 resoult/ 目录的所有 *.json                    │
│     AssembleSyncJson/resoult/                              │
│     - mysql2hive_01.json（数据同步）                        │
│     - mysql2hive_02.json（数据同步）                        │
│     - root.json（虚节点）                                   │
│     AssembleScriptJson/resoult/                            │
│     - test_sparksql.json（脚本任务）                        │
│     - ...                                                  │
│                                                             │
│  2. 解析所有任务脚本中的数据源信息（去重）                   │
│     - dataSourceName                                        │
│     - dataSourceType                                        │
│     - schema                                                │
│                                                             │
│  3. 生成 package.json                                       │
│     - createTime                                            │
│     - packageName (sync_package_时间戳)                     │
│     - dataSourceList (合并去重)                             │
│     - engineList                                            │
│                                                             │
### 4. 生成 task_catalogue.json（从 MySQL rdos_batch_catalogue 查目录树 → nodePid 追溯）

│  5. 生成 task.xls（行顺序 = 上游依赖拓扑排序, 类型 = TASK_TYPE_MAP 精确匹配） │
│                                                             │
│  6. 创建 tasks/ 目录并放置所有任务脚本                       │
│                                                             │
│  7. 创建空 error.log 文件                                   │
│                                                             │
│  8. 输出到 C:/Users/67461/Desktop/sync_package_时间戳/       │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

## Example

### 输入文件

**AssembleSyncJson/resoult/:**
```
mysql2hive_01.json
mysql2hive_02.json
root.json
```

**AssembleScriptJson/resoult/:**
```
test_sparksql.json
```

**publicService_info.xlsx (Sheet3):**
```
| 任务名称      | 上游依赖 |
|--------------|----------|
| mysql2hive_01 | 无       |
| mysql2hive_02 | root     |
```

### 输出目录

```
C:/Users/67461/Desktop/sync_package_20260509_092906/
├── package.json
├── task_catalogue.json
├── task.xls (目录层级=MySQL追溯拼接, 行序=Excel原始行序)
├── error.log
└── tasks/
    ├── mysql2hive_01.json
    └── mysql2hive_02.json
```

## Related Skills

| Skill | 作用 | 输出 |
|-------|------|------|
| [AssembleSyncJson](../AssembleSyncJson/SKILL.md) | 数据同步 + 虚节点任务配置生成 | *.json |
| [AssembleScriptJson](../AssembleScriptJson/SKILL.md) | 脚本任务配置生成（SparkSql/HiveSql/Python/Shell） | *.json |
| [AssembleModel](../AssembleModel/SKILL.md) | 单任务发布包组装 | package_时间戳/ |
| **AssembleSyncReleasePackage** | **多任务发布包组装** | **sync_package_时间戳/** |

## Files

- `SKILL.md` - This file
- `references/package.json` - 包配置模板
- `references/task_catalogue.json` - 任务目录模板
- `references/task.xls` - 任务 Excel 模板（参考）
- `references/tasks/` - 参考任务 JSON 文件
- `scripts/assemble_sync_package.py` - 组装脚本
- `resoult/` - 临时输出目录（可选）

## Complete TransferData Flow

### 原流程（单任务）

```
┌─────────────────────────────────────────────────────────────┐
│              单任务流程 (AssembleModel)                      │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  1️⃣  MysqlReader                                            │
│      mysql_info.xlsx → mysql_reader_config.json             │
│                                                             │
│  2️⃣  HdfsWriter                                             │
│      hdfs_info.xlsx → hdfs_writer_config.json               │
│                                                             │
│  3️⃣  ParseSqlText                                           │
│      拼接 → sql_text.json                                   │
│                                                             │
│  4️⃣  ParseScript / ParseScriptBase64                        │
│      Base64 编码 → mysql2hive_script.json                   │
│                                                             │
│  5️⃣  AssembleModel                                          │
│      组装发布包 → package_时间戳/                            │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

### 新流程（多任务）

```
┌─────────────────────────────────────────────────────────────┐
│              多任务流程 (AssembleSyncJson + AssembleScriptJson + Release) │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  📊 publicService_info.xlsx (Sheet2)  ──┐                              │
│  📊 publicService_info.xlsx (Sheet4)     ────┼──→ AssembleSyncJson           │
│  📊 publicService_info.xlsx (Sheet3)─┘     ↓                          │
│                              resoult/*.json                 │
│                                     ↓                       │
│  1️⃣  AssembleSyncJson（数据同步 + 虚节点）                  │
│      多任务配置生成 → resoult/mysql2hive_01.json, ...       │
│                                                             │
│  2️⃣  AssembleScriptJson（脚本任务）                        │
│      SQL 配置生成 → resoult/test_sparksql.json, ...         │
│                                                             │
│  3️⃣  AssembleSyncReleasePackage                            │
│      读取两个 resoult/ + publicService_info.xlsx (Sheet3)             │
│      生成 task.xls                                          │
│      多任务发布包组装 → sync_package_时间戳/                │
│                                                             │
│  4️⃣  在 DTStack 平台导入发布包                               │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

## Comparison: AssembleModel vs AssembleSyncReleasePackage

| Feature | AssembleModel | AssembleSyncReleasePackage |
|---------|---------------|---------------------------|
| 输入来源 | ParseScriptBase64 / ParseScript | AssembleSyncJson + AssembleScriptJson |
| 任务数量 | 单任务 | 多任务 |
| 输入文件 | mysql2hive_script.json | *.json (多个) |
| 输出目录 | package_时间戳/ | sync_package_时间戳/ |
| task.xls 来源 | 静态模板复制 | **catalog dict + TASK_TYPE_MAP (目录层级=MySQL追溯, 行序=上游依赖拓扑排序, 类型=TASK_TYPE_MAP精确匹配)** |
| 适用场景 | 独立 SQL 任务 / 单数据同步任务 | 多任务批量发布 |
| 数据源提取 | 从单个任务提取 | 从所有任务合并去重 |

## Troubleshooting

| Issue | Possible Cause | Solution |
|-------|----------------|----------|
| 找不到任务脚本 | AssembleSyncJson / AssembleScriptJson 未运行 | 先运行对应生成脚本 |
| 输出目录无法创建 | Windows 路径权限问题 | 检查 C 盘访问权限 |
| 数据源解析失败 | sqlText 解码错误 | 检查 JSON 格式是否有效 |
| 空任务列表 | 两个 resoult/ 目录均为空 | 确认 AssembleSyncJson 和 AssembleScriptJson 已生成 JSON 文件 |
| task.xls 生成失败 | publicService_info.xlsx (Sheet3) 格式错误 | 检查 Excel 文件格式和列结构 |

## Quick Start

```bash
# 1. 生成数据同步 + 虚节点任务配置
cd /home/shuofeng/.openclaw/workspace
python3 skills/TransferData2/AssembleSyncJson/scripts/generate_config.py

# 2. 生成脚本任务配置
python3 skills/TransferData2/AssembleScriptJson/scripts/generate_sql_config.py

# 3. 组装发布包（合并两个 resoult/，自动生成 task_catalogue + task.xls）
python3 skills/TransferData2/AssembleSyncReleasePackage/scripts/assemble_sync_package.py

# 4. 在 C 盘查看输出
# C:/Users/67461/Desktop/sync_package_YYYYMMDD_HHMMSS/
```

---

*Created: 2026-05-09*
*Updated: 2026-08-14 - 补充 AssembleScriptJson/resoult/ 输入源，与代码逻辑对齐*
*Updated: 2026-08-20 (v1.1) - task.xls 行顺序改为上游依赖拓扑排序，上游依赖列固定留空*
*Updated: 2026-08-20 (v1.2) - dataSourceList 动态填充、base64 解码修复、锁文件过滤、工作流内拓扑排序*
*Updated: 2026-08-20 (v1.3) - 脚本内容填充修复（is_script_format 统一加载 sqlText，buildPayload 支持脚本类格式）*
