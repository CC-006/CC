const storage = require('../../utils/storage')
const GameHelper = require('../../utils/gameHelper')

Page({
  data: {
    recentMatches: [],
    stats: {
      totalPlayers: 0,
      totalMatches: 0,
      todayMatches: 0
    }
  },

  onLoad() {
    this.loadData()
  },

  onShow() {
    this.loadData()
  },

  loadData() {
    const matches = storage.getMatches()
    const recentMatches = matches.slice(0, 5).map(match => ({
      ...match,
      gameTypeName: GameHelper.getGameTypeName(match.gameType),
      date: this.formatDate(new Date(match.createTime))
    }))

    const players = storage.getPlayers()
    const today = new Date().toDateString()
    const todayMatches = matches.filter(m =>
      new Date(m.createTime).toDateString() === today
    ).length

    this.setData({
      recentMatches,
      stats: {
        totalPlayers: players.length,
        totalMatches: matches.length,
        todayMatches
      }
    })
  },

  // 开始记分 → 跳转记分页
  startScoring() {
    wx.switchTab({
      url: '/pages/scoring/scoring'
    })
  },

  // 实时监控
  goToLive() {
    wx.switchTab({
      url: '/pages/live/live'
    })
  },

  // 仿真推演
  goToSim() {
    wx.switchTab({
      url: '/pages/billiard-sim/billiard-sim'
    })
  },

  // 赛事生成
  goToMatchGenerator() {
    wx.switchTab({
      url: '/pages/match-generator/match-generator'
    })
  },

  // 历史记录
  goToHistory() {
    wx.navigateTo({
      url: '/pages/history/history'
    })
  },

  // 选手管理
  goToPlayers() {
    wx.navigateTo({
      url: '/pages/players/players'
    })
  },

  // 投屏显示
  goToScreen() {
    wx.navigateTo({
      url: '/pages/screen/screen'
    })
  },

  // 比赛详情
  viewMatchDetail(e) {
    const id = e.currentTarget.dataset.id
    wx.navigateTo({
      url: `/pages/history/history?id=${id}`
    })
  },

  formatDate(date) {
    const month = date.getMonth() + 1
    const day = date.getDate()
    const hour = date.getHours()
    const minute = date.getMinutes().toString().padStart(2, '0')
    return `${month}月${day}日 ${hour}:${minute}`
  }
})
