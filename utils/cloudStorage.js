// 云存储工具类
const CloudStorage = {
  // 检查是否初始化云开发
  isCloudReady: false,

  // 初始化云开发
  init(envId) {
    if (!wx.cloud) {
      console.error('当前环境不支持云开发')
      return false
    }

    try {
      wx.cloud.init({
        env: envId,
        traceUser: true
      })
      this.isCloudReady = true
      console.log('云开发初始化成功', envId)
      return true
    } catch (e) {
      console.error('云开发初始化失败', e)
      return false
    }
  },

  // 保存选手数据（每个选手单独存储，同步删除云端多余记录，包含详细统计）
  async savePlayers(players) {
    if (!this.isCloudReady) {
      throw new Error('云开发未初始化')
    }

    try {
      const db = wx.cloud.database()
      
      // 获取云端所有选手
      const cloudPlayersRes = await db.collection('players').get()
      const cloudPlayers = cloudPlayersRes.data
      const cloudPlayerIds = cloudPlayers.map(p => p.localId)
      const localPlayerIds = players.map(p => p.id)

      // 获取所有比赛记录用于计算统计
      const matchesRes = await db.collection('matches').get()
      const matches = matchesRes.data

      // 1. 删除云端多余的记录（本地已删除的选手）
      const toDelete = cloudPlayers.filter(p => !localPlayerIds.includes(p.localId))
      if (toDelete.length > 0) {
        const deleteTasks = toDelete.map(p => 
          db.collection('players').doc(p._id).remove()
        )
        await Promise.all(deleteTasks)
        console.log(`从云端删除 ${toDelete.length} 名选手`)
      }

      // 2. 更新或添加选手（包含详细统计）
      const tasks = players.map(async (player) => {
        // 计算该选手的统计
        const playerMatches = matches.filter(m => 
          m.player1?.id === player.id || m.player2?.id === player.id
        )
        
        const totalGames = playerMatches.length
        const wins = playerMatches.filter(m => m.winnerId === player.id).length
        const winRate = totalGames > 0 ? ((wins / totalGames) * 100).toFixed(1) : 0

        const playerData = {
          localId: player.id,
          name: player.name,
          createTime: player.createTime,
          updateTime: new Date().toISOString(),
          stats: {
            totalGames,
            wins,
            losses: totalGames - wins,
            winRate: parseFloat(winRate)
          }
        }

        // 如果云端已有，更新；否则添加
        const existing = cloudPlayers.find(p => p.localId === player.id)
        if (existing) {
          await db.collection('players').doc(existing._id).update({
            data: playerData
          })
        } else {
          await db.collection('players').add({
            data: playerData
          })
        }
      })
      
      await Promise.all(tasks)
      console.log(`成功同步 ${players.length} 名选手到云端（含统计）`)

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
        .orderBy('createTime', 'asc')
        .get()

      // 转换为与本地格式一致
      return res.data.map(item => ({
        id: item.localId,
        name: item.name,
        createTime: item.createTime
      }))
    } catch (e) {
      console.error('获取选手数据失败', e)
      throw e
    }
  },

  // 保存比赛数据（每场比赛单独存储）
  async saveMatches(matches) {
    if (!this.isCloudReady) {
      throw new Error('云开发未初始化')
    }

    try {
      const db = wx.cloud.database()
      
      // 获取云端已有的比赛ID列表
      const cloudMatches = await db.collection('matches').field({ localId: true }).get()
      const cloudMatchIds = cloudMatches.data.map(m => m.localId)

      // 找出需要新增的比赛（本地有但云端没有的）
      const toAdd = matches.filter(m => !cloudMatchIds.includes(m.id))

      // 批量添加新比赛记录
      if (toAdd.length > 0) {
        const tasks = toAdd.map(match => 
          db.collection('matches').add({
            data: {
              localId: match.id,
              gameType: match.gameType,
              gameTypeName: this.getGameTypeName(match.gameType),
              totalGames: match.totalGames,
              player1: match.player1,
              player2: match.player2,
              frames: match.frames,
              winnerId: match.winnerId,
              winnerName: match.winnerName,
              startTime: match.startTime,
              endTime: match.endTime,
              createTime: match.createTime || new Date().toISOString()
            }
          })
        )
        await Promise.all(tasks)
        console.log(`成功上传 ${toAdd.length} 场比赛到云端`)
      }

      return true
    } catch (e) {
      console.error('保存比赛数据到云端失败', e)
      throw e
    }
  },

  // 获取游戏类型名称
  getGameTypeName(gameType) {
    const types = {
      'snooker': '斯诺克',
      'eight_ball': '中式八球'
    }
    return types[gameType] || gameType
  },

  // 获取比赛数据
  async getMatches() {
    if (!this.isCloudReady) {
      throw new Error('云开发未初始化')
    }

    try {
      const db = wx.cloud.database()
      const res = await db.collection('matches')
        .orderBy('createTime', 'desc')
        .get()

      if (res.data.length > 0) {
        return res.data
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
