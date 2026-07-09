App({
  globalData: {},
  currentMatch: null,

  onLaunch() {
    // 小程序启动时执行
    console.log('台球记分助手启动')
    console.log('========== 检查云开发支持 ==========')
    console.log('wx.cloud:', wx.cloud)
    console.log('wx.cloud 存在:', typeof wx.cloud !== 'undefined')
    console.log('wx.cloud === undefined:', wx.cloud === undefined)
    console.log('wx.cloud 类型:', typeof wx.cloud)

    // 初始化云开发
    if (wx.cloud) {
      console.log('开始初始化云开发...')
      try {
        wx.cloud.init({
          traceUser: true,
        })
        console.log('✓ 云开发初始化成功')
      } catch (e) {
        console.error('✗ 云开发初始化失败:', e)
      }
    } else {
      console.error('✗ wx.cloud 不存在，当前环境不支持云开发')
      console.error('可能原因：')
      console.error('1. 云开发服务未在微信公众平台开通')
      console.error('2. 微信开发者工具版本太旧')
      console.error('3. AppID 不正确')
      console.error('4. 项目配置有问题')
    }
  },

  // 设置当前比赛数据（供投屏页使用）
  setCurrentMatch(match) {
    this.currentMatch = match
  },

  // 获取当前比赛数据
  getCurrentMatch() {
    return this.currentMatch
  },

  // 清除当前比赛数据
  clearCurrentMatch() {
    this.currentMatch = null
  }
})
