# auto_fetch_params — 数栈参数自动获取

## 用途

自动获取 DTStack 数栈初始化参数（tenantId、projectId、nodePid、yarnResourceName 等），填充到
`publicService_info.xlsx` 的 Sheet `1-数栈初始化` 中。

## 预期输入

- DTStack 平台的 API 地址及认证凭据
- 或通过 DTStack CLI 工具获取

## 预期输出

一个 JSON 对象，格式如：

```json
{
  "tenantId": "10719",
  "projectId": "695",
  "nodePid": "33357",
  "yarnResourceName": "saas",
  "租户名称": "default"
}
```

## 集成方式

在 Web UI 的 Tab 1 "数栈初始化" 页面中增加「自动获取」按钮，
点击后调用本目录下的脚本，将返回值回填到表单中。

## 当前状态

- [ ] 待开发
- [ ] 待对接 DTStack API
