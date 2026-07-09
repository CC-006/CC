// 台球仿真页面 - 数据回放系统
const ThreeRenderer = require('../../utils/three-renderer.js')

Page({
  data: {
    isPlaying: false,
    currentDemo: null,
    currentFrame: 0,
    totalFrames: 0,

    demoList: [
      { id: 1, name: '中式八球击球演示', type: 'chinese8', desc: '' },
      { id: 2, name: '斯诺克击球演示', type: 'snooker', desc: '' }
    ],

    uploadedFileName: '',
    pastedDataName: '',

    shotMarkers: [],
    timelineInfo: {
      duration: 0,
      currentTime: 0,
      fps: 20
    },

    viewMode: '2d',
    current3DView: 'angle',
    trackedBalls: [],
    showGestureHint: false,
  },

  // 组件实例
  balls: [],
  demoData: null,
  playTimer: null,
  ctx: null,
  canvas: null,
  _dpr: 2,

  // 3D渲染器
  _threeRenderer: null,
  _threeRenderTimer: null,

  // 击球标记
  _shotFrames: [],
  _shotFrameSet: null,

  // 上传
  _uploadedFilePath: null,

  // ==================== 生命周期 ====================
  onLoad() {
    this.initDemoData()
  },

  onReady() {
    this.init2DCanvas()
  },

  onShow() {
    if (this.ctx) this.draw()
  },

  onUnload() {
    this.stopPlayback()
    this.disconnectWebSocket()
    if (this._threeRenderTimer) { clearInterval(this._threeRenderTimer); this._threeRenderTimer = null }
    if (this._threeRenderer) {
      this._threeRenderer.dispose()
      this._threeRenderer = null
    }
    try { wx.removeStorageSync('shared_demo_data') } catch (e) {}
    this.demoData = null
    this.balls = []
    this.ctx = null
    this.canvas = null
  },

  // ==================== Canvas初始化 ====================
  init2DCanvas() {
    this._dpr = wx.getSystemInfoSync().pixelRatio || 2

    const query = wx.createSelectorQuery()
    query.select('#billiardCanvas')
      .fields({ node: true, size: true })
      .exec((res) => {
        if (res[0] && res[0].node) {
          const canvas = res[0].node
          // 使用实际容器宽度，保持 700:380 的宽高比
          const displayWidth = res[0].width || 700
          const displayHeight = displayWidth * (380 / 700)
          canvas.width = displayWidth * this._dpr
          canvas.height = displayHeight * this._dpr

          // 记录显示尺寸供 draw() 使用
          this._canvasDisplayW = displayWidth
          this._canvasDisplayH = displayHeight

          this.canvas = canvas
          this.ctx = canvas.getContext('2d')
          this.ctx.scale(this._dpr, this._dpr)

          this.draw()
        } else {
          setTimeout(() => this.init2DCanvas(), 200)
        }
      })
  },

  // ==================== 3D Canvas初始化 ====================
  init3DCanvas() {
    const query = wx.createSelectorQuery()
    query.select('#threeCanvas')
      .fields({ node: true })
      .exec((res) => {
        if (!res || !res[0] || !res[0].node) return

        const canvas = res[0].node
        const systemInfo = wx.getSystemInfoSync()
        const pixelRatio = systemInfo.pixelRatio || 2

        canvas.width = systemInfo.windowWidth * pixelRatio
        canvas.height = Math.floor(systemInfo.windowWidth * 0.5) * pixelRatio

        try {
          this._threeRenderer = new ThreeRenderer(canvas)
          this._threeRenderer.setView(this.data.current3DView)
          this.start3DRender()
          if (this.balls && this.balls.length > 0) {
            this.update3DView()
          }
        } catch (e) {
          console.error('[3D] 初始化失败:', e)
        }
      })
  },

  start3DRender() {
    if (this._threeRenderTimer || !this._threeRenderer) return
    this._threeRenderTimer = setInterval(() => {
      if (this._threeRenderer && this.balls && this.balls.length > 0) {
        this.update3DView()
        this._threeRenderer.render()
      }
    }, 30)
  },

  update3DView() {
    if (!this._threeRenderer || !this.balls || this.balls.length === 0) return
    const balls3D = this.balls.map(ball => ({
      id: ball.id,
      x: (ball.x - 400) * 0.5,
      z: ball.y * 0.5 - 100,
      color: ball.color,
      number: ball.number,
      pocketed: ball.pocketed || false
    }))
    this._threeRenderer.updateAllBalls(balls3D)
  },

  set3DView(e) {
    const view = e.currentTarget.dataset.view
    if (this._threeRenderer) this._threeRenderer.setView(view)
    this.setData({ current3DView: view, showGestureHint: true })
    // 3秒后隐藏手势提示
    clearTimeout(this._gestureHintTimer)
    this._gestureHintTimer = setTimeout(() => {
      this.setData({ showGestureHint: false })
    }, 3000)
  },

  // ==================== 3D相机手势交互 ====================
  _touchState: { mode: null, startDist: 0, lastX: 0, lastY: 0, startTime: 0 },

  on3DTouchStart(e) {
    const touches = e.touches
    if (touches.length === 1) {
      // 单指：旋转
      this._touchState = {
        mode: 'rotate',
        lastX: touches[0].x,
        lastY: touches[0].y,
        startTime: Date.now()
      }
    } else if (touches.length === 2) {
      // 双指：缩放
      const dx = touches[0].x - touches[1].x
      const dy = touches[0].y - touches[1].y
      this._touchState = {
        mode: 'zoom',
        startDist: Math.sqrt(dx * dx + dy * dy),
        lastX: (touches[0].x + touches[1].x) / 2,
        lastY: (touches[0].y + touches[1].y) / 2,
        startTime: Date.now()
      }
    }
  },

  on3DTouchMove(e) {
    if (!this._threeRenderer) return
    const touches = e.touches
    
    if (touches.length === 1 && this._touchState.mode === 'rotate') {
      const deltaX = touches[0].x - this._touchState.lastX
      const deltaY = touches[0].y - this._touchState.lastY
      this._threeRenderer.handleRotate(deltaX, deltaY)
      this._touchState.lastX = touches[0].x
      this._touchState.lastY = touches[0].y
    } else if (touches.length === 2) {
      // 双指：同时支持旋转+缩放
      const dx = touches[0].x - touches[1].x
      const dy = touches[0].y - touches[1].y
      const newDist = Math.sqrt(dx * dx + dy * dy)
      
      if (this._touchState.mode === 'zoom' || this._touchState.mode === 'rotate') {
        // 缩放
        const distDelta = newDist - this._touchState.startDist
        this._threeRenderer.handleZoom(distDelta)
        
        // 同时旋转（双指中点移动）
        const midX = (touches[0].x + touches[1].x) / 2
        const midY = (touches[0].y + touches[1].y) / 2
        const rDeltaX = midX - this._touchState.lastX
        const rDeltaY = midY - this._touchState.lastY
        if (Math.abs(rDeltaX) > 2 || Math.abs(rDeltaY) > 2) {
          this._threeRenderer.handleRotate(rDeltaX * 0.7, rDeltaY * 0.7)
        }
        
        this._touchState.mode = 'zoom'
        this._touchState.startDist = newDist
        this._touchState.lastX = midX
        this._touchState.lastY = midY
      }
    }
  },

  on3DTouchEnd(e) {
    this._touchState.mode = null
  },

  setViewMode(e) {
    const mode = e.currentTarget.dataset.mode
    this.setData({ viewMode: mode })
    if (mode !== '2d') {
      if (!this._threeRenderer) {
        this.init3DCanvas()
      } else {
        this.start3DRender()
      }
      if (this.balls && this.balls.length > 0) {
        setTimeout(() => this.update3DView(), 200)
      }
    }
    if (mode === '2d') {
      if (this._threeRenderTimer) {
        clearInterval(this._threeRenderTimer)
        this._threeRenderTimer = null
      }
    }
  },

  // ==================== 演示数据生成 ====================
  initDemoData() {
    const TABLE_W = 800, TABLE_H = 400
    const BALL_R = 14
    const FRICTION = 0.984
    const RESTITUTION = 0.85
    const SPEED_THRESHOLD = 0.3
    const POCKET_R = 18

    const ballConfigs = [
      { id: 0, color: '#ffffff', number: 0 },
      { id: 1, color: '#f1c40f', number: 1 },
      { id: 2, color: '#f1c40f', number: 2 },
      { id: 3, color: '#f1c40f', number: 3 },
      { id: 4, color: '#f1c40f', number: 4 },
      { id: 5, color: '#f1c40f', number: 5 },
      { id: 6, color: '#f1c40f', number: 6 },
      { id: 7, color: '#f1c40f', number: 7 },
      { id: 8, color: '#1a1a1a', number: 8 },
      { id: 9, color: '#e74c3c', number: 9 },
      { id: 10, color: '#e74c3c', number: 10 },
      { id: 11, color: '#e74c3c', number: 11 },
      { id: 12, color: '#e74c3c', number: 12 },
      { id: 13, color: '#e74c3c', number: 13 },
      { id: 14, color: '#e74c3c', number: 14 },
      { id: 15, color: '#e74c3c', number: 15 }
    ]

    const initPositions = [
      { id: 0, x: 600, y: 200 },    // 白球在右侧开球区
      { id: 1, x: 320, y: 80 },     // 三角区顶点（左移约200）
      { id: 2, x: 420, y: 120 },
      { id: 3, x: 500, y: 180 },
      { id: 4, x: 500, y: 260 },
      { id: 5, x: 420, y: 320 },
      { id: 6, x: 320, y: 350 },
      { id: 7, x: 220, y: 320 },
      { id: 8, x: 220, y: 200 },
      { id: 9, x: 120, y: 80 },
      { id: 10, x: 60, y: 120 },
      { id: 11, x: 30, y: 180 },
      { id: 12, x: 30, y: 280 },
      { id: 13, x: 60, y: 340 },
      { id: 14, x: 120, y: 360 },
      { id: 15, x: 200, y: 320 }
    ]

    const pockets = [
      { x: 25, y: 25 }, { x: 400, y: 10 }, { x: 775, y: 25 },
      { x: 25, y: 375 }, { x: 400, y: 390 }, { x: 775, y: 375 }
    ]

    // 击球计划
    const shotPlans = [
      { targetId: 1, power: 10, desc: '第1杆: 击打1号球' },
      { targetId: 3, power: 9, desc: '第2杆: 击打3号球' },
      { targetId: 8, power: 8, desc: '第3杆: 击打8号球' },
      { targetId: 5, power: 7, desc: '第4杆: 击打5号球' }
    ]

    // 初始化球状态
    const balls = initPositions.map(p => ({
      ...p,
      vx: 0, vy: 0,
      pocketed: false
    }))

    const getSpeed = (b) => Math.sqrt(b.vx * b.vx + b.vy * b.vy)
    const allStopped = () => balls.every(b => b.pocketed || getSpeed(b) < SPEED_THRESHOLD)

    // 物理更新一帧
    const stepPhysics = () => {
      // 移动 + 摩擦
      balls.forEach(b => {
        if (b.pocketed) return
        b.x += b.vx
        b.y += b.vy
        b.vx *= FRICTION
        b.vy *= FRICTION
        // 边界反弹
        if (b.x < BALL_R) { b.x = BALL_R; b.vx = -b.vx * RESTITUTION }
        if (b.x > TABLE_W - BALL_R) { b.x = TABLE_W - BALL_R; b.vx = -b.vx * RESTITUTION }
        if (b.y < BALL_R) { b.y = BALL_R; b.vy = -b.vy * RESTITUTION }
        if (b.y > TABLE_H - BALL_R) { b.y = TABLE_H - BALL_R; b.vy = -b.vy * RESTITUTION }
      })

      // 球间碰撞（3次迭代确保多球碰撞时充分分离，消除视觉重叠）
      for (let iter = 0; iter < 3; iter++) {
        for (let i = 0; i < balls.length; i++) {
          for (let j = i + 1; j < balls.length; j++) {
            const b1 = balls[i], b2 = balls[j]
            if (b1.pocketed || b2.pocketed) continue
            const dx = b2.x - b1.x
            const dy = b2.y - b1.y
            const dist = Math.sqrt(dx * dx + dy * dy)
            if (dist < BALL_R * 2 && dist > 0) {
              const nx = dx / dist, ny = dy / dist
              const dvn = (b1.vx - b2.vx) * nx + (b1.vy - b2.vy) * ny
              if (dvn > 0) {
                b1.vx -= dvn * nx
                b1.vy -= dvn * ny
                b2.vx += dvn * nx
                b2.vy += dvn * ny
              }
              const overlap = BALL_R * 2 - dist
              b1.x -= nx * overlap / 2
              b1.y -= ny * overlap / 2
              b2.x += nx * overlap / 2
              b2.y += ny * overlap / 2
            }
          }
        }
      }

      // 袋口检测
      balls.forEach(b => {
        if (b.pocketed) return
        for (const p of pockets) {
          const dx = b.x - p.x, dy = b.y - p.y
          if (Math.sqrt(dx * dx + dy * dy) < POCKET_R) {
            b.pocketed = true
            b.vx = 0
            b.vy = 0
            break
          }
        }
      })
    }

    // 拍摄一帧数据（快照）
    const snapshot = (frameIndex, fps) => ({
      frame: frameIndex,
      time: frameIndex / fps,
      balls: balls.map((b, i) => ({
        id: b.id,
        x: Math.round(b.x * 10) / 10,
        y: Math.round(b.y * 10) / 10,
        color: ballConfigs[i].color,
        number: ballConfigs[i].number,
        pocketed: b.pocketed
      }))
    })

    const FPS = 60                 // 提升到60fps，画面更流畅
    const MAX_FRAMES = 1200       // 总帧数加倍，总时长约20秒
    const WAIT_FRAMES = Math.round(waitFrames * (60 / 20))  // 按比例换算等待帧数
    const PHYSICS_SUB_STEPS = 1   // 物理每帧只走一步（60fps已够细）  // 每杆之间等待帧数

    const frames = []
    const shots = []
    let currentShot = 0
    let waitCount = 0

    for (let i = 0; i < MAX_FRAMES; i++) {
      // 检查是否可以发下一杆
      if (currentShot < shotPlans.length && allStopped()) {
        waitCount++
        if (waitCount >= WAIT_FRAMES) {
          // 执行击球
          const plan = shotPlans[currentShot]
          const cue = balls[0]
          const target = balls[plan.targetId]
          const dx = target.x - cue.x, dy = target.y - cue.y
          const dist = Math.sqrt(dx * dx + dy * dy)
          if (dist > 0) {
            cue.vx = plan.power * dx / dist
            cue.vy = plan.power * dy / dist
          }
          shots.push({
            shotFrame: i,
            desc: plan.desc,
            shotTime: i / FPS
          })
          currentShot++
          waitCount = 0
        }
      } else {
        waitCount = 0
      }

      // 物理步进
      stepPhysics()

      // 保存帧
      frames.push(snapshot(i, FPS))
    }

    this.demoData = {
      name: '完整比赛模拟',
      fps: FPS,
      frames: frames,
      shots: shots
    }

    this._shotFrames = shots.map(s => s.shotFrame)
    this._shotFrameSet = new Set(this._shotFrames)
  },

  // ==================== 中式八球数据生成（标准三角摆位） ====================
  initChinese8BallData() {
    const TABLE_W = 800, TABLE_H = 400
    const BALL_R = 14
    const FRICTION = 0.984
    const RESTITUTION = 0.85
    const SPEED_THRESHOLD = 0.3
    const POCKET_R = 18

    // 中式八球标准配色：0白/1-7黄(实色)/8黑/9-15红(花色)
    const ballConfigs = [
      { id: 0, color: '#ffffff', number: 0 },
      { id: 1, color: '#f1c40f', number: 1 },
      { id: 2, color: '#3498db', number: 2 },
      { id: 3, color: '#e74c3c', number: 3 },
      { id: 4, color: '#9b59b6', number: 4 },
      { id: 5, color: '#e67e22', number: 5 },
      { id: 6, color: '#27ae60', number: 6 },
      { id: 7, color: '#c0392b', number: 7 },
      { id: 8, color: '#1a1a1a', number: 8 },
      { id: 9, color: '#f1c40f', number: 9 },
      { id: 10, color: '#3498db', number: 10 },
      { id: 11, color: '#e74c3c', number: 11 },
      { id: 12, color: '#9b59b6', number: 12 },
      { id: 13, color: '#e67e22', number: 13 },
      { id: 14, color: '#27ae60', number: 14 },
      { id: 15, color: '#c0392b', number: 15 }
    ]

    // 中式八球标准三角形摆位
    // 脚点(开球线对面中点): x=600, y=200（标准置球点）
    // 三角形顶点在脚点上，5行球向后延伸
    const footX = 600, footY = 200
    const gap = BALL_R * 2 // 球心间距（紧密排列，球直径28）

    // 按标准规则摆放：8号在第三行中间
    // 三角形布局 (行0是顶点):
    // 行0: 1球
    // 行1: 2球
    // 行2: 3球
    // 行3: 4球
    // 行4: 5球
    const triangleLayout = []
    const rows = 5
    for (let row = 0; row < rows; row++) {
      const cols = row + 1
      for (let col = 0; col < cols; col++) {
        triangleLayout.push({
          row, col,
          x: footX + row * gap * Math.cos(Math.PI / 6),
          y: footY + (col - row / 2) * gap
        })
      }
    }

    // 标准中式八球摆位规则：8号在第三行中间(row=2, col=1)
    // 底角各放一个实色一个花色
    const ballOrder = [1, 9, 2, 10, 8, 11, 3, 12, 4, 13, 5, 14, 6, 15, 7]
    // 顶点放哪个球？规则未严格要求，放1号球
    // row=0: 1号; row=1: 9,2; row=2: 10,8,11; row=3: 3,12,4,13; row=4: 5,14,6,15,7

    const initPositions = [{ id: 0, x: 150, y: 200 }] // 母球在开球线后
    for (let i = 0; i < ballOrder.length; i++) {
      const pos = triangleLayout[i]
      initPositions.push({
        id: ballOrder[i],
        x: Math.round(pos.x),
        y: Math.round(pos.y)
      })
    }

    const pockets = [
      { x: 25, y: 25 }, { x: 400, y: 10 }, { x: 775, y: 25 },
      { x: 25, y: 375 }, { x: 400, y: 390 }, { x: 775, y: 375 }
    ]

    // 击球计划：开球
    const shotPlans = [
      { targetId: 8, power: 16, desc: '开球: 大力击散三角阵' },
      { targetId: 1, power: 9, desc: '第2杆: 击打1号球' },
      { targetId: 3, power: 8, desc: '第3杆: 击打3号球' },
      { targetId: 6, power: 7, desc: '第4杆: 击打6号球' }
    ]

    this._generateDemoData(TABLE_W, TABLE_H, BALL_R, FRICTION, RESTITUTION, SPEED_THRESHOLD, POCKET_R, ballConfigs, initPositions, pockets, shotPlans, '中式八球演示')
  },

  // ==================== 斯诺克数据生成（22球标准摆放） ====================
  initSnookerData() {
    const TABLE_W = 800, TABLE_H = 400
    const BALL_R = 14
    const FRICTION = 0.992      // 降低摩擦，球速衰减更慢
    const RESTITUTION = 0.88    // 提高弹性，碰撞更有力
    const SPEED_THRESHOLD = 0.4 // 稍提高停止阈值，减少尾部慢速帧
    const POCKET_R = 18

    // 斯诺克22球配置（不显示号码，只显示颜色）
    // 球0: 白球(母球), 球1-15: 红球, 球16: 黄, 球17: 绿, 球18: 棕, 球19: 蓝, 球20: 粉, 球21: 黑
    const ballConfigs = [
      { id: 0, color: '#ffffff', number: -1 },
      // 15颗红球 (编号不显示)
      { id: 1, color: '#e74c3c', number: -1 },
      { id: 2, color: '#e74c3c', number: -1 },
      { id: 3, color: '#e74c3c', number: -1 },
      { id: 4, color: '#e74c3c', number: -1 },
      { id: 5, color: '#e74c3c', number: -1 },
      { id: 6, color: '#e74c3c', number: -1 },
      { id: 7, color: '#e74c3c', number: -1 },
      { id: 8, color: '#e74c3c', number: -1 },
      { id: 9, color: '#e74c3c', number: -1 },
      { id: 10, color: '#e74c3c', number: -1 },
      { id: 11, color: '#e74c3c', number: -1 },
      { id: 12, color: '#e74c3c', number: -1 },
      { id: 13, color: '#e74c3c', number: -1 },
      { id: 14, color: '#e74c3c', number: -1 },
      { id: 15, color: '#e74c3c', number: -1 },
      // 6颗彩球 (编号不显示)
      { id: 16, color: '#f1c40f', number: -1 }, // 黄球 2分
      { id: 17, color: '#27ae60', number: -1 }, // 绿球 3分
      { id: 18, color: '#8b4513', number: -1 }, // 棕球 4分
      { id: 19, color: '#3498db', number: -1 }, // 蓝球 5分
      { id: 20, color: '#ff69b4', number: -1 }, // 粉球 6分
      { id: 21, color: '#1a1a1a', number: -1 }  // 黑球 7分
    ]

    // 斯诺克标准初始摆放（国际规则）
    // 白球在开球区(D区): x=150, y=200
    // 15颗红球: 三角形摆放在粉球后方，顶点紧挨粉球
    // 彩球位置:
    //   黄球: 右侧D区角落 (x=150, y=80)
    //   绿球: 左侧D区角落 (x=150, y=320)
    //   棕球: D区中点 (x=150, y=200) → 白球会在此附近但实际白球可在D区任意位置
    //   蓝球: 球桌正中 (x=400, y=200)
    //   粉球: 蓝球与红球堆之间 (x=550, y=200)
    //   黑球: 红球堆后方 (x=680, y=200)

    // 调整：粉球在 x=520, 红球三角形顶点在 x=562
    const pinkX = 520, pinkY = 200
    const gap = BALL_R * 2  // 球心间距（紧密排列，球直径28）

    // 红球三角形：顶点紧挨粉球后方 (x=562, y=200)
    // 5行三角形
    const triangleLayout = []
    const rows = 5
    const apexX = pinkX + gap * Math.cos(Math.PI / 6) + 4  // ≈562
    for (let row = 0; row < rows; row++) {
      const cols = row + 1
      for (let col = 0; col < cols; col++) {
        triangleLayout.push({
          x: apexX + row * gap * Math.cos(Math.PI / 6),
          y: pinkY + (col - row / 2) * gap
        })
      }
    }

    const initPositions = [
      // 母球 — D区（棕球点150,200为圆心，半径约56的半圆内）
      // 标准开局白球放在D区弧线内偏左下方，离棕球有一定距离
      { id: 0, x: 120, y: 240 },
      // 15颗红球
      ...triangleLayout.map((pos, i) => ({
        id: i + 1,
        x: Math.round(pos.x),
        y: Math.round(pos.y)
      })),
      // 6颗彩球 (id 16-21)
      { id: 16, x: 150, y: 80 },   // 黄球 — D区右上角
      { id: 17, x: 150, y: 320 },  // 绿球 — D区右下角
      { id: 18, x: 150, y: 200 },  // 棕球 — D区中点(圆心)
      { id: 19, x: 400, y: 200 },  // 蓝球 — 球桌正中
      { id: 20, x: pinkX, y: 200 }, // 粉球 — 红球堆前方
      { id: 21, x: 710, y: 200 }   // 黑球 — 红球堆后方（留够距离）
    ]

    const pockets = [
      { x: 25, y: 25 }, { x: 400, y: 10 }, { x: 775, y: 25 },
      { x: 25, y: 375 }, { x: 400, y: 390 }, { x: 775, y: 375 }
    ]

    const shotPlans = [
      // 开球：白球(120,240)打黑球(680,200)右上方，让白球撞击后弹向台面中央偏上
      { targetId: 21, power: 18, offsetAngle: 0.25, desc: '开球: 偏角击散红球堆' },
      // 第2杆：击打红球，白球偏向台面上方，远离底袋
      { targetId: 1, power: 12, offsetAngle: -0.2, desc: '第2杆: 轻推红球入中袋' },
      // 第3杆：击打黄球(150,80)，白球偏左推避免弹入角袋
      { targetId: 16, power: 11, offsetAngle: 0.15, desc: '第3杆: 薄切黄球至底袋' },
      // 第4杆：击打蓝球(400,200)，白球偏下避开中袋
      { targetId: 19, power: 13, offsetAngle: -0.18, desc: '第4杆: 击打蓝球走位' }
    ]

    this._generateDemoData(TABLE_W, TABLE_H, BALL_R, FRICTION, RESTITUTION, SPEED_THRESHOLD, POCKET_R, ballConfigs, initPositions, pockets, shotPlans, '斯诺克演示', 15, true)
  },

  // ==================== 通用物理引擎演示生成 ====================
  _generateDemoData(TABLE_W, TABLE_H, BALL_R, FRICTION, RESTITUTION, SPEED_THRESHOLD, POCKET_R, ballConfigs, initPositions, pockets, shotPlans, demoName, waitFrames = 30, protectCueBall = false) {
    // 初始化球状态
    const balls = initPositions.map(p => ({
      ...p,
      vx: 0, vy: 0,
      pocketed: false
    }))

    const getSpeed = (b) => Math.sqrt(b.vx * b.vx + b.vy * b.vy)
    const allStopped = () => balls.every(b => b.pocketed || getSpeed(b) < SPEED_THRESHOLD)

    // 物理更新一帧
    const stepPhysics = () => {
      // 移动 + 摩擦
      balls.forEach(b => {
        if (b.pocketed) return
        b.x += b.vx
        b.y += b.vy
        b.vx *= FRICTION
        b.vy *= FRICTION
        if (b.x < BALL_R) { b.x = BALL_R; b.vx = -b.vx * RESTITUTION }
        if (b.x > TABLE_W - BALL_R) { b.x = TABLE_W - BALL_R; b.vx = -b.vx * RESTITUTION }
        if (b.y < BALL_R) { b.y = BALL_R; b.vy = -b.vy * RESTITUTION }
        if (b.y > TABLE_H - BALL_R) { b.y = TABLE_H - BALL_R; b.vy = -b.vy * RESTITUTION }
      })

      // 球间碰撞（3次迭代）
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
                b1.vx -= dvn * nx
                b1.vy -= dvn * ny
                b2.vx += dvn * nx
                b2.vy += dvn * ny
              }
              const overlap = BALL_R * 2 - dist
              b1.x -= nx * overlap / 2
              b1.y -= ny * overlap / 2
              b2.x += nx * overlap / 2
              b2.y += ny * overlap / 2
            }
          }
        }
      }

      // 袋口检测
      balls.forEach(b => {
        if (b.pocketed) return
        if (protectCueBall && b.id === 0) return  // 保护白球不掉袋
        for (const p of pockets) {
          const dx = b.x - p.x, dy = b.y - p.y
          if (Math.sqrt(dx * dx + dy * dy) < POCKET_R) {
            b.pocketed = true
            b.vx = 0
            b.vy = 0
            break
          }
        }
      })
    }

    // 拍摄一帧数据
    const snapshot = (frameIndex, fps) => ({
      frame: frameIndex,
      time: frameIndex / fps,
      balls: balls.map((b, i) => ({
        id: b.id,
        x: Math.round(b.x * 10) / 10,
        y: Math.round(b.y * 10) / 10,
        color: ballConfigs[i].color,
        number: ballConfigs[i].number,
        pocketed: b.pocketed
      }))
    })

    const FPS = 20
    const MAX_FRAMES = 600
    const WAIT_FRAMES = waitFrames

    const frames = []
    const shots = []
    let currentShot = 0
    let waitCount = 0

    for (let i = 0; i < MAX_FRAMES; i++) {
      if (currentShot < shotPlans.length && allStopped()) {
        waitCount++
        if (waitCount >= WAIT_FRAMES) {
          const plan = shotPlans[currentShot]
          const cue = balls[0]
          const target = balls[plan.targetId]
          const dx = target.x - cue.x, dy = target.y - cue.y
          const dist = Math.sqrt(dx * dx + dy * dy)
          if (dist > 0) {
            // 支持偏角击球：offsetAngle 让白球偏离正对目标球中心的方向
            const baseAngle = Math.atan2(dy, dx)
            const offsetAngle = plan.offsetAngle || 0
            const finalAngle = baseAngle + offsetAngle
            cue.vx = plan.power * Math.cos(finalAngle)
            cue.vy = plan.power * Math.sin(finalAngle)
          }
          shots.push({
            shotFrame: i,
            desc: plan.desc,
            shotTime: i / FPS
          })
          currentShot++
          waitCount = 0
        }
      } else {
        waitCount = 0
      }

      stepPhysics()
      frames.push(snapshot(i, FPS))
    }

    this.demoData = {
      name: demoName,
      fps: FPS,
      frames: frames,
      shots: shots
    }

    this._shotFrames = shots.map(s => s.shotFrame)
    this._shotFrameSet = new Set(this._shotFrames)
  },

  // ==================== 绘制 ====================
  draw() {
    if (!this.ctx) return

    const ctx = this.ctx
    const TABLE_W = 800, TABLE_H = 400
    // 使用动态 Canvas 尺寸，回退到默认值（兼容初始化前调用）
    const DISPLAY_W = this._canvasDisplayW || 700
    const DISPLAY_H = this._canvasDisplayH || 380
    const scale = Math.min(DISPLAY_W / TABLE_W, DISPLAY_H / TABLE_H)
    const ox = (DISPLAY_W - TABLE_W * scale) / 2
    const oy = (DISPLAY_H - TABLE_H * scale) / 2

    ctx.clearRect(0, 0, DISPLAY_W, DISPLAY_H)

    // 球桌背景
    ctx.fillStyle = '#1a5f2a'
    ctx.fillRect(ox, oy, TABLE_W * scale, TABLE_H * scale)

    // 边框
    ctx.strokeStyle = '#5d3a1a'
    ctx.lineWidth = Math.max(6, 8 * scale)
    ctx.strokeRect(ox, oy, TABLE_W * scale, TABLE_H * scale)

    // 袋口
    const pocketPositions = [
      { x: 19, y: 18 }, { x: 400, y: 9 }, { x: 781, y: 18 },
      { x: 19, y: 382 }, { x: 400, y: 391 }, { x: 781, y: 382 }
    ]
    ctx.fillStyle = '#0a0a0a'
    pocketPositions.forEach(p => {
      ctx.beginPath()
      ctx.arc(ox + p.x * scale, oy + p.y * scale, Math.max(10, 16 * scale), 0, Math.PI * 2)
      ctx.fill()
    })

    // 球半径（与物理BALL_R=14一致，避免视觉重叠）
    const R = 14 * scale
    const NUMBER_CIRCLE_R = R * 0.58
    const FONT_SIZE = R * 0.72

    if (!this.balls || this.balls.length === 0) return

    this.balls.forEach(ball => {
      if (ball.pocketed) return
      if (ball.x == null || ball.y == null) return

      const x = ox + ball.x * scale
      const y = oy + ball.y * scale
      const num = ball.number != null ? ball.number : 0
      const isCueBall = (num === 0 || ball.color === '#ffffff' || ball.id === 0)

      // 阴影（缩小到球的85%并半透明，避免与邻球重叠产生视觉混淆）
      ctx.beginPath()
      ctx.arc(x + R * 0.12, y + R * 0.15, R * 0.85, 0, Math.PI * 2)
      ctx.fillStyle = 'rgba(0,0,0,0.15)'
      ctx.fill()

      // 球体
      const grad = ctx.createRadialGradient(x - R * 0.25, y - R * 0.3, 0, x, y, R)
      if (isCueBall) {
        grad.addColorStop(0, '#ffffff')
        grad.addColorStop(0.6, '#f0f0f0')
        grad.addColorStop(1, '#d0d0d0')
      } else if (num === 8) {
        grad.addColorStop(0, '#5a5a5a')
        grad.addColorStop(0.6, '#1a1a1a')
        grad.addColorStop(1, '#000000')
      } else {
        const c = ball.color || '#888'
        grad.addColorStop(0, this.lightenColor(c, 45))
        grad.addColorStop(0.6, c)
        grad.addColorStop(1, this.darkenColor(c, 35))
      }

      ctx.beginPath()
      ctx.arc(x, y, R, 0, Math.PI * 2)
      ctx.fillStyle = grad
      ctx.fill()

      // 高光
      ctx.beginPath()
      ctx.arc(x - R * 0.3, y - R * 0.35, R * 0.18, 0, Math.PI * 2)
      ctx.fillStyle = 'rgba(255,255,255,0.65)'
      ctx.fill()

      // 号码（非母球，且number >= 0才显示号码）
      // snooker球的number为-1，不显示号码，只保留纯色球
      if (num > 0) {
        // 号码数字
        ctx.fillStyle = num === 8 ? '#ffffff' : '#111111'
        ctx.font = `bold ${FONT_SIZE}px Arial`
        ctx.textAlign = 'center'
        ctx.textBaseline = 'middle'
        // 8号球：黑底白字，无描边
        if (num === 8) {
          ctx.beginPath()
          ctx.arc(x, y, NUMBER_CIRCLE_R, 0, Math.PI * 2)
          ctx.fillStyle = '#000000'
          ctx.fill()
          ctx.fillStyle = '#ffffff'
          ctx.fillText('8', x, y)
        } else {
          // 其他球：白底圆+黑字
          ctx.beginPath()
          ctx.arc(x, y, NUMBER_CIRCLE_R, 0, Math.PI * 2)
          ctx.fillStyle = '#ffffff'
          ctx.fill()
          ctx.strokeStyle = 'rgba(0,0,0,0.3)'
          ctx.lineWidth = Math.max(1, R * 0.05)
          ctx.stroke()
          ctx.fillStyle = '#111111'
          ctx.fillText(num.toString(), x, y)
        }
      }
    })
  },

  lightenColor(hex, pct) {
    const n = parseInt(hex.replace('#', ''), 16)
    const a = Math.round(2.55 * pct)
    const r = Math.min(255, (n >> 16) + a)
    const g = Math.min(255, ((n >> 8) & 0xFF) + a)
    const b = Math.min(255, (n & 0xFF) + a)
    return `rgb(${r},${g},${b})`
  },

  // ==================== 坐标追踪 ====================
  _getTrackedBallsData() {
    if (!this.balls || this.balls.length === 0) return null
    // 追踪所有非进袋球，彩球优先排在红球前面
    const allBalls = this.balls
      .filter(b => !b.pocketed && b.x != null && b.y != null)
      .map(b => {
        const num = b.number != null && b.number >= 0 ? b.number : ''
        const label = b.number === 0 || (b.number == null ? false : b.number === 0) || b.id === 0
          ? '母球' : (num !== '' ? num + '号' : '球' + b.id)
        // 彩球/母球权重=0(排前)，红球权重=1(排后)
        const isColorBall = (b.id === 0 || b.id >= 16)
        return {
          id: b.id,
          label: label,
          color: b.color || '#888',
          x: b.x.toFixed(1),
          y: b.y.toFixed(1),
          _sort: isColorBall ? 0 : 1
        }
      })
      .sort((a, b) => a._sort - b._sort || a.id - b.id)
    return allBalls
  },

  // 更新追踪数据
  _updateTrackedBalls() {
    const allBalls = this._getTrackedBallsData()
    if (!allBalls) return
    this.setData({ trackedBalls: allBalls })
  },

  darkenColor(hex, pct) {
    const n = parseInt(hex.replace('#', ''), 16)
    const a = Math.round(2.55 * pct)
    const r = Math.max(0, (n >> 16) - a)
    const g = Math.max(0, ((n >> 8) & 0xFF) - a)
    const b = Math.max(0, (n & 0xFF) - a)
    return `rgb(${r},${g},${b})`
  },

  // ==================== 演示选择 ====================
  onDemoSelect(e) {
    const demo = this.data.demoList[e.currentTarget.dataset.index]
    wx.showModal({
      title: '确认播放',
      content: `确定要播放演示"${demo.name}"吗？`,
      success: (res) => {
        if (res.confirm) {
          if (demo.type === 'chinese8') {
            this.loadChinese8Ball()
          } else if (demo.type === 'snooker') {
            this.loadSnooker()
          } else {
            this.loadAndPlayDemo(demo)
          }
        }
      }
    })
  },

  loadAndPlayDemo(demo) {
    wx.showLoading({ title: '加载演示数据...' })
    wx.request({
      url: `http://localhost:8081/demos/${demo.file}`,
      success: (res) => {
        wx.hideLoading()
        if (res.data && res.data.frames) {
          this.demoData = res.data
          this.balls = res.data.frames[0].balls
          this.preparePlayback()
        } else {
          wx.showToast({ title: '数据格式错误', icon: 'none' })
        }
      },
      fail: () => {
        wx.hideLoading()
        wx.showToast({ title: '加载失败，使用内置演示', icon: 'none' })
        this.loadLocalDemo()
      }
    })
  },

  loadLocalDemo() {
    wx.showLoading({ title: '加载演示...' })
    // 重新生成数据（initDemoData 已在 onLoad 调用过，这里确保有数据）
    if (!this.demoData || !this.demoData.frames) {
      this.initDemoData()
    }
    wx.hideLoading()
    this.balls = this.demoData.frames[0].balls
    this.preparePlayback()
  },

  // ==================== 中式八球演示 ====================
  loadChinese8Ball() {
    wx.showLoading({ title: '生成中式八球演示...' })
    // 使用内置物理引擎生成，但用标准三角摆位
    this.initChinese8BallData()
    wx.hideLoading()
    if (this.demoData && this.demoData.frames) {
      this.balls = this.demoData.frames[0].balls
      this.preparePlayback()
    }
  },

  // ==================== 斯诺克演示 ====================
  loadSnooker() {
    wx.showLoading({ title: '生成斯诺克演示...' })
    this.initSnookerData()
    wx.hideLoading()
    if (this.demoData && this.demoData.frames) {
      this.balls = this.demoData.frames[0].balls
      this.preparePlayback()
    }
  },

  // ==================== 文件上传 ====================
  chooseFile() {
    wx.chooseMessageFile({
      count: 1,
      type: 'file',
      extension: ['json'],
      success: (res) => {
        this.setData({ uploadedFileName: res.tempFiles[0].name })
        this._uploadedFilePath = res.tempFiles[0].path
        this.readUploadedFile(res.tempFiles[0].path)
      }
    })
  },

  // 从剪贴板粘贴JSON内容
  pasteJSON() {
    wx.getClipboardData({
      success: (res) => {
        const jsonStr = res.data
        if (!jsonStr || jsonStr.trim().length === 0) {
          wx.showToast({ title: '剪贴板为空', icon: 'none' })
          return
        }
        // 简单校验是否像JSON
        const trimmed = jsonStr.trim()
        if (!trimmed.startsWith('{') && !trimmed.startsWith('[')) {
          wx.showToast({ title: '剪贴板内容不是JSON', icon: 'none' })
          return
        }
        this.setData({ pastedDataName: '剪贴板数据', uploadedFileName: '' })
        this.parseUploadedJSON(jsonStr)
        // parseUploadedJSON 内部会设置 currentDemo，这里先尝试快速解析显示类型
        try {
          const preview = JSON.parse(jsonStr)
          const gType = preview.gameType || preview.match?.gameType || ''
          const label = gType === 'snooker' ? '斯诺克' : gType === 'chinese8' ? '中式八球' : '台球'
          this.setData({ pastedDataName: `[${label}] 剪贴板数据` })
        } catch (e) {}
      },
      fail: () => {
        wx.showToast({ title: '读取剪贴板失败', icon: 'none' })
      }
    })
  },

  readUploadedFile(filePath) {
    wx.showLoading({ title: '读取文件...' })
    wx.getFileSystemManager().readFile({
      filePath,
      encoding: 'utf8',
      success: (res) => this.parseUploadedJSON(res.data),
      fail: () => {
        wx.hideLoading()
        wx.showToast({ title: '读取文件失败', icon: 'none' })
      }
    })
  },

  parseUploadedJSON(jsonStr) {
    try {
      const data = JSON.parse(jsonStr)
      if (data.version === '2.0' && data.match && data.players) {
        this.loadTwinJSON(data)
      } else if (data.match && data.players && (data.balls || data.initialBalls || data.frames)) {
        this.loadTwinJSON(data)
      } else if (data.frames && data.balls) {
        this.loadFrameJSON(data)
      } else if (Array.isArray(data)) {
        this.loadSimpleJSON(data)
      } else {
        wx.hideLoading()
        wx.showToast({ title: '不支持的文件格式', icon: 'none' })
      }
    } catch (err) {
      wx.hideLoading()
      wx.showToast({ title: 'JSON格式错误', icon: 'none' })
    }
  },

  loadTwinJSON(data) {
    wx.showLoading({ title: '加载比赛数据...' })
    const TABLE_W = 800, TABLE_H = 400
    const sw = data.table?.width || 840
    const sh = data.table?.height || 440
    const sx = TABLE_W / sw, sy = TABLE_H / sh

    if (data.frames && data.frames.length > 0) {
      const frames = data.frames.map(f => ({
        frame: f.frame,
        time: f.frame / (data.match?.fps || 20),
        balls: f.balls.map(b => ({
          id: b.id,
          x: (b.x || 0) * sx,
          y: (b.y || 0) * sy,
          color: b.color,
          number: b.number !== undefined ? b.number : (b.type === 'cue' ? 0 : b.id),
          pocketed: b.pocketed || false
        }))
      }))

      const gameTypeLabel = data.gameType === 'snooker' ? '斯诺克' :
                           data.gameType === 'chinese8' ? '中式八球' : 
                           (data.match?.gameType === 'snooker' ? '斯诺克' :
                            data.match?.gameType === 'chinese8' ? '中式八球' : '台球')
      this.demoData = {
        name: `[${gameTypeLabel}] ${data.players[0].name} vs ${data.players[1].name}`,
        fps: data.match?.fps || 20,
        frames: frames,
        shots: data.shots || [],
        gameType: data.gameType || data.match?.gameType || 'unknown'
      }
      this.balls = frames[0].balls
      this._shotFrames = (data.shots || []).map(s => s.shotFrame)
      this._shotFrameSet = new Set(this._shotFrames)

      this.setData({
        currentDemo: this.demoData.name,
        uploadedFileName: this._uploadedFilePath ? this._uploadedFilePath.split('/').pop() : ''
      })

      wx.hideLoading()
      wx.showToast({ title: `加载成功: ${frames.length}帧`, icon: 'success' })
      this.preparePlayback()
    } else {
      wx.hideLoading()
      wx.showToast({ title: '无效的比赛数据', icon: 'none' })
    }
  },

  loadFrameJSON(data) {
    wx.showLoading({ title: '加载帧数据...' })
    this.demoData = {
      name: data.name || '比赛回放',
      fps: data.fps || 20,
      frames: data.frames,
      shots: data.shots || []
    }
    this.balls = data.frames[0] ? data.frames[0].balls : data.balls
    this.setData({
      currentDemo: this.demoData.name,
      uploadedFileName: this._uploadedFilePath ? this._uploadedFilePath.split('/').pop() : ''
    })
    wx.hideLoading()
    wx.showToast({ title: '加载成功', icon: 'success' })
    this.preparePlayback()
  },

  loadSimpleJSON(ballsData) {
    wx.showLoading({ title: '加载球位置...' })
    const balls = ballsData.map((b, i) => ({
      id: i, color: b.color || '#fff', number: i,
      x: b.x || 0, y: b.y || 0, pocketed: b.pocketed || false
    }))
    this.demoData = {
      name: '球位置回放',
      fps: 20,
      frames: [{ frame: 0, time: 0, balls }],
      shots: []
    }
    this.balls = balls
    this.setData({
      currentDemo: this.demoData.name,
      uploadedFileName: this._uploadedFilePath ? this._uploadedFilePath.split('/').pop() : ''
    })
    wx.hideLoading()
    wx.showToast({ title: '加载成功', icon: 'success' })
    this.preparePlayback()
  },

  // ==================== 准备播放 ====================
  preparePlayback() {
    if (!this.demoData) return

    const shotMarkers = (this.demoData.shots || []).map((shot, i) => ({
      frame: shot.shotFrame,
      desc: shot.desc || `第${i + 1}杆`,
      time: shot.shotTime || (shot.shotFrame / this.demoData.fps)
    }))

    const duration = this.demoData.frames.length / this.demoData.fps

    this.setData({
      demoData: this.demoData,
      currentDemo: this.demoData.name || '演示',
      totalFrames: this.demoData.frames.length,
      currentFrame: 0,
      'timelineInfo.duration': duration,
      'timelineInfo.currentTime': 0,
      'timelineInfo.fps': this.demoData.fps || 20
    })

    try { wx.setStorageSync('shared_demo_data', this.demoData) } catch (e) {}

    if (this._threeRenderer && this.balls) this.update3DView()

    wx.hideLoading()
    wx.showToast({ title: `加载成功: ${this.demoData.frames.length}帧`, icon: 'success' })

    // 关键：等待 WXML 完成 hideLoading/showToast 渲染后再开始播放
    // requestAnimationFrame 保证在下一个渲染帧之后执行，确保 loading 遮罩已真正移除
    if (this.canvas && this.canvas.requestAnimationFrame) {
      this.canvas.requestAnimationFrame(() => {
        this.canvas.requestAnimationFrame(() => this.startPlayback())
      })
    } else {
      setTimeout(() => this.startPlayback(), 100)
    }
  },

  // ==================== 播放控制 ====================
  startPlayback() {
    if (this.playTimer) return
    this.stopPlayback()

    const fps = this.demoData.fps || 20
    const totalFrames = this.demoData.frames.length
    // 数据帧间隔：fps=20 → 每隔 50ms 推进一帧
    const frameInterval = Math.round(1000 / fps)

    // 初始化：从第0帧开始
    this._playFrame = 0
    this._playing = true
    this.balls = this.demoData.frames[0].balls

    this.setData({
      isPlaying: true,
      currentFrame: 0,
      'timelineInfo.currentTime': 0
    })

    // ====== 第一层：数据定时器 —— 只负责推进帧号 ======
    // 每 frameInterval (50ms) 推进一帧，纯数据操作，不做任何绘制/UI
    this.playTimer = setInterval(() => {
      if (!this._playing) return

      this._playFrame++

      if (this._playFrame >= totalFrames) {
        // 数据已到末尾
        this._playFrame = totalFrames
        this._playing = false
        this.balls = this.demoData.frames[totalFrames - 1].balls
        // 最后一帧绘制
        this.draw()
        // 同步最终 UI 状态
        this.setData({
          currentFrame: totalFrames,
          'timelineInfo.currentTime': totalFrames / fps,
          isPlaying: false
        })
        this._updateTrackedBalls()
        this.stopPlayback()
        wx.showToast({ title: '演示结束', icon: 'success' })
        return
      }

      // 只做一件事：读取帧数据赋给 balls（供 draw 消费）
      this.balls = this.demoData.frames[this._playFrame].balls

    }, frameInterval)

    // ====== 第二层：requestAnimationFrame 循环 —— 只负责绘制 + 节流UI ======
    // 与数据定时器完全解耦。rAF 以屏幕刷新率运行（~60fps），
    // 每次 just 读取当前的 balls 并绘制。如果数据没变就重绘同一帧，视觉上无感知。
    // UI 更新以 ~200ms 节流，避免 setData 拥堵。
    let lastUIUpdate = 0
    const UI_UPDATE_INTERVAL = 200

    const renderLoop = () => {
      if (!this._playing) return

      // 始终绘制当前 balls 状态（可能同一帧画多次，但 Canvas 即时模式无开销）
      this.draw()

      // 节流更新 UI 文字（帧数/时间/坐标追踪）
      const now = Date.now()
      if (now - lastUIUpdate >= UI_UPDATE_INTERVAL && this._playFrame != null) {
        lastUIUpdate = now
        this.setData({ currentFrame: this._playFrame, 'timelineInfo.currentTime': this._playFrame / fps })
        this._updateTrackedBalls()
      }

      this._rafId = this.canvas ? this.canvas.requestAnimationFrame(renderLoop) : null
      // 如果 canvas 不支持 rAF（理论上不会），降级一次
      if (!this._rafId && this._playing) {
        setTimeout(renderLoop, 16)
      }
    }

    // 启动渲染循环
    if (this.canvas && this.canvas.requestAnimationFrame) {
      this._rafId = this.canvas.requestAnimationFrame(renderLoop)
    } else {
      setTimeout(renderLoop, 16)
    }
  },

  stopPlayback() {
    // 停止数据定时器
    if (this.playTimer) {
      clearInterval(this.playTimer)
      this.playTimer = null
    }
    // 停止渲染循环
    this._playing = false
    this._rafId = null
    this._playFrame = null
    this.setData({ isPlaying: false })
  },

  pausePlayback() {
    this.stopPlayback()
  },

  resumePlayback() {
    if (this.demoData && !this.data.isPlaying) {
      this.startPlayback()
    }
  },

  // ==================== 逐帧/跳转 ====================
  onPrevFrame() {
    if (!this.demoData) return
    this.goToFrame(Math.max(0, this.data.currentFrame - 1))
  },

  onNextFrame() {
    if (!this.demoData) return
    this.goToFrame(Math.min(this.demoData.frames.length - 1, this.data.currentFrame + 1))
  },

  goToFrame(frame) {
    if (!this.demoData || frame < 0 || frame >= this.demoData.frames.length) return
    this.stopPlayback()
    const fps = this.demoData.fps || 20
    this.balls = this.demoData.frames[frame].balls
    this._playFrame = frame
    this.draw()
    this.setData({
      currentFrame: frame,
      'timelineInfo.currentTime': frame / fps
    })
    this._updateTrackedBalls()
    this.update3DView()
  },

  onSliderChange(e) {
    this.goToFrame(parseInt(e.detail.value))
  },

  onTimelineTap(e) {
    if (!this.demoData) return
    const frame = Math.floor(e.detail.value / 100 * this.demoData.frames.length)
    this.goToFrame(frame)
  },

  resetDemo() {
    this.stopPlayback()
    this._shotFrames = (this.demoData?.shots || []).map(s => s.shotFrame)
    this._shotFrameSet = new Set(this._shotFrames)
    if (this.demoData && this.demoData.frames.length > 0) {
      this.balls = this.demoData.frames[0].balls
      this._playFrame = 0
      this.draw()
      this.setData({
        currentFrame: 0,
        'timelineInfo.currentTime': 0
      })
      this._updateTrackedBalls()
      this.update3DView()
    }
  },

  // ==================== WebSocket ====================
  connectWebSocket() {
    if (this._wsConnected) {
      wx.showToast({ title: '已在连接中', icon: 'none' })
      return
    }
    this._removeSocketListeners()
    this._wsConnected = true
    wx.showLoading({ title: '连接服务器...' })
    wx.connectSocket({
      url: 'ws://localhost:8081',
      fail: () => {
        wx.hideLoading()
        this._wsConnected = false
        wx.showToast({ title: '连接失败，请检查服务器', icon: 'none' })
      }
    })
    wx.onSocketOpen(() => {
      wx.hideLoading()
      wx.showToast({ title: '连接成功', icon: 'success' })
      this.sendSocketMessage({ type: 'start_realtime' })
    })
    wx.onSocketMessage((res) => {
      try {
        this.handleSocketMessage(JSON.parse(res.data))
      } catch (e) {}
    })
    wx.onSocketClose(() => {
      this._wsConnected = false
      wx.showToast({ title: '连接已断开', icon: 'none' })
    })
  },

  _removeSocketListeners() {
    try { wx.offSocketOpen() } catch (e) {}
    try { wx.offSocketMessage() } catch (e) {}
    try { wx.offSocketClose() } catch (e) {}
  },

  handleSocketMessage(msg) {
    // 实时物理仿真帧
    if (msg.type === 'frame' && msg.data) {
      this.balls = msg.data.balls.map(b => ({ ...b, pocketed: b.pocketed || false }))
      this._realtimeFrame++
      this.setData({
        currentDemo: '实时演示',
        currentFrame: this._realtimeFrame
      })
      if (this.ctx) this.draw()
      this.update3DView()
      this._updateTrackedBalls()
    }
    // BCVE 检测帧（实时视觉识别）
    else if (msg.type === 'frame' && msg.balls && !msg.data) {
      const TABLE_W = 800, TABLE_H = 400
      const sw = (msg.tableInfo && msg.tableInfo.width) || 820
      const sh = (msg.tableInfo && msg.tableInfo.height) || 460
      const sx = TABLE_W / sw, sy = TABLE_H / sh

      this.balls = msg.balls.map(b => ({
        id: b.id || 0,
        x: (b.x || 0) * sx,
        y: (b.y || 0) * sy,
        color: b.color || '#ffffff',
        number: b.id || 0,
        pocketed: b.pocketed || false
      }))
      this._realtimeFrame = msg.frameNumber || 0
      this.setData({
        currentDemo: '实时识别',
        currentFrame: this._realtimeFrame
      })
      if (this.ctx) this.draw()
      this.update3DView()
      this._updateTrackedBalls()
    }
    // billiard_system 离线识别结果（完整 JSON）
    else if (msg.type === 'detection_result') {
      this.loadDetectionResultData(msg)
    }
    // 订阅成功
    else if (msg.type === 'subscribed') {
      console.log('[WS] 已订阅:', msg.channel)
    }
  },

  // ==================== 加载 billiard_system 识别结果 ====================
  loadDetectionResultData(msg) {
    if (!msg.frames || msg.frames.length === 0) {
      wx.showToast({ title: '识别结果为空', icon: 'none' })
      return
    }

    const data = msg
    const TABLE_W = 800, TABLE_H = 400

    // 获取源坐标系
    let sw = data.table?.width || 800
    let sh = data.table?.height || 400
    const sx = TABLE_W / Math.max(sw, 1)
    const sy = TABLE_H / Math.max(sh, 1)

    // 判断是否已经是小程序格式（version 2.0）
    if (data.version === '2.0') {
      // 直接使用，无需转换
      const frames = data.frames.map(f => ({
        frame: f.frame,
        time: f.time || f.frame / (data.fps || 20),
        balls: f.balls.map(b => ({
          id: b.id,
          x: b.x * sx,
          y: b.y * sy,
          color: b.color || '#ffffff',
          number: b.number !== undefined ? b.number : b.id,
          pocketed: b.pocketed || false
        }))
      }))

      this.demoData = {
        name: data.name || '识别回放',
        fps: data.fps || 20,
        frames: frames,
        shots: data.shots || [],
        gameType: data.gameType || 'unknown'
      }
    } else {
      // 兼容旧格式（recognition_summary.json）
      const frames = data.per_frame_summary ? data.per_frame_summary.map(fr => ({
        frame: fr.frame,
        time: fr.timestamp || fr.frame / (data.fps || 20),
        balls: (fr.ball_details || fr.balls || []).map(b => ({
          id: b.id || 0,
          x: (b.x || 0) * sx,
          y: (b.y || 0) * sy,
          color: b.hex || b.color || '#ffffff',
          number: b.id || 0,
          pocketed: false
        }))
      })) : []

      this.demoData = {
        name: data.game_type || '识别回放',
        fps: data.fps || 20,
        frames: frames,
        shots: [],
        gameType: data.game_type || 'unknown'
      }
    }

    if (this.demoData.frames.length > 0) {
      this.balls = this.demoData.frames[0].balls
      this._shotFrames = []
      this._shotFrameSet = new Set()
      this.setData({
        currentDemo: this.demoData.name,
        uploadedFileName: ''
      })
      wx.showToast({ title: `加载成功: ${this.demoData.frames.length}帧`, icon: 'success' })
      this.preparePlayback()
    } else {
      wx.showToast({ title: '无法解析识别结果', icon: 'none' })
    }
  },

  // ==================== 通过 HTTP 加载识别结果 ====================
  loadDetectionFromServer() {
    wx.showLoading({ title: '加载识别结果...' })
    wx.request({
      url: 'http://localhost:8081/api/latest-detection',
      success: (res) => {
        wx.hideLoading()
        if (res.data && res.data.success && res.data.data) {
          this.loadDetectionResultData(res.data.data)
        } else {
          wx.showToast({ title: '暂无识别结果，请先运行识别系统', icon: 'none' })
        }
      },
      fail: () => {
        wx.hideLoading()
        wx.showToast({ title: '服务器未启动，请先启动 server.js', icon: 'none' })
      }
    })
  },

  // ==================== WebSocket 请求识别结果 ====================
  requestDetectionResult() {
    this.sendSocketMessage({ type: 'getDetectionResult' })
  },

  sendSocketMessage(data) {
    if (wx && wx.sendSocketMessage) {
      wx.sendSocketMessage({ data: JSON.stringify(data) })
    }
  },

  disconnectWebSocket() {
    this._removeSocketListeners()
    this._wsConnected = false
    try { wx.closeSocket() } catch (e) {}
  },

  resetRealtime() {
    this.sendSocketMessage({ type: 'reset' })
  },

  stopRealtime() {
    this.sendSocketMessage({ type: 'stop_realtime' })
    this.disconnectWebSocket()
  },

  onResumeFrom3D() {
    try {
      const data = wx.getStorageSync('billiard3d_return_data')
      if (data) {
        const d = JSON.parse(data)
        if (d.currentFrame !== undefined) this.goToFrame(d.currentFrame)
        wx.removeStorageSync('billiard3d_return_data')
      }
    } catch (e) {}
  }
})
