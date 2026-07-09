const storage = require('../../utils/storage')
const cloudStorage = require('../../utils/cloudStorage')

Page({
  data: {
    cloudEnabled: false,
    cloudEnvId: '',
    syncing: false,
    testing: false,
    testResult: '',
    hasCloudSupport: false,
    lastSyncTime: '',
    stats: {
      playersCount: 0,
      matchesCount: 0
    },
    dataSize: '0 KB'
  },

  onLoad() {
    console.log('========== 设置页面加载 ==========')
    console.log('wx.cloud 存在:', !!wx.cloud)

    // 检查云开发支持
    const hasCloudSupport = typeof wx.cloud !== 'undefined'
    this.setData({ hasCloudSupport })

    console.log('hasCloudSupport:', hasCloudSupport)

    this.loadSettings()
    this.loadStats()
  },

  onShow() {
    this.loadStats()
  },

  // 加载设置
  loadSettings() {
    const cloudSettings = wx.getStorageSync('cloud_settings') || {}
    
    this.setData({
      cloudEnabled: cloudSettings.enabled || false,
      cloudEnvId: cloudSettings.envId || '',
      lastSyncTime: cloudSettings.lastSyncTime ? this.formatDate(new Date(cloudSettings.lastSyncTime)) : ''
    })

    // 如果启用了云存储，初始化云开发
    if (this.data.cloudEnabled && this.data.cloudEnvId) {
      cloudStorage.init(this.data.cloudEnvId)
    }
  },

  // 加载统计数据
  loadStats() {
    const players = storage.getPlayers()
    const matches = storage.getMatches()
    
    // 计算数据大小
    let dataSize = 0
    try {
      const dataStr = JSON.stringify({ players, matches })
      dataSize = dataStr.length
    } catch (e) {
      console.error('计算数据大小失败', e)
    }

    this.setData({
      stats: {
        playersCount: players.length,
        matchesCount: matches.length
      },
      dataSize: this.formatSize(dataSize)
    })
  },

  // 切换云存储
  toggleCloudStorage(e) {
    const enabled = e.detail.value
    console.log('========== 切换云存储 ==========')
    console.log('enabled:', enabled)
    console.log('wx.cloud存在:', !!wx.cloud)
    console.log('hasCloudSupport:', this.data.hasCloudSupport)
    console.log('当前开关状态:', this.data.cloudEnabled)

    if (enabled && !this.data.hasCloudSupport) {
      console.error('wx.cloud 不存在！')
      wx.showModal({
        title: '提示',
        content: '当前环境不支持云开发，请更新微信版本',
        showCancel: false
      })
      return
    }

    if (enabled) {
      console.log('准备启用云存储')
      // 首次启用，引导设置环境ID
      this.setData({ cloudEnabled: true })
      this.saveCloudSettings()

      // 延迟弹出输入框
      setTimeout(() => {
        console.log('准备弹出输入框')
        this.setCloudEnv()
      }, 100)
    } else {
      console.log('准备关闭云存储')
      // 关闭云存储
      wx.showModal({
        title: '关闭云存储',
        content: '关闭后数据将不再同步到云端，是否继续？',
        success: (res) => {
          if (res.confirm) {
            this.setData({ cloudEnabled: false })
            this.saveCloudSettings()
          } else {
            // 取消则恢复原状态
            this.setData({ cloudEnabled: true })
          }
        }
      })
    }
  },

  // 设置云环境ID
  setCloudEnv() {
    const currentValue = this.data.cloudEnvId || ''
    console.log('========== 打开环境ID设置对话框 ==========')
    console.log('当前值:', currentValue)

    wx.showModal({
      title: '设置云环境ID',
      editable: true,
      placeholderText: '请输入云环境ID',
      content: currentValue,
      success: (res) => {
        console.log('========== 对话框返回 ==========')
        console.log('res:', res)
        console.log('res.confirm:', res.confirm)
        console.log('res.content:', res.content)

        if (res.confirm && res.content && res.content.trim()) {
          const envId = res.content.trim()
          console.log('输入的环境ID:', envId)

          // 初始化云开发
          console.log('准备初始化云开发...')
          const initResult = cloudStorage.init(envId)
          console.log('初始化结果:', initResult)

          if (initResult) {
            this.setData({ cloudEnvId: envId })
            this.saveCloudSettings()

            wx.showToast({
              title: '设置成功',
              icon: 'success'
            })
          } else {
            wx.showToast({
              title: '云环境ID无效',
              icon: 'none'
            })
          }
        } else if (res.confirm) {
          console.log('用户确认但内容为空')
          wx.showToast({
            title: '请输入环境ID',
            icon: 'none'
          })
        }
      },
      fail: (err) => {
        console.error('========== 打开对话框失败 ==========')
        console.error('错误:', err)
        this.setData({ testResult: '对话框打开失败: ' + JSON.stringify(err) })
      }
    })
  },

  // 保存云设置
  saveCloudSettings() {
    wx.setStorageSync('cloud_settings', {
      enabled: this.data.cloudEnabled,
      envId: this.data.cloudEnvId,
      lastSyncTime: this.data.lastSyncTime ? new Date(this.data.lastSyncTime).getTime() : null
    })
  },

  // 测试云连接
  async testCloudConnection() {
    console.log('========== 开始测试云连接 ==========')
    console.log('环境ID:', this.data.cloudEnvId)

    if (!this.data.cloudEnvId) {
      console.error('环境ID为空')
      wx.showToast({
        title: '请先设置云环境ID',
        icon: 'none'
      })
      return
    }

    this.setData({ testing: true, testResult: '测试中...' })

    try {
      // 检查 wx.cloud
      console.log('检查 wx.cloud:', !!wx.cloud)
      if (!wx.cloud) {
        throw new Error('wx.cloud 不存在，可能云开发未开通')
      }

      // 重新初始化云开发
      console.log('初始化云开发...')
      const success = cloudStorage.init(this.data.cloudEnvId)
      console.log('初始化结果:', success)

      if (!success) {
        throw new Error('云开发初始化失败')
      }

      // 尝试访问数据库
      const db = wx.cloud.database()
      console.log('创建数据库对象成功')

      // 测试读取权限
      console.log('测试数据库读取...')
      try {
        const result = await db.collection('players').limit(1).get()
        console.log('数据库查询结果:', result)
      } catch (e) {
        // 集合不存在是正常的
        console.log('集合不存在（这是正常的，需要创建）:', e)
      }

      this.setData({ testResult: '连接成功' })

      wx.showModal({
        title: '连接成功',
        content: '云开发连接正常，但请确保已在控制台创建以下集合：\n\n• players\n• matches\n• settings',
        showCancel: false,
        confirmText: '我知道了'
      })
    } catch (e) {
      console.error('========== 测试连接失败 ==========')
      console.error('错误信息:', e)
      console.error('错误详情:', e.message, e.stack)

      const errorMsg = '连接失败\n\n错误：' + e.message

      this.setData({ testResult: '连接失败: ' + e.message })

      wx.showModal({
        title: '连接失败',
        content: errorMsg,
        showCancel: false,
        confirmText: '我知道了'
      })
    } finally {
      this.setData({ testing: false })
    }
  },

  // 同步到云端
  async syncToCloud() {
    if (!this.data.cloudEnvId) {
      wx.showToast({
        title: '请先设置云环境ID',
        icon: 'none'
      })
      return
    }

    this.setData({ syncing: true })

    try {
      const players = storage.getPlayers()
      const matches = storage.getMatches()
      const settings = storage.getSettings()

      // 上传数据到云端
      await Promise.all([
        cloudStorage.savePlayers(players),
        cloudStorage.saveMatches(matches),
        cloudStorage.saveSettings(settings)
      ])

      // 更新最后同步时间
      const now = new Date()
      this.setData({ lastSyncTime: this.formatDate(now) })
      
      wx.setStorageSync('cloud_settings', {
        enabled: this.data.cloudEnabled,
        envId: this.data.cloudEnvId,
        lastSyncTime: now.getTime()
      })

      wx.showToast({
        title: '同步成功',
        icon: 'success'
      })
    } catch (e) {
      console.error('同步失败', e)
      wx.showToast({
        title: '同步失败: ' + e.message,
        icon: 'none',
        duration: 2000
      })
    } finally {
      this.setData({ syncing: false })
    }
  },

  // 导出数据
  async exportData() {
    wx.showLoading({ title: '导出中...' })

    try {
      const data = await cloudStorage.exportData()
      
      // 生成JSON字符串
      const jsonStr = JSON.stringify(data, null, 2)
      
      // 写入文件
      const fs = wx.getFileSystemManager()
      const fileName = `billiards_backup_${Date.now()}.json`
      const filePath = `${wx.env.USER_DATA_PATH}/${fileName}`
      
      fs.writeFileSync(filePath, jsonStr, 'utf8')
      
      wx.hideLoading()
      
      wx.showModal({
        title: '导出成功',
        content: `数据已导出到:\n${filePath}`,
        confirmText: '查看',
        success: (res) => {
          if (res.confirm) {
            wx.openDocument({
              filePath: filePath,
              fileType: 'json'
            })
          }
        }
      })
    } catch (e) {
      wx.hideLoading()
      console.error('导出失败', e)
      wx.showToast({
        title: '导出失败',
        icon: 'none'
      })
    }
  },

  // 导入数据
  importData() {
    wx.showModal({
      title: '导入数据',
      content: '导入数据将覆盖当前数据，是否继续？',
      success: (res) => {
        if (res.confirm) {
          // 选择文件
          wx.chooseMessageFile({
            count: 1,
            type: 'file',
            extension: ['json'],
            success: (res) => {
              const tempFilePath = res.tempFiles[0].path
              this.importFile(tempFilePath)
            }
          })
        }
      }
    })
  },

  // 导入文件
  importFile(filePath) {
    wx.showLoading({ title: '导入中...' })

    try {
      const fs = wx.getFileSystemManager()
      const content = fs.readFileSync(filePath, 'utf8')
      const data = JSON.parse(content)

      // 验证数据格式
      if (!data.players || !Array.isArray(data.players)) {
        throw new Error('数据格式不正确')
      }

      // 导入数据
      cloudStorage.importData(data)

      wx.hideLoading()
      
      wx.showToast({
        title: '导入成功',
        icon: 'success'
      })

      this.loadStats()
    } catch (e) {
      wx.hideLoading()
      console.error('导入失败', e)
      wx.showToast({
        title: '导入失败: ' + e.message,
        icon: 'none'
      })
    }
  },

  // 清空数据
  clearData() {
    wx.showModal({
      title: '清空数据',
      content: '确定要清空所有数据吗？此操作不可恢复！',
      confirmText: '确定清空',
      confirmColor: '#e74c3c',
      success: (res) => {
        if (res.confirm) {
          wx.showModal({
            title: '再次确认',
            content: '数据清空后将无法恢复，真的要清空吗？',
            confirmText: '确认清空',
            confirmColor: '#e74c3c',
            success: (res) => {
              if (res.confirm) {
                storage.clearAll()
                wx.clearStorageSync()

                wx.showToast({
                  title: '已清空',
                  icon: 'success'
                })

                this.loadStats()
              }
            }
          })
        }
      }
    })
  },

  // 格式化日期
  formatDate(date) {
    const year = date.getFullYear()
    const month = (date.getMonth() + 1).toString().padStart(2, '0')
    const day = date.getDate().toString().padStart(2, '0')
    const hour = date.getHours().toString().padStart(2, '0')
    const minute = date.getMinutes().toString().padStart(2, '0')
    return `${year}-${month}-${day} ${hour}:${minute}`
  },

  // 格式化大小
  formatSize(bytes) {
    if (bytes === 0) return '0 B'
    const k = 1024
    const sizes = ['B', 'KB', 'MB', 'GB']
    const i = Math.floor(Math.log(bytes) / Math.log(k))
    return (bytes / Math.pow(k, i)).toFixed(2) + ' ' + sizes[i]
  },

  // 跳转到诊断页面
  goToDiagnose() {
    wx.navigateTo({
      url: '/pages/diagnose/diagnose'
    })
  }
})
