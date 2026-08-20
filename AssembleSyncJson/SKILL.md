# AssembleSyncJson Skill

## Description

AssembleSyncJson 是一个整合型技能，将 MysqlReader、Writer（HDFS/PostgreSQL）、Parser、ParseSqlText、ParseScriptBase64 的功能整合成一个完整流程。该技能直接从 Excel 配置文件中读取数据源信息、任务信息和调度信息，生成完整的 DTStack 数据同步任务 JSON 配置。

**支持的数据同步流程**：多种数据源随机组合（如 MySQL → Hive、MySQL → PostgreSQL、Doris → MySQL 等），根据源/目标数据源类型从 `references/model/` 模板中动态组装 reader + writer。

**支持的数据源类型（9 种，可任意组合）**：

| 数据源 | reader | writer |
|--------|--------|--------|
| MySQL | mysqlreader | mysqlwriter |
| Hive/HDFS | hdfsreader | hdfswriter |
| PostgreSQL | postgresqlreader | postgresqlwriter |
| GaussDB | postgresqlreader | postgresqlwriter |
| Oracle | oraclereader | oraclewriter |
| SQLServer | sqlserverreader | sqlserverwriter |
| ClickHouse | clickhousereader | clickhousewriter |
| Doris | dorisreader | doriswriter |
| StarRocks | starrocksreader | starrockswriter |

## Dynamic Fields: taskType and engineType

### taskType — 任务类型 ID

`taskType` 值从 Sheet3 `task_type` 列查询**内置 TASK_TYPE_MAP** 获取（不依赖 Excel 文件 `task_type.xlsx`）。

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

实现逻辑（`get_task_type_id()`）：使用内置完整映射表直接 lookup，Excel 映射仅作为补充兼容。兜底返回 `'2'`（数据同步）。

### engineType — 引擎类型

`engineType` 值根据任务类型动态计算：

- **0**: flink / 数据同步
- **1**: sparksql / spark
- **其他**: 待接入，默认 0

实现逻辑（`build_task_config()`）：根据 `sync_task_type` 判断赋值，不依赖模板默认值。

## Capabilities

- 读取 `publicService_info.xlsx` Sheet2 数据源配置信息
- 读取 `publicService_info.xlsx` Sheet4 任务脚本信息（支持新格式/旧格式兼容）
- 读取 `publicService_info.xlsx` Sheet3 任务调度配置信息
- 根据 task_info 中的数据源类型自动匹配对应的数据源配置
- 处理字段映射关系（同行映射，"是否映射"为"是"则关联）
- 自动识别分区字段并配置分区值（如 dt=20260508）
- 生成完整的 taskInfo 和 taskTaskInfo 配置
- 输出 Base64 编码的任务脚本 JSON

## Input Files

### 1. 数据源配置（Sheet2: 2-数据源初始化）

路径：`publicService_info.xlsx (Sheet2: 2-数据源初始化)`

包含多个 sheet 页，每个 sheet 页对应一个数据源配置：

| 字段 | 说明 | 示例 |
|------|------|------|
| 数据源类型 | 数据源类型标识 | `mysql`, `hdfs` |
| dataSourceName | 数据源名称 | `zy_test_MYSQL` |
| dataSourceType | 数据源类型 ID | `1` (MySQL), `45` (Hadoop) |
| jdbc | 连接字符串 | `jdbc:mysql://...` |
| username | 用户名 | `drpeco` |
| password | 密码 | `DT#passw0rd2024` |
| path | HDFS 路径（仅 HDFS） | `/user/hive/warehouse/...` |
| partition | 分区配置（仅 HDFS） | `pt=20260508` |
| hadoopConfig | Hadoop 配置（仅 HDFS） | JSON 字符串 |

### 2. 任务脚本清单（Sheet4: 任务脚本清单）

**本地路径**（优先）：`publicService_info.xlsx (Sheet4: 任务脚本清单)`  
**远程路径**（回退）：`publicService_info.xlsx (Sheet4: 任务脚本清单)`

包含多个 sheet 页，每个 sheet 页对应一个任务。

**🆕 新格式**（11列，含 `源名称`/`目标名称`）：

| 字段 | 说明 | 示例 |
|------|------|------|
| 源名称 | 源数据源名称（匹配 dataSource_info 的 sheet 名/dataSourceName） | `zy_test_MYSQL` |
| 源表类型 | 源数据源类型 | `mysql` |
| 源表表名 | MySQL 源表名 | `students` |
| 源表字段 | 源字段名 | `age` |
| 源表字段类型 | 源字段类型 | `int` |
| 是否映射 | 是否进行字段映射 | `是`, `否` |
| 目标名称 | 目标数据源名称（匹配 dataSource_info 的 sheet 名/dataSourceName） | `zy_test_HADOOP` |
| 目标表类型 | 目标数据源类型 | `hdfs` |
| 目标表表名 | Hive 目标表名 | `students` |
| 目标表字段 | 目标字段名 | `id` |
| 目标表字段类型 | 目标字段类型 | `int` |

**🔙 旧格式**（9列，兼容格式，无 `源名称`/`目标名称`）：

| 字段 | 说明 | 示例 |
|------|------|------|
| 源表表名 | MySQL 源表名 | `student_sex` |
| 源表类型 | 源数据源类型（用于类型匹配查找 dataSource_info） | `mysql` |
| 源表字段 | 源字段名 | `id` |
| 源表字段类型 | 源字段类型 | `int` |
| 是否映射 | 是否进行字段映射 | `是`, `否` |
| 目标表表名 | Hive 目标表名 | `students_zwq` |
| 目标表类型 | 目标数据源类型（用于类型匹配查找 dataSource_info） | `hdfs` |
| 目标表字段 | 目标字段名 | `id` |
| 目标表字段类型 | 目标字段类型 | `int` |

**数据源匹配规则（新格式）**：
- 根据 `源名称` 列的值（如 `zy_test_MYSQL`）去 `publicService_info.xlsx` Sheet2 查找对应 sheet 页名称或 `dataSourceName`
- 根据 `目标名称` 列的值（如 `zy_test_HADOOP`）去 `publicService_info.xlsx` Sheet2 查找对应 sheet 页名称或 `dataSourceName`
- 如果未填写源名称/目标名称（旧格式），则回退到按数据源类型（`mysql`/`hdfs`）匹配

**字段映射规则**：
- 同行映射：源字段和目标字段在同一行
- "是否映射"为"是"：两个字段进行关联
- "是否映射"为"否"：不进行关联（字段忽略）
- 分区字段：单独一行，第一列为"分区字段"

### 3. 任务调度清单（Sheet3: 任务列表清单）

路径：`publicService_info.xlsx (Sheet3: 任务列表清单)`

任务调度配置信息：

| 字段 | 说明 | 示例 |
|------|------|------|
| 任务名称 | 任务名 | `mysql2hive_01`, `root` |
| 上游依赖 | 依赖的上游任务 | `无`, `root` |

### 4. Reference Templates

- `references/schedule_info.json` — 调度类型模板
- `references/task_type.xlsx` — 任务类型映射表
- `references/virtual_node_template.json` — 任务 JSON wrapper 基础结构（数据同步 + 虚节点共用）
- `references/model/` — 数据源读写模板（9 种数据源的 reader/writer 结构）

**数据源读写模板（`references/model/`）**：

命名规则 `{源}2{目标}.json`，每个文件包含该数据源作为源时的 reader 和作为目标时的 writer 结构骨架。组装 job 时按源类型取 reader、按目标类型取 writer，实现随机组合。

| 模板文件 | reader | writer |
|----------|--------|--------|
| mysql2mysql.json | mysqlreader | mysqlwriter |
| hive2hive.json | hdfsreader | hdfswriter |
| postgre2postgre.json | postgresqlreader | postgresqlwriter |
| gaussdb2gaussdb.json | postgresqlreader | postgresqlwriter |
| oracle2oracle.json | oraclereader | oraclewriter |
| sqlserver2sqlserver.json | sqlserverreader | sqlserverwriter |
| clickhouse2clickhouse.json | clickhousereader | clickhousewriter |
| doris2doris.json | dorisreader | doriswriter |
| starrocks2starrocks.json | starrocksreader | starrockswriter |

参考模板，提供输出格式和默认值。

## Output Format

### Generated JSON Structure

每个任务生成一个独立的 JSON 文件：

```json
{
  "taskInfo": {
    "name": "mysql2hive_01",
    "taskType": 2,
    "nodePid": 33357,
    "projectId": 695,
    "tenantId": 10719,
    "scheduleConf": "{\"isFailRetry\":true,\"periodType\":\"2\",\"maxRetryNum\":\"3\"}",
    "sqlText": "{...Base64 编码的任务配置...}",
    "taskParams": "## 任务运行方式配置..."
  },
  "taskTaskInfo": [
    {
      "customOffset": 0,
      "forwardDirection": 1,
      "isCurrentProject": true,
      "projectAlias": "zy_test",
      "taskName": "root",  // 依赖的任务名（此处显式依赖了名为 root 的虚节点任务）
      "taskType": 2,       // 依赖任务类型 ID（内置 TASK_TYPE_MAP，如数据同步→2）
      "upDownRelyType": 0
    }
  ],
  "updateEnvParam": false
}
```

### Output Files

```
skills/TransferData/AssembleSyncJson/resoult/
├── mysql2hive_01.json
├── mysql2hive_02.json
└── ...
```

## Data Flow

```
┌─────────────────────────────────────────────────────────────────┐
│              AssembleSyncJson 完整流程                           │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│  📊 publicService_info.xlsx (Sheet2: 数据源)                                        │
│       ├── zy_test_MYSQL (sheet)                                 │
│       └── zy_test_HADOOP (sheet)                                │
│                                                                 │
│  📊 publicService_info.xlsx (Sheet4: 脚本)                   ← 优先读取 输入文件/ 本地副本│
│       ├── mysql2hive_01 (sheet, 新格式)                          │
│       │   源名称→zy_test_MYSQL, 目标名称→zy_test_HADOOP          │
│       ├── mysql2hive_02 (sheet, 旧格式兼容)                      │
│       └── test_sparksql (SQL任务)                                │
│                                                                 │
│  📊 publicService_info.xlsx (Sheet3: 调度)                                      │
│       └── Sheet1                                                │
│                                                                 │
│       │                                                         │
│       ▼                                                         │
│  ┌─────────────────────────────────────────────────────────┐   │
│  │              AssembleSyncJson Skill                      │   │
│  │                                                          │   │
│  │  1. 读取数据源配置 → 构建 dataSourceMap                  │   │
│  │  2. 读取任务信息 → 按 sheet 分组处理                     │   │
│  │     🔑 新格式: 根据 源名称/目标名称 匹配 dataSource_info │   │
│  │                的 sheet 页（dataSourceName）              │   │
│  │     🔙 旧格式: 回退到按数据源类型（mysql/hdfs）匹配       │   │
│  │  3. 读取调度配置 → 构建 taskScheduleMap                  │   │
│  │  4. 对每个任务：                                         │   │
│  │     - 解析字段映射关系                                   │   │
│  │     - 识别分区字段                                       │   │
│  │     - 构建 parser 配置                                   │   │
│  │     - 构建 job 配置（reader + writer）                    │   │
│  │     - Base64 编码 sqlText                                │   │
│  │     - 构建 taskTaskInfo（调度依赖）                      │   │
│  │  5. 输出 JSON 文件                                        │   │
│  └─────────────────────────────────────────────────────────┘   │
│                                                                 │
│       ▼                                                         │
│  📄 resoult/mysql2hive_01.json                                  │
│  📄 resoult/mysql2hive_02.json                                  │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

## Usage

### 运行脚本

```bash
cd /home/shuofeng/.openclaw/workspace
python3 skills/TransferData/AssembleSyncJson/scripts/generate_config.py
```

### 输出位置

```
skills/TransferData/AssembleSyncJson/resoult/
```

## Column Mapping Rules

### 字段映射逻辑

1. **同行映射**: 源字段和目标字段在同一行
2. **是否映射="是"**: 建立字段关联，加入 keymap
3. **是否映射="否"**: 忽略该字段，不加入映射
4. **分区字段**: 第一列为"分区字段"的行，标记为分区字段

### 分区字段处理

- 在 targetMap.column 中标记 `isPart: true`
- 在 keymap.target 中排除分区字段
- 自动添加分区值，如 `pt=20260508`

### 类型映射

**MySQL → HDFS/Hive**:

| MySQL Type | HDFS/Hive Type |
|------------|----------------|
| INT | int |
| VARCHAR | string |
| BIGINT | bigint |
| DATETIME | string |
| TEXT | string |
| DECIMAL | decimal |

**MySQL → PostgreSQL**:

| MySQL Type | PostgreSQL Type |
|------------|----------------|
| INT | int4 |
| BIGINT | int8 |
| SMALLINT | int2 |
| VARCHAR | varchar |
| TEXT | text |
| DATETIME | timestamp |
| TIMESTAMP | timestamp |
| DECIMAL | numeric |
| FLOAT | float8 |
| DOUBLE | float8 |
| BOOLEAN | bool |
| JSON | jsonb |

### PostgreSQL Writer 配置

当目标数据源类型为 4（PostgreSQL）或 JDBC 以 `jdbc:postgresql` 开头时，自动使用 `postgresqlwriter`。

与 HDFS Writer 的主要区别：
- 无 `path`、`partition`、`hadoopConfig`、`defaultFS`、`fileType` 字段
- 连接方式为 `jdbcUrl` + `schema` + `table`
- `writeMode` 固定为 `insert`
- 支持 `preSql` / `postSql` / `session` 扩展字段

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
    "taskType": 2,               // 依赖任务类型 ID（内置 TASK_TYPE_MAP）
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

> ⚠️ **跨类型依赖**：依赖任务可能是 SQL 任务，也可能是数据同步任务。本技能加载 Sheet4 时会**不分类型**地把所有任务的「目标项目」存入 `task_info.target_projects`（SQL 任务只存 target_project，不存脚本内容），这样「数据同步任务依赖 SQL 任务」时也能查到正确的 projectAlias。同理 AssembleScriptJson 侧维护 `sql_task_info.target_projects` 处理「SQL 任务依赖数据同步任务」。

## Related Skills

此技能整合了以下技能的功能：

| 技能 | 作用 | 整合方式 |
|------|------|----------|
| [MysqlReader](../MysqlReader/SKILL.md) | MySQL 读取配置 | 直接从 dataSource_info 读取 |
| [HdfsWriter](../HdfsWriter/SKILL.md) | HDFS 写入配置 | 直接从 dataSource_info 读取 |
| [Parser](../Parser/SKILL.md) | 字段映射整合 | 从 task_info 解析映射关系 |
| [ParseSqlText](../ParseSqlText/SKILL.md) | 配置拼接 | 内部构建完整 job 配置 |
| [ParseScriptBase64](../ParseScriptBase64/SKILL.md) | Base64 编码 | 内部进行 Base64 编码 |

## Example

### 输入：publicService_info.xlsx (Sheet4, mysql2hive_01 sheet)

| 源表表名 | 源表类型 | 源表字段 | 源表字段类型 | 是否映射 | 目标表表名 | 目标表类型 | 目标表字段 | 目标表字段类型 |
|----------|----------|----------|--------------|----------|------------|------------|------------|----------------|
| students | mysql | age | int | 是 | students | hdfs | id | int |
| students | mysql | name | varchar(100) | 是 | students | hdfs | name | string |
| students | mysql | id | int | 是 | students | hdfs | age | int |
| 分区字段 | students | hdfs | pt | string | | | | |

### 输出：mysql2hive_01.json

- taskInfo.name: `mysql2hive_01`
- sourceMap.column: [age, name, id]
- targetMap.column: [id, name, age, pt] (包含分区字段)
- keymap.target: [id, name, age] (排除分区字段)
- partition: `pt=20260508`
- taskTaskInfo: 根据 taskSchedule_info 配置依赖关系

## Troubleshooting

| Issue | Possible Cause | Solution |
|-------|----------------|----------|
| 找不到输入文件 | Excel 文件路径错误 | 优先将 publicService_info.xlsx 放入 `输入文件/`；确认远程文件在 `C:\Users\67461\Desktop\sync_model\model\` |
| 数据源匹配失败（新格式） | `源名称`/`目标名称` 与 dataSource_info 的 sheet 名或 dataSourceName 不一致 | 检查名称拼写，确保与 dataSource_info 中的值一致 |
| 数据源匹配失败（旧格式） | task_info 中的数据源类型与 dataSource_info 不一致 | 检查数据源类型标识（mysql/hdfs/postgresql）或改用新格式的 源名称/目标名称 |
| 字段映射错误 | "是否映射"列值不是"是"或"否" | 确保使用中文"是"或"否" |
| 分区字段未识别 | 分区字段行第一列不是"分区字段" | 确保第一列为"分区字段"；PostgreSQL 目标不自动添加分区字段 |
| 调度依赖缺失 | taskSchedule_info 中缺少任务名 | 在 taskSchedule_info 中添加对应任务 |
| PostgreSQL 连接失败 | 数据源类型或 jdbc 配置错误 | 确保 dataSourceType=4 且 jdbc 以 `jdbc:postgresql` 开头 |

## Files

- `SKILL.md` - This file
- `references/task_type.xlsx` - 任务类型映射表
- `references/schedule_info.json` - 调度模板
- `references/virtual_node_template.json` - 任务 JSON wrapper 基础结构
- `references/model/` - 数据源读写模板（9 种数据源的 reader/writer）
- `scripts/generate_config.py` - 配置生成脚本
- `resoult/` - 输出目录
- `../输入文件/` - 输入文件目录

## Complete TransferData Flow Comparison

### 原流程（6 步）

```
1️⃣  MysqlReader       → mysql_reader_config.json
2️⃣  HdfsWriter        → hdfs_writer_config.json
3️⃣  Parser            → parser.json
4️⃣  ParseSqlText      → sql_text.json
5️⃣  ParseScriptBase64 → mysql2hive_script.json
6️⃣  AssembleModel     → package_YYYYMMDD_HHMMSS/
```

### AssembleSyncJson 流程（1 步）

```
📊 publicService_info.xlsx (Sheet2: 数据源)  ──┐
📊 publicService_info.xlsx (Sheet4: 脚本)     ────┼──→ AssembleSyncJson ──→ resoult/*.json
📊 publicService_info.xlsx (Sheet3: 调度)─┘
```

---

*最后更新：2026-05-24*
*Updated: 2026-08-20 (v1.2) - 脚本类格式统一加载：新增 `is_script_format()`（sql/Shell/Python/PySpark/SparkSql/HiveSql/FlinkSql/MySQL/Spark/Flink），`_populate_tasks_from_scripts` 由 `format == 'sql'` 改为 `is_script_format()`，修复精确格式任务 sqlText 回退为模板占位符 SELECT 1 的问题*
*Updated: 2026-08-20 (v1.2) - `_find_latest_public_service` 过滤 Excel 锁文件（`~$` 开头临时文件），防止 Excel 打开时误读导致 PermissionError*
