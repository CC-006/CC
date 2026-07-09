// 游戏规则助手
const GameHelper = {
  // 游戏类型
  GAME_TYPE: {
    SNOOKER: 'snooker',
    EIGHT_BALL: 'eight_ball'
  },

  // 获取游戏类型名称
  getGameTypeName(type) {
    const names = {
      snooker: '斯诺克',
      eight_ball: '中式八球'
    }
    return names[type] || type
  },

  // 斯诺克球分值
  SNOOKER_POINTS: {
    red: 1,
    yellow: 2,
    green: 3,
    brown: 4,
    blue: 5,
    pink: 6,
    black: 7
  },

  // 斯诺克犯规罚分
  SNOOKER_FOUL_POINTS: [4, 5, 6, 7],

  // 计算选手统计
  calculatePlayerStats(player, matches, gameType) {
    const playerMatches = matches.filter(m => 
      m.gameType === gameType && 
      (m.player1.id === player.id || m.player2.id === player.id)
    )

    const totalGames = playerMatches.length
    const wins = playerMatches.filter(m => {
      const winnerId = m.winnerId
      return winnerId === player.id
    }).length

    const winRate = totalGames > 0 ? ((wins / totalGames) * 100).toFixed(1) : 0

    // 计算犯规次数（仅斯诺克）
    let fouls = 0
    if (gameType === 'snooker') {
      playerMatches.forEach(match => {
        if (match.player1.id === player.id && match.player1.fouls) {
          fouls += match.player1.fouls
        }
        if (match.player2.id === player.id && match.player2.fouls) {
          fouls += match.player2.fouls
        }
      })
    }

    return {
      totalGames,
      wins,
      winRate,
      fouls
    }
  },

  // 获取排行榜
  getLeaderboard(players, matches, gameType) {
    const stats = players.map(player => {
      const stat = this.calculatePlayerStats(player, matches, gameType)
      return {
        ...player,
        ...stat
      }
    })

    // 按胜率排序
    return stats.sort((a, b) => b.winRate - a.winRate)
  },

  // 对比两名选手
  comparePlayers(player1, player2, matches, gameType) {
    const headToHead = matches.filter(m => 
      m.gameType === gameType &&
      ((m.player1.id === player1.id && m.player2.id === player2.id) ||
       (m.player1.id === player2.id && m.player2.id === player1.id))
    )

    const p1Wins = headToHead.filter(m => m.winnerId === player1.id).length
    const p2Wins = headToHead.filter(m => m.winnerId === player2.id).length

    return {
      headToHead,
      p1Wins,
      p2Wins,
      p1Stats: this.calculatePlayerStats(player1, matches, gameType),
      p2Stats: this.calculatePlayerStats(player2, matches, gameType)
    }
  },

  // 验证比赛数据
  validateMatch(match) {
    if (!match.gameType || !['snooker', 'eight_ball'].includes(match.gameType)) {
      return { valid: false, error: '游戏类型无效' }
    }
    if (!match.player1 || !match.player2) {
      return { valid: false, error: '选手信息不完整' }
    }
    if (match.player1.id === match.player2.id) {
      return { valid: false, error: '不能选择相同选手' }
    }
    if (!match.totalGames || match.totalGames < 1) {
      return { valid: false, error: '总局数无效' }
    }
    return { valid: true }
  }
}

module.exports = GameHelper
