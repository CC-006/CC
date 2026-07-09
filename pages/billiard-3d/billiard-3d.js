// 3D台球仿真页面 - Three.js 版本
const WsService = require('../../utils/websocket.js')
const ThreeRenderer = require('../../utils/three-renderer.js')

Page({
  data: {
    // 连接状态
    isConnected: false,
    fps: 0,
    frameCount: 0,
    currentFrame: 0,
    totalFrames: 0,
    
    // 视角
    currentView: 'angle',
    
    // 显示控制
    showBallShadow: true,
    showTrajectory: false,
    
    // 球状态
    ballCount: 16,
    pocketedCount: 0,
    
    // 演示相关
    currentDemo: null,
    isPlaying: false,
    demoList: [
      { id: 1, name: '直线击球', file: 'demo_straight.json', desc: '母球直线撞击彩球' },
      { id: 2, name: '连续击球', file: 'demo_combo.json', desc: '连续击球演示' },
      { id: 3, name: '弧线效果', file: 'demo_curve.json', desc: '左塞/右塞弧线效果' },
      { id: 4, name: '击球入袋', file: 'demo_pocketing.json', desc: '彩球进袋演示' }
    ],
    
    // 检测数据状态
    detectionMode: false,
    sourceType: 'demo', // 'demo', 'camera', 'video'
    
    // 播放速度
    playbackSpeed: 1
  },

  // 内部变量
  renderer: null,
  _wsService: null,
  _fpsCount: 0,
  _fpsTimer: null,
  _renderTimer: null,
  _pixelRatio: 2,
  _detectionWsService: null,
  
  // 演示数据
  _demoData: null,
  _playbackTimer: null,
  _playbackFrame: 0,
  _isRealtime: false,
  _shotFrames: [],
  _trajectoryHistory: [],
  
  // ==================== 生命周期 ====================
  onLoad(options) {
    console.log('[3D仿真] 页面加载')
    this.initFpsCounter()
    
    // 预加载演示数据（等renderer初始化后再应用）
    this._pendingDemoData = null
    this._pendingStartFrame = 0
    this._checkSharedData()
    
    // 只有在没有共享数据时才初始化本地演示
    // initDemoData 会在 _checkSharedData 中如果没有数据时被调用
  },

  // 检查是否有共享数据
  _checkSharedData() {
    try {
      // 从全局存储读取演示数据（来自2D页面）
      const sharedData = wx.getStorageSync('shared_demo_data')
      
      if (!sharedData) {
        console.log('[3D仿真] 无共享数据，初始化本地演示')
        this.initDemoData()
        return
      }
      
      // 调试日志
      console.log('[3D仿真] 读取到共享数据, keys:', Object.keys(sharedData))
      console.log('[3D仿真] sharedData.demoData exists:', !!sharedData.demoData)
      console.log('[3D仿真] sharedData.frames exists:', !!sharedData.frames)
      
      if (sharedData && sharedData.demoData) {
        // 新格式：包含demoData和currentFrame
        console.log('[3D仿真] 从全局存储读取演示数据:', sharedData.demoData.name, '当前帧:', sharedData.currentFrame)
        this._pendingDemoData = sharedData.demoData
        this._pendingStartFrame = sharedData.currentFrame || 0
        
        // 清除已使用的数据
        wx.removeStorageSync('shared_demo_data')
        return
      }
      
      if (sharedData && sharedData.frames && sharedData.frames.length > 0) {
        // 旧格式：直接是demoData
        console.log('[3D仿真] 从全局存储读取演示数据:', sharedData.name)
        this._pendingDemoData = sharedData
        this._pendingStartFrame = 0
        
        // 清除已使用的数据
        wx.removeStorageSync('shared_demo_data')
        return
      }

      // 如果都没有，初始化本地演示数据
      console.log('[3D仿真] 无共享数据，初始化本地演示')
      this.initDemoData()
    } catch (e) {
      console.error('[3D仿真] 读取共享数据失败:', e)
      this.initDemoData()
    }
  },

  // 加载回放数据
  _loadReplayData(demoData, startFrame = 0) {
    console.log('[3D仿真] 加载回放数据:', demoData.name, '起始帧:', startFrame)

    this._demoData = demoData
    this._playbackFrame = Math.max(0, Math.min(startFrame, demoData.totalFrames - 1))
    this._isRealtime = false

    // 计算起始帧的球位置
    const frameIndex = this._playbackFrame
    const frameData = demoData.frames && demoData.frames[frameIndex]
    
    // 更新初始球位置
    if (frameData && frameData.balls) {
      this.renderer.updateAllBalls(frameData.balls)
    } else if (demoData.frames && demoData.frames[0] && demoData.frames[0].balls) {
      this.renderer.updateAllBalls(demoData.frames[0].balls)
    }

    const currentFrameData = frameData || (demoData.frames ? demoData.frames[0] : null)
    const pocketedCount = currentFrameData ? currentFrameData.balls.filter(b => b.pocketed).length : 0
    const ballCount = currentFrameData ? currentFrameData.balls.length - pocketedCount : 16

    this.setData({
      currentDemo: demoData.name + ' (3D回放)',
      totalFrames: demoData.totalFrames || (demoData.frames ? demoData.frames.length : 0),
      currentFrame: this._playbackFrame,
      ballCount: ballCount,
      pocketedCount: pocketedCount
    })

    wx.showToast({ title: '已加载3D回放数据', icon: 'success', duration: 1500 })

    // 自动开始播放（从当前帧继续）
    setTimeout(() => {
      this.startPlayback()
    }, 500)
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
    console.log('[3D仿真] 开始初始化Canvas...')
    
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
            this.renderer = new ThreeRenderer(canvas)
            this.renderer.setView('angle')
            this.startRender()
            
            wx.hideLoading()
            console.log('[3D仿真] 3D场景初始化成功')
            wx.showToast({ title: '3D场景初始化成功', icon: 'success' })
            
            // Renderer初始化完成后，应用预加载的演示数据
            this._applyPendingDemoData()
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
  
  // 应用预加载的演示数据
  _applyPendingDemoData() {
    console.log('[3D仿真] _applyPendingDemoData called, pending:', !!this._pendingDemoData)
    if (this._pendingDemoData) {
      console.log('[3D仿真] 应用预加载演示数据:', this._pendingDemoData.name, '起始帧:', this._pendingStartFrame)
      this._loadReplayData(this._pendingDemoData, this._pendingStartFrame)
      this._pendingDemoData = null
    } else {
      console.log('[3D仿真] 没有预加载数据，跳过')
    }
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
    
    // 渲染循环：只在必要时渲染（当播放更新时）
    this._needsRender = true
    
    this._renderTimer = setInterval(() => {
      if (this._needsRender && this.renderer) {
        this.renderer.render()
        this._fpsCount++
        this._needsRender = false
      }
    }, 16)  // ~60fps，但只在需要时渲染
  },

  // 标记需要渲染（由播放循环调用）
  markRender() {
    this._needsRender = true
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

  // ==================== 显示控制 ====================
  toggleShadow(e) {
    this.setData({ showBallShadow: e.detail.value })
  },

  toggleTrajectory(e) {
    this.setData({ showTrajectory: e.detail.value })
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
    if (this._wsService && this._wsService.isConnected()) {
      wx.showToast({ title: '已在连接中', icon: 'none' })
      return
    }

    wx.showLoading({ title: '连接服务器...' })

    this._wsService = new WsService('ws://localhost:8081', {
      onOpen: this.onOpen.bind(this),
      onMessage: this.onMessage.bind(this),
      onClose: this.onClose.bind(this),
      onError: this.onError.bind(this)
    })

    this._wsService.connect()
  },

  disconnect() {
    this._isRealtime = false
    if (this._wsService) {
      this._wsService.send({ type: 'stop_realtime' })
      this._wsService.close()
      this._wsService = null
    }
    this.setData({ isConnected: false, currentDemo: null })
  },

  // ==================== WebSocket事件 ====================
  onOpen() {
    console.log('[3D仿真] WebSocket连接已打开')
    wx.hideLoading()
    wx.showToast({ title: '连接成功', icon: 'success' })
    this.setData({ isConnected: true })
    
    // 发送实时模式请求
    this._isRealtime = true
    this._wsService.send({ type: 'start_realtime' })
  },

  onMessage(data) {
    try {
      const msg = typeof data === 'string' ? JSON.parse(data) : data
      
      // 处理检测数据
      if (msg.type === 'detection' && msg.balls) {
        this.handleDetectionData(msg)
        return
      }
      
      // 处理帧数据
      if (msg.type === 'frame' && msg.data && msg.data.balls) {
        this.handleFrameData(msg.data)
      }
    } catch (e) {
      console.error('[3D仿真] 消息解析错误:', e)
    }
  },

  onClose() {
    console.log('[3D仿真] WebSocket连接已关闭')
    this._isRealtime = false
    wx.showToast({ title: '连接已断开', icon: 'none' })
    this.setData({ isConnected: false })
  },

  onError(err) {
    console.error('[3D仿真] WebSocket错误:', err)
    wx.hideLoading()
    wx.showToast({ title: '连接错误', icon: 'none' })
    this.setData({ isConnected: false })
  },

  // ==================== 检测数据处理 ====================
  handleDetectionData(data) {
    if (!this.renderer || !data.balls) return
    
    // 检测数据格式与服务器帧格式类似
    this.renderer.updateAllBalls(data.balls)
    
    // 统计球数量
    const pocketedCount = data.balls.filter(b => b.pocketed).length
    const ballCount = data.balls.length - pocketedCount
    
    this.setData({
      frameCount: data.frame || 0,
      ballCount,
      pocketedCount,
      currentDemo: '实时检测'
    })
  },

  // ==================== 检测模式切换 ====================
  toggleDetectionMode() {
    if (this.data.detectionMode) {
      this.stopDetectionMode()
    } else {
      this.startDetectionMode()
    }
  },

  startDetectionMode() {
    // 停止其他播放
    this.stopPlayback()
    this.disconnect()
    
    wx.showLoading({ title: '连接检测服务器...' })
    
    // 连接检测数据服务器
    this._detectionWsService = new WsService('ws://localhost:8082', {
      onOpen: () => {
        console.log('[检测] 连接成功')
        wx.hideLoading()
        wx.showToast({ title: '检测模式已开启', icon: 'success' })
        this.setData({ detectionMode: true, currentDemo: '实时检测' })
      },
      onMessage: (data) => {
        this.onMessage(data)
      },
      onClose: () => {
        console.log('[检测] 连接关闭')
        this.setData({ detectionMode: false })
      },
      onError: (err) => {
        console.error('[检测] 错误:', err)
        wx.hideLoading()
        wx.showToast({ title: '检测服务器连接失败', icon: 'none' })
      }
    })
    
    this._detectionWsService.connect()
  },

  stopDetectionMode() {
    if (this._detectionWsService) {
      this._detectionWsService.close()
      this._detectionWsService = null
    }
    this.setData({ detectionMode: false })
    wx.showToast({ title: '检测模式已关闭', icon: 'none' })
  },

  // ==================== 数据处理 ====================
  handleFrameData(data) {
    if (!this.renderer || !data.balls) return
    
    // 更新3D球位置
    this.renderer.updateAllBalls(data.balls)
    
    // 统计球数量
    const pocketedCount = data.balls.filter(b => b.pocketed).length
    const ballCount = data.balls.length - pocketedCount
    
    this.setData({
      frameCount: this.data.frameCount + 1,
      ballCount,
      pocketedCount
    })
  },

  // ==================== 本地演示数据 ====================
  _getLocalDemoData(demoId) {
    const BALL_R = 5
    const TABLE_HW = 200
    const TABLE_HH = 100
    const FRICTION = 0.985
    const RESTITUTION = 0.9
    const POCKET_R = 18

    // 袋口位置
    const pockets = [
      { x: -TABLE_HW + 5, y: -TABLE_HH + 5 },
      { x: 0, y: -TABLE_HH - 2 },
      { x: TABLE_HW - 5, y: -TABLE_HH + 5 },
      { x: -TABLE_HW + 5, y: TABLE_HH - 5 },
      { x: 0, y: TABLE_HH + 2 },
      { x: TABLE_HW - 5, y: TABLE_HH - 5 }
    ]

    // 初始球位置（三角形排列）
    const getInitialBalls = () => [
      { id: 0, x: -80, y: 0, vx: 0, vy: 0, color: '#ffffff', number: 0, pocketed: false },
      { id: 1, x: 60, y: -20, vx: 0, vy: 0, color: '#f1c40f', number: 1, pocketed: false },
      { id: 2, x: 60, y: 20, vx: 0, vy: 0, color: '#3498db', number: 2, pocketed: false },
      { id: 3, x: 100, y: -40, vx: 0, vy: 0, color: '#e74c3c', number: 3, pocketed: false },
      { id: 4, x: 100, y: 0, vx: 0, vy: 0, color: '#9b59b6', number: 4, pocketed: false },
      { id: 5, x: 100, y: 40, vx: 0, vy: 0, color: '#e67e22', number: 5, pocketed: false },
      { id: 6, x: 140, y: -60, vx: 0, vy: 0, color: '#27ae60', number: 6, pocketed: false },
      { id: 7, x: 140, y: -20, vx: 0, vy: 0, color: '#6b2c1a', number: 7, pocketed: false },
      { id: 8, x: 140, y: 20, vx: 0, vy: 0, color: '#1a1a1a', number: 8, pocketed: false },
      { id: 9, x: 140, y: 60, vx: 0, vy: 0, color: '#f1c40f', number: 11, pocketed: false },
      { id: 10, x: 180, y: -80, vx: 0, vy: 0, color: '#3498db', number: 12, pocketed: false },
      { id: 11, x: 180, y: -40, vx: 0, vy: 0, color: '#e74c3c', number: 13, pocketed: false },
      { id: 12, x: 180, y: 0, vx: 0, vy: 0, color: '#9b59b6', number: 14, pocketed: false },
      { id: 13, x: 180, y: 40, vx: 0, vy: 0, color: '#e67e22', number: 15, pocketed: false },
      { id: 14, x: 180, y: 80, vx: 0, vy: 0, color: '#27ae60', number: 16, pocketed: false },
      { id: 15, x: 220, y: -60, vx: 0, vy: 0, color: '#6b2c1a', number: 17, pocketed: false }
    ]

    const getSpeed = (ball) => Math.sqrt(ball.vx * ball.vx + ball.vy * ball.vy)

    // 物理模拟
    const simulate = (balls, shotFn, frameCount) => {
      const simBalls = balls.map(b => ({ ...b }))
      let shotExecuted = false
      let frame = 0
      const frames = []

      while (frame < frameCount) {
        if (!shotExecuted && frame > 10) {
          shotFn(simBalls)
          shotExecuted = true
        }

        // 物理更新
        simBalls.forEach(ball => {
          if (ball.pocketed) return
          ball.x += ball.vx
          ball.y += ball.vy
          ball.vx *= FRICTION
          ball.vy *= FRICTION
          if (getSpeed(ball) < 0.2) { ball.vx = 0; ball.vy = 0 }
        })

        // 球-球碰撞
        for (let i = 0; i < simBalls.length; i++) {
          for (let j = i + 1; j < simBalls.length; j++) {
            const b1 = simBalls[i], b2 = simBalls[j]
            if (b1.pocketed || b2.pocketed) continue
            const dx = b2.x - b1.x, dy = b2.y - b1.y
            const dist = Math.sqrt(dx * dx + dy * dy)
            if (dist < BALL_R * 2 && dist > 0.001) {
              const nx = dx / dist, ny = dy / dist
              const dvx = b1.vx - b2.vx, dvy = b1.vy - b2.vy
              const dvn = dvx * nx + dvy * ny
              if (dvn > 0) {
                b1.vx -= dvn * nx * RESTITUTION
                b1.vy -= dvn * ny * RESTITUTION
                b2.vx += dvn * nx * RESTITUTION
                b2.vy += dvn * ny * RESTITUTION
              }
              const overlap = (BALL_R * 2 - dist) / 2
              b1.x -= nx * overlap; b1.y -= ny * overlap
              b2.x += nx * overlap; b2.y += ny * overlap
            }
          }
        }

        // 边界和袋口
        simBalls.forEach(ball => {
          if (ball.pocketed) return
          const wallGap = BALL_R + 8
          if (ball.x < -TABLE_HW + wallGap) { ball.x = -TABLE_HW + wallGap; ball.vx = -ball.vx * RESTITUTION }
          if (ball.x > TABLE_HW - wallGap) { ball.x = TABLE_HW - wallGap; ball.vx = -ball.vx * RESTITUTION }
          if (ball.y < -TABLE_HH + wallGap) { ball.y = -TABLE_HH + wallGap; ball.vy = -ball.vy * RESTITUTION }
          if (ball.y > TABLE_HH - wallGap) { ball.y = TABLE_HH - wallGap; ball.vy = -ball.vy * RESTITUTION }
          pockets.forEach(pocket => {
            const dx = ball.x - pocket.x, dy = ball.y - pocket.y
            if (Math.sqrt(dx * dx + dy * dy) < POCKET_R) { ball.pocketed = true; ball.vx = 0; ball.vy = 0 }
          })
        })

        frames.push({ balls: simBalls.map(b => ({ ...b })) })
        frame++
      }
      return frames
    }

    // 根据演示ID生成数据
    const balls = getInitialBalls()
    let shotFn, totalFrames

    switch (demoId) {
      case 1: // 直线击球
        shotFn = (b) => { b[0].vx = 12; b[0].vy = 0 }
        totalFrames = 200
        break
      case 2: // 连续击球
        shotFn = (b) => { b[0].vx = 10; b[0].vy = 3 }
        totalFrames = 300
        break
      case 3: // 弧线效果
        shotFn = (b) => { b[0].vx = 10; b[0].vy = 2; b[0].spinX = 0.5 }
        totalFrames = 250
        break
      case 4: // 击球入袋
        shotFn = (b) => {
          b[0].vx = 8
          b[0].vy = -4
        }
        totalFrames = 200
        break
      default:
        return null
    }

    const frames = simulate(balls, shotFn, totalFrames)
    return { totalFrames, frames, fps: 20 }
  },

  // ==================== HTTP加载演示 ====================
  loadDemo(e) {
    const demo = e.currentTarget.dataset.demo
    console.log('[3D仿真] 加载演示:', demo.name)
    
    // 如果正在播放，先停止
    this.stopPlayback()
    
    wx.showLoading({ title: '加载演示数据...' })
    
    // 从服务器加载JSON文件
    const serverUrl = `http://localhost:8081/demos/${demo.file}`
    
    wx.request({
      url: serverUrl,
      success: (res) => {
        wx.hideLoading()
        if (res.data && res.data.frames) {
          this._demoData = res.data
          this._playbackFrame = 0
          
          // 更新初始球位置
          if (res.data.frames[0] && res.data.frames[0].balls) {
            this.renderer.updateAllBalls(res.data.frames[0].balls)
          }
          
          this.setData({
            currentDemo: demo.name,
            totalFrames: res.data.totalFrames,
            currentFrame: 0,
            ballCount: res.data.frames[0] ? res.data.frames[0].balls.length : 16,
            pocketedCount: 0
          })
          
          wx.showToast({ title: `加载成功: ${res.data.totalFrames}帧`, icon: 'success' })
          this.startPlayback()
        } else {
          wx.showToast({ title: '数据格式错误', icon: 'none' })
        }
      },
      fail: (err) => {
        wx.hideLoading()
        console.log('[3D仿真] 服务器不可用，使用本地演示数据')
        
        // 服务器不可用，使用本地演示数据
        const localData = this._getLocalDemoData(demo.id)
        if (localData) {
          this._demoData = localData
          this._playbackFrame = 0
          
          if (localData.frames[0] && localData.frames[0].balls) {
            this.renderer.updateAllBalls(localData.frames[0].balls)
          }
          
          this.setData({
            currentDemo: demo.name + ' (本地)',
            totalFrames: localData.totalFrames,
            currentFrame: 0,
            ballCount: localData.frames[0] ? localData.frames[0].balls.length : 16,
            pocketedCount: 0
          })
          
          wx.showToast({ title: `本地演示: ${localData.totalFrames}帧`, icon: 'success' })
          this.startPlayback()
        } else {
          wx.showToast({ title: '加载失败，请检查服务器', icon: 'none' })
        }
      }
    })
  },

  // ==================== 播放控制 ====================
  startPlayback() {
    if (this._playbackTimer || !this._demoData) return
    
    this._isRealtime = false
    this.setData({ isPlaying: true })
    
    const fps = this._demoData.fps || 20
    const speed = this.data.playbackSpeed || 1
    const interval = 1000 / (fps * speed)
    
    this._playbackTimer = setInterval(() => {
      if (!this._demoData || !this.renderer) {
        this.stopPlayback()
        return
      }
      
      // 获取当前帧数据
      const frameData = this._demoData.frames[this._playbackFrame]
      if (frameData && frameData.balls) {
        this.renderer.updateAllBalls(frameData.balls)
        // 标记需要渲染
        this.markRender()
        
        // 统计袋口球（降低更新频率，每10帧更新一次UI）
        if (this._playbackFrame % 10 === 0) {
          const pocketedCount = frameData.balls.filter(b => b.pocketed).length
          this.setData({
            currentFrame: this._playbackFrame + 1,
            ballCount: frameData.balls.length - pocketedCount,
            pocketedCount
          })
        }
      }
      
      this._playbackFrame++
      
      // 播放结束
      if (this._playbackFrame >= this._demoData.totalFrames) {
        this.stopPlayback()
        wx.showToast({ title: '演示播放完成', icon: 'success' })
      }
    }, interval)
    
    console.log('[3D仿真] 开始播放演示 (速度:' + speed + 'x, 起始帧:' + this._playbackFrame + ')')
  },

  stopPlayback() {
    if (this._playbackTimer) {
      clearInterval(this._playbackTimer)
      this._playbackTimer = null
    }
    this.setData({ isPlaying: false })
    console.log('[3D仿真] 停止播放')
  },

  // ==================== 本地演示 ====================

  // ==================== 本地演示 ====================
  loadLocalDemo() {
    console.log('[演示] 开始加载本地演示')
    
    this._stopLocalAnimation()
    this.stopPlayback()
    
    if (!this.renderer) {
      wx.showToast({ title: '渲染器未初始化', icon: 'none' })
      return
    }

    this.renderer.resetBalls()
    
    // 物理参数 - 球桌尺寸 400x200
    const BALL_R = this.renderer.ballRadius || 5
    const TABLE_HW = 200   // 半宽
    const TABLE_HH = 100   // 半高
    const FRICTION = 0.985
    const RESTITUTION = 0.9
    const SPEED_THRESHOLD = 0.2
    const UPDATE_INTERVAL = 50
    const MAX_DURATION = 60000
    
    // 球状态
    const balls = this.renderer.balls.map((ball) => ({
      x: ball.position.x,
      y: ball.position.z,
      vx: 0,
      vy: 0,
      pocketed: false
    }))
    
    // 袋口位置 (与渲染器同步)
    const pockets = [
      { x: -TABLE_HW + 5, y: -TABLE_HH + 5 },
      { x: 0, y: -TABLE_HH - 2 },
      { x: TABLE_HW - 5, y: -TABLE_HH + 5 },
      { x: -TABLE_HW + 5, y: TABLE_HH - 5 },
      { x: 0, y: TABLE_HH + 2 },
      { x: TABLE_HW - 5, y: TABLE_HH - 5 }
    ]
    
    // 击球 - 母球击向三角形
    const shots = [{ ballIdx: 0, targetX: 100, targetY: 0, power: 15 }]
    
    let shotExecuted = false
    let frameCount = 0
    let startTime = Date.now()
    let lastUpdateTime = 0
    let pocketedCount = 0
    let uiUpdateCount = 0
    
    const getSpeed = (ball) => Math.sqrt(ball.vx * ball.vx + ball.vy * ball.vy)
    const allStopped = () => balls.every(b => b.pocketed || getSpeed(b) < SPEED_THRESHOLD)
    
    // 球-球碰撞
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
            
            // 相对速度
            const dvx = b1.vx - b2.vx, dvy = b1.vy - b2.vy
            const dvn = dvx * nx + dvy * ny
            
            // 只处理靠近的碰撞
            if (dvn > 0) {
              b1.vx -= dvn * nx * RESTITUTION
              b1.vy -= dvn * ny * RESTITUTION
              b2.vx += dvn * nx * RESTITUTION
              b2.vy += dvn * ny * RESTITUTION
            }
            
            // 分离重叠
            const overlap = (minDist - dist) / 2
            b1.x -= nx * overlap
            b1.y -= ny * overlap
            b2.x += nx * overlap
            b2.y += ny * overlap
          }
        }
      }
    }
    
    // 边界和袋口检测
    const handleBoundaries = () => {
      balls.forEach(ball => {
        if (ball.pocketed) return
        
        // 边界反弹 (留出边框空间)
        const wallGap = BALL_R + 8
        
        if (ball.x < -TABLE_HW + wallGap) {
          ball.x = -TABLE_HW + wallGap
          ball.vx = -ball.vx * RESTITUTION
        }
        if (ball.x > TABLE_HW - wallGap) {
          ball.x = TABLE_HW - wallGap
          ball.vx = -ball.vx * RESTITUTION
        }
        if (ball.y < -TABLE_HH + wallGap) {
          ball.y = -TABLE_HH + wallGap
          ball.vy = -ball.vy * RESTITUTION
        }
        if (ball.y > TABLE_HH - wallGap) {
          ball.y = TABLE_HH - wallGap
          ball.vy = -ball.vy * RESTITUTION
        }
        
        // 袋口检测
        pockets.forEach(pocket => {
          const dx = ball.x - pocket.x, dy = ball.y - pocket.y
          const dist = Math.sqrt(dx * dx + dy * dy)
          if (dist < 18) {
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
      if (now - startTime > MAX_DURATION) {
        this._stopLocalAnimation()
        wx.showToast({ title: '演示结束', icon: 'success' })
        return
      }
      
      if (now - lastUpdateTime >= UPDATE_INTERVAL) {
        lastUpdateTime = now
        frameCount++
        
        // 执行击球
        if (!shotExecuted && frameCount > 15) {
          const ball = balls[0]
          const shot = shots[0]
          if (ball && !ball.pocketed) {
            const dx = shot.targetX - ball.x, dy = shot.targetY - ball.y
            const dist = Math.sqrt(dx * dx + dy * dy)
            if (dist > 0) {
              ball.vx = (dx / dist) * shot.power
              ball.vy = (dy / dist) * shot.power
            }
          }
          shotExecuted = true
        }
        
        // 物理更新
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
        balls.forEach((ball, idx) => {
          const mesh = this.renderer.balls[idx]
          if (!mesh) return
          
          if (ball.pocketed) {
            mesh.position.set(-300 - idx * 10, -50, 0)
          } else {
            mesh.position.set(ball.x, BALL_R, ball.y)
          }
        })
        
        pocketedCount = balls.filter(b => b.pocketed).length
        
        // UI更新
        uiUpdateCount++
        if (uiUpdateCount % 10 === 0) {
          this.setData({
            frameCount: frameCount,
            ballCount: balls.length - pocketedCount,
            pocketedCount: pocketedCount
          })
        }
        
        // 结束条件
        if (allStopped() && frameCount > 60) {
          this._stopLocalAnimation()
          wx.showToast({ title: '演示结束', icon: 'success' })
        }
      }
    }, UPDATE_INTERVAL)
    
    wx.showToast({ title: '开始3D演示', icon: 'success' })
    this.setData({ frameCount: 0, ballCount: 16, pocketedCount: 0 })
  },
  
  // 停止本地动画
  _stopLocalAnimation() {
    this._localAnimating = false
    if (this._animationTimerId) {
      clearTimeout(this._animationTimerId)
      this._animationTimerId = null
    }
  },

  // 返回2D视图页面
  goBackTo2D() {
    // 停止播放
    this.stopPlayback()
    this._stopLocalAnimation()

    // 存储当前帧数据以便2D页面恢复
    const returnData = {
      currentFrame: this._playbackFrame > 0 ? this._playbackFrame - 1 : this.data.currentFrame,
      demoName: this.data.currentDemo
    }

    try {
      wx.setStorageSync('billiard3d_return_data', JSON.stringify(returnData))
    } catch (e) {
      console.error('存储返回数据失败:', e)
    }

    // 返回上一页
    wx.navigateBack({
      delta: 1,
      fail: () => {
        // 如果没有上一页，尝试跳转到2D页面
        wx.switchTab({
          url: '/pages/billiard-sim/billiard-sim'
        })
      }
    })
  },

  // 设置播放速度
  setPlaybackSpeed(e) {
    const speed = parseFloat(e.currentTarget.dataset.speed)
    this.setData({ playbackSpeed: speed })
    
    // 如果正在播放，重启播放以应用新速度
    if (this.data.isPlaying) {
      this.stopPlayback()
      this.startPlayback()
    }
    
    wx.showToast({ title: `播放速度: ${speed}x`, icon: 'none', duration: 1000 })
  },

  // 重置播放
  resetPlayback() {
    this.stopPlayback()
    this._playbackFrame = 0
    
    if (this._demoData && this._demoData.frames && this._demoData.frames[0]) {
      this.renderer.updateAllBalls(this._demoData.frames[0].balls)
    }
    
    this.setData({ currentFrame: 0 })
    wx.showToast({ title: '已重置', icon: 'none', duration: 1000 })
  },

  // ==================== 本地演示数据初始化 ====================
  initDemoData() {
    // 预设演示数据，包含击球信息
    const demoData = {
      name: '完整比赛模拟',
      totalFrames: 800,
      fps: 20,
      balls: [
        { id: 0, color: '#ffffff', number: 0 },
        { id: 1, color: '#f1c40f', number: 1 },
        { id: 2, color: '#3498db', number: 2 },
        { id: 3, color: '#e74c3c', number: 3 },
        { id: 4, color: '#9b59b6', number: 4 },
        { id: 5, color: '#e67e22', number: 5 },
        { id: 6, color: '#27ae60', number: 6 },
        { id: 7, color: '#6b2c1a', number: 7 },
        { id: 8, color: '#1a1a1a', number: 8 },
        { id: 9, color: '#f1c40f', number: 11 },
        { id: 10, color: '#3498db', number: 12 },
        { id: 11, color: '#e74c3c', number: 13 },
        { id: 12, color: '#9b59b6', number: 14 },
        { id: 13, color: '#e67e22', number: 15 },
        { id: 14, color: '#27ae60', number: 16 },
        { id: 15, color: '#6b2c1a', number: 17 }
      ],
      frames: [],
      shots: []
    }

    // 物理常量
    const TABLE_W = 800, TABLE_H = 400
    const BALL_R = 14
    const FRICTION = 0.984
    const SPIN_DECAY = 0.96
    const CURVE_FACTOR = 0.06
    const RESTITUTION = 0.85
    const SPEED_THRESHOLD = 0.3

    // 球状态
    const balls = [
      { id: 0, x: 150, y: 200, vx: 0, vy: 0, spinX: 0, spinY: 0, pocketed: false },
      { id: 1, x: 500, y: 80, vx: 0, vy: 0, spinX: 0, spinY: 0, pocketed: false },
      { id: 2, x: 600, y: 120, vx: 0, vy: 0, spinX: 0, spinY: 0, pocketed: false },
      { id: 3, x: 680, y: 180, vx: 0, vy: 0, spinX: 0, spinY: 0, pocketed: false },
      { id: 4, x: 680, y: 260, vx: 0, vy: 0, spinX: 0, spinY: 0, pocketed: false },
      { id: 5, x: 600, y: 320, vx: 0, vy: 0, spinX: 0, spinY: 0, pocketed: false },
      { id: 6, x: 500, y: 350, vx: 0, vy: 0, spinX: 0, spinY: 0, pocketed: false },
      { id: 7, x: 400, y: 320, vx: 0, vy: 0, spinX: 0, spinY: 0, pocketed: false },
      { id: 8, x: 400, y: 200, vx: 0, vy: 0, spinX: 0, spinY: 0, pocketed: false },
      { id: 9, x: 300, y: 80, vx: 0, vy: 0, spinX: 0, spinY: 0, pocketed: false },
      { id: 10, x: 220, y: 120, vx: 0, vy: 0, spinX: 0, spinY: 0, pocketed: false },
      { id: 11, x: 150, y: 180, vx: 0, vy: 0, spinX: 0, spinY: 0, pocketed: false },
      { id: 12, x: 150, y: 280, vx: 0, vy: 0, spinX: 0, spinY: 0, pocketed: false },
      { id: 13, x: 220, y: 340, vx: 0, vy: 0, spinX: 0, spinY: 0, pocketed: false },
      { id: 14, x: 300, y: 360, vx: 0, vy: 0, spinX: 0, spinY: 0, pocketed: false },
      { id: 15, x: 380, y: 320, vx: 0, vy: 0, spinX: 0, spinY: 0, pocketed: false }
    ]

    // 袋口位置
    const pockets = [
      { x: 25, y: 25 },
      { x: 400, y: 10 },
      { x: 775, y: 25 },
      { x: 25, y: 375 },
      { x: 400, y: 390 },
      { x: 775, y: 375 }
    ]

    // 击球计划
    const shotPlans = [
      { targetId: 1, power: 10, spinX: 0, desc: '第1杆: 击打1号球' },
      { targetId: 3, power: 9, spinX: 0.3, desc: '第2杆: 右塞击打3号' },
      { targetId: 8, power: 8, spinX: -0.4, desc: '第3杆: 左塞击打8号' },
      { targetId: 5, power: 7, spinX: 0, desc: '第4杆: 击打5号' }
    ]

    const getSpeed = (ball) => Math.sqrt(ball.vx * ball.vx + ball.vy * ball.vy)
    const allStopped = () => balls.every(b => getSpeed(b) < SPEED_THRESHOLD)

    const updatePhysics = () => {
      balls.forEach(ball => {
        if (ball.pocketed) return
        const spd = getSpeed(ball)

        if (spd > 0.5 && Math.abs(ball.spinX) > 0.01) {
          const angle = Math.atan2(ball.vy, ball.vx)
          const newAngle = angle + ball.spinX * CURVE_FACTOR * Math.min(1, spd / 5)
          ball.vx = spd * Math.cos(newAngle)
          ball.vy = spd * Math.sin(newAngle)
        }

        ball.x += ball.vx
        ball.y += ball.vy
        ball.spinX *= SPIN_DECAY
        ball.spinY *= SPIN_DECAY
        ball.vx *= FRICTION
        ball.vy *= FRICTION

        // 边界反弹
        if (ball.x < BALL_R) { ball.x = BALL_R; ball.vx = -ball.vx * RESTITUTION }
        if (ball.x > TABLE_W - BALL_R) { ball.x = TABLE_W - BALL_R; ball.vx = -ball.vx * RESTITUTION }
        if (ball.y < BALL_R) { ball.y = BALL_R; ball.vy = -ball.vy * RESTITUTION }
        if (ball.y > TABLE_H - BALL_R) { ball.y = TABLE_H - BALL_R; ball.vy = -ball.vy * RESTITUTION }
      })

      // 球与球碰撞
      for (let i = 0; i < balls.length; i++) {
        for (let j = i + 1; j < balls.length; j++) {
          const b1 = balls[i], b2 = balls[j]
          if (b1.pocketed || b2.pocketed) continue
          const dx = b2.x - b1.x
          const dy = b2.y - b1.y
          const dist = Math.sqrt(dx * dx + dy * dy)

          if (dist < BALL_R * 2 && dist > 0) {
            const nx = dx / dist
            const ny = dy / dist
            const dvx = b1.vx - b2.vx
            const dvy = b1.vy - b2.vy
            const dvn = dvx * nx + dvy * ny

            if (dvn > 0) {
              b1.vx -= dvn * nx
              b1.vy -= dvn * ny
              b2.vx += dvn * nx
              b2.vy += dvn * ny
              b2.spinX += b1.spinX * 0.3
              b2.spinY += b1.spinY * 0.3
              b1.spinX *= 0.7
              b1.spinY *= 0.7
            }

            const overlap = BALL_R * 2 - dist
            b1.x -= nx * overlap / 2
            b1.y -= ny * overlap / 2
            b2.x += nx * overlap / 2
            b2.y += ny * overlap / 2
          }
        }
      }

      // 袋口检测
      balls.forEach(ball => {
        if (ball.pocketed) return
        pockets.forEach(pocket => {
          const dx = ball.x - pocket.x
          const dy = ball.y - pocket.y
          const dist = Math.sqrt(dx * dx + dy * dy)
          if (dist < 18) {
            ball.pocketed = true
            ball.vx = 0
            ball.vy = 0
          }
        })
      })
    }

    const executeShot = (plan, frameIndex) => {
      const cueBall = balls[0]
      const targetBall = balls[plan.targetId]
      const dx = targetBall.x - cueBall.x
      const dy = targetBall.y - cueBall.y
      const dist = Math.sqrt(dx * dx + dy * dy)

      if (dist > 0) {
        const nx = dx / dist
        const ny = dy / dist
        cueBall.vx = plan.power * nx
        cueBall.vy = plan.power * ny
        cueBall.spinX = plan.spinX
        cueBall.spinY = 0
      }

      this._shotFrames.push(frameIndex)
      demoData.shots.push({
        ...plan,
        shotFrame: frameIndex,
        shotTime: frameIndex / demoData.fps,
        cueBallPos: { x: cueBall.x, y: cueBall.y }
      })
    }

    let currentShot = 0
    let waitFrames = 0
    const WAIT_TIME = 40

    for (let i = 0; i < 800; i++) {
      if (currentShot < shotPlans.length && allStopped()) {
        if (waitFrames > WAIT_TIME) {
          executeShot(shotPlans[currentShot], i)
          currentShot++
          waitFrames = 0
        } else {
          waitFrames++
        }
      }

      updatePhysics()

      // 记录轨迹
      const cueBall = balls[0]
      if (!cueBall.pocketed && getSpeed(cueBall) > 0.5) {
        this._trajectoryHistory.push({ frame: i, x: cueBall.x, y: cueBall.y })
      }

      demoData.frames.push({
        frame: i,
        time: i / demoData.fps,
        balls: balls.map(b => ({
          id: b.id,
          x: b.x,
          y: b.y,
          vx: b.vx,
          vy: b.vy,
          spin: Math.round((b.spinX + b.spinY) * 100) / 100,
          spinX: Math.round(b.spinX * 100) / 100,
          spinY: Math.round(b.spinY * 100) / 100,
          color: demoData.balls[b.id].color,
          number: demoData.balls[b.id].number,
          pocketed: b.pocketed
        }))
      })
    }

    this._demoData = demoData
    this._shotFrames = demoData.shots.map(s => s.shotFrame)
    
    // 计算统计数据
    const totalPocketed = balls.filter(b => b.pocketed).length
    
    this.setData({
      currentDemo: demoData.name,
      totalFrames: demoData.totalFrames,
      currentFrame: 0,
      ballCount: balls.filter(b => !b.pocketed).length,
      pocketedCount: totalPocketed
    })

    // 自动开始播放
    wx.showToast({ title: '已加载本地演示', icon: 'success', duration: 1000 })
    setTimeout(() => {
      this.startPlayback()
    }, 500)
  }
})