// 本地存储工具类
const STORAGE_KEY = {
  PLAYERS: 'billiards_players',
  MATCHES: 'billiards_matches',
  SETTINGS: 'billiards_settings'
}

class Storage {
  // 获取选手列表
  getPlayers() {
    try {
      const players = wx.getStorageSync(STORAGE_KEY.PLAYERS)
      return players || []
    } catch (e) {
      console.error('获取选手列表失败', e)
      return []
    }
  }

  // 保存选手列表
  savePlayers(players) {
    try {
      wx.setStorageSync(STORAGE_KEY.PLAYERS, players)
      return true
    } catch (e) {
      console.error('保存选手列表失败', e)
      return false
    }
  }

  // 添加选手
  addPlayer(player) {
    const players = this.getPlayers()
    player.id = Date.now()
    player.createTime = new Date().toISOString()
    players.push(player)
    return this.savePlayers(players)
  }

  // 更新选手
  updatePlayer(playerId, updateData) {
    const players = this.getPlayers()
    const index = players.findIndex(p => p.id === playerId)
    if (index !== -1) {
      players[index] = { ...players[index], ...updateData }
      return this.savePlayers(players)
    }
    return false
  }

  // 删除选手
  deletePlayer(playerId) {
    const players = this.getPlayers().filter(p => p.id !== playerId)
    return this.savePlayers(players)
  }

  // 获取比赛记录
  getMatches() {
    try {
      const matches = wx.getStorageSync(STORAGE_KEY.MATCHES)
      return matches || []
    } catch (e) {
      console.error('获取比赛记录失败', e)
      return []
    }
  }

  // 保存比赛记录
  saveMatches(matches) {
    try {
      wx.setStorageSync(STORAGE_KEY.MATCHES, matches)
      return true
    } catch (e) {
      console.error('保存比赛记录失败', e)
      return false
    }
  }

  // 添加比赛记录
  addMatch(match) {
    const matches = this.getMatches()
    match.id = Date.now()
    match.createTime = new Date().toISOString()
    matches.unshift(match) // 新记录在前面
    return this.saveMatches(matches)
  }

  // 删除比赛记录
  deleteMatch(matchId) {
    const matches = this.getMatches().filter(m => m.id !== matchId)
    return this.saveMatches(matches)
  }

  // 获取设置
  getSettings() {
    try {
      const settings = wx.getStorageSync(STORAGE_KEY.SETTINGS)
      return settings || { 
        defaultGameType: 'snooker', 
        defaultTotalGames: 7,
        customRules: []
      }
    } catch (e) {
      console.error('获取设置失败', e)
      return { defaultGameType: 'snooker', defaultTotalGames: 7, customRules: [] }
    }
  }

  // 保存设置
  saveSettings(settings) {
    try {
      wx.setStorageSync(STORAGE_KEY.SETTINGS, settings)
      return true
    } catch (e) {
      console.error('保存设置失败', e)
      return false
    }
  }

  // 清空所有数据
  clearAll() {
    try {
      wx.clearStorageSync()
      return true
    } catch (e) {
      console.error('清空数据失败', e)
      return false
    }
  }
}

module.exports = new Storage()
