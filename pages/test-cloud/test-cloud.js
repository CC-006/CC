// pages/test-cloud/test-cloud.js
Page({
  data: {
    hasCloud: false,
    cloudStatus: '检查中...',
    envId: '',
    testResult: '',
    logs: []
  },

  onLoad() {
    this.checkCloud()
  },

  // 检查云开发
  checkCloud() {
    const hasCloud = typeof wx.cloud !== 'undefined'

    this.setData({
      hasCloud: hasCloud,
      cloudStatus: hasCloud ? '支持' : '不支持'
    })

    this.addLog('开始检查云开发...')
    this.addLog(`wx.cloud 存在: ${hasCloud}`)

    // 读取环境ID
    const cloudSettings = wx.getStorageSync('cloud_settings') || {}
    this.setData({ envId: cloudSettings.envId || '未设置' })
    this.addLog(`环境ID: ${cloudSettings.envId || '未设置'}`)

    if (!hasCloud) {
      this.addLog('❌ 当前环境不支持云开发')
      this.addLog('可能原因：')
      this.addLog('1. 微信开发者工具版本太旧')
      this.addLog('2. 使用的是测试号（需要正式appid）')
      this.addLog('3. project.config.json 中 appid 不正确')
    } else {
      this.addLog('✓ wx.cloud 存在')
      this.addLog('说明：云开发API可用')
    }
  },

  // 测试云连接
  async testConnection() {
    const envId = this.data.envId

    if (!envId || envId === '未设置') {
      this.addLog('❌ 请先设置环境ID')
      return
    }

    this.addLog('========== 开始测试连接 ==========')
    this.addLog(`环境ID: ${envId}`)

    try {
      // 初始化云开发
      this.addLog('调用 wx.cloud.init...')
      wx.cloud.init({
        env: envId,
        traceUser: true
      })
      this.addLog('✓ wx.cloud.init 成功')

      // 测试数据库
      this.addLog('测试数据库连接...')
      const db = wx.cloud.database()
      this.addLog('✓ 数据库对象创建成功')

      // 尝试读取集合
      this.addLog('尝试读取 players 集合...')
      try {
        const result = await db.collection('players').limit(1).get()
        this.addLog(`✓ 读取成功，找到 ${result.data.length} 条记录`)
      } catch (e) {
        if (e.errCode === -502001) {
          this.addLog('✓ 集合不存在（这是正常的）')
          this.addLog('提示：请先在云开发控制台创建集合')
        } else {
          this.addLog(`读取失败: ${e.errMsg}`)
        }
      }

      this.setData({ testResult: '连接成功 ✓' })
      this.addLog('========== 测试通过 ==========')

    } catch (e) {
      this.addLog(`❌ 连接失败: ${e.message}`)
      this.addLog(`错误详情: ${JSON.stringify(e)}`)
      this.setData({ testResult: '连接失败 ✗' })
      this.addLog('========== 测试失败 ==========')
    }
  },

  // 设置环境ID
  setEnvId() {
    wx.showModal({
      title: '设置云环境ID',
      editable: true,
      placeholderText: '请输入云环境ID',
      content: this.data.envId,
      success: (res) => {
        if (res.confirm && res.content && res.content.trim()) {
          const envId = res.content.trim()
          wx.setStorageSync('cloud_settings', {
            envId: envId,
            enabled: false,
            lastSyncTime: null
          })
          this.setData({ envId: envId })
          this.addLog(`✓ 环境ID已设置: ${envId}`)
        }
      }
    })
  },

  // 添加日志
  addLog(message) {
    const now = new Date()
    const time = `${now.getHours()}:${now.getMinutes()}:${now.getSeconds()}`
    const logs = this.data.logs
    logs.push(`[${time}] ${message}`)
    this.setData({ logs })
  },

  // 清空日志
  clearLogs() {
    this.setData({ logs: [] })
  },

  // 复制日志
  copyLogs() {
    const text = this.data.logs.join('\n')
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
