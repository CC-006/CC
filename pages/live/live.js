// 直播页面 - 增强版实时监控
// 支持连接BCVE引擎或本地仿真服务器

const WsService = require('../../utils/websocket.js')

// 配置
const CONFIG = {
  BCVE_SERVER: 'ws://localhost:8081/billiard-vision',
  LOCAL_SERVER: 'ws://localhost:8081',
  DEFAULT_MODE: 'bcve',
  RENDER_INTERVAL: 100,   // 渲染间隔(ms)，约10fps，避免频繁setData干扰原生video组件
  STATS_INTERVAL: 1000    // 统计数据更新间隔(ms)
}

Page({
  data: {
    // 连接模式
    connectionMode: 'bcve',
    serverUrl: CONFIG.BCVE_SERVER,
    
    // 连接状态
    isConnected: false,
    connectionStatus: 'disconnected',
    fps: 0,
    frameCount: 0,
    latency: 0,

    // 画面数据
    originalImage: '',
    processedImage: '',
    hasOriginal: false,
    hasProcessed: false,
    
    // 演示视频
    demoVideoUrl: '',
    
    // 球数据（精简版，只传渲染需要的字段）
    balls: [],
    ballCount: 0,
    
    // 球员阵营
    teams: {
      solids: [],
      stripes: []
    },
    
    // 台面信息
    tableWidth: 800,
    tableHeight: 400,

    // 球渲染尺寸 (px, 由 _calcBallSize 动态计算)
    // 默认值按屏幕430px(iPhone15ProMax)估算: 430*0.94/800*28*0.82 ≈ 12px
    ballSizePx: 12,
    largeBallSizePx: 15,
    ballNumSizePx: 8,
    stripeBorderPx: 1,
    tablePixelWidth: 0,
    tablePixelHeight: 0,
    
    // 统计数据
    stats: {
      startTime: 0,
      totalFrames: 0,
      receivedFrames: 0,
      comboCount: 0,
      maxCombo: 0,
      pocketedCount: 0,
      shotCount: 0
    },
    
    // 实时遥测
    telemetry: {
      fps: 0,
      rps: 0,
      precision: 0
    },

    // 帧数据（精简）
    lastData: null,
    
    // 轨迹追踪
    trajectory: [],
    showTrajectory: true,
    
    // 击球标记
    shotMarkers: [],
    
    // 错误信息
    errorMessage: '',
    
    // 设置显示
    showSettings: false,
    editedServerUrl: '',
    
    // 视图模式
    viewMode: 'split',
  },

  _wsService: null,
  _fpsCount: 0,
  _fpsTimer: null,
  _lastTimestamp: 0,
  _mode: 'bcve',
  _lastBallStates: {},
  _comboCount: 0,
  _trajectoryHistory: [],
  
  // 性能优化相关
  _pendingData: null,        // 待渲染的最新数据
  _renderTimer: null,        // 渲染定时器
  _lastRenderTime: 0,        // 上次渲染时间
  _lastImageData: '',        // 上次图片数据，避免重复传输
  _frameSkipCount: 0,        // 跳帧计数
  _statsUpdateTimer: null,   // 统计更新定时器
  _pendingStats: null,       // 待更新的统计数据

  onLoad(options) {
    console.log('[Live] 页面加载', options)

    // 设置演示视频地址（通过 server.js 静态文件服务）
    this.setData({
      demoVideoUrl: 'http://localhost:8081/billiard.mp4'
    })

    if (options.mode === 'local') {
      this.setData({
        connectionMode: 'local',
        serverUrl: CONFIG.LOCAL_SERVER,
        editedServerUrl: CONFIG.LOCAL_SERVER
      })
      this._mode = 'local'
    } else {
      this.setData({
        connectionMode: 'bcve',
        serverUrl: CONFIG.BCVE_SERVER,
        editedServerUrl: CONFIG.BCVE_SERVER
      })
      this._mode = 'bcve'
    }

    this.initFpsCounter()
    this.initRpsCounter()
    this.startRenderLoop()
  },

  onReady() {
    // 计算台面实际尺寸和球大小
    this._calcBallSize()
  },

  _calcBallSize() {
    // 同步计算：基于屏幕宽度和台面容器比例
    try {
      const sysInfo = wx.getSystemInfoSync()
      const screenWidth = sysInfo.screenWidth  // 屏幕逻辑像素宽度(px)

      // .table-container width:100% ≈ screenWidth (减去页面边距)
      // .sim-table: left3% right3% → felt宽度 ≈ screenWidth * 0.94
      const feltWidth = screenWidth * 0.94

      // 物理坐标系 800x400, BALL_R=14 => 直径28
      // 缩放系数0.82：CSS纯色圆球需要比物理直径小一些，
      // 让紧密排列的球之间露出背景色间隙，避免视觉重叠
      const scale = feltWidth / 800 * 0.82
      const ballPxDiam = Math.round(28 * scale)
      const largeBallPxDiam = Math.round(ballPxDiam * 1.25)
      const numFontSize = Math.max(8, Math.round(ballPxDiam * 0.44))
      const stripeBorderW = Math.max(1, Math.round(ballPxDiam * 0.08))

      this.setData({
        ballSizePx: ballPxDiam,
        largeBallSizePx: largeBallPxDiam,
        ballNumSizePx: numFontSize,
        stripeBorderPx: stripeBorderW
      })

      console.log(`[Live] 屏幕${screenWidth}px, 台面≈${feltWidth.toFixed(0)}px, 球直径=${ballPxDiam}px`)
    } catch(e) {
      console.error('[Live] _calcBallSize 失败', e)
    }
  },

  onShow() {
    console.log('[Live] 页面显示')
    this.startRenderLoop()
    this._calcBallSize()
  },

  onHide() {
    console.log('[Live] 页面隐藏')
    this.stopRenderLoop()
  },

  onUnload() {
    this.disconnect()
    this.stopRenderLoop()
    if (this._fpsTimer) clearInterval(this._fpsTimer)
    if (this._statsUpdateTimer) clearInterval(this._statsUpdateTimer)
  },

  // 启动渲染循环
  startRenderLoop() {
    this.stopRenderLoop()
    this._renderTimer = setInterval(() => {
      this._flushPendingData()
    }, CONFIG.RENDER_INTERVAL)
  },

  // 停止渲染循环
  stopRenderLoop() {
    if (this._renderTimer) {
      clearInterval(this._renderTimer)
      this._renderTimer = null
    }
  },

  // 将待处理数据刷新到UI（合并所有setData）
  // 降低渲染频率到约10fps，避免频繁 setData 导致原生 video 组件被重置
  _flushPendingData() {
    const updates = this._pendingData
    this._pendingData = null
    
    if (!updates) return
    
    const now = Date.now()
    // 约10fps（每100ms一次），给原生 video 组件足够的稳定时间
    if (now - this._lastRenderTime < 100) return
    this._lastRenderTime = now
    
    this.setData(updates)
  },

  initFpsCounter() {
    this._fpsTimer = setInterval(() => {
      this.setData({ 
        fps: this._fpsCount,
        'telemetry.fps': this._fpsCount
      })
      this._fpsCount = 0
    }, 1000)
  },

  initRpsCounter() {
    setInterval(() => {
      // RPS: Replay events per second (击球检测)
      const rps = this._shotEvents || 0
      this.setData({ 
        'telemetry.rps': rps.toFixed(1)
      })
      this._shotEvents = 0
    }, 1000)
  },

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

    const url = this.data.serverUrl
    console.log('[Live] 开始连接:', url)

    wx.showLoading({ title: '连接中...' })
    this.setData({ connectionStatus: 'connecting' })

    this._wsService = new WsService(url, {
      onOpen: this.onOpen.bind(this),
      onMessage: this.onMessage.bind(this),
      onClose: this.onClose.bind(this),
      onError: this.onError.bind(this)
    })

    this._wsService.connect()
  },

  disconnect() {
    if (this._wsService) {
      this._wsService.close()
      this._wsService = null
    }
    // 重置所有图片/视频相关状态，确保视频能正常显示
    this._pendingData = null
    this._lastImageData = ''
    this.setData({
      isConnected: false,
      connectionStatus: 'disconnected',
      originalImage: '',
      processedImage: '',
      hasOriginal: false,
      hasProcessed: false
    })
  },

  onOpen() {
    console.log('[Live] WebSocket连接已打开')
    wx.hideLoading()
    
    const startTime = Date.now()
    this.setData({
      isConnected: true,
      connectionStatus: 'connected',
      'stats.startTime': startTime,
      'stats.totalFrames': 0
    })
    
    wx.showToast({ title: '连接成功', icon: 'success' })
    
    this._wsService.send({
      type: 'subscribe',
      channel: 'detection'
    })
  },

  onMessage(data) {
    try {
      const msg = typeof data === 'string' ? JSON.parse(data) : data
      
      this._fpsCount++
      
      if (msg.type === 'frame' || msg.originalImage || msg.processedImage || msg.balls) {
        this.handleFrameData(msg)
      }
      
      if (msg.type === 'connected') {
        console.log('[Live] 服务器确认连接:', msg.message)
      }
      
      if (msg.type === 'subscribed') {
        console.log('[Live] 已订阅检测数据')
      }

      if (msg.type === 'shot_detected') {
        this._shotEvents++
        this._comboCount++
        // 统计类数据延迟合并更新
        if (!this._pendingStats) this._pendingStats = {}
        this._pendingStats['stats.comboCount'] = this._comboCount
        this._pendingStats['stats.maxCombo'] = Math.max(this.data.stats.maxCombo, this._comboCount)
        // 延迟更新统计
        if (!this._statsUpdateTimer) {
          this._statsUpdateTimer = setTimeout(() => {
            this._flushStats()
          }, CONFIG.STATS_INTERVAL)
        }
      }

    } catch (e) {
      console.error('[Live] 消息解析错误:', e)
    }
  },

  _flushStats() {
    this._statsUpdateTimer = null
    if (this._pendingStats) {
      this.setData(this._pendingStats)
      this._pendingStats = null
    }
  },

  onClose(res) {
    console.log('[Live] WebSocket连接已关闭', res)
    wx.hideLoading()
    
    // 断开时清理所有渲染缓存和图片状态，确保下次重连视频正常
    this._pendingData = null
    this._lastImageData = ''
    this._lastBallStates = {}
    this._trajectoryHistory = []
    
    this.setData({
      isConnected: false,
      connectionStatus: 'disconnected',
      errorMessage: '',
      originalImage: '',
      processedImage: '',
      hasOriginal: false,
      hasProcessed: false,
      balls: [],
      ballCount: 0,
      trajectory: []
    })
    
    wx.showToast({ title: '连接已断开', icon: 'none' })
  },

  onError(err) {
    console.error('[Live] WebSocket错误:', err)
    wx.hideLoading()
    
    this.setData({
      isConnected: false,
      connectionStatus: 'error',
      errorMessage: err.errMsg || '连接错误'
    })
    
    wx.showToast({ title: '连接错误', icon: 'none' })
  },

  handleFrameData(data) {
    // 处理图片数据（仅变化时更新，避免频繁 setData 影响视频组件）
    let originalImage = null  // null 表示不需要更新
    let hasOriginal = null
    if (data.originalImage) {
      const imgData = data.originalImage.startsWith('data:image') 
        ? data.originalImage 
        : (data.originalImage.length > 100 ? `data:image/jpeg;base64,${data.originalImage}` : data.originalImage)
      if (imgData !== this._lastImageData) {
        originalImage = imgData
        hasOriginal = true
      }
    }
    
    let processedImage = null
    let hasProcessed = null
    if (data.processedImage) {
      const imgData = data.processedImage.startsWith('data:image')
        ? data.processedImage
        : (data.processedImage.length > 100 ? `data:image/jpeg;base64,${data.processedImage}` : data.processedImage)
      if (imgData !== this._lastImageData) {
        processedImage = imgData
        hasProcessed = true
      }
    }
    
    // 处理球数据（只提取渲染必需的字段）
    let balls = this.data.balls
    let solids = this.data.teams.solids
    let stripes = this.data.teams.stripes
    let pocketedCount = this.data.stats.pocketedCount
    let trajectory = this.data.trajectory
    
    if (data.balls && Array.isArray(data.balls)) {
      pocketedCount = 0
      solids = []
      stripes = []
      
      balls = data.balls.map((ball, index) => {
        const number = ball.number || ball.id || 0
        // 中式八球: 9-15号为花色球(条纹)
        const isStripeBall = number >= 9
        const displayNum = isStripeBall ? number - 8 : number
        
        let color = ball.color || '#ffffff'
        // 中式八球标准颜色映射 (与模拟回放一致)
        if (number === 0)  color = '#ffffff'
        else if (number === 1)  color = '#f1c40f'
        else if (number === 2)  color = '#3498db'
        else if (number === 3)  color = '#e74c3c'
        else if (number === 4)  color = '#9b59b6'
        else if (number === 5)  color = '#e67e22'
        else if (number === 6)  color = '#27ae60'
        else if (number === 7)  color = '#c0392b'
        else if (number === 8)  color = '#1a1a1a'
        else if (number === 9)  color = '#f1c40f'
        else if (number === 10) color = '#3498db'
        else if (number === 11) color = '#e74c3c'
        else if (number === 12) color = '#9b59b6'
        else if (number === 13) color = '#e67e22'
        else if (number === 14) color = '#27ae60'
        else if (number === 15) color = '#c0392b'
        
        const x = typeof ball.x === 'number' ? Math.max(0, Math.min(800, ball.x)) : 0
        const y = typeof ball.y === 'number' ? Math.max(0, Math.min(400, ball.y)) : 0
        const speed = ball.speed || 0
        const moving = ball.moving || (speed > 0.1)
        const pocketed = ball.pocketed || false
        
        // 阵营分类
        if (pocketed) {
          pocketedCount++
          if (isStripeBall) {
            stripes.push({ id: ball.id || index, color, displayNum })
          } else if (number > 0 && number < 8) {
            solids.push({ id: ball.id || index, color, displayNum })
          }
        }
        
        // 检测击球事件
        const lastState = this._lastBallStates[ball.id || index]
        if (lastState && speed > 1 && lastState.speed < 0.5) {
          this._shotEvents = (this._shotEvents || 0) + 1
        }
        
        // 轨迹追踪（每5帧记录一次，减少数据量）
        if (number === 0 && !pocketed && speed > 0.1 && this.data.stats.totalFrames % 5 === 0) {
          this._trajectoryHistory.push({ x, y })
          if (this._trajectoryHistory.length > 100) {
            this._trajectoryHistory = this._trajectoryHistory.slice(-100)
          }
          trajectory = this._trajectoryHistory
        }
        
        this._lastBallStates[ball.id || index] = { speed }
        
        // 只返回渲染必需字段
        return { id: ball.id || index, number, displayNum, color, x, y, moving, pocketed, isStripe: isStripeBall }
      })
    }
    
    // 检测连击重置
    const allStopped = balls.length > 0 && balls.every(b => b.moving === false)
    if (allStopped && this._comboCount > 2) {
      this._comboCount = 0
    }
    
    const frameCount = this.data.stats.totalFrames + 1
    const now = Date.now()
    const latency = data.serverTimestamp ? now - data.serverTimestamp : 0
    
    // 精简的帧数据
    const lastData = {
      frameNumber: data.frameNumber || data.frame || frameCount,
      ballCount: balls.length,
      engineState: data.engineState || 'running'
    }
    
    // 合并到待渲染数据，由渲染循环统一刷新
    if (!this._pendingData) this._pendingData = {}
    // 核心数据始终更新
    Object.assign(this._pendingData, {
      balls,
      ballCount: balls.length,
      teams: { solids, stripes },
      lastData,
      trajectory,
      latency,
      'stats.totalFrames': frameCount,
      'stats.receivedFrames': frameCount,
      'stats.pocketedCount': pocketedCount
    })
    // 图片数据仅在有实际变化时才更新，避免频繁 setData 干扰 video 组件
    if (originalImage !== null) this._pendingData.originalImage = originalImage
    if (processedImage !== null) this._pendingData.processedImage = processedImage
    if (hasOriginal !== null) this._pendingData.hasOriginal = hasOriginal
    if (hasProcessed !== null) this._pendingData.hasProcessed = hasProcessed
    
    // 统计类数据合并
    if (!this._pendingStats) this._pendingStats = {}
    if (this._comboCount > 0) {
      this._pendingStats['stats.comboCount'] = this._comboCount
    }
    
    // 每10帧打一次日志
    if (frameCount % 300 === 0) {
      console.log('[Live] 帧数据:', { hasOriginal, hasProcessed, ballCount: balls.length })
    }
  },

  toggleSettings() {
    this.setData({
      showSettings: !this.data.showSettings,
      editedServerUrl: this.data.serverUrl
    })
  },

  onServerUrlInput(e) {
    this.setData({
      editedServerUrl: e.detail.value
    })
  },

  saveSettings() {
    const url = this.data.editedServerUrl.trim()
    if (!url) {
      wx.showToast({ title: '请输入服务器地址', icon: 'none' })
      return
    }
    
    if (!url.startsWith('ws://') && !url.startsWith('wss://')) {
      wx.showToast({ title: '请输入有效的WebSocket地址', icon: 'none' })
      return
    }
    
    this.setData({
      serverUrl: url,
      showSettings: false
    })
    
    if (this.data.isConnected) {
      this.disconnect()
      this.connect()
    }
    
    wx.showToast({ title: '设置已保存', icon: 'success' })
  },

  useBCVEMode() {
    this.setData({
      connectionMode: 'bcve',
      editedServerUrl: CONFIG.BCVE_SERVER,
      serverUrl: CONFIG.BCVE_SERVER
    })
    wx.showToast({ title: '已切换到BCVE模式', icon: 'success' })
  },

  useLocalMode() {
    this.setData({
      connectionMode: 'local',
      editedServerUrl: CONFIG.LOCAL_SERVER,
      serverUrl: CONFIG.LOCAL_SERVER
    })
    wx.showToast({ title: '已切换到本地模式', icon: 'success' })
  },

  // 切换视图模式
  setViewMode(e) {
    const mode = e.currentTarget.dataset.mode
    this.setData({ viewMode: mode })
  },

  // 切换轨迹显示
  toggleTrajectory() {
    this.setData({ showTrajectory: !this.data.showTrajectory })
  },

  // 清除数据
  clearData() {
    this._trajectoryHistory = []
    this._lastBallStates = {}
    this._comboCount = 0
    
    this.setData({
      originalImage: '',
      processedImage: '',
      hasOriginal: false,
      hasProcessed: false,
      balls: [],
      ballCount: 0,
      teams: { solids: [], stripes: [] },
      frameCount: 0,
      lastData: null,
      trajectory: [],
      shotMarkers: [],
      'stats.totalFrames': 0,
      'stats.comboCount': 0,
      'stats.maxCombo': 0,
      'stats.pocketedCount': 0,
      'stats.shotCount': 0
    })
    wx.showToast({ title: '已清空', icon: 'success' })
  },

  onOriginalError(e) {
    console.error('[Live] 原始画面加载失败:', e)
    this.setData({ hasOriginal: false })
  },

  onProcessedError(e) {
    console.error('[Live] 处理画面加载失败:', e)
    this.setData({ hasProcessed: false })
  }
})
