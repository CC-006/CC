const GameHelper = require('../../utils/gameHelper')

Page({
  data: {
    // 比赛状态
    hasMatch: false,
    matchStarted: false,
    matchEnded: false,
    winnerName: '',
    
    // 比赛信息
    gameType: 'snooker',
    gameTypeName: '斯诺克',
    currentFrame: 1,
    totalGames: 7,
    framesToWin: 4,
    currentPlayer: 1,
    
    // 选手1
    player1Name: '',
    player1Frames: 0,
    player1Score: 0,
    player1Break: 0,
    
    // 选手2
    player2Name: '',
    player2Frames: 0,
    player2Score: 0,
    player2Break: 0,
    
    // 计时器
    timerDisplay: '00:00',
    
    // 自动刷新
    refreshInterval: null
  },

  onLoad() {
    // 设置自动刷新（每500ms更新一次，更快响应）
    this.data.refreshInterval = setInterval(() => {
      this.loadCurrentMatch()
    }, 500)
    
    // 立即加载一次
    this.loadCurrentMatch()
  },

  onUnload() {
    if (this.data.refreshInterval) {
      clearInterval(this.data.refreshInterval)
    }
  },

  onShow() {
    this.loadCurrentMatch()
  },

  // 加载当前比赛数据
  loadCurrentMatch() {
    const app = getApp()
    
    if (app && app.currentMatch) {
      const match = app.currentMatch
      const framesToWin = Math.ceil(match.totalGames / 2)
      
      this.setData({
        hasMatch: true,
        matchStarted: match.matchStarted || false,
        matchEnded: match.matchEnded || false,
        winnerName: match.winnerName || '',
        
        gameType: match.gameType,
        gameTypeName: GameHelper.getGameTypeName(match.gameType),
        currentFrame: match.currentFrame || 1,
        totalGames: match.totalGames || 7,
        framesToWin,
        currentPlayer: match.currentPlayer || 1,
        
        player1Name: match.player1?.name || '',
        player1Frames: match.player1?.frames || 0,
        player1Score: match.player1?.score || 0,
        player1Break: match.player1?.breakScore || 0,
        
        player2Name: match.player2?.name || '',
        player2Frames: match.player2?.frames || 0,
        player2Score: match.player2?.score || 0,
        player2Break: match.player2?.breakScore || 0,
        
        timerDisplay: match.timerDisplay || '00:00'
      })
    } else {
      this.setData({
        hasMatch: false
      })
    }
  }
})
