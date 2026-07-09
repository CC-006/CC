const storage = require('../../utils/storage')
const GameHelper = require('../../utils/gameHelper')

Page({
  data: {
    matches: [],
    gameTypeFilter: 'all',
    filteredMatches: [],
    showDetail: false,
    currentMatch: null
  },

  onLoad(options) {
    // 如果从详情页跳转，显示对应比赛
    if (options.id) {
      this.loadMatches()
      this.viewDetailById(parseInt(options.id))
    } else {
      this.loadMatches()
    }
  },

  onShow() {
    this.loadMatches()
  },

  // 加载比赛记录
  loadMatches() {
    const matches = storage.getMatches()
    const matchesWithDisplay = matches.map(match => ({
      ...match,
      gameTypeName: GameHelper.getGameTypeName(match.gameType),
      date: this.formatDate(new Date(match.createTime)),
      fullDate: this.formatFullDate(new Date(match.createTime)),
      duration: this.calculateDuration(match.startTime, match.endTime)
    }))

    this.setData({
      matches: matchesWithDisplay,
      filteredMatches: matchesWithDisplay
    })
  },

  // 按游戏类型筛选
  filterGameType(e) {
    const type = e.currentTarget.dataset.type
    this.setData({ gameTypeFilter: type })

    let filtered = this.data.matches
    if (type !== 'all') {
      filtered = this.data.matches.filter(m => m.gameType === type)
    }

    this.setData({ filteredMatches: filtered })
  },

  // 查看详情
  viewDetail(e) {
    const id = e.currentTarget.dataset.id
    this.viewDetailById(id)
  },

  viewDetailById(id) {
    const match = this.data.matches.find(m => m.id === id)
    if (match) {
      this.setData({
        showDetail: true,
        currentMatch: match
      })
    }
  },

  // 关闭详情
  closeDetail() {
    this.setData({
      showDetail: false,
      currentMatch: null
    })
  },

  // 阻止事件冒泡
  stopPropagation() {
    // 空函数，阻止点击关闭弹窗
  },

  // 删除比赛记录
  deleteMatch(e) {
    console.log('deleteMatch called', e)
    const id = e.currentTarget.dataset.id
    console.log('deleteMatch id:', id)
    const match = this.data.matches.find(m => m.id === id)
    console.log('deleteMatch match:', match)
    if (!match) return

    wx.showModal({
      title: '确认删除',
      content: `确定要删除这场比赛吗？\n\n${match.player1.name} VS ${match.player2.name}\n${match.date}`,
      confirmText: '删除',
      confirmColor: '#e74c3c',
      cancelText: '取消',
      success: (res) => {
        if (res.confirm) {
          storage.deleteMatch(id)
          // 同步更新选手统计数据
          this.updatePlayerStatsAfterDelete(match)
          this.loadMatches()
          this.closeDetail()
          wx.showToast({
            title: '已删除',
            icon: 'success'
          })
        }
      }
    })
  },

  // 删除比赛后更新选手统计
  updatePlayerStatsAfterDelete(match) {
    const players = storage.getPlayers()
    const p1Id = match.player1.id
    const p2Id = match.player2.id
    const p1Won = match.winnerId === 1
    const p2Won = match.winnerId === 2

    // 更新选手1统计
    const p1Index = players.findIndex(p => p.id === p1Id)
    if (p1Index !== -1 && players[p1Index].stats) {
      players[p1Index].stats.totalGames = Math.max(0, (players[p1Index].stats.totalGames || 0) - 1)
      if (p1Won) {
        players[p1Index].stats.wins = Math.max(0, (players[p1Index].stats.wins || 0) - 1)
      } else {
        players[p1Index].stats.losses = Math.max(0, (players[p1Index].stats.losses || 0) - 1)
      }
      if (players[p1Index].stats.totalGames > 0) {
        players[p1Index].stats.winRate = ((players[p1Index].stats.wins / players[p1Index].stats.totalGames) * 100).toFixed(1)
      } else {
        players[p1Index].stats.winRate = 0
      }
    }

    // 更新选手2统计
    const p2Index = players.findIndex(p => p.id === p2Id)
    if (p2Index !== -1 && players[p2Index].stats) {
      players[p2Index].stats.totalGames = Math.max(0, (players[p2Index].stats.totalGames || 0) - 1)
      if (p2Won) {
        players[p2Index].stats.wins = Math.max(0, (players[p2Index].stats.wins || 0) - 1)
      } else {
        players[p2Index].stats.losses = Math.max(0, (players[p2Index].stats.losses || 0) - 1)
      }
      if (players[p2Index].stats.totalGames > 0) {
        players[p2Index].stats.winRate = ((players[p2Index].stats.wins / players[p2Index].stats.totalGames) * 100).toFixed(1)
      } else {
        players[p2Index].stats.winRate = 0
      }
    }

    storage.savePlayers(players)
  },

  // 格式化日期
  formatDate(date) {
    const month = date.getMonth() + 1
    const day = date.getDate()
    const hour = date.getHours()
    const minute = date.getMinutes().toString().padStart(2, '0')
    return `${month}月${day}日 ${hour}:${minute}`
  },

  // 格式化完整日期
  formatFullDate(date) {
    const year = date.getFullYear()
    const month = date.getMonth() + 1
    const day = date.getDate()
    const hour = date.getHours()
    const minute = date.getMinutes().toString().padStart(2, '0')
    const second = date.getSeconds().toString().padStart(2, '0')
    return `${year}年${month}月${day}日 ${hour}:${minute}:${second}`
  },

  // 计算比赛用时
  calculateDuration(startTime, endTime) {
    if (!startTime || !endTime) return '--'
    
    const start = new Date(startTime)
    const end = new Date(endTime)
    const diff = Math.floor((end - start) / 1000)

    if (diff < 60) return `${diff}秒`
    if (diff < 3600) {
      const minutes = Math.floor(diff / 60)
      const seconds = diff % 60
      return `${minutes}分${seconds}秒`
    }
    const hours = Math.floor(diff / 3600)
    const minutes = Math.floor((diff % 3600) / 60)
    return `${hours}小时${minutes}分`
  }
})
