const storage = require('../../utils/storage')
const GameHelper = require('../../utils/gameHelper')
const cloudStorage = require('../../utils/cloudStorage')

Page({
  data: {
    currentTab: 'snooker',
    players: [],
    playerStats: [],
    leaderboard: [],
    selectedPlayers: [],
    compareData: {
      p1Stats: { wins: 0, winRate: 0, fouls: 0 },
      p2Stats: { wins: 0, winRate: 0, fouls: 0 },
      p1Wins: 0,
      p2Wins: 0
    }
  },

  onLoad() {
    this.loadData()
  },

  onShow() {
    this.loadData()
  },

  loadData() {
    const players = storage.getPlayers()
    const matches = storage.getMatches()
    const { currentTab } = this.data

    // 计算每个选手的统计数据
    const playerStats = players.map(player => {
      const stats = GameHelper.calculatePlayerStats(player, matches, currentTab)
      return {
        ...player,
        ...stats,
        checked: this.data.selectedPlayers.some(p => p.id === player.id)
      }
    })

    // 获取排行榜
    const leaderboard = GameHelper.getLeaderboard(players, matches, currentTab).slice(0, 5)

    this.setData({
      players,
      playerStats,
      leaderboard
    })

    // 如果已选择选手，更新对比数据
    if (this.data.selectedPlayers.length === 2) {
      this.updateCompareData()
    }
  },

  // 同步选手数据到云端
  async syncToCloud() {
    const cloudSettings = wx.getStorageSync('cloud_settings') || {}
    if (!cloudSettings.enabled || !cloudSettings.envId) {
      return
    }

    try {
      cloudStorage.init(cloudSettings.envId)
      const players = storage.getPlayers()
      await cloudStorage.savePlayers(players)
      console.log('选手数据已同步到云端')
    } catch (e) {
      console.error('同步选手到云端失败:', e)
    }
  },

  // 切换标签
  switchTab(e) {
    const tab = e.currentTarget.dataset.tab
    this.setData({ currentTab: tab })
    this.loadData()
  },

  // 选择选手
  selectPlayer(e) {
    const player = e.currentTarget.dataset.player
    this.togglePlayerSelect({ currentTarget: { dataset: { id: player.id } } })
  },

  // 切换选手选择状态
  togglePlayerSelect(e) {
    const id = e.currentTarget.dataset.id
    let { selectedPlayers, players } = this.data

    const index = selectedPlayers.findIndex(p => p.id === id)
    if (index !== -1) {
      selectedPlayers.splice(index, 1)
    } else {
      if (selectedPlayers.length >= 2) {
        selectedPlayers.shift()
      }
      const player = players.find(p => p.id === id)
      if (player) {
        selectedPlayers.push(player)
      }
    }

    this.setData({ selectedPlayers })

    // 如果选择了两个选手，更新对比数据
    if (selectedPlayers.length === 2) {
      this.updateCompareData()
    }
  },

  // 更新对比数据
  updateCompareData() {
    const { selectedPlayers, currentTab } = this.data
    const matches = storage.getMatches()

    const player1 = selectedPlayers[0]
    const player2 = selectedPlayers[1]

    const compare = GameHelper.comparePlayers(player1, player2, matches, currentTab)

    this.setData({
      compareData: {
        p1Stats: {
          name: player1.name,
          ...compare.p1Stats
        },
        p2Stats: {
          name: player2.name,
          ...compare.p2Stats
        },
        p1Wins: compare.p1Wins,
        p2Wins: compare.p2Wins
      }
    })
  },

  // 清除对比
  clearCompare() {
    this.setData({
      selectedPlayers: [],
      compareData: {
        p1Stats: { wins: 0, winRate: 0, fouls: 0 },
        p2Stats: { wins: 0, winRate: 0, fouls: 0 },
        p1Wins: 0,
        p2Wins: 0
      }
    })
  },

  // 显示添加选手弹窗
  showAddPlayer() {
    wx.showModal({
      title: '添加选手',
      editable: true,
      placeholderText: '请输入选手姓名',
      success: (res) => {
        if (res.confirm && res.content.trim()) {
          const name = res.content.trim()
          
          // 检查是否已存在
          const { players } = this.data
          if (players.find(p => p.name === name)) {
            wx.showToast({
              title: '选手已存在',
              icon: 'none'
            })
            return
          }

          storage.addPlayer({ name })
          wx.showToast({
            title: '添加成功',
            icon: 'success'
          })
          this.loadData()
          // 同步到云端
          this.syncToCloud()
        }
      }
    })
  },

  // 编辑选手
  editPlayer(e) {
    const id = e.currentTarget.dataset.id
    const { players } = this.data
    const player = players.find(p => p.id === id)

    wx.showModal({
      title: '编辑选手',
      editable: true,
      placeholderText: '请输入新的姓名',
      content: player.name,
      success: (res) => {
        if (res.confirm && res.content.trim()) {
          const name = res.content.trim()

          // 检查名称是否与其他选手冲突
          if (name !== player.name && players.find(p => p.name === name && p.id !== id)) {
            wx.showToast({
              title: '选手名称已存在',
              icon: 'none'
            })
            return
          }

          storage.updatePlayer(id, { name })
          wx.showToast({
            title: '修改成功',
            icon: 'success'
          })
          this.loadData()
          // 同步到云端
          this.syncToCloud()
        }
      }
    })
  },

  // 删除选手
  deletePlayer(e) {
    const id = e.currentTarget.dataset.id
    const { players } = this.data
    const player = players.find(p => p.id === id)

    wx.showModal({
      title: '删除选手',
      content: `确定要删除选手「${player.name}」吗？`,
      success: (res) => {
        if (res.confirm) {
          storage.deletePlayer(id)
          wx.showToast({
            title: '删除成功',
            icon: 'success'
          })
          
          // 清除选中状态
          const { selectedPlayers } = this.data
          const newSelected = selectedPlayers.filter(p => p.id !== id)
          this.setData({ selectedPlayers: newSelected })

          this.loadData()
          // 同步到云端
          this.syncToCloud()
        }
      }
    })
  }
})
