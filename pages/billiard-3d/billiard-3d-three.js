// 3D台球仿真页面 - Three.js 版本
const WebGLRenderer3D = require('../../utils/webgl-3d.js')
const ThreeRenderer = require('../../utils/three-renderer.js')

Page({
  data: {
    isConnected: false,
    fps: 0,
    frameCount: 0,
    currentView: 'angle',
    showBallShadow: true,
    showTrajectory: false,
    ballCount: 16,
    pocketedCount: 0,
    rendererType: 'native'  // 'native' 或 'three'
  },

  renderer: null,
  _wsService: null,
  _fpsCount: 0,
  _fpsTimer: null,
  _renderTimer: null,
  _pixelRatio: 2,
  _threeLib: null,

  onLoad() {
    console.log('[3D仿真] 页面加载')
    this.initFpsCounter()
  },

  onReady() {
    this.initCanvas()
  },

  onShow() {
    if (this.renderer) {
      this.startRender()
    }
  },

  onHide() {
    this.stopRender()
  },

  onUnload() {
    this.disconnect()
    this.stopRender()
    if (this._fpsTimer) {
      clearInterval(this._fpsTimer)
    }
  },

  // ==================== Canvas初始化 ====================
  initCanvas() {
    wx.showLoading({ title: '初始化3D场景...' })
    
    setTimeout(() => {
      const query = wx.createSelectorQuery()
      query.select('#threeCanvas')
        .fields({ node: true })
        .exec((res) => {
          if (!res || !res[0] || !res[0].node) {
            wx.hideLoading()
            console.error('[3D仿真] Canvas节点获取失败')
            wx.showToast({ title: 'Canvas节点获取失败', icon: 'none' })
            return
          }

          const canvas = res[0].node
          const systemInfo = wx.getSystemInfoSync()
          this._pixelRatio = systemInfo.pixelRatio || 2

          const width = systemInfo.windowWidth
          const height = Math.floor(width * 0.6)

          canvas.width = width * this._pixelRatio
          canvas.height = height * this._pixelRatio

          try {
            // 根据渲染类型创建渲染器
            if (this.data.rendererType === 'three') {
              this._initThreeRenderer(canvas, width, height)
            } else {
              this._initNativeRenderer(canvas)
            }
          } catch (e) {
            wx.hideLoading()
            console.error('[3D仿真] 初始化失败:', e)
            wx.showModal({
              title: '初始化失败',
              content: '错误: ' + (e.message || e),
              showCancel: false
            })
          }
        })
    }, 100)
  },

  // 原生WebGL渲染器
  _initNativeRenderer(canvas) {
    console.log('[3D仿真] 使用原生WebGL渲染器')
    this.renderer = new WebGLRenderer3D(canvas)
    this.renderer.setView('angle')
    this.startRender()
    wx.hideLoading()
    wx.showToast({ title: 'WebGL渲染器初始化成功', icon: 'success' })
  },

  // Three.js渲染器
  _initThreeRenderer(canvas, width, height) {
    console.log('[3D仿真] 使用Three.js渲染器')
    
    // 动态加载 Three.js
    const that = this
    const loadThree = () => {
      return new Promise((resolve, reject) => {
        // 方法1: 从本地加载 (需要先下载 three.min.js)
        try {
          const ThreeLib = require('../../utils/three.min.js')
          resolve(ThreeLib)
        } catch (e) {
          // 方法2: 从网络加载 (开发模式)
          wx.request({
            url: 'https://cdn.jsdelivr.net/npm/three@0.128.0/build/three.min.js',
            success: (res) => {
              if (res.statusCode === 200) {
                // 将代码转为可执行函数
                const code = res.data
                const fn = new Function(code)
                fn()
                resolve(global.THREE)
              } else {
                reject(new Error('下载Three.js失败'))
              }
            },
            fail: (e) => {
              console.error('[3D仿真] 下载Three.js失败:', e)
              reject(new Error('请先下载 three.min.js 到 utils/ 目录'))
            }
          })
        }
      })
    }

    loadThree().then(THREE => {
      global.THREE = THREE
      that.renderer = new ThreeRenderer(canvas)
      that.renderer.setView('angle')
      that.startRender()
      wx.hideLoading()
      wx.showToast({ title: 'Three.js渲染器初始化成功', icon: 'success' })
    }).catch(e => {
      wx.hideLoading()
      console.error('[3D仿真] Three.js加载失败:', e)
      wx.showModal({
        title: 'Three.js加载失败',
        content: e.message + '\n\n将自动切换到原生WebGL渲染器',
        success: () => {
          that.setData({ rendererType: 'native' }, () => {
            that._initNativeRenderer(canvas)
          })
        }
      })
    })
  },

  // 切换渲染器
  switchRenderer(e) {
    const type = e.currentTarget.dataset.type
    if (type === this.data.rendererType) return
    
    this.stopRender()
    if (this.renderer && this.renderer.dispose) {
      this.renderer.dispose()
    }
    this.renderer = null

    this.setData({ rendererType: type }, () => {
      this.initCanvas()
    })
  },

  // ==================== 渲染循环 ====================
  initFpsCounter() {
    this._fpsTimer = setInterval(() => {
      this.setData({ fps: this._fpsCount })
      this._fpsCount = 0
    }, 1000)
  },

  startRender() {
    if (this._renderTimer || !this.renderer) return

    this._renderTimer = setInterval(() => {
      this.renderer.render()
      this._fpsCount++
    }, 16)
  },

  stopRender() {
    if (this._renderTimer) {
      clearInterval(this._renderTimer)
      this._renderTimer = null
    }
  },

  // ==================== 视角控制 ====================
  setView(e) {
    const view = e.currentTarget.dataset.view
    if (this.renderer) {
      this.renderer.setView(view)
    }
    this.setData({ currentView: view })
  },

  // ==================== 本地演示 ====================
  loadLocalDemo() {
    if (!this.renderer) {
      wx.showToast({ title: '渲染器未初始化', icon: 'none' })
      return
    }

    this.renderer.resetBalls()

    const BALL_R = 14
    const TABLE_HW = 200
    const TABLE_HH = 100
    const FRICTION = 0.985
    const RESTITUTION = 0.9
    const SPEED_THRESHOLD = 0.2
    const UPDATE_INTERVAL = 50

    const balls = this.renderer.balls.map(ball => ({
      x: ball.position[0] || ball.position.x,
      y: ball.position[2] || ball.position.z,
      vx: 0, vy: 0,
      pocketed: false
    }))

    const pockets = [
      { x: -TABLE_HW + 5, y: -TABLE_HH + 5 },
      { x: 0, y: -TABLE_HH - 2 },
      { x: TABLE_HW - 5, y: -TABLE_HH + 5 },
      { x: -TABLE_HW + 5, y: TABLE_HH - 5 },
      { x: 0, y: TABLE_HH + 2 },
      { x: TABLE_HW - 5, y: TABLE_HH - 5 }
    ]

    let shotExecuted = false
    let frameCount = 0
    let lastUpdateTime = 0
    let uiUpdateCount = 0

    const getSpeed = b => Math.sqrt(b.vx * b.vx + b.vy * b.vy)
    const allStopped = () => balls.every(b => b.pocketed || getSpeed(b) < SPEED_THRESHOLD)

    const handleCollisions = () => {
      for (let i = 0; i < balls.length; i++) {
        for (let j = i + 1; j < balls.length; j++) {
          const b1 = balls[i], b2 = balls[j]
          if (b1.pocketed || b2.pocketed) continue
          
          const dx = b2.x - b1.x, dy = b2.y - b1.y
          const dist = Math.sqrt(dx * dx + dy * dy)
          const minDist = BALL_R * 2
          
          if (dist < minDist && dist > 0.001) {
            const nx = dx / dist, ny = dy / dist
            const dvx = b1.vx - b2.vx, dvy = b1.vy - b2.vy
            const dvn = dvx * nx + dvy * ny
            
            if (dvn > 0) {
              b1.vx -= dvn * nx * RESTITUTION
              b1.vy -= dvn * ny * RESTITUTION
              b2.vx += dvn * nx * RESTITUTION
              b2.vy += dvn * ny * RESTITUTION
            }
            
            const overlap = (minDist - dist) / 2
            b1.x -= nx * overlap
            b1.y -= ny * overlap
            b2.x += nx * overlap
            b2.y += ny * overlap
          }
        }
      }
    }

    const handleBoundaries = () => {
      balls.forEach(ball => {
        if (ball.pocketed) return
        
        const wallGap = BALL_R + 8
        
        if (ball.x < -TABLE_HW + wallGap) { ball.x = -TABLE_HW + wallGap; ball.vx = -ball.vx * RESTITUTION }
        if (ball.x > TABLE_HW - wallGap) { ball.x = TABLE_HW - wallGap; ball.vx = -ball.vx * RESTITUTION }
        if (ball.y < -TABLE_HH + wallGap) { ball.y = -TABLE_HH + wallGap; ball.vy = -ball.vy * RESTITUTION }
        if (ball.y > TABLE_HH - wallGap) { ball.y = TABLE_HH - wallGap; ball.vy = -ball.vy * RESTITUTION }
        
        pockets.forEach(pocket => {
          const dx = ball.x - pocket.x, dy = ball.y - pocket.y
          if (Math.sqrt(dx * dx + dy * dy) < 18) {
            ball.pocketed = true
            ball.vx = 0; ball.vy = 0
          }
        })
      })
    }

    this._localAnimating = true

    this._animationTimerId = setInterval(() => {
      if (!this._localAnimating || !this.renderer) return
      
      const now = Date.now()
      
      if (now - lastUpdateTime >= UPDATE_INTERVAL) {
        lastUpdateTime = now
        frameCount++

        if (!shotExecuted && frameCount > 15) {
          const ball = balls[0]
          if (ball && !ball.pocketed) {
            const dx = 100 - ball.x, dy = -ball.y
            const dist = Math.sqrt(dx * dx + dy * dy)
            if (dist > 0) {
              ball.vx = (dx / dist) * 15
              ball.vy = (dy / dist) * 15
            }
          }
          shotExecuted = true
        }

        balls.forEach(ball => {
          if (ball.pocketed) return
          ball.x += ball.vx
          ball.y += ball.vy
          ball.vx *= FRICTION
          ball.vy *= FRICTION
          if (getSpeed(ball) < SPEED_THRESHOLD) {
            ball.vx = 0; ball.vy = 0
          }
        })

        handleCollisions()
        handleBoundaries()

        // 更新3D位置
        if (this.data.rendererType === 'three') {
          balls.forEach((ball, idx) => {
            const mesh = this.renderer.balls[idx]
            if (mesh) {
              mesh.position.set(
                ball.x,
                ball.pocketed ? -50 : BALL_R,
                ball.y
              )
            }
          })
        } else {
          balls.forEach((ball, idx) => {
            this.renderer.updateBallPosition(idx, ball.x, ball.y)
          })
        }

        const pocketedCount = balls.filter(b => b.pocketed).length

        uiUpdateCount++
        if (uiUpdateCount % 10 === 0) {
          this.setData({
            frameCount,
            ballCount: balls.length - pocketedCount,
            pocketedCount
          })
        }

        if (allStopped() && frameCount > 60) {
          this._stopLocalAnimation()
          wx.showToast({ title: '演示结束', icon: 'success' })
        }
      }
    }, UPDATE_INTERVAL)

    wx.showToast({ title: '开始3D演示', icon: 'success' })
    this.setData({ frameCount: 0, ballCount: 16, pocketedCount: 0 })
  },

  _stopLocalAnimation() {
    this._localAnimating = false
    if (this._animationTimerId) {
      clearTimeout(this._animationTimerId)
      this._animationTimerId = null
    }
  },

  // ==================== 连接控制 ====================
  toggleConnection() {
    if (this.data.isConnected) {
      this.disconnect()
    } else {
      this.connect()
    }
  },

  connect() {
    wx.showLoading({ title: '连接服务器...' })
    this._wsService = new (require('../../utils/websocket.js'))('ws://localhost:8081', {
      onOpen: () => {
        wx.hideLoading()
        wx.showToast({ title: '连接成功', icon: 'success' })
        this.setData({ isConnected: true })
        this._wsService.send({ type: 'start_realtime' })
      },
      onMessage: (data) => {
        try {
          const msg = typeof data === 'string' ? JSON.parse(data) : data
          if (msg.type === 'frame' && msg.data) {
            this.renderer.updateAllBalls(msg.data.balls)
          }
        } catch (e) {}
      },
      onClose: () => {
        wx.showToast({ title: '连接已断开', icon: 'none' })
        this.setData({ isConnected: false })
      },
      onError: (err) => {
        wx.hideLoading()
        console.error('[3D仿真] WebSocket错误:', err)
        this.setData({ isConnected: false })
      }
    })
    this._wsService.connect()
  },

  disconnect() {
    if (this._wsService) {
      this._wsService.close()
      this._wsService = null
    }
    this.setData({ isConnected: false })
  }
})
