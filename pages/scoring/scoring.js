const storage = require('../../utils/storage')
const GameHelper = require('../../utils/gameHelper')
const cloudStorage = require('../../utils/cloudStorage')
const app = getApp()

Page({
  data: {
    // 设置界面数据
    gameType: 'snooker',
    totalGames: 7,
    player1: {},
    player2: {},
    players: [],
    canStart: false,
    customRules: [],
    selectedCustomRule: null,
    
    // 自定义玩法管理
    showCustomRuleManager: false,
    showCustomRuleModal: false,
    editingRule: null,
    ruleForm: {
      name: '',
      totalGames: 5,
      totalGamesIndex: 2,  // 默认选中第3个（5局）
      useFrameSystem: true,  // 是否采用局分制
      breakWinnerStays: true,
      foulPenalty: 'none',
      callPocket: false,
      timeLimit: 0
    },
    
    // 比赛进行中数据
    matchStarted: false,
    matchEnded: false,
    gameTypeName: '',
    currentFrame: 1,
    currentPlayer: 1,
    match: {
      gameType: '',
      totalGames: 0,
      player1: {},
      player2: {},
      frames: [],
      startTime: null,
      endTime: null
    },
    
    // 计时器
    timer: 0,
    timerDisplay: '00:00',
    timerInterval: null,
    
    // 击打倒计时
    timeLimit: 0,
    shotTimer: 0,
    shotTimerDisplay: '00',
    shotTimerInterval: null,
    
    // 结果界面
    winnerName: '',
    totalTime: ''
  },

  onLoad(options) {
    // 优先从 URL 参数获取，否则从 storage 获取，否则使用默认值
    const type = options.type || wx.getStorageSync('selected_game_type') || 'snooker'
    const settings = storage.getSettings()

    // 清除 storage 中的临时值
    wx.removeStorageSync('selected_game_type')

    // 检测是否显示自定义玩法管理面板
    const showCustomRuleManager = options.mode === 'custom_rules'
    
    this.initPage(type, settings, showCustomRuleManager)
  },

  // 初始化页面状态
  initPage(type, settings, showCustomRuleManager) {
    settings = settings || storage.getSettings()
    
    // 加载自定义玩法
    const customRules = settings.customRules || []
    
    // 重置所有比赛状态，确保每次进入都是新比赛设置界面
    this.setData({
      gameType: type || this.data.gameType || 'snooker',
      totalGames: settings.defaultTotalGames,
      players: storage.getPlayers(),
      customRules: customRules,
      selectedCustomRule: null,
      showCustomRuleManager: showCustomRuleManager || false,
      
      // 重置比赛状态
      matchStarted: false,
      matchEnded: false,
      player1: {},
      player2: {},
      canStart: false,
      
      // 重置比赛进行中数据
      match: {
        gameType: '',
        totalGames: 0,
        player1: {},
        player2: {},
        frames: [],
        startTime: null,
        endTime: null
      },
      currentFrame: 1,
      currentPlayer: 1,
      timer: 0,
      timerDisplay: '00:00',
      winnerName: '',
      totalTime: ''
    })
  },

  // 每次显示页面时检查并重置状态
  onShow() {
    // 如果当前显示的是结束界面，重置为设置界面
    if (this.data.matchEnded) {
      console.log('检测到比赛已结束，重置页面状态')
      this.initPage()
    }
  },

  onUnload() {
    if (this.data.timerInterval) {
      clearInterval(this.data.timerInterval)
    }
  },

  // 更新能否开始比赛
  updateCanStart() {
    const { player1, player2 } = this.data
    this.setData({
      canStart: player1.id && player2.id && player1.id !== player2.id
    })
  },

  // 选择游戏类型
  selectGameType(e) {
    const type = e.currentTarget.dataset.type
    this.setData({ gameType: type, selectedCustomRule: null })
  },

  // 选择自定义玩法
  selectCustomRule(e) {
    const ruleIndex = parseInt(e.currentTarget.dataset.index)
    const rule = this.data.customRules[ruleIndex]
    
    this.setData({
      selectedCustomRule: rule,
      gameType: 'custom',
      totalGames: rule.totalGames
    })
  },

  // 清除自定义玩法
  clearCustomRule() {
    this.setData({
      selectedCustomRule: null,
      gameType: 'snooker',
      totalGames: 7
    })
  },

  // 选择总局数
  selectTotalGames(e) {
    const count = parseInt(e.currentTarget.dataset.count)
    this.setData({ totalGames: count })
  },

  // 选择选手1
  selectPlayer1() {
    this.showPlayerPicker(1)
  },

  // 选择选手2
  selectPlayer2() {
    this.showPlayerPicker(2)
  },

  // 显示选手选择器
  showPlayerPicker(playerNum) {
    const { players } = this.data
    if (players.length === 0) {
      wx.showToast({
        title: '请先添加选手',
        icon: 'none'
      })
      setTimeout(() => {
        wx.switchTab({
          url: '/pages/players/players'
        })
      }, 1500)
      return
    }

    const playerNames = players.map(p => p.name)
    wx.showActionSheet({
      itemList: playerNames,
      success: (res) => {
        const selectedPlayer = players[res.tapIndex]
        if (playerNum === 1) {
          this.setData({ player1: selectedPlayer })
        } else {
          this.setData({ player2: selectedPlayer })
        }
        this.updateCanStart()
      }
    })
  },

  // 开始比赛
  startMatch() {
    if (!this.data.canStart) {
      wx.showToast({
        title: '请先设置比赛参数',
        icon: 'none'
      })
      return
    }

    const { gameType, totalGames, player1, player2, selectedCustomRule } = this.data
    const timeLimit = selectedCustomRule ? selectedCustomRule.timeLimit : 0
    const useFrameSystem = selectedCustomRule ? (selectedCustomRule.useFrameSystem !== false) : true
    
    this.setData({
      matchStarted: true,
      timeLimit: timeLimit,
      gameTypeName: GameHelper.getGameTypeName(gameType),
      match: {
        gameType,
        totalGames,
        timeLimit,
        useFrameSystem,
        player1: {
          id: player1.id,
          name: player1.name,
          frames: 0,
          score: 0,
          breakScore: 0,
          fouls: 0
        },
        player2: {
          id: player2.id,
          name: player2.name,
          frames: 0,
          score: 0,
          breakScore: 0,
          fouls: 0
        },
        frames: [],
        startTime: new Date().toISOString()
      },
      currentPlayer: 1
    })

    // 同步到投屏页面
    this.syncToScreen()

    this.startTimer()
    
    // 如果有击打限时，启动击打倒计时
    if (timeLimit > 0) {
      this.startShotTimer()
    }
  },

  // 开始计时
  startTimer() {
    this.setData({
      timer: 0,
      timerDisplay: '00:00'
    })

    this.data.timerInterval = setInterval(() => {
      const timer = this.data.timer + 1
      const minutes = Math.floor(timer / 60)
      const seconds = timer % 60
      this.setData({
        timer,
        timerDisplay: `${minutes.toString().padStart(2, '0')}:${seconds.toString().padStart(2, '0')}`
      })
      
      // 同步到投屏页面
      this.syncToScreen()
    }, 1000)
  },

  // 停止计时
  stopTimer() {
    if (this.data.timerInterval) {
      clearInterval(this.data.timerInterval)
      this.data.timerInterval = null
    }
    // 同时停止击打倒计时
    this.stopShotTimer()
  },

  // 开始击打倒计时
  startShotTimer() {
    const { timeLimit } = this.data
    if (timeLimit <= 0) return

    this.setData({
      shotTimer: timeLimit,
      shotTimerDisplay: timeLimit.toString()
    })

    this.data.shotTimerInterval = setInterval(() => {
      const timer = this.data.shotTimer - 1
      
      if (timer <= 0) {
        // 超时处理
        this.handleShotTimeout()
        return
      }
      
      this.setData({
        shotTimer: timer,
        shotTimerDisplay: timer.toString()
      })
      
      // 同步到投屏页面
      this.syncToScreen()
    }, 1000)
  },

  // 停止击打倒计时
  stopShotTimer() {
    if (this.data.shotTimerInterval) {
      clearInterval(this.data.shotTimerInterval)
      this.data.shotTimerInterval = null
    }
  },

  // 重置击打倒计时
  resetShotTimer() {
    const { timeLimit } = this.data
    if (timeLimit <= 0) return

    this.setData({
      shotTimer: timeLimit,
      shotTimerDisplay: timeLimit.toString()
    })
  },

  // 击打超时处理
  handleShotTimeout() {
    // 如果比赛已结束，不处理超时
    if (this.data.matchEnded) {
      return
    }
    
    this.stopShotTimer()
    const { currentPlayer, match } = this.data
    
    const playerName = currentPlayer === 1 ? match.player1.name : match.player2.name
    
    wx.showModal({
      title: '超时！',
      content: `${playerName} 击打超时，当前局判负`,
      showCancel: false,
      success: () => {
        // 超时选手本局判负
        this.timeoutLoseFrame()
      }
    })
  },

  // 超时判负本局
  timeoutLoseFrame() {
    const { currentPlayer, match, currentFrame } = this.data
    const winner = currentPlayer === 1 ? 2 : 1  // 超时方输

    if (winner === 1) {
      match.player1.frames += 1
    } else {
      match.player2.frames += 1
    }

    // 记录本局
    match.frames.push({
      frameNumber: currentFrame,
      winner: winner,
      reason: 'timeout'
    })

    // 检查比赛是否结束
    const framesToWin = Math.ceil(match.totalGames / 2)
    const p1Frames = match.player1.frames
    const p2Frames = match.player2.frames

    if (p1Frames >= framesToWin || p2Frames >= framesToWin) {
      this.setData({ match })
      this.syncToScreen()
      this.endMatch(p1Frames >= framesToWin ? 1 : 2)
    } else {
      // 进入下一局
      this.setData({
        match,
        currentFrame: currentFrame + 1,
        currentPlayer: winner
      })
      
      // 重置本局分数
      match.player1.score = 0
      match.player1.breakScore = 0
      match.player2.score = 0
      match.player2.breakScore = 0

      const winnerName = winner === 1 ? match.player1.name : match.player2.name
      wx.showToast({
        title: `${winnerName}获胜（超时判负）`,
        icon: 'success'
      })

      this.vibrate()
      this.syncToScreen()
      
      // 重启击打倒计时
      this.startShotTimer()
    }
  },

  // 斯诺克：加分
  addScore(e) {
    const points = parseInt(e.currentTarget.dataset.points)
    const { currentPlayer, match } = this.data

    if (currentPlayer === 1) {
      match.player1.score += points
      match.player1.breakScore += points
    } else {
      match.player2.score += points
      match.player2.breakScore += points
    }

    this.setData({ match })
    this.resetShotTimer()  // 重置击打倒计时
    this.vibrate()
    
    // 同步到投屏页面
    this.syncToScreen()
  },

  // 斯诺克：犯规
  foul(e) {
    const points = parseInt(e.currentTarget.dataset.points)
    const { currentPlayer, match } = this.data

    // 当前选手犯规，对方加分
    if (currentPlayer === 1) {
      match.player1.fouls += 1
      match.player1.breakScore = 0
      match.player2.score += points
    } else {
      match.player2.fouls += 1
      match.player2.breakScore = 0
      match.player1.score += points
    }

    // 犯规后切换击球权，重置倒计时
    this.setData({
      match,
      currentPlayer: currentPlayer === 1 ? 2 : 1
    })
    this.resetShotTimer()

    wx.showToast({
      title: `犯规罚${points}分`,
      icon: 'none'
    })

    this.vibrate()
    
    // 同步到投屏页面
    this.syncToScreen()
  },

  // 切换击球手
  switchPlayer() {
    const { currentPlayer, match } = this.data

    // 重置当前选手的单杆分
    if (currentPlayer === 1) {
      match.player1.breakScore = 0
    } else {
      match.player2.breakScore = 0
    }

    const newPlayer = currentPlayer === 1 ? 2 : 1
    this.setData({
      match,
      currentPlayer: newPlayer
    })
    this.resetShotTimer()  // 重置击打倒计时

    this.vibrate()
    
    // 同步到投屏页面
    this.syncToScreen()
  },

  // 结束本局
  endFrame() {
    const { match, currentFrame, currentPlayer } = this.data

    // 确定本局获胜者（分数高的）
    const p1WinsFrame = match.player1.score > match.player2.score
    const winner = p1WinsFrame ? 1 : 2

    if (winner === 1) {
      match.player1.frames += 1
    } else {
      match.player2.frames += 1
    }

    // 记录本局详情
    match.frames.push({
      frameNumber: currentFrame,
      player1Score: match.player1.score,
      player2Score: match.player2.score,
      winner
    })

    // 重置本局分数
    match.player1.score = 0
    match.player1.breakScore = 0
    match.player2.score = 0
    match.player2.breakScore = 0

    // 检查是否有人达到胜局数
    const framesToWin = Math.ceil(match.totalGames / 2)
    const p1Frames = match.player1.frames
    const p2Frames = match.player2.frames

    if (p1Frames >= framesToWin || p2Frames >= framesToWin) {
      this.endMatch(p1Frames >= framesToWin ? 1 : 2)
    } else {
      const newPlayer = winner === 1 ? 2 : 1
      this.setData({
        match,
        currentFrame: currentFrame + 1,
        currentPlayer: newPlayer
      })
      this.startShotTimer()  // 重新启动击打倒计时

      wx.showToast({
        title: `选手${winner}胜出本局`,
        icon: 'success'
      })
    }

    this.vibrate()
    
    // 同步到投屏页面
    this.syncToScreen()
  },

  // ========== 自定义比赛操作 ==========

  // 自定义比赛：加分
  addCustomScore(e) {
    const points = parseInt(e.currentTarget.dataset.points)
    const { currentPlayer, match } = this.data

    if (currentPlayer === 1) {
      match.player1.score += points
    } else {
      match.player2.score += points
    }

    this.setData({ match })
    this.resetShotTimer()
    this.vibrate()
    
    // 同步到投屏页面
    this.syncToScreen()
  },

  // 自定义比赛：犯规
  customFoul(e) {
    const points = parseInt(e.currentTarget.dataset.points)
    const { currentPlayer, match } = this.data
    const foulPlayer = currentPlayer
    const nextPlayer = currentPlayer === 1 ? 2 : 1

    // 犯规方减分（最低为0）
    if (foulPlayer === 1) {
      match.player1.score = Math.max(0, match.player1.score - points)
    } else {
      match.player2.score = Math.max(0, match.player2.score - points)
    }

    // 犯规后切换击球权，重置倒计时
    this.setData({
      match,
      currentPlayer: nextPlayer
    })
    this.resetShotTimer()

    const foulName = foulPlayer === 1 ? match.player1.name : match.player2.name
    const nextName = nextPlayer === 1 ? match.player1.name : match.player2.name
    wx.showToast({
      title: `${foulName}犯规，${nextName}继续`,
      icon: 'none'
    })

    this.vibrate()
    
    // 同步到投屏页面
    this.syncToScreen()
  },

  // 自定义比赛：结束本局（选择获胜方）
  endCustomFrame() {
    const { match, currentFrame } = this.data
    const p1Name = match.player1.name
    const p2Name = match.player2.name

    wx.showModal({
      title: '选择本局获胜方',
      content: `${p1Name} 或 ${p2Name} 获胜？`,
      confirmText: p2Name,
      cancelText: p1Name,
      success: (res) => {
        const winner = res.confirm ? 2 : 1
        this.processCustomFrameEnd(winner)
      }
    })
  },

  // 处理自定义比赛本局结束
  processCustomFrameEnd(winner) {
    const { match, currentFrame } = this.data

    // 获胜方加一分
    if (winner === 1) {
      match.player1.frames += 1
    } else {
      match.player2.frames += 1
    }

    // 记录本局
    match.frames.push({
      frameNumber: currentFrame,
      player1Score: match.player1.score,
      player2Score: match.player2.score,
      winner: winner
    })

    // 检查比赛是否结束
    const framesToWin = Math.ceil(match.totalGames / 2)
    const p1Frames = match.player1.frames
    const p2Frames = match.player2.frames

    if (p1Frames >= framesToWin || p2Frames >= framesToWin) {
      this.setData({ match })
      this.vibrate()
      this.syncToScreen()
      this.endMatch(p1Frames >= framesToWin ? 1 : 2)
    } else {
      // 重置本局分数
      match.player1.score = 0
      match.player2.score = 0

      this.setData({
        match,
        currentFrame: currentFrame + 1
      })
      this.startShotTimer()

      const winnerName = winner === 1 ? match.player1.name : match.player2.name
      wx.showToast({
        title: `${winnerName}胜出本局`,
        icon: 'success'
      })

      this.vibrate()
      this.syncToScreen()
    }
  },

  // 中式八球：结束本局（选择获胜方）
  endEightBallFrame() {
    const { match } = this.data
    const p1Name = match.player1.name
    const p2Name = match.player2.name

    wx.showModal({
      title: '选择本局获胜方',
      content: `${p1Name} 或 ${p2Name} 获胜？`,
      confirmText: p2Name,
      cancelText: p1Name,
      success: (res) => {
        const winner = res.confirm ? 2 : 1  // confirm=true 为选手2，cancel 为选手1
        this.processEightBallFrameEnd(winner)
      }
    })
  },

  // 处理中式八球本局结束
  processEightBallFrameEnd(winner) {
    const { match, currentFrame } = this.data

    // 获胜方加一分
    if (winner === 1) {
      match.player1.frames += 1
    } else {
      match.player2.frames += 1
    }

    // 记录本局
    match.frames.push({
      frameNumber: currentFrame,
      winner: winner
    })

    // 检查比赛是否结束
    const framesToWin = Math.ceil(match.totalGames / 2)
    const p1Frames = match.player1.frames
    const p2Frames = match.player2.frames

    if (p1Frames >= framesToWin || p2Frames >= framesToWin) {
      // 比赛结束
      this.setData({ match })
      this.vibrate()
      this.syncToScreen()
      this.endMatch(p1Frames >= framesToWin ? 1 : 2)
    } else {
      // 获胜方继续开球（不切换 currentPlayer）
      this.setData({
        match,
        currentFrame: currentFrame + 1
      })
      this.startShotTimer()  // 重新启动击打倒计时

      const winnerName = winner === 1 ? match.player1.name : match.player2.name
      wx.showToast({
        title: `${winnerName}胜出本局，下局继续开球`,
        icon: 'success'
      })

      this.vibrate()
      this.syncToScreen()
    }
  },

  // 结束比赛
  async endMatch(winner) {
    // 先停止所有计时器，防止超时弹窗
    this.stopShotTimer()
    this.stopTimer()

    const { match } = this.data
    match.endTime = new Date().toISOString()
    match.winnerId = winner === 1 ? match.player1.id : match.player2.id

    // 保存比赛记录
    storage.addMatch(match)

    // 保存默认设置
    storage.saveSettings({
      defaultGameType: match.gameType,
      defaultTotalGames: match.totalGames
    })

    const winnerName = winner === 1 ? match.player1.name : match.player2.name
    const totalTime = this.data.timerDisplay

    this.setData({
      matchEnded: true,
      match,
      winnerName,
      totalTime
    })

    // 自动同步到云端
    this.autoSyncToCloud()

    wx.showToast({
      title: `${winnerName}获胜！`,
      icon: 'success',
      duration: 2000
    })
  },

  // 自动同步到云端
  async autoSyncToCloud() {
    const cloudSettings = wx.getStorageSync('cloud_settings') || {}

    // 如果没有启用云存储，直接返回
    if (!cloudSettings.enabled || !cloudSettings.envId) {
      console.log('云存储未启用，跳过自动同步')
      return
    }

    try {
      console.log('========== 自动同步到云端 ==========')

      // 初始化云开发
      cloudStorage.init(cloudSettings.envId)

      // 获取所有数据
      const players = storage.getPlayers()
      const matches = storage.getMatches()
      const settings = storage.getSettings()

      // 上传到云端
      await Promise.all([
        cloudStorage.savePlayers(players),
        cloudStorage.saveMatches(matches),
        cloudStorage.saveSettings(settings)
      ])

      console.log('✓ 自动同步成功')

      wx.showToast({
        title: '已同步到云端',
        icon: 'success',
        duration: 1500
      })
    } catch (e) {
      console.error('自动同步失败:', e)
    }
  },

  // 暂停比赛
  pauseMatch() {
    wx.showModal({
      title: '暂停比赛',
      content: '比赛将暂停计时，确定要暂停吗？',
      success: (res) => {
        if (res.confirm) {
          this.stopTimer()
          wx.showToast({
            title: '比赛已暂停',
            icon: 'none'
          })
        }
      }
    })
  },

  // 跳转投屏页面
  goToScreen() {
    // 先同步数据到全局
    this.syncToScreen()
    // 跳转到投屏页面
    wx.navigateTo({
      url: '/pages/screen/screen'
    })
  },

  // 放弃比赛（中途结束）
  abandonMatch() {
    wx.showModal({
      title: '放弃比赛',
      content: '确定要放弃当前比赛吗？比赛结果将不会保存。',
      success: (res) => {
        if (res.confirm) {
          this.stopTimer()
          wx.navigateBack()
        }
      }
    })
  },

  // 返回首页
  goHome() {
    wx.switchTab({
      url: '/pages/index/index'
    })
  },

  // 查看历史详情
  viewHistory() {
    wx.switchTab({
      url: '/pages/history/history'
    })
  },

  // 震动反馈
  vibrate() {
    wx.vibrateShort({
      type: 'light'
    })
  },

  // 同步数据到投屏页面
  syncToScreen() {
    if (app && app.setCurrentMatch) {
      const { match, currentFrame, currentPlayer, gameTypeName, timerDisplay, matchStarted, matchEnded, winnerName, timeLimit, shotTimer, shotTimerDisplay } = this.data
      
      // 只要有比赛数据就同步，不管是否开始或结束
      if (match && match.player1 && match.player2) {
        app.setCurrentMatch({
          matchStarted,
          matchEnded,
          winnerName,
          
          gameType: match.gameType,
          gameTypeName,
          currentFrame,
          totalGames: match.totalGames,
          timeLimit,
          shotTimer,
          shotTimerDisplay,
          currentPlayer,
          player1: match.player1,
          player2: match.player2,
          timerDisplay
        })
      }
    }
  },

  // 页面卸载时清除投屏数据
  onUnload() {
    if (this.data.timerInterval) {
      clearInterval(this.data.timerInterval)
    }
    if (this.data.shotTimerInterval) {
      clearInterval(this.data.shotTimerInterval)
    }

    // 清除投屏数据
    if (app && app.clearCurrentMatch) {
      app.clearCurrentMatch()
    }
  },

  // ========== 自定义玩法管理 ==========

  // 显示自定义玩法管理面板
  showCustomRuleManager() {
    this.setData({ showCustomRuleManager: true })
  },

  // 隐藏自定义玩法管理面板
  hideCustomRuleManager() {
    this.setData({ showCustomRuleManager: false })
  },

  // 打开新建规则弹窗
  openNewRuleModal() {
    this.setData({
      showCustomRuleModal: true,
      editingRule: null,
      ruleForm: {
        name: '',
        totalGames: 5,
        totalGamesIndex: 2,
        useFrameSystem: true,
        breakWinnerStays: true,
        foulPenalty: 'none',
        callPocket: false,
        timeLimit: 0
      }
    })
  },

  // 编辑规则
  editRule(e) {
    const index = e.currentTarget.dataset.index
    const rule = this.data.customRules[index]
    
    // 计算 totalGames 对应的索引
    const range = [1, 3, 5, 7, 9, 11, 21]
    const totalGamesIndex = range.indexOf(rule.totalGames)
    
    this.setData({
      showCustomRuleModal: true,
      editingRule: index,
      ruleForm: { 
        ...rule,
        totalGamesIndex: totalGamesIndex >= 0 ? totalGamesIndex : 2
      }
    })
  },

  // 关闭弹窗
  closeModal() {
    this.setData({
      showCustomRuleModal: false,
      editingRule: null
    })
  },

  // 阻止事件冒泡
  stopPropagation() {
    // 空方法，用于阻止事件冒泡
  },

  // 更新表单数据（输入框）
  updateFormInput(e) {
    const field = e.currentTarget.dataset.field
    const value = e.detail.value

    this.setData({
      [`ruleForm.${field}`]: value
    })
  },

  // 更新表单数据（picker 选择）
  updateFormSelect(e) {
    const field = e.currentTarget.dataset.field
    let value = e.detail.value

    // 处理picker的值（索引转实际值）
    if (field === 'totalGames') {
      const range = [1, 3, 5, 7, 9, 11, 21]
      const index = parseInt(value)
      if (!isNaN(index) && index >= 0 && index < range.length) {
        value = range[index]
        // 同时更新索引
        this.setData({
          [`ruleForm.${field}`]: value,
          [`ruleForm.totalGamesIndex`]: index
        })
        return
      } else {
        return
      }
    }

    // 处理switch的值
    if (field === 'breakWinnerStays' || field === 'callPocket' || field === 'useFrameSystem') {
      value = e.detail.checked
    }

    // 处理犯规惩罚的点击
    if (e.currentTarget.dataset.value) {
      value = e.currentTarget.dataset.value
    }

    this.setData({
      [`ruleForm.${field}`]: value
    })
  },

  // 保存规则
  saveRule() {
    const form = this.data.ruleForm

    if (!form.name || !form.name.trim()) {
      wx.showToast({ title: '请输入玩法名称', icon: 'none' })
      return
    }

    const rule = {
      id: form.id || 'custom_' + Date.now(),
      name: form.name.trim(),
      totalGames: parseInt(form.totalGames) || 5,
      useFrameSystem: form.useFrameSystem !== false,  // 默认为true
      breakWinnerStays: form.breakWinnerStays,
      foulPenalty: form.foulPenalty,
      callPocket: form.callPocket,
      timeLimit: parseInt(form.timeLimit) || 0,
      createTime: form.createTime || new Date().toISOString()
    }

    let customRules = [...this.data.customRules]

    if (this.data.editingRule !== null) {
      // 编辑模式
      customRules[this.data.editingRule] = rule
    } else {
      // 新增模式
      customRules.push(rule)
    }

    this.setData({ customRules, showCustomRuleModal: false })
    this.saveCustomRules()

    wx.showToast({
      title: this.data.editingRule !== null ? '已更新' : '已添加',
      icon: 'success'
    })
  },

  // 删除规则
  deleteRule(e) {
    const index = e.currentTarget.dataset.index
    const rule = this.data.customRules[index]

    wx.showModal({
      title: '确认删除',
      content: `确定要删除玩法"${rule.name}"吗？`,
      confirmColor: '#e74c3c',
      success: (res) => {
        if (res.confirm) {
          const customRules = this.data.customRules.filter((_, i) => i !== index)
          this.setData({ customRules })
          this.saveCustomRules()
          wx.showToast({ title: '已删除', icon: 'success' })
        }
      }
    })
  },

  // 保存自定义规则
  saveCustomRules() {
    const settings = storage.getSettings()
    settings.customRules = this.data.customRules
    storage.saveSettings(settings)
  }
})
