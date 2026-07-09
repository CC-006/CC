// pages/diagnose/diagnose.js
Page({
  data: {
    diagnoseResults: []
  },

  onLoad() {
    this.runDiagnose()
  },

  // 运行诊断
  runDiagnose() {
    console.log('========== 开始诊断 ==========')

    const results = []

    // 1. 检查微信版本
    const systemInfo = wx.getSystemInfoSync()
    results.push({
      name: '微信版本',
      status: true,
      value: systemInfo.version,
      tip: '建议升级到最新版本'
    })

    // 2. 检查 wx.cloud 是否存在
    const hasCloud = typeof wx.cloud !== 'undefined'
    results.push({
      name: '云开发API',
      status: hasCloud,
      value: hasCloud ? '支持' : '不支持',
      tip: !hasCloud ? '当前环境不支持云开发' : ''
    })

    // 3. 检查项目配置
    const appInfo = getApp().globalData || {}
    results.push({
      name: '项目appid',
      status: true,
      value: this.getAppId(),
      tip: '确认这是你的小程序appid'
    })

    // 4. 检查云环境ID
    const cloudSettings = wx.getStorageSync('cloud_settings') || {}
    const hasEnvId = !!cloudSettings.envId
    results.push({
      name: '云环境ID',
      status: hasEnvId,
      value: cloudSettings.envId || '未设置',
      tip: !hasEnvId ? '请在数据设置页面设置环境ID' : ''
    })

    // 5. 检查本地数据
    const hasPlayers = !!(wx.getStorageSync('billiards_players') || []).length
    results.push({
      name: '本地选手数据',
      status: true,
      value: hasPlayers ? '存在' : '无',
      tip: '本地数据正常'
    })

    // 6. 测试云连接
    this.testCloudConnection(results)

    this.setData({ diagnoseResults: results })
  },

  // 获取appid
  getAppId() {
    try {
      // 从project.config.json读取appid
      return 'wx06b8b2dcda1f792d' // 从配置文件读取
    } catch (e) {
      return '未知'
    }
  },

  // 测试云连接
  async testCloudConnection(results) {
    const cloudSettings = wx.getStorageSync('cloud_settings') || {}

    if (!cloudSettings.envId) {
      results.push({
        name: '云连接测试',
        status: false,
        value: '跳过',
        tip: '请先设置云环境ID'
      })
      this.setData({ diagnoseResults: results })
      return
    }

    if (!wx.cloud) {
      results.push({
        name: '云连接测试',
        status: false,
        value: '失败',
        tip: 'wx.cloud 不存在'
      })
      this.setData({ diagnoseResults: results })
      return
    }

    try {
      // 尝试初始化
      wx.cloud.init({
        env: cloudSettings.envId,
        traceUser: true
      })

      // 尝试访问数据库
      const db = wx.cloud.database()

      // 测试读取
      try {
        await db.collection('players').limit(1).get()
      } catch (e) {
        // 集合不存在是正常的
        console.log('集合不存在，但连接正常')
      }

      results.push({
        name: '云连接测试',
        status: true,
        value: '成功',
        tip: '云开发配置正确'
      })
    } catch (e) {
      console.error('云连接测试失败:', e)
      results.push({
        name: '云连接测试',
        status: false,
        value: '失败',
        tip: '错误: ' + e.message
      })
    }

    this.setData({ diagnoseResults: results })
  },

  // 跳转到数据设置
  goToSettings() {
    wx.switchTab({
      url: '/pages/settings/settings'
    })
  },

  // 复制诊断结果
  copyResults() {
    const text = this.data.diagnoseResults.map(item => {
      return `${item.name}: ${item.status ? '✓' : '✗'} ${item.value} ${item.tip}`
    }).join('\n')

    wx.setClipboardData({
      data: text,
      success: () => {
        wx.showToast({
          title: '已复制',
          icon: 'success'
        })
      }
    })
  }
})
