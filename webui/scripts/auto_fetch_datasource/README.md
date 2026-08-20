# auto_fetch_datasource — 数据源 JSON 自动获取

## 用途

在 Web UI 中配置数据源名称和类型后，调用本目录下的脚本自动获取该数据源
的完整 JSON 连接内容（JDBC URL、用户名、Hadoop 配置等），填充到
`publicService_info.xlsx` 的 Sheet `2-数据源初始化` 的「内容」列。

## 预期输入

- 数据源名称（如 `zy_test_MYSQL`）
- 数据源类型（如 `1` = MySQL, `45` = HDFS）
- DTStack 平台 API 地址及认证凭据

## 预期输出

对应数据源的完整 JSON 连接配置，格式如：

```json
{
  "dataSourceName": "zy_test_MYSQL",
  "dataSourceType": 1,
  "sourceIds": 1,
  "dtCenterSourceId": 1,
  "jdbc": "jdbc:mysql://172.16.114.43:3306/zy_test?useUnicode=true&characterEncoding=utf8",
  "username": "root",
  "password": ""
}
```

## 集成方式

在 Web UI 的 Tab 2 "数据源" 编辑面板中，数据源名称和类型由用户手动填写后，
点击「获取 JSON」按钮调用本目录脚本，将返回值填入「内容 (JSON)」编辑器。

## 当前状态

- [ ] 待开发
- [ ] 待对接 DTStack API
