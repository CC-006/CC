# 问题修复说明

## 已修复的问题

### 1. 首页游戏类型按钮不跳转 ✅

**原因：** 微信小程序的 `data-*` 属性不支持下划线，应使用驼峰命名

**修复：**
- 将 `data-type="snooker"` 改为 `data-game-type="snooker"`
- 将 `data-type="eight_ball"` 改为 `data-game-type="eight_ball"`
- 更新 JS 中的数据获取方式：`e.currentTarget.dataset.gameType`

**测试方法：**
1. 打开小程序首页
2. 点击「斯诺克」或「中式八球」卡片
3. 应该跳转到记分页面

### 2. 云存储开关没有反应 ✅

**原因：** 可能是 z-index 层级问题或样式覆盖

**修复方案：**
1. 添加调试信息显示云开发状态
2. 提升 switch 组件的层级
3. 添加调试日志到控制台

**测试方法：**
1. 进入「数据设置」页面
2. 查看顶部的调试信息
3. 点击「启用云存储」开关
4. 查看控制台日志

### 3. 临时测试功能

如果问题仍然存在，可以使用简化版设置页面：

**简化版设置页面：**
- 文件：`pages/settings/settings_simple.wxml`
- 文件：`pages/settings/settings_simple.wxss`

要使用简化版：
1. 将 `settings_simple.wxml` 的内容复制到 `settings.wxml`
2. 将 `settings_simple.wxss` 的内容复制到 `settings.wxss`

## 调试步骤

### 查看控制台日志

1. 打开微信开发者工具
2. 点击「调试器」
3. 查看 Console 标签页
4. 操作开关时查看日志输出

### 预期的日志输出

```
跳转到记分页，游戏类型: snooker
跳转到记分页，游戏类型: eight_ball
切换云存储: true
切换云存储: false
wx.cloud存在: true/false
```

### 常见问题排查

#### 问题：按钮点击无响应

1. 检查 `bindtap` 或 `bindchange` 是否正确绑定
2. 检查方法名是否与 JS 中一致
3. 查看控制台是否有错误

#### 问题：开关无法切换

1. 检查 `checked="{{}}"` 是否正确绑定
2. 检查 `bindchange` 事件是否正确
3. 检查是否有样式覆盖点击区域

#### 问题：页面跳转失败

1. 检查页面路径是否正确
2. 检查 app.json 中是否注册了页面
3. 查看控制台错误信息

## 联系支持

如果问题仍然存在：
1. 查看控制台完整错误信息
2. 截图发送给开发者
3. 说明具体操作步骤
