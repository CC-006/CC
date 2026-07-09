// 云存储工具类 - 增强调试版本
const CloudStorage = {
  // 检查是否初始化云开发
  isCloudReady: false,
  envId: '',

  // 初始化云开发
  init(envId) {
    console.log('========== CloudStorage.init 开始 ==========')
    console.log('传入的envId:', envId)

    if (!wx.cloud) {
      console.error('wx.cloud 不存在！')
      console.error('请检查：')
      console.error('1. 是否在微信开发者工具中开通了云开发')
      console.error('2. project.config.json 中 appid 是否正确')
      console.error('3. 微信版本是否支持云开发')
      return false
    }

    try {
      console.log('开始调用 wx.cloud.init...')
      console.log('参数: { env: "' + envId + '", traceUser: true }')

      wx.cloud.init({
        env: envId,
        traceUser: true
      })

      this.isCloudReady = true
      this.envId = envId

      console.log('✓ 云开发初始化成功')
      console.log('环境ID:', envId)

      // 验证初始化是否成功
      try {
        const db = wx.cloud.database()
        console.log('✓ 数据库对象创建成功')
      } catch (e) {
        console.error('数据库对象创建失败:', e)
      }

      return true
    } catch (e) {
      console.error('✗ 云开发初始化失败')
      console.error('错误类型:', e.name)
      console.error('错误信息:', e.message)
      console.error('错误堆栈:', e.stack)

      // 提供更详细的错误提示
      if (e.message && e.message.includes('env')) {
        console.error('可能原因：环境ID不正确')
      } else if (e.message && e.message.includes('permission')) {
        console.error('可能原因：权限不足')
      } else if (e.message && e.message.includes('network')) {
        console.error('可能原因：网络连接问题')
      }

      return false
    } finally {
      console.log('========== CloudStorage.init 结束 ==========')
    }
  },

  // 保存选手数据
  async savePlayers(players) {
    if (!this.isCloudReady) {
      throw new Error('云开发未初始化')
    }

    try {
      const db = wx.cloud.database()

      // 先删除旧数据
      await db.collection('players').get().then(res => {
        const deleteTasks = res.data.map(item =>
          db.collection('players').doc(item._id).remove()
        )
        return Promise.all(deleteTasks)
      })

      // 添加新数据
      if (players.length > 0) {
        await db.collection('players').add({
          data: {
            players: players,
            updateTime: new Date().toISOString()
          }
        })
      }

      return true
    } catch (e) {
      console.error('保存选手数据到云端失败', e)
      throw e
    }
  },

  // 获取选手数据
  async getPlayers() {
    if (!this.isCloudReady) {
      throw new Error('云开发未初始化')
    }

    try {
      const db = wx.cloud.database()
      const res = await db.collection('players')
        .orderBy('updateTime', 'desc')
        .limit(1)
        .get()

      if (res.data.length > 0) {
        return res.data[0].players || []
      }
      return []
    } catch (e) {
      console.error('获取选手数据失败', e)
      throw e
    }
  },

  // 保存比赛数据
  async saveMatches(matches) {
    if (!this.isCloudReady) {
      throw new Error('云开发未初始化')
    }

    try {
      const db = wx.cloud.database()

      // 先删除旧数据
      await db.collection('matches').get().then(res => {
        const deleteTasks = res.data.map(item =>
          db.collection('matches').doc(item._id).remove()
        )
        return Promise.all(deleteTasks)
      })

      // 添加新数据
      if (matches.length > 0) {
        await db.collection('matches').add({
          data: {
            matches: matches,
            updateTime: new Date().toISOString()
          }
        })
      }

      return true
    } catch (e) {
      console.error('保存比赛数据到云端失败', e)
      throw e
    }
  },

  // 获取比赛数据
  async getMatches() {
    if (!this.isCloudReady) {
      throw new Error('云开发未初始化')
    }

    try {
      const db = wx.cloud.database()
      const res = await db.collection('matches')
        .orderBy('updateTime', 'desc')
        .limit(1)
        .get()

      if (res.data.length > 0) {
        return res.data[0].matches || []
      }
      return []
    } catch (e) {
      console.error('获取比赛数据失败', e)
      throw e
    }
  },

  // 保存设置
  async saveSettings(settings) {
    if (!this.isCloudReady) {
      throw new Error('云开发未初始化')
    }

    try {
      const db = wx.cloud.database()
      const res = await db.collection('settings')
        .limit(1)
        .get()

      if (res.data.length > 0) {
        await db.collection('settings').doc(res.data[0]._id).update({
          data: {
            ...settings,
            updateTime: new Date().toISOString()
          }
        })
      } else {
        await db.collection('settings').add({
          data: {
            ...settings,
            updateTime: new Date().toISOString()
          }
        })
      }

      return true
    } catch (e) {
      console.error('保存设置到云端失败', e)
      throw e
    }
  },

  // 获取设置
  async getSettings() {
    if (!this.isCloudReady) {
      throw new Error('云开发未初始化')
    }

    try {
      const db = wx.cloud.database()
      const res = await db.collection('settings')
        .limit(1)
        .get()

      if (res.data.length > 0) {
        const { _id, updateTime, ...settings } = res.data[0]
        return settings
      }
      return { defaultGameType: 'snooker', defaultTotalGames: 7 }
    } catch (e) {
      console.error('获取设置失败', e)
      throw e
    }
  },

  // 导出数据（备份）
  async exportData() {
    const localPlayers = wx.getStorageSync('billiards_players') || []
    const localMatches = wx.getStorageSync('billiards_matches') || []
    const localSettings = wx.getStorageSync('billiards_settings') || {}

    return {
      players: localPlayers,
      matches: localMatches,
      settings: localSettings,
      exportTime: new Date().toISOString()
    }
  },

  // 导入数据（恢复）
  async importData(data) {
    try {
      if (data.players) {
        wx.setStorageSync('billiards_players', data.players)
      }
      if (data.matches) {
        wx.setStorageSync('billiards_matches', data.matches)
      }
      if (data.settings) {
        wx.setStorageSync('billiards_settings', data.settings)
      }
      return true
    } catch (e) {
      console.error('导入数据失败', e)
      throw e
    }
  }
}

module.exports = CloudStorage
