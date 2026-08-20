# AssembleScriptJson Skill

## Description

AssembleScriptJson 是一个专门用于**构建 SQL 任务配置**的技能。它从 Excel 配置文件中读取 SQL 任务信息，生成 DTStack 平台的脚本类型任务 JSON 配置（如 SparkSql、HiveSql、Python、Shell、FlinkSql、MySQL 等）。

此技能是从 `AssembleSyncJson` 分离出来的独立技能，专注于非数据同步类型的 SQL 脚本任务。

## Capabilities

- 读取 `publicService_info.xlsx` Sheet4 SQL 任务 sheet 页
- 读取 `publicService_info.xlsx` Sheet3 任务调度配置
- 支持多种脚本任务类型：SparkSql、HiveSql、Python、Shell 等
- 构建完整的 taskInfo 配置（包含 sqlText、taskParams、scheduleConf 等）
- 构建 taskTaskInfo 调度依赖配置（支持多依赖）
- 输出独立的 SQL 任务 JSON 配置文件

## Input Files

### 1. 任务脚本清单（Sheet4: 任务脚本清单）

路径：`publicService_info.xlsx (Sheet4: 任务脚本清单)`

**SQL 任务 sheet 页识别规则：**
- 如果 sheet 页的第一行第一列以 SQL 关键字开头（`--`, `SELECT`, `WITH`, `INSERT`, `UPDATE`, `DELETE`, `CREATE`），则视为 SQL 任务
- SQL 任务 sheet 页的每一行第一列拼接成完整的 SQL 内容

**示例：sparksql_etl sheet 页**
```
| -- 数据清洗任务                                    |
| INSERT OVERWRITE TABLE target_table                |
| SELECT                                             |
|     id,                                            |
|     name,                                          |
|     age                                            |
| FROM source_table                                  |
| WHERE dt = '${bdp.system.bizdate}'                 |
```

### 2. publicService_info.xlsx (Sheet3: 任务列表清单)

路径：`C:/Users/67461/Desktop/sync_model/model/publicService_info.xlsx`

任务调度配置（Sheet3 内容）：

| 字段 | 说明 | 示例 |
|------|------|------|
| 任务名称 | 任务名 | `sparksql_etl`, `hivesql_query` |
| 任务类型 | 脚本引擎类型 | `SparkSql`, `HiveSql`, `Python`, `Shell` |
| 上游依赖 | 依赖的上游任务 | `无`, `root`, `mysql2hive_01` |
| 调度时间 | 调度执行时间 | `00:00`, `01:30` |
| 调度类型 | 调度频率 | `天`, `周`, `月`, `小时`, `分钟`, `cron` |

### 3. schedule_info.json（可选）

路径：`C:/Users/67461/Desktop/sync_model/model/schedule_info.json`

调度类型模板，定义不同调度类型的配置结构。

### 4. Reference Template

路径（`references/` 目录）：
- `test_sparksql.json` — SparkSql 参考模板（含 agentResourceId / componentVersion）
- `test_hivesql.json` — HiveSql 参考模板
- `test_python.json` — Python 参考模板
- `test_shell.json` — Shell 参考模板

参考模板，提供不同脚本任务的默认配置格式。注意：代码中 `SPARKSQL_TEMPLATE` 指向 `test_sparksql.json`（不是 `sparksql_template.json`）。

## Output Format

### Generated JSON Structure

每个 SQL 任务生成一个独立的 JSON 文件：

```json
{
  "taskInfo": {
    "agentResourceId": 17,
    "appType": 1,
    "computeType": 1,
    "createUserId": 1,
    "dependOnSettings": 0,
    "dtuicTenantId": 0,
    "engineType": 1,    // SparkSql→1 (Spark引擎)
    "exeArgs": "",
    "flowId": 0,
    "id": 0,
    "isDeleted": 0,
    "isPublishToProduce": 0,
    "jobBuildType": 1,
    "mainClass": "",
    "name": "sparksql_etl",
    "nodePid": 33357,
    "ownerUserId": 1,
    "ownerUserName": "admin@dtstack.com",
    "periodType": 2,
    "projectId": 695,
    "projectScheduleStatus": 0,
    "scheduleConf": "{\"isFailRetry\":true,\"periodType\":\"2\",\"hour\":0,\"min\":0,...}",
    "scheduleStatus": 1,
    "sqlText": "-- 数据清洗任务\nINSERT OVERWRITE TABLE...",
    "submitStatus": 1,
    "taskDesc": "",
    "taskGroup": 0,
    "taskId": 0,
    "taskType": 0,
    "taskParams": "## Spark 配置参数\n# spark.driver.cores=1\n# spark.driver.memory=1g\n...",
    "tenantId": 10719,
    "yarnResourceName": "saas"
  },
  "taskTaskInfo": [
    {
      "customOffset": 0,
      "forwardDirection": 1,
      "isCurrentProject": true,
      "projectAlias": "zy_test",
      "taskName": "root",
      "taskType": 0,
      "upDownRelyType": 0
    }
  ],
  "updateEnvParam": false
}
```

### Output Files

```
skills/TransferData2/AssembleScriptJson/resoult/
├── sparksql_etl.json
├── hivesql_query.json
└── ...
```

## Data Flow

```
┌─────────────────────────────────────────────────────────────────┐
│              AssembleScriptJson 完整流程                         │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  📊 publicService_info.xlsx (Sheet4: 脚本)                                              │
│       ├── mysql2hive_01 (数据同步任务，跳过)                     │
│       ├── sparksql_etl (SQL 任务) ←──┐                         │
│       └── hivesql_query (Hive 任务) ←─┼─ 读取 SQL 内容           │
│                                        │                        │
│  📊 publicService_info.xlsx (Sheet3: 任务列表清单)               │                        │
│       └── Sheet1                         │                        │
│           ├── sparksql_etl ──────────────┤                        │
│           └── hivesql_query ────────────┼─ 读取调度配置          │
│                                          │                        │
│       │                                  │                        │
│       ▼                                  │                        │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │           AssembleScriptJson Skill                       │   │
│  │                                                          │   │
│  │  1. 读取 publicService_info.xlsx Sheet4，识别 SQL 任务 sheet 页             │   │
│  │  2. 读取 publicService_info.xlsx (Sheet3: 任务列表清单)，获取调度配置              │   │
│  │  3. 对每个 SQL 任务：                                     │   │
│  │     - 拼接 SQL 内容                                        │   │
│  │     - 构建 scheduleConf（根据调度类型）                    │   │
│  │     - 构建 taskTaskInfo（调度依赖）                       │   │
│  │     - 构建 taskParams（SQL 引擎配置参数）                  │   │
│  │     - 生成完整 taskInfo                                   │   │
│  │  4. 输出 JSON 文件                                        │   │
│  └─────────────────────────────────────────────────────────┘   │
│                                                                 │
│       ▼                                                         │
│  📄 resoult/sparksql_etl.json                                   │
│  📄 resoult/hivesql_query.json                                  │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

## Usage

### 运行脚本

```bash
cd /home/shuofeng/.openclaw/workspace
python3 skills/TransferData2/AssembleScriptJson/scripts/generate_sql_config.py
```

### 输出位置

```
skills/TransferData2/AssembleScriptJson/resoult/
```

## Script Task Type Mapping

**完整 mapping 表（内置于代码 `get_task_type_id()`）：**

| 任务类型 | taskType 值 | 任务类型 | taskType 值 | 任务类型 | taskType 值 |
|----------|-------------|----------|-------------|----------|-------------|
| 虚节点 | -1 | Spark SQL | 0 | Spark | 1 |
| 数据同步 | 2 | PySpark | 3 | R | 4 |
| 深度学习 | 5 | Python | 6 | Shell | 7 |
| 机器学习 | 8 | HadoopMR | 9 | 工作流 | 10 |
| CarbonSQL | 12 | Notebook | 13 | 算法实验 | 14 |
| GaussDB SQL | 15 | Hive SQL | 17 | Impala SQL | 18 |
| TiDB SQL | 19 | Oracle SQL | 20 | Greenplum SQL | 21 |
| TensorFlow 1.x | 22 | Keras | 23 | Presto | 24 |
| PyTorch | 25 | kingbase | 26 | 空任务 | 27 |
| Inceptor SQL | 28 | Shell on Agent | 29 | AnalyticDB PostgreSQL | 30 |
| Flink SQL | 31 | MySQL | 32 | SQL Server | 33 |
| DB2 | 34 | OceanBase for MySQL | 35 | Trino SQL | 36 |
| DATA_COLLECTION | 37 | TensorFlow 2.x | 38 | Flink | 39 |
| 事件任务 | 41 | 条件分支 | 42 | FileCopy | 99 |
| HANA SQL | 43 | StarRocks | 44 | HashData | 45 |
| OushuDB | 46 | Doris SQL | 47 | Python on Agent | 100 |
| DMDB for MySQL | 49 | Seabox | 50 | DMDB for Oracle | 51 |
| OceanBase for Oracle | 48 | | | | |

**获取方式**：从 Sheet3 `taskSchedule_info` 的 `task_type` 列动态查询内置映射表，**不依赖 Excel 文件 `task_type.xlsx`**。

### engineType — 引擎类型

根据任务类型动态计算（`_get_engine_type_dynamic()`），从 `references/` 目录对应模板中提取 `engineType`，无模板则默认 0：

| engineType | 任务类型 | 来源模板 |
|------------|----------|---------|
| 1 | sparksql / spark | `test_sparksql.json` |
| 12 | hivesql / hive | `test_hivesql.json` |
| 7 | python | `test_python.json` |
| 6 | shell | `test_shell.json` |
| 0 (默认) | flinksql / mysql / 其他待接入 | 无模板 |

## Task Parameters by Type

### SparkSql 任务参数

```
# 以下为默认模板配置
## Driver 程序使用的 CPU 核数，默认为 1
# spark.driver.cores=1

## Driver 程序使用内存大小，默认 1g
# spark.driver.memory=1g

## 对 Spark 每个 action 结果集大小的限制
# spark.driver.maxResultSize=1g

## 启动的 executor 的数量，默认为 1
# spark.executor.instances=1

## 每个 executor 使用的 CPU 核数，默认为 1
# spark.executor.cores=1

## 每个 executor 内存大小，默认 1g
# spark.executor.memory=1g

## 任务优先级，值越小，优先级越高，范围:1-1000

## spark 日志级别
# logLevel = INFO

## spark 中所有网络交互的最大超时时间
# spark.network.timeout=120s

## 设置 spark sql shuffle 分区数，默认 200
# spark.sql.shuffle.partitions=200
```

## Task Schedule Configuration

### taskTaskInfo 结构

严格按 Sheet3「上游依赖」列生成条目，**无上游依赖时不输出该字段**（JSON 里不保留 taskTaskInfo）：

```json
"taskTaskInfo": [
  {
    "customOffset": 0,
    "forwardDirection": 1,
    "isCurrentProject": true,
    "projectAlias": "zy_test",
    "taskName": "mysql2hive_01",  // 依赖的任务名
    "taskType": 0,               // 依赖任务类型 ID（内置 TASK_TYPE_MAP）
    "upDownRelyType": 0
  }
]
```

### 调度依赖规则

严格按 Sheet3「上游依赖」列解析，**不自动填充任何依赖**：

| 上游依赖 | taskTaskInfo | 说明 |
|----------|--------------|------|
| 无 / 空 | 不输出该字段 | 无上游依赖，JSON 中不保留 taskTaskInfo 字段 |
| `root` | 1 条 `taskName=root` 依赖 | root 是显式配置的任务，按普通依赖解析 |
| 其他任务名 | 对应任务名依赖 | 依赖指定任务 |
| 多依赖 `t1,t2` | 逗号拆分逐条 | 支持多上游依赖 |

**projectAlias 取值规则**（重要，避免依赖项目名填错）：
- 依赖某个具体任务：`projectAlias` = 该「依赖任务」在 Sheet4 任务脚本清单里的「目标项目」字段值
- 依赖任务目标项目为空时：回退到「当前任务」的目标项目，再回退 `DEFAULT_CONFIG['projectAlias']`（当前为 `zy_test`）

即：任务 A 依赖任务 B 时，A 的 taskTaskInfo 里 B 条目的 projectAlias 取的是 **B 的目标项目**（而非 A 的）。

> ⚠️ **跨类型依赖**：依赖任务可能是 SQL 任务，也可能是数据同步任务。本技能加载 Sheet4 时会**不分类型**地把所有任务的「目标项目」存入 `sql_task_info.target_projects`（数据同步任务只存 target_project，不存脚本内容），这样「SQL 任务依赖数据同步任务」时也能查到正确的 projectAlias。同理 AssembleSyncJson 侧维护 `task_info.target_projects` 处理「数据同步任务依赖 SQL 任务」。

**chosenDatabase 取值规则**（SparkSql / HiveSql）：
- 从 Sheet2 数据源中查找 hive/hdfs 类型数据源（类型归一化匹配，兼容 `'hdfs / hive'` label），截取其 JDBC URL 末尾 schema 作为 chosenDatabase
- 找不到时兜底返回 `zy_test`

## Related Skills

| 技能 | 作用 | 输出 |
|------|------|------|
| [AssembleSyncJson](../AssembleSyncJson/SKILL.md) | 数据同步任务 + 虚节点任务配置 | `resoult/*.json` |
| **AssembleScriptJson** | **SQL 任务配置** | **`resoult/*.json`** |
| [AssembleSyncReleasePackage](../AssembleSyncReleasePackage/SKILL.md) | 多任务发布包组装 | `sync_package_*/` |

## TransferData2 技能分工

```
┌─────────────────────────────────────────────────────────────┐
│              TransferData2 技能分工                          │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  AssembleSyncJson          AssembleScriptJson               │
│  ┌─────────────────┐       ┌─────────────────┐             │
│  │ 数据同步任务     │       │ 脚本任务           │             │
│  │ - MySQL→Hive    │       │ - SparkSql      │             │
│  │ - MySQL→HDFS    │       │ - HiveSql       │             │
│  │ - HDFS→Hive     │       │ - Python        │             │
│  │                 │       │ - Shell         │             │
│  │ 虚节点任务       │       │                 │             │
│  │ - 根节点         │       │                 │             │
│  │ - 依赖节点       │       │                 │             │
│  └─────────────────┘       └─────────────────┘             │
│           │                          │                      │
│           └──────────┬───────────────┘                      │
│                      │                                      │
│                      ▼                                      │
│         AssembleSyncReleasePackage                          │
│         ┌─────────────────────────┐                         │
│         │ 多任务发布包组装         │                         │
│         │ 读取所有任务 JSON         │                         │
│         │ 生成 sync_package_*/    │                         │
│         └─────────────────────────┘                         │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

## Example

### 输入：publicService_info.xlsx (Sheet4, sparksql_etl sheet)

```
| -- 数据清洗任务                                    |
| INSERT OVERWRITE TABLE target_table                |
| SELECT                                             |
|     id,                                            |
|     name,                                          |
|     age                                            |
| FROM source_table                                  |
| WHERE dt = '${bdp.system.bizdate}'                 |
```

### 输入：publicService_info.xlsx (Sheet3: 任务列表清单)

| 任务名称 | 任务类型 | 上游依赖 | 调度时间 | 调度类型 |
|----------|----------|----------|----------|----------|
| sparksql_etl | SparkSql | mysql2hive_01 | 01:00 | 天 |

### 输出：sparksql_etl.json

- taskInfo.name: `sparksql_etl`
- taskInfo.taskType: `0` (SQL 任务)
- taskInfo.sqlText: 完整的 SQL 语句
- taskInfo.taskParams: Spark 配置参数
- taskTaskInfo[0].taskName: `mysql2hive_01` (依赖上游)
- taskTaskInfo[0].taskType: `0` (SQL 任务依赖)

## Troubleshooting

| Issue | Possible Cause | Solution |
|-------|----------------|----------|
| 找不到 SQL 任务 | publicService_info.xlsx Sheet4 中 SQL 内容格式不正确 | 确保第一行以 SQL 关键字开头 |
| 调度配置缺失 | publicService_info.xlsx (Sheet3: 任务列表清单) 中缺少任务名 | 在 taskSchedule_info 中添加对应任务 |
| SQL 内容为空 | sheet 页识别失败 | 检查第一行是否以 `--` 或 SQL 关键字开头 |
| 依赖任务不存在 | taskTaskInfo 引用的任务未生成 | 先运行 AssembleSyncJson 生成依赖任务 |

## Files

- `SKILL.md` - This file
- `references/test_sparksql.json` - SparkSql 参考模板
- `references/test_hivesql.json` - HiveSql 参考模板
- `references/test_python.json` - Python 参考模板
- `references/test_shell.json` - Shell 参考模板
- `scripts/generate_sql_config.py` - SQL 任务配置生成脚本
- `resoult/` - 输出目录

## Quick Start

```bash
cd /home/shuofeng/.openclaw/workspace

# 生成 SQL 任务配置
python3 skills/TransferData2/AssembleScriptJson/scripts/generate_sql_config.py

# 输出位置：
# skills/TransferData2/AssembleScriptJson/resoult/*.json
```

---

*Created: 2026-05-17*
*Separated from AssembleSyncJson to provide dedicated SQL task configuration generation*
*Updated: 2026-08-20 (v1.1) - 海豚调度适配器 SHELL/PYTHON 任务解析修复：脚本内容从 rawScript/pythonScript 字段提取（原误用 sql 字段导致脚本为空）；Shell 任务在 web"任务脚本"tab 显示为 Shell 格式（非 SQL 任务），前端按 SCRIPT_FORMATS 脚本类分区统一处理*
*Updated: 2026-08-20 (v1.2) - 修复 sqlText 丢失：脚本类格式（SparkSql/HiveSql/Shell/Python/FlinkSql/MySQL）统一通过 is_script_format() 加载 Excel Sheet4 脚本内容；原仅处理 format==sql 导致精确格式任务的脚本回退为模板占位符 SELECT 1*
