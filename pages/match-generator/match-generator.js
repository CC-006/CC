// 赛事生成页面 - 支持中式八球/斯诺克两种模式
// 模拟生成一局：使用物理引擎生成帧数据 → 导出JSON → 存储 → 模拟回放

Page({
  data: {
    // 模式选择
    gameMode: 'chinese8', // 'chinese8' | 'snooker'
    modeLabel: '中式八球',
    
    // 球桌配置
    tableWidth: 800,
    tableHeight: 400,
    displayWidth: 350,
    displayHeight: 175,
    
    // 球数据
    balls: [],
    ballCount: 16,
    gameStatus: '准备生成',
    
    // 选手分数
    player1: { name: '选手A', score: 0, active: true },
    player2: { name: '选手B', score: 0, active: false },
    
    // 生成状态
    isGenerating: false,
    generationProgress: 0,
    currentFrame: 0,
    totalFrames: 0,
    
    // 导出
    exportData: null,
    savedFilePath: '',
    savedFileName: '',
    exportHistory: []
  },

  // 内部状态
  _frameHistory: [],
  _shotHistory: [],
  _currentShot: null,
  _generationTimer: null,
  _physicsBalls: null,
  _physicsConfig: null,
  _initialBalls: null,

  onLoad() {
    this.calculateDisplaySize()
    this.initBalls()
    // 加载导出历史
    const history = wx.getStorageSync('exportHistory') || []
    this.setData({ exportHistory: history })
  },

  onReady() {
    this.drawTable()
  },

  onUnload() {
    this.stopGeneration()
  },

  // ==================== 模式切换 ====================
  switchToChinese8() {
    if (this.data.gameMode === 'chinese8') return
    this.setData({ gameMode: 'chinese8', modeLabel: '中式八球', gameStatus: '准备生成' })
    this._frameHistory = []
    this._shotHistory = []
    this.setData({ exportData: null, generationProgress: 0, currentFrame: 0, totalFrames: 0,
      'player1.score': 0, 'player2.score': 0 })
    this.initBalls()
    setTimeout(() => this.drawTable(), 100)
  },

  switchToSnooker() {
    if (this.data.gameMode === 'snooker') return
    this.setData({ gameMode: 'snooker', modeLabel: '斯诺克', gameStatus: '准备生成' })
    this._frameHistory = []
    this._shotHistory = []
    this.setData({ exportData: null, generationProgress: 0, currentFrame: 0, totalFrames: 0,
      'player1.score': 0, 'player2.score': 0 })
    this.initBalls()
    setTimeout(() => this.drawTable(), 100)
  },

  // ==================== 球桌初始化 ====================
  calculateDisplaySize() {
    const sysInfo = wx.getSystemInfoSync()
    const screenWidth = sysInfo.windowWidth - 40
    const ratio = this.data.tableHeight / this.data.tableWidth
    this.setData({
      displayWidth: screenWidth,
      displayHeight: screenWidth * ratio
    })
  },

  initBalls() {
    const scaleX = this.data.displayWidth / this.data.tableWidth
    const scaleY = this.data.displayHeight / this.data.tableHeight
    const R = 12 * scaleX

    let balls = []
    if (this.data.gameMode === 'chinese8') {
      // 中式八球：白球 + 15颗彩球（标准三角摆位）
      // 球桌物理坐标 800×400，球半径14
      // 置球点（foot spot）在台面纵轴线距底库约1/4处：x=600, y=200
      const footX = 600, footY = 200
      const ballDiam = 28  // 球直径，用于紧密排列
      // 三角形布局（5行，顶点在置球点，向底库方向延伸）
      const triangle = []
      for (let row = 0; row < 5; row++) {
        for (let col = 0; col <= row; col++) {
          triangle.push({
            x: Math.round(footX + row * ballDiam * Math.cos(Math.PI / 6)),
            y: Math.round(footY + (col - row / 2) * ballDiam)
          })
        }
      }
      // 标准摆球顺序：8号在第三行中间位置
      const ballOrder = [1, 9, 2, 10, 8, 11, 3, 12, 4, 13, 5, 14, 6, 15, 7]
      
      balls = [{ id: 0, type: 'cue', color: '#ffffff', name: '白球', number: 0 }]
      for (let i = 0; i < ballOrder.length; i++) {
        const id = ballOrder[i]
        const pos = triangle[i]
        const isSolid = (id >= 1 && id <= 7)
        balls.push({
          id: id,
          type: id === 8 ? 'black' : (isSolid ? 'solid' : 'stripe'),
          color: this._getChinese8Color(id),
          name: `${id}号球`,
          number: id,
          points: 0
        })
        // 用物理坐标存储
        this._physicsPositions = this._physicsPositions || []
        this._physicsPositions.push({ id: id, x: pos.x, y: pos.y })
      }
    } else {
      // 斯诺克：白球 + 15红 + 6彩球（标准国际规则摆放）
      // D区圆心在 x=150, y=200，半径约56
      // 彩球点位：
      //   黄球(2分): D区右上角 (150, 80)
      //   绿球(3分): D区右下角 (150, 320)
      //   棕球(4分): D区圆心 (150, 200)
      //   蓝球(5分): 球桌正中 (400, 200)
      //   粉球(6分): 蓝球与红球堆之间 (530, 200)
      //   黑球(7分): 红球堆后方底线 (680, 200)
      const colors = [
        { id: 16, color: '#f1c40f', name: '黄球', points: 2, px: 150, py: 80 },
        { id: 17, color: '#27ae60', name: '绿球', points: 3, px: 150, py: 320 },
        { id: 18, color: '#8b4513', name: '棕球', points: 4, px: 150, py: 200 },
        { id: 19, color: '#3498db', name: '蓝球', points: 5, px: 400, py: 200 },
        { id: 20, color: '#ff69b4', name: '粉球', points: 6, px: 520, py: 200 },
        { id: 21, color: '#1a1a1a', name: '黑球', points: 7, px: 710, py: 200 }
      ]
      
      balls = [{ id: 0, type: 'cue', color: '#ffffff', name: '白球', number: -1, points: 0 }]
      
      // 15颗红球：标准斯诺克三角形摆放在粉球后方
      // 标准点位：蓝球400, 粉球520, 红球三角顶点562, 黑球710
      const redGap = 28  // 球直径紧密排列
      const apexX = 562   // 三角形顶点（紧挨粉球后方，保持1球距离）
      const apexY = 200
      const snookerTriangle = []
      for (let row = 0; row < 5; row++) {
        for (let col = 0; col <= row; col++) {
          snookerTriangle.push({
            x: Math.round(apexX + row * redGap * Math.cos(Math.PI / 6)),
            y: Math.round(apexY + (col - row / 2) * redGap)
          })
        }
      }
      for (let i = 0; i < 15; i++) {
        balls.push({
          id: i + 1,
          type: 'red',
          color: '#e74c3c',
          name: '红球',
          number: -1,
          points: 1
        })
      }
      // 彩球
      colors.forEach(c => {
        balls.push({
          id: c.id,
          type: 'color',
          color: c.color,
          name: c.name,
          number: -1,
          points: c.points
        })
      })
    }

    // 转换到显示坐标
    balls = balls.map((b, idx) => {
      const physPos = this._getInitPhysPos(b.id, idx)
      return {
        ...b,
        x: physPos.x * scaleX,
        y: physPos.y * scaleY,
        radius: R,
        vx: 0, vy: 0,
        pocketed: false
      }
    })

    this.setData({ balls, ballCount: balls.length })
    this._initialBalls = JSON.parse(JSON.stringify(balls))
  },

  _getChinese8Color(id) {
    const colorMap = {
      1: '#f1c40f', 2: '#3498db', 3: '#e74c3c', 4: '#9b59b6',
      5: '#e67e22', 6: '#27ae60', 7: '#c0392b', 8: '#1a1a1a',
      9: '#f1c40f', 10: '#3498db', 11: '#e74c3c', 12: '#9b59b6',
      13: '#e67e22', 14: '#27ae60', 15: '#c0392b'
    }
    return colorMap[id] || '#888'
  },

  _getInitPhysPos(id, idx) {
    // 物理坐标（800x400）
    if (this.data.gameMode === 'chinese8') {
      if (id === 0) return { x: 150, y: 200 }  // 白球在开球线后方
      // 置球点 x=600, y=200，球直径28紧密排列
      const footX = 600, footY = 200, ballDiam = 28
      const ballOrder = [1, 9, 2, 10, 8, 11, 3, 12, 4, 13, 5, 14, 6, 15, 7]
      const orderIdx = ballOrder.indexOf(id)
      const row = Math.floor((Math.sqrt(8 * orderIdx + 1) - 1) / 2)
      const col = orderIdx - row * (row + 1) / 2
      return {
        x: Math.round(footX + row * ballDiam * Math.cos(Math.PI / 6)),
        y: Math.round(footY + (col - row / 2) * ballDiam)
      }
    } else {
      // 斯诺克：标准国际规则点位
      if (id === 0) return { x: 120, y: 240 }  // 白球在D区内
      if (id <= 15) {
        // 红球三角形，顶点在562（粉球520后方，保持1球距离）
        const redGap = 28, apexX = 562, apexY = 200
        const orderIdx = id - 1
        const row = Math.floor((Math.sqrt(8 * orderIdx + 1) - 1) / 2)
        const col = orderIdx - row * (row + 1) / 2
        return {
          x: Math.round(apexX + row * redGap * Math.cos(Math.PI / 6)),
          y: Math.round(apexY + (col - row / 2) * redGap)
        }
      }
      // 彩球点位（6颗）— 标准斯诺克点位
      const colorPositions = {
        16: { x: 150, y: 80 },    // 黄球 - D区右上角
        17: { x: 150, y: 320 },   // 绿球 - D区右下角
        18: { x: 150, y: 200 },   // 棕球 - D区圆心
        19: { x: 400, y: 200 },   // 蓝球 - 球桌正中
        20: { x: 520, y: 200 },   // 粉球 - 蓝球与红球堆之间
        21: { x: 710, y: 200 }    // 黑球 - 红球堆后方底线
      }
      return colorPositions[id] || { x: 400, y: 200 }
    }
  },

  // ==================== Canvas 绘制 ====================
  drawTable() {
    const query = wx.createSelectorQuery()
    query.select('#tableCanvas')
      .fields({ node: true, size: true })
      .exec((res) => {
        if (!res[0]) return
        const canvas = res[0].node
        const ctx = canvas.getContext('2d')
        const dpr = wx.getSystemInfoSync().pixelRatio

        canvas.width = this.data.displayWidth * dpr
        canvas.height = this.data.displayHeight * dpr
        ctx.scale(dpr, dpr)

        this.renderTable(ctx)
      })
  },

  renderTable(ctx) {
    const w = this.data.displayWidth
    const h = this.data.displayHeight

    // 清空
    ctx.clearRect(0, 0, w, h)

    // 边框
    ctx.fillStyle = '#5d4037'
    ctx.fillRect(0, 0, w, h)

    // 台呢
    ctx.fillStyle = '#1b5e20'
    ctx.fillRect(12, 12, w - 24, h - 24)

    // 袋口
    const pockets = [
      { x: 25, y: 25 }, { x: 400, y: 10 }, { x: 775, y: 25 },
      { x: 25, y: 375 }, { x: 400, y: 390 }, { x: 775, y: 375 }
    ]
    const scaleX = w / this.data.tableWidth
    const scaleY = h / this.data.tableHeight
    ctx.fillStyle = '#0a0a0a'
    pockets.forEach(p => {
      ctx.beginPath()
      ctx.arc(p.x * scaleX, p.y * scaleY, 14 * scaleX, 0, Math.PI * 2)
      ctx.fill()
    })

    // 斯诺克D形区
    if (this.data.gameMode === 'snooker') {
      ctx.strokeStyle = 'rgba(255,255,255,0.25)'
      ctx.lineWidth = 2
      ctx.beginPath()
      ctx.arc(200 * scaleX, 200 * scaleY, 70 * scaleX, Math.PI / 2, -Math.PI / 2)
      ctx.stroke()
      // 开球线
      ctx.beginPath()
      ctx.moveTo(200 * scaleX, 200 * scaleY - 70 * scaleX)
      ctx.lineTo(200 * scaleX, 200 * scaleY + 70 * scaleX)
      ctx.stroke()
    }

    // 中线
    ctx.strokeStyle = 'rgba(255,255,255,0.2)'
    ctx.lineWidth = 1.5
    ctx.beginPath()
    ctx.moveTo(400 * scaleX, 12)
    ctx.lineTo(400 * scaleX, h - 12)
    ctx.stroke()

    // 绘制球
    this.data.balls.forEach(ball => {
      if (ball.pocketed) return
      this.drawBall(ctx, ball)
    })
  },

  drawBall(ctx, ball) {
    const x = ball.x, y = ball.y, R = ball.radius
    const num = ball.number != null ? ball.number : -1
    const isCue = (ball.id === 0 || ball.type === 'cue')

    // 阴影
    ctx.beginPath()
    ctx.arc(x + R * 0.1, y + R * 0.12, R * 0.88, 0, Math.PI * 2)
    ctx.fillStyle = 'rgba(0,0,0,0.18)'
    ctx.fill()

    // 球体渐变
    const grad = ctx.createRadialGradient(x - R * 0.25, y - R * 0.3, 0, x, y, R)
    if (isCue) {
      grad.addColorStop(0, '#ffffff')
      grad.addColorStop(0.6, '#f0f0f0')
      grad.addColorStop(1, '#d0d0d0')
    } else if (ball.id === 8 && ball.type === 'black') {
      grad.addColorStop(0, '#5a5a5a')
      grad.addColorStop(0.6, '#1a1a1a')
      grad.addColorStop(1, '#000000')
    } else {
      const c = ball.color || '#888'
      grad.addColorStop(0, this._lightenColor(c, 45))
      grad.addColorStop(0.6, c)
      grad.addColorStop(1, this._darkenColor(c, 35))
    }

    ctx.beginPath()
    ctx.arc(x, y, R, 0, Math.PI * 2)
    ctx.fillStyle = grad
    ctx.fill()

    // 高光
    ctx.beginPath()
    ctx.arc(x - R * 0.3, y - R * 0.35, R * 0.18, 0, Math.PI * 2)
    ctx.fillStyle = 'rgba(255,255,255,0.6)'
    ctx.fill()

    // 中式八球显示号码
    if (this.data.gameMode === 'chinese8' && num > 0) {
      const circleR = R * 0.52
      if (num === 8) {
        ctx.beginPath()
        ctx.arc(x, y, circleR, 0, Math.PI * 2)
        ctx.fillStyle = '#000'
        ctx.fill()
        ctx.fillStyle = '#fff'
      } else {
        ctx.beginPath()
        ctx.arc(x, y, circleR, 0, Math.PI * 2)
        ctx.fillStyle = '#fff'
        ctx.fill()
        ctx.strokeStyle = 'rgba(0,0,0,0.2)'
        ctx.lineWidth = 1
        ctx.stroke()
        ctx.fillStyle = '#111'
      }
      ctx.font = `bold ${R * 0.65}px Arial`
      ctx.textAlign = 'center'
      ctx.textBaseline = 'middle'
      ctx.fillText(num.toString(), x, y + 1)
    }
  },

  _lightenColor(color, amount) {
    const num = parseInt(color.replace('#', ''), 16)
    const R = Math.min(255, (num >> 16) + amount)
    const G = Math.min(255, ((num >> 8) & 0xFF) + amount)
    const B = Math.min(255, (num & 0xFF) + amount)
    return '#' + ((R << 16) | (G << 8) | B).toString(16).padStart(6, '0')
  },

  _darkenColor(color, amount) {
    const num = parseInt(color.replace('#', ''), 16)
    const R = Math.max(0, (num >> 16) - amount)
    const G = Math.max(0, ((num >> 8) & 0xFF) - amount)
    const B = Math.max(0, (num & 0xFF) - amount)
    return '#' + ((R << 16) | (G << 8) | B).toString(16).padStart(6, '0')
  },

  // ==================== 模拟生成一局（物理引擎） ====================
  simulateGenerate() {
    if (this.data.isGenerating) return

    this._frameHistory = []
    this._shotHistory = []
    this._currentShot = null
    this._shotCount = 0

    // 重置球到初始位置
    this.initBalls()
    // 存储物理状态
    this._resetPhysicsState()

    this.setData({
      isGenerating: true,
      gameStatus: '物理模拟中...',
      generationProgress: 0,
      currentFrame: 0,
      'player1.score': 0,
      'player2.score': 0,
      'player1.active': true,  // 重置选手A先手
      'player2.active': false
    })

    wx.showToast({ title: '开始物理模拟生成', icon: 'none' })

    // 物理参数
    const cfg = this._physicsConfig
    const FPS = 20
    const MAX_FRAMES = 600
    const WAIT_FRAMES = 30

    // 击球计划
    const shotPlans = this._getShotPlans()

    const balls = this._physicsBalls
    const allStopped = () => balls.every(b => b.pocketed || this._getSpeed(b) < cfg.SPEED_THRESHOLD)

    let currentShot = 0
    let waitCount = 0
    let frame = 0

    // 逐帧推进（异步分片避免阻塞 + 实时动画预览）
    const runBatch = () => {
      if (!this.data.isGenerating) return

      const batchSize = 10  // 每批次处理10帧
      let batchCount = 0

      while (batchCount < batchSize && frame < MAX_FRAMES) {
        // 检查是否所有球停止，准备下一杆
        if (currentShot < shotPlans.length && allStopped()) {
          waitCount++
          if (waitCount >= WAIT_FRAMES) {
            // 重置本杆进袋记录（只统计这一杆的进球）
            this._framePocketedBalls = []
            const plan = shotPlans[currentShot]
            const cue = balls[0]
            const target = balls[plan.targetId]
            if (target && !target.pocketed) {
              const dx = target.x - cue.x, dy = target.y - cue.y
              const dist = Math.sqrt(dx * dx + dy * dy)
              if (dist > 0) {
                const baseAngle = Math.atan2(dy, dx)
                // 智能偏移：计算白球击打目标球后，目标球的去向，避开袋口
                const offset = this._calcSafeOffset(cue, target, baseAngle, plan, cfg)
                const finalAngle = baseAngle + offset
                cue.vx = plan.power * Math.cos(finalAngle)
                cue.vy = plan.power * Math.sin(finalAngle)
              }
            }
            this._shotHistory.push({
              shotNumber: currentShot + 1,
              shotFrame: frame,
              desc: plan.desc,
              player: this.data.player1.active ? '选手A' : '选手B'
            })
            // 根据比赛规则判断是否换手
            this._handleTurnSwitch()
            currentShot++
            waitCount = 0
          }
        } else {
          waitCount = 0
        }

        this._stepPhysics(balls, cfg)
        this._recordPhysicsFrame(frame, FPS)
        frame++
        batchCount++
      }

      // 更新进度
      const progress = Math.floor(frame / MAX_FRAMES * 100)
      this.setData({
        generationProgress: progress,
        currentFrame: frame,
        totalFrames: MAX_FRAMES
      })

      // 重绘 canvas 显示当前帧的球位置（实时动画）
      this.drawTable()

      if (frame < MAX_FRAMES) {
        // 继续下一批（30ms间隔，约33fps动画速度）
        this._generationTimer = setTimeout(runBatch, 30)
      } else {
        // 完成
        this._onSimulationComplete(FPS)
      }
    }

    this._generationTimer = setTimeout(runBatch, 100)
  },

  _resetPhysicsState() {
    // 边框偏移：canvas 台呢区域从 (12,12) 开始，需将物理边界内缩
    // scaleX = displayWidth / 800，物理边距 = 12 / scaleX
    const scaleX = this.data.displayWidth / this.data.tableWidth
    const scaleY = this.data.displayHeight / this.data.tableHeight
    const wallMarginX = Math.ceil(12 / scaleX)
    const wallMarginY = Math.ceil(12 / scaleY)
    const WALL_X = Math.max(wallMarginX, 28)   // 至少球直径
    const WALL_Y = Math.max(wallMarginY, 28)

    const cfg = this.data.gameMode === 'chinese8'
      ? { TABLE_W: 800, TABLE_H: 400, BALL_R: 14, WALL_X, WALL_Y, FRICTION: 0.984, RESTITUTION: 0.85, SPEED_THRESHOLD: 0.3, POCKET_R: 18 }
      : { TABLE_W: 800, TABLE_H: 400, BALL_R: 14, WALL_X, WALL_Y, FRICTION: 0.992, RESTITUTION: 0.88, SPEED_THRESHOLD: 0.4, POCKET_R: 18 }

    this._physicsConfig = cfg

    // 初始化物理球（使用物理坐标800x400）
    const balls = this.data.balls.map(b => {
      const scaleX = this.data.displayWidth / this.data.tableWidth
      const scaleY = this.data.displayHeight / this.data.tableHeight
      const physX = b.x / scaleX
      const physY = b.y / scaleY
      return {
        id: b.id,
        type: b.type,
        color: b.color,
        number: b.number != null ? b.number : -1,
        name: b.name || '',
        x: physX,
        y: physY,
        vx: 0, vy: 0,
        pocketed: false,
        points: b.points || 0
      }
    })

    this._physicsBalls = balls
  },

  _getSpeed(b) {
    return Math.sqrt(b.vx * b.vx + b.vy * b.vy)
  },

  _stepPhysics(balls, cfg) {
    const { TABLE_W, TABLE_H, BALL_R, WALL_X, WALL_Y, FRICTION, RESTITUTION, POCKET_R } = cfg

    // 移动 + 摩擦
    balls.forEach(b => {
      if (b.pocketed) return
      b.x += b.vx
      b.y += b.vy
      b.vx *= FRICTION
      b.vy *= FRICTION
      // 墙壁反弹：球心必须在 [WALL_X, TABLE_W-WALL_X] 范围内（含边框偏移）
      if (b.x < WALL_X) { b.x = WALL_X; b.vx = -b.vx * RESTITUTION }
      if (b.x > TABLE_W - WALL_X) { b.x = TABLE_W - WALL_X; b.vx = -b.vx * RESTITUTION }
      if (b.y < WALL_Y) { b.y = WALL_Y; b.vy = -b.vy * RESTITUTION }
      if (b.y > TABLE_H - WALL_Y) { b.y = TABLE_H - WALL_Y; b.vy = -b.vy * RESTITUTION }
      // 限速：防止单帧位移过大导致穿墙
      const speed = this._getSpeed(b)
      if (speed > BALL_R * 2) {
        const scale = (BALL_R * 2) / speed
        b.vx *= scale; b.vy *= scale
      }
    })

    // 碰撞检测（3次迭代）
    for (let iter = 0; iter < 3; iter++) {
      for (let i = 0; i < balls.length; i++) {
        for (let j = i + 1; j < balls.length; j++) {
          const b1 = balls[i], b2 = balls[j]
          if (b1.pocketed || b2.pocketed) continue
          const dx = b2.x - b1.x, dy = b2.y - b1.y
          const dist = Math.sqrt(dx * dx + dy * dy)
          if (dist < BALL_R * 2 && dist > 0) {
            const nx = dx / dist, ny = dy / dist
            const dvn = (b1.vx - b2.vx) * nx + (b1.vy - b2.vy) * ny
            if (dvn > 0) {
              b1.vx -= dvn * nx * RESTITUTION
              b1.vy -= dvn * ny * RESTITUTION
              b2.vx += dvn * nx * RESTITUTION
              b2.vy += dvn * ny * RESTITUTION
            }
            // 分离重叠的球
            const overlap = BALL_R * 2 - dist
            b1.x -= nx * overlap * 0.5
            b1.y -= ny * overlap * 0.5
            b2.x += nx * overlap * 0.5
            b2.y += ny * overlap * 0.5
          }
        }
      }

      // 碰撞分离后，所有球再次强制归位到墙壁范围内
      balls.forEach(b => {
        if (b.pocketed) return
        if (b.x < WALL_X) { b.x = WALL_X; b.vx = Math.abs(b.vx) * RESTITUTION }
        if (b.x > TABLE_W - WALL_X) { b.x = TABLE_W - WALL_X; b.vx = -Math.abs(b.vx) * RESTITUTION }
        if (b.y < WALL_Y) { b.y = WALL_Y; b.vy = Math.abs(b.vy) * RESTITUTION }
        if (b.y > TABLE_H - WALL_Y) { b.y = TABLE_H - WALL_Y; b.vy = -Math.abs(b.vy) * RESTITUTION }
      })
    }

    // 袋口检测
    const pockets = [
      { x: 25, y: 25 }, { x: 400, y: 10 }, { x: 775, y: 25 },
      { x: 25, y: 375 }, { x: 400, y: 390 }, { x: 775, y: 375 }
    ]
    // 本帧进袋的球（用于判断换手）
    this._framePocketedBalls = this._framePocketedBalls || []
    balls.forEach(b => {
      if (b.pocketed) return
      for (const p of pockets) {
        const dx = b.x - p.x, dy = b.y - p.y
        if (Math.sqrt(dx * dx + dy * dy) < POCKET_R) {
          b.pocketed = true
          b.vx = 0; b.vy = 0
          this._framePocketedBalls.push(b)
          // 计分（斯诺克按分值计，中式八球进球不计分但记录用于换手判断）
          if (b.id !== 0 && b.points) {
            if (this.data.player1.active) {
              this.setData({ 'player1.score': this.data.player1.score + b.points })
            } else {
              this.setData({ 'player2.score': this.data.player2.score + b.points })
            }
          }
          break
        }
      }
    })
  },

  _recordPhysicsFrame(frameIndex, fps) {
    const scaleX = this.data.displayWidth / this.data.tableWidth
    const scaleY = this.data.displayHeight / this.data.tableHeight

    const frameData = {
      frame: frameIndex,
      time: frameIndex / fps,
      balls: this._physicsBalls.map(b => ({
        id: b.id,
        type: b.type,
        color: b.color,
        number: b.number,
        name: b.name,
        x: Math.round(b.x * 10) / 10,
        y: Math.round(b.y * 10) / 10,
        pocketed: b.pocketed,
        vx: Math.round(b.vx * 100) / 100,
        vy: Math.round(b.vy * 100) / 100,
        points: b.points || 0
      })),
      scores: { player1: this.data.player1.score, player2: this.data.player2.score },
      currentPlayer: this.data.player1.active ? 1 : 2
    }
    this._frameHistory.push(frameData)

    // 同步更新显示球
    const displayBalls = frameData.balls.map(b => ({
      id: b.id,
      type: b.type,
      color: b.color,
      number: b.number,
      name: b.name,
      x: b.x * scaleX,
      y: b.y * scaleY,
      radius: 12 * scaleX,
      vx: b.vx,
      vy: b.vy,
      pocketed: b.pocketed,
      points: b.points
    }))
    this.setData({ balls: displayBalls })
  },

  _getShotPlans() {
    const rand = (min, max) => Math.random() * (max - min) + min
    const randInt = (min, max) => Math.floor(Math.random() * (max - min + 1)) + min
    const randSign = () => Math.random() < 0.5 ? -1 : 1

    // 随机击球杆数：4~8杆
    const numShots = randInt(4, 8)

    const plans = []

    if (this.data.gameMode === 'chinese8') {
      // 中式八球：targetId 1-15（所有彩球），避免一直打同一个
      const usedTargets = new Set()
      const actions = ['大力冲开', '侧切', '轻推', '中杆推击', '薄切', '低杆拉击', '弹库走位', '防守推杆']
      const directions = ['球堆', '台面中央', '安全区', '底库附近', '边库弹回', '台面上方', '台面下方']

      for (let i = 0; i < numShots; i++) {
        let targetId
        // 尽量不重复选目标球
        let attempts = 0
        do {
          targetId = randInt(1, 15)
          attempts++
        } while (usedTargets.has(targetId) && usedTargets.size < 15 && attempts < 30)
        usedTargets.add(targetId)

        const power = rand(6, 18)
        const offsetAngle = rand(0.1, 0.5) * randSign()
        const action = actions[randInt(0, actions.length - 1)]
        const direction = directions[randInt(0, directions.length - 1)]
        const desc = `第${i + 1}杆: ${action}${targetId}号球至${direction}`

        plans.push({ targetId, power: Math.round(power), offsetAngle, desc })
      }
    } else {
      // 斯诺克：目标球可选红球(1-15)或彩球(16-21)
      const usedTargets = new Set()
      const actions = ['大力冲开', '侧切', '轻推', '中杆推击', '薄切', '低杆拉击', '弹库走位', '防守推杆']
      const directions = ['红球堆', '安全区', '底库附近', '边库弹回', '台面上方', '台面下方', '远离袋口']

      // 第一杆优先打黑球(21)冲散红球堆，或随机彩球
      const firstTargets = [21, 20, 19, 16, 17, 18]
      const firstTargetId = firstTargets[randInt(0, firstTargets.length - 1)]
      usedTargets.add(firstTargetId)
      const firstBallName = this._getSnookerBallName(firstTargetId)
      plans.push({
        targetId: firstTargetId,
        power: Math.round(rand(14, 22)),
        offsetAngle: rand(0.1, 0.5) * randSign(),
        desc: `第1杆: 大力冲开${firstBallName}冲散红球堆`
      })

      for (let i = 1; i < numShots; i++) {
        // 随机选红球或彩球
        let targetId
        let attempts = 0
        do {
          if (Math.random() < 0.5) {
            targetId = randInt(1, 15) // 红球
          } else {
            targetId = randInt(16, 21) // 彩球
          }
          attempts++
        } while (usedTargets.has(targetId) && usedTargets.size < 21 && attempts < 30)
        usedTargets.add(targetId)

        const power = rand(6, 18)
        const offsetAngle = rand(0.1, 0.5) * randSign()
        const action = actions[randInt(0, actions.length - 1)]
        const direction = directions[randInt(0, directions.length - 1)]
        const ballName = this._getSnookerBallName(targetId)
        const desc = `第${i + 1}杆: ${action}${ballName}至${direction}`

        plans.push({ targetId, power: Math.round(power), offsetAngle, desc })
      }
    }

    return plans
  },

  // 获取斯诺克球名称
  _getSnookerBallName(id) {
    if (id >= 1 && id <= 15) return '红球'
    const names = { 16: '黄球', 17: '绿球', 18: '棕球', 19: '蓝球', 20: '粉球', 21: '黑球' }
    return names[id] || `${id}号球`
  },

  // 计算安全的击球偏移角：确保目标球不飞向袋口
  _calcSafeOffset(cue, target, baseAngle, plan, cfg) {
    const pockets = [
      { x: 25, y: 25 }, { x: 400, y: 10 }, { x: 775, y: 25 },
      { x: 25, y: 375 }, { x: 400, y: 390 }, { x: 775, y: 375 }
    ]

    // 白球到目标球的单位向量
    const nx = Math.cos(baseAngle)
    const ny = Math.sin(baseAngle)

    // 碰撞后目标球的运动方向 = 白球→目标球方向（简化模型：对心碰撞）
    // 目标球的去向角度
    const targetOutAngle = baseAngle

    // 检查该方向是否指向任何袋口（容差角度约25度 ≈ 0.44rad）
    const SAFE_ANGLE = 0.44
    let bestOffset = plan.offsetAngle || 0
    let bestDanger = Infinity

    // 尝试多个偏移角，选最安全的
    const offsets = [0, 0.2, -0.2, 0.35, -0.35, 0.5, -0.5, 0.15, -0.15, 0.3, -0.3, 0.45, -0.45]
    for (const off of offsets) {
      const outAngle = targetOutAngle + off
      // 计算目标球去向与最近袋口的距离
      let minPocketDist = Infinity
      for (const p of pockets) {
        const pdx = p.x - target.x
        const pdy = p.y - target.y
        const pocketAngle = Math.atan2(pdy, pdx)
        let angleDiff = Math.abs(outAngle - pocketAngle)
        if (angleDiff > Math.PI) angleDiff = 2 * Math.PI - angleDiff
        if (angleDiff < minPocketDist) minPocketDist = angleDiff
      }
      // 远离袋口更好，且偏移不宜过大
      const score = minPocketDist - Math.abs(off) * 0.1
      if (minPocketDist > SAFE_ANGLE && score > bestDanger) {
        bestDanger = score
        bestOffset = off
      } else if (minPocketDist > bestDanger && Math.abs(off) <= 0.5) {
        bestDanger = minPocketDist
        bestOffset = off
      }
    }

    return bestOffset
  },

  _onSimulationComplete(fps) {
    this.setData({
      isGenerating: false,
      gameStatus: '物理模拟完成',
      generationProgress: 100
    })
    wx.showToast({ title: '模拟完成，可导出JSON', icon: 'success' })
  },

  // ==================== 极速生成一局（同步物理引擎，无等待） ====================
  quickGenerate() {
    if (this.data.isGenerating) return

    this._frameHistory = []
    this._shotHistory = []
    this._currentShot = null
    this._shotCount = 0

    // 重置球到初始位置
    this.initBalls()
    this._resetPhysicsState()

    this.setData({
      isGenerating: true,
      gameStatus: '极速生成中...',
      generationProgress: 0,
      currentFrame: 0,
      'player1.score': 0,
      'player2.score': 0,
      'player1.active': true,  // 重置选手A先手
      'player2.active': false
    })

    // 物理参数（与模拟生成一致）
    const cfg = this._physicsConfig
    const FPS = 20
    const MAX_FRAMES = 600
    const WAIT_FRAMES = 30

    // 击球计划（与模拟生成一致）
    const shotPlans = this._getShotPlans()

    const balls = this._physicsBalls
    const allStopped = () => balls.every(b => b.pocketed || this._getSpeed(b) < cfg.SPEED_THRESHOLD)

    let currentShot = 0
    let waitCount = 0

    // 同步循环跑完所有帧（不使用setTimeout，无等待）
    for (let frame = 0; frame < MAX_FRAMES; frame++) {
      // 检查是否所有球停止，准备下一杆
      if (currentShot < shotPlans.length && allStopped()) {
        waitCount++
        if (waitCount >= WAIT_FRAMES) {
          // 重置本杆进袋记录（只统计这一杆的进球）
          this._framePocketedBalls = []
          const plan = shotPlans[currentShot]
          const cue = balls[0]
          const target = balls[plan.targetId]
          if (target && !target.pocketed) {
            const dx = target.x - cue.x, dy = target.y - cue.y
            const dist = Math.sqrt(dx * dx + dy * dy)
            if (dist > 0) {
              const baseAngle = Math.atan2(dy, dx)
              const offset = this._calcSafeOffset(cue, target, baseAngle, plan, cfg)
              const finalAngle = baseAngle + offset
              cue.vx = plan.power * Math.cos(finalAngle)
              cue.vy = plan.power * Math.sin(finalAngle)
            }
          }
          this._shotHistory.push({
            shotNumber: currentShot + 1,
            shotFrame: frame,
            desc: plan.desc,
            player: this.data.player1.active ? '选手A' : '选手B'
          })
          // 根据比赛规则判断是否换手
          this._handleTurnSwitch()
          currentShot++
          waitCount = 0
        }
      } else {
        waitCount = 0
      }

      this._stepPhysics(balls, cfg)
      this._recordPhysicsFrame(frame, FPS)
    }

    this.setData({
      isGenerating: false,
      gameStatus: '极速生成完成',
      generationProgress: 100,
      currentFrame: MAX_FRAMES,
      totalFrames: MAX_FRAMES
    })

    wx.showToast({ title: '极速生成完成，可导出JSON', icon: 'success' })
    setTimeout(() => this.drawTable(), 100)
  },

  // ==================== 停止生成 ====================
  stopGeneration() {
    if (this._generationTimer) {
      clearTimeout(this._generationTimer)
      this._generationTimer = null
    }
    if (this.data.isGenerating) {
      this.setData({ isGenerating: false, gameStatus: '已停止' })
    }
  },

  // ==================== 导出 JSON ====================
  exportJSON() {
    if (this._frameHistory.length === 0) {
      wx.showToast({ title: '请先生成比赛数据', icon: 'none' })
      return
    }

    wx.showLoading({ title: '构建JSON...' })

    const gameType = this.data.gameMode === 'chinese8' ? 'chinese8' : 'snooker'
    const modeName = this.data.gameMode === 'chinese8' ? '中式八球' : '斯诺克'

    // 构建初始球配置
    const scaleX = this.data.displayWidth / this.data.tableWidth
    const scaleY = this.data.displayHeight / this.data.tableHeight

    const ballConfig = this.data.balls.map(b => ({
      id: b.id,
      type: b.type,
      color: b.color,
      number: b.number != null ? b.number : -1,
      name: b.name || '',
      points: b.points || 0
    }))

    const initialBalls = this.data.balls.map(b => ({
      id: b.id,
      type: b.type,
      color: b.color,
      number: b.number != null ? b.number : -1,
      name: b.name || '',
      x: Math.round(b.x / scaleX * 10) / 10,
      y: Math.round(b.y / scaleY * 10) / 10,
      points: b.points || 0
    }))

    const exportData = {
      version: '2.0',
      exportTime: new Date().toISOString(),
      gameType: gameType,
      match: {
        type: gameType,
        gameType: gameType,
        name: `${modeName}比赛数据`,
        status: 'completed',
        totalFrames: this._frameHistory.length,
        currentFrame: this.data.currentFrame,
        duration: this._frameHistory.length / 20,
        fps: 20
      },
      players: [
        { id: 1, name: this.data.player1.name, score: this.data.player1.score, finalScore: this.data.player1.score },
        { id: 2, name: this.data.player2.name, score: this.data.player2.score, finalScore: this.data.player2.score }
      ],
      table: {
        width: this.data.tableWidth,
        height: this.data.tableHeight,
        displayWidth: this.data.displayWidth,
        displayHeight: this.data.displayHeight,
        pockets: [
          { x: 25, y: 25, type: 'corner' },
          { x: 400, y: 10, type: 'middle' },
          { x: 775, y: 25, type: 'corner' },
          { x: 25, y: 375, type: 'corner' },
          { x: 400, y: 390, type: 'middle' },
          { x: 775, y: 375, type: 'corner' }
        ]
      },
      initialBalls: initialBalls,
      ballConfig: ballConfig,
      frames: this._frameHistory,
      shots: this._shotHistory,
      statistics: {
        totalShots: this._shotHistory.length,
        player1Score: this.data.player1.score,
        player2Score: this.data.player2.score,
        winner: this.data.player1.score > this.data.player2.score ? 1 :
                this.data.player2.score > this.data.player1.score ? 2 : 0,
        totalFrames: this._frameHistory.length
      }
    }

    this.setData({ exportData })

    const jsonStr = JSON.stringify(exportData, null, 2)
    const prefix = this.data.gameMode === 'chinese8' ? 'chinese8' : 'snooker'
    const fileName = `${prefix}_match_${Date.now()}.json`

    wx.hideLoading()

    // 同时复制到剪贴板（最可靠的回放加载方式）
    this.copyJSONContent(jsonStr, false) // 静默复制，不弹 toast

    // 显示导出选项
    wx.showActionSheet({
      itemList: ['保存到本地文件', '复制JSON内容（已自动复制）'],
      success: (res) => {
        if (res.tapIndex === 0) {
          this.saveToLocalFile(jsonStr, fileName, exportData)
        } else {
          // 已复制，提示用户
          wx.showToast({ title: 'JSON已在剪贴板中', icon: 'none', duration: 2000 })
        }
      }
    })
  },

  // ==================== 文件存储 ====================
  saveToLocalFile(jsonStr, fileName, exportData) {
    wx.showLoading({ title: '保存中...' })

    const fs = wx.getFileSystemManager()
    // 方案：写入 USER_DATA_PATH，然后通过分享/打开文档的方式让用户可访问
    const filePath = `${wx.env.USER_DATA_PATH}/${fileName}`

    fs.writeFile({
      filePath: filePath,
      data: jsonStr,
      encoding: 'utf8',
      success: () => {
        wx.hideLoading()

        // 更新历史记录
        const history = this.data.exportHistory || []
        history.unshift({
          fileName: fileName,
          filePath: filePath,
          timestamp: new Date().toLocaleString(),
          gameType: this.data.gameMode === 'chinese8' ? '中式八球' : '斯诺克',
          p1Score: this.data.player1.score,
          p2Score: this.data.player2.score,
          frameCount: this._frameHistory.length
        })
        if (history.length > 10) history.pop()

        this.setData({
          savedFilePath: filePath,
          savedFileName: fileName,
          exportHistory: history
        })

        wx.setStorageSync('exportHistory', history)

        // 保存成功后，提供两种使用方式
        wx.showModal({
          title: '导出成功',
          content: `文件名: ${fileName}\n帧数: ${this._frameHistory.length}\n模式: ${this.data.gameMode === 'chinese8' ? '中式八球' : '斯诺克'}\n\n请选择下一步操作：`,
          confirmText: '复制JSON内容',
          cancelText: '查看详情',
          success: (res) => {
            if (res.confirm) {
              // 复制JSON内容到剪贴板，用户可以在回放页面通过"粘贴加载"使用
              this.copyJSONContent(jsonStr)
            } else {
              // 显示详情（含路径信息）
              wx.showModal({
                title: '文件详情',
                content: `文件路径: ${filePath}\n\n提示：在模拟回放页面点击"从聊天选择文件"前，请先通过微信将JSON文件发送给文件传输助手或好友，再从聊天中选择。`,
                showCancel: false,
                confirmText: '知道了'
              })
            }
          }
        })
      },
      fail: (err) => {
        wx.hideLoading()
        console.error('writeFile 失败:', err)
        // 降级：直接复制JSON内容到剪贴板
        wx.showModal({
          title: '本地写入失败',
          content: '无法写入本地文件系统。\n\n已自动将JSON内容复制到剪贴板，您可以在模拟回放页面通过"粘贴加载"方式使用。\n\n或者您可以手动将内容保存为.json文件。',
          confirmText: '复制JSON内容',
          success: () => { this.copyJSONContent(jsonStr) }
        })
      }
    })
  },

  copyJSONContent(jsonStr, showToast = true) {
    wx.setClipboardData({
      data: jsonStr,
      success: () => {
        if (showToast) {
          wx.showToast({ title: 'JSON已复制到剪贴板', icon: 'success', duration: 2000 })
        }
      }
    })
  },

  // ==================== 导出历史 ====================
  viewExportHistory() {
    const history = wx.getStorageSync('exportHistory') || []
    if (history.length === 0) {
      wx.showToast({ title: '暂无导出记录', icon: 'none' })
      return
    }

    let content = '最近导出记录：\n\n'
    history.slice(0, 8).forEach((item, i) => {
      content += `${i + 1}. [${item.gameType || '未知'}] ${item.fileName}\n`
      content += `   比分: ${item.p1Score}:${item.p2Score} | 帧数: ${item.frameCount || '?'}\n`
      content += `   ${item.timestamp}\n\n`
    })

    wx.showModal({
      title: `导出历史 (${history.length})`,
      content: content,
      showCancel: true,
      confirmText: '查看最新',
      cancelText: '关闭',
      success: (res) => {
        if (res.confirm && history.length > 0) {
          const latest = history[0]
          this.readAndShowFile(latest.filePath)
        }
      }
    })
  },

  openSavedFiles() {
    const history = wx.getStorageSync('exportHistory') || []
    if (history.length === 0) {
      wx.showToast({ title: '暂无保存的文件', icon: 'none' })
      return
    }

    let content = '最近保存的JSON文件：\n\n'
    history.slice(0, 5).forEach((h, i) => {
      content += `${i + 1}. [${h.gameType || '?'}] ${h.fileName}\n`
      content += `   比分: ${h.p1Score}:${h.p2Score}\n`
      content += `   帧数: ${h.frameCount || '?'}\n\n`
    })

    wx.showModal({
      title: `本地文件 (${history.length})`,
      content: content,
      confirmText: '查看内容',
      cancelText: '关闭',
      success: (r) => {
        if (r.confirm && history.length > 0) {
          this.readAndShowFile(history[0].filePath)
        }
      }
    })
  },

  readAndShowFile(filePath) {
    const fs = wx.getFileSystemManager()
    fs.readFile({
      filePath: filePath,
      encoding: 'utf8',
      success: (res) => {
        wx.showModal({
          title: 'JSON内容预览',
          content: res.data.substring(0, 500) + (res.data.length > 500 ? '\n\n...(内容已截断)' : ''),
          confirmText: '复制全部',
          cancelText: '关闭',
          success: (r) => {
            if (r.confirm) {
              wx.setClipboardData({ data: res.data })
            }
          }
        })
      },
      fail: () => {
        wx.showToast({ title: '读取失败，文件可能已过期', icon: 'none' })
      }
    })
  },

  // ==================== 切换选手 ====================
  switchPlayer(e) {
    const player = e.currentTarget.dataset.player
    if (player === 'player1') {
      this.setData({ 'player1.active': true, 'player2.active': false })
    } else {
      this.setData({ 'player1.active': false, 'player2.active': true })
    }
  },

  // ==================== 根据比赛规则自动换手 ====================
  _handleTurnSwitch() {
    // _framePocketedBalls 记录了上一杆击球后所有进袋的球
    const pocketed = this._framePocketedBalls || []
    this._framePocketedBalls = [] // 清空，为下一杆做准备

    if (this.data.gameMode === 'chinese8') {
      // 中式八球规则：
      // - 击球后如果有合法球进袋 → 继续击球（不换手）
      // - 没有进球 / 白球进袋(犯规) / 对方球进袋 → 换手
      // - 简化判断：只要有非白球进袋就算成功，继续击球；否则换手
      const cuePocketed = pocketed.some(b => b.id === 0)       // 白球犯规
      const anyBallPocketed = pocketed.some(b => b.id !== 0)   // 有球进袋
      if (!anyBallPocketed || cuePocketed) {
        // 无进球或白球进袋 → 换手
        if (this.data.player1.active) {
          this.setData({ 'player1.active': false, 'player2.active': true })
        } else {
          this.setData({ 'player1.active': true, 'player2.active': false })
        }
      }
      // 有合法进球 → 不换手，当前选手继续
    } else {
      // 斯诺克规则（简化）：
      // - 红球阶段：打进红球得分，下一杆必须打彩球；打进球就继续
      // - 彩球阶段：指定彩球打进得分
      // - 未打进或犯规 → 换手
      // - 简化：只要有球进袋且不是白球犯规 → 继续击球；否则换手
      const cuePocketed = pocketed.some(b => b.id === 0)
      const scoredBall = pocketed.some(b => b.id !== 0 && b.points > 0)
      if (!scoredBall || cuePocketed) {
        if (this.data.player1.active) {
          this.setData({ 'player1.active': false, 'player2.active': true })
        } else {
          this.setData({ 'player1.active': true, 'player2.active': false })
        }
      }
    }
  }
})
