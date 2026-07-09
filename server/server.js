const net = require('net');
const fs = require('fs');
const path = require('path');

// ============== 实时物理引擎 ==============
class RealtimePhysics {
  constructor() {
    this.TABLE_W = 800
    this.TABLE_H = 400
    this.BALL_R = 14
    this.FRICTION = 0.984
    this.SPIN_DECAY = 0.96
    this.CURVE_FACTOR = 0.06
    this.RESTITUTION = 0.85
    this.SPEED_THRESHOLD = 0.3

    // 母球初始位置
    this.CUE_BALL_INIT = { x: 150, y: 200 }

    // 袋子位置
    this.POCKETS = [
      { x: 0, y: 0 },
      { x: this.TABLE_W / 2, y: 0 },
      { x: this.TABLE_W, y: 0 },
      { x: 0, y: this.TABLE_H },
      { x: this.TABLE_W / 2, y: this.TABLE_H },
      { x: this.TABLE_W, y: this.TABLE_H }
    ]
    this.POCKET_R = 22

    // 中式八球标准: 0白/1-7实色/8黑/9-15花色
    // 三角摆位: 脚点(600,200), BALL_R=14, 5行三角形
    // 号码排列: 8号在第三行中间, 底角各一实色一花色
    this.balls = [
      { id: 0,  x: 150, y: 200, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#ffffff', number: 0,  pocketed: false },
      // 三角顶点(行0, col0): 1号
      { id: 1,  x: 600, y: 200, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#f1c40f', number: 1,  pocketed: false },
      // 行1: 9号(花色), 2号(实色)
      { id: 2,  x: 624, y: 186, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#3498db', number: 2,  pocketed: false },
      { id: 9,  x: 624, y: 214, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#f1c40f', number: 9,  pocketed: false },
      // 行2: 10号(花色), 8号(黑), 11号(花色)
      { id: 10, x: 648, y: 172, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#3498db', number: 10, pocketed: false },
      { id: 8,  x: 648, y: 200, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#1a1a1a', number: 8,  pocketed: false },
      { id: 11, x: 648, y: 228, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#e74c3c', number: 11, pocketed: false },
      // 行3: 3号(实色), 12号(花色), 4号(实色), 13号(花色)
      { id: 3,  x: 672, y: 158, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#e74c3c', number: 3,  pocketed: false },
      { id: 12, x: 672, y: 186, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#9b59b6', number: 12, pocketed: false },
      { id: 4,  x: 672, y: 214, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#9b59b6', number: 4,  pocketed: false },
      { id: 13, x: 672, y: 242, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#e67e22', number: 13, pocketed: false },
      // 行4: 5号(实色), 14号(花色), 6号(实色), 15号(花色), 7号(实色)
      { id: 5,  x: 696, y: 144, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#e67e22', number: 5,  pocketed: false },
      { id: 14, x: 696, y: 172, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#27ae60', number: 14, pocketed: false },
      { id: 6,  x: 696, y: 200, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#27ae60', number: 6,  pocketed: false },
      { id: 15, x: 696, y: 228, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#c0392b', number: 15, pocketed: false },
      { id: 7,  x: 696, y: 256, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#c0392b', number: 7,  pocketed: false }
    ]

    this.frameCount = 0
    this._cueBallJustReset = false
    this._pocketedBalls = []
  }

  getSpeed(ball) {
    return Math.sqrt(ball.vx * ball.vx + ball.vy * ball.vy)
  }

  isAllStopped() {
    return this.balls.every(b => this.getSpeed(b) < this.SPEED_THRESHOLD)
  }

  executeShot(plan) {
    const cueBall = this.balls[0]
    const targetBall = this.balls[plan.targetId]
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
  }

  update() {
    this._cueBallJustReset = false
    this._pocketedBalls = []

    this.balls.forEach(ball => {
      if (ball.pocketed) return

      for (const pocket of this.POCKETS) {
        const dx = ball.x - pocket.x
        const dy = ball.y - pocket.y
        const dist = Math.sqrt(dx * dx + dy * dy)
        if (dist < this.POCKET_R) {
          ball.pocketed = true
          ball.vx = 0
          ball.vy = 0

          if (ball.id === 0) {
            ball.x = this.CUE_BALL_INIT.x
            ball.y = this.CUE_BALL_INIT.y
            this._cueBallJustReset = true
          } else {
            this._pocketedBalls.push({ id: ball.id, number: ball.number })
          }
          break
        }
      }
    })

    this.balls.forEach(ball => {
      if (ball.pocketed) return

      const spd = this.getSpeed(ball)

      if (spd > 0.5 && Math.abs(ball.spinX) > 0.01) {
        const angle = Math.atan2(ball.vy, ball.vx)
        const newAngle = angle + ball.spinX * this.CURVE_FACTOR * Math.min(1, spd / 5)
        ball.vx = spd * Math.cos(newAngle)
        ball.vy = spd * Math.sin(newAngle)
      }

      ball.x += ball.vx
      ball.y += ball.vy
      ball.spinX *= this.SPIN_DECAY
      ball.spinY *= this.SPIN_DECAY
      ball.vx *= this.FRICTION
      ball.vy *= this.FRICTION

      if (ball.x < this.BALL_R) { ball.x = this.BALL_R; ball.vx = -ball.vx * this.RESTITUTION }
      if (ball.x > this.TABLE_W - this.BALL_R) { ball.x = this.TABLE_W - this.BALL_R; ball.vx = -ball.vx * this.RESTITUTION }
      if (ball.y < this.BALL_R) { ball.y = this.BALL_R; ball.vy = -ball.vy * this.RESTITUTION }
      if (ball.y > this.TABLE_H - this.BALL_R) { ball.y = this.TABLE_H - this.BALL_R; ball.vy = -ball.vy * this.RESTITUTION }
    })

    for (let i = 0; i < this.balls.length; i++) {
      for (let j = i + 1; j < this.balls.length; j++) {
        const b1 = this.balls[i], b2 = this.balls[j]
        if (b1.pocketed || b2.pocketed) continue

        const dx = b2.x - b1.x
        const dy = b2.y - b1.y
        const dist = Math.sqrt(dx * dx + dy * dy)

        if (dist < this.BALL_R * 2 && dist > 0) {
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
          }

          const overlap = this.BALL_R * 2 - dist
          b1.x -= nx * overlap / 2
          b1.y -= ny * overlap / 2
          b2.x += nx * overlap / 2
          b2.y += ny * overlap / 2
        }
      }
    }

    this.frameCount++
    return this.getFrameData()
  }

  getFrameData() {
    const resetFlag = this._cueBallJustReset
    const pocketedBalls = this._pocketedBalls || []
    this._cueBallJustReset = false
    this._pocketedBalls = []

    return {
      frame: this.frameCount,
      cueBallReset: resetFlag,
      pocketedBalls: pocketedBalls,
      balls: this.balls.map(b => ({
        id: b.id,
        x: Math.round(b.x * 100) / 100,
        y: Math.round(b.y * 100) / 100,
        vx: Math.round(b.vx * 100) / 100,
        vy: Math.round(b.vy * 100) / 100,
        color: b.color,
        number: b.number,
        pocketed: b.pocketed
      }))
    }
  }

  reset() {
    // 中式八球标准配色: 0白/1黄/2蓝/3红/4紫/5橙/6绿/7深红(实色)/8黑/9黄/10蓝/11红/12紫/13橙/14绿/15深红(花色)
    this.balls = [
      { id: 0,  x: 150, y: 200, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#ffffff', number: 0,  pocketed: false },
      { id: 1,  x: 600, y: 200, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#f1c40f', number: 1,  pocketed: false },
      { id: 2,  x: 624, y: 186, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#3498db', number: 2,  pocketed: false },
      { id: 3,  x: 624, y: 214, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#e74c3c', number: 3,  pocketed: false },
      { id: 4,  x: 648, y: 172, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#9b59b6', number: 4,  pocketed: false },
      { id: 5,  x: 648, y: 228, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#e67e22', number: 5,  pocketed: false },
      { id: 6,  x: 648, y: 200, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#27ae60', number: 6,  pocketed: false },
      { id: 7,  x: 672, y: 158, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#c0392b', number: 7,  pocketed: false },
      { id: 8,  x: 672, y: 242, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#1a1a1a', number: 8,  pocketed: false },
      { id: 9,  x: 672, y: 186, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#f1c40f', number: 9,  pocketed: false },
      { id: 10, x: 672, y: 214, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#3498db', number: 10, pocketed: false },
      { id: 11, x: 696, y: 144, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#e74c3c', number: 11, pocketed: false },
      { id: 12, x: 696, y: 256, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#9b59b6', number: 12, pocketed: false },
      { id: 13, x: 696, y: 172, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#e67e22', number: 13, pocketed: false },
      { id: 14, x: 696, y: 228, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#27ae60', number: 14, pocketed: false },
      { id: 15, x: 696, y: 200, vx: 0, vy: 0, spinX: 0, spinY: 0, color: '#c0392b', number: 15, pocketed: false }
    ]
    this.frameCount = 0
  }
}

const realtimePhysics = new RealtimePhysics()

// ============== 存储从 billiard_system 提交的识别结果 ==============
let latestDetectionResult = null   // 最新识别结果（含帧数据）
let detectionResultsCache = []     // 历史识别结果缓存

// ============== HTTP API 处理 ==============
function handleApiRequest(req, socket) {
  const path = req.path
  const method = req.method
  const body = req.body || ''

  console.log(`[API] ${method} ${path}`)

  let responseData = {}

  if (path === '/api/shoot' && method === 'POST') {
    try {
      const cmd = JSON.parse(body)
      const { angle = 0, power = 8 } = cmd
      const cueBall = realtimePhysics.balls[0]
      const angleRad = (angle * Math.PI) / 180
      cueBall.vx = power * Math.cos(angleRad)
      cueBall.vy = power * Math.sin(angleRad)
      responseData = { success: true, message: '击球已执行', angle, power }
    } catch (e) {
      responseData = { success: false, error: e.message }
    }
  } else if (path === '/api/reset' && method === 'POST') {
    realtimePhysics.reset()
    responseData = { success: true, message: '已重置' }
  } else if (path === '/api/status' && method === 'GET') {
    const frame = realtimePhysics.getFrameData()
    responseData = { success: true, frame: frame.frame, ballCount: frame.balls.length }
  } else if (path === '/api/frame' && method === 'GET') {
    const frame = realtimePhysics.getFrameData()
    responseData = { success: true, data: frame }
  } 
  // ====== 新增：接收 billiard_system 提交的识别结果 ======
  else if (path === '/api/detection-result' && method === 'POST') {
    try {
      const detectionData = JSON.parse(body)
      latestDetectionResult = {
        ...detectionData,
        serverReceivedAt: Date.now()
      }
      detectionResultsCache.push(latestDetectionResult)
      // 只保留最近 100 个结果
      if (detectionResultsCache.length > 100) {
        detectionResultsCache = detectionResultsCache.slice(-50)
      }
      
      // 广播给所有连接的 WebSocket 客户端（小程序）
      broadcastToAllClients({
        type: 'detection_result',
        data: latestDetectionResult
      })
      
      console.log(`[API] 收到识别结果: ${detectionData.gameType || 'unknown'}, ${detectionData.totalFrames || 0} 帧`)
      responseData = { success: true, message: '识别结果已接收并广播' }
    } catch (e) {
      responseData = { success: false, error: e.message }
    }
  }
  // ====== 新增：获取最新识别结果（小程序轮询用） ======
  else if (path === '/api/latest-detection' && method === 'GET') {
    if (latestDetectionResult) {
      responseData = { success: true, data: latestDetectionResult }
    } else {
      responseData = { success: false, message: '暂无识别结果' }
    }
  }
  // ====== 新增：获取所有历史识别结果列表 ======
  else if (path === '/api/detection-list' && method === 'GET') {
    const list = detectionResultsCache.map(r => ({
      taskId: r.taskId || '',
      gameType: r.gameType || 'unknown',
      totalFrames: r.totalFrames || 0,
      name: r.name || '未命名',
      receivedAt: r.serverReceivedAt || 0
    }))
    responseData = { success: true, data: list }
  }
  else {
    responseData = { success: false, error: 'Unknown API' }
  }

  const response = JSON.stringify(responseData)
  socket.write(httpResponse(200, 'OK', 'application/json', response))
  socket.end()
}

// ============== WebSocket 工具 ==============

function handleWebSocket(data) {
  const str = data.toString()
  const keyMatch = str.match(/Sec-WebSocket-Key:\s*(.+)/i)
  if (!keyMatch) return null

  const crypto = require('crypto')
  const acceptKey = crypto
    .createHash('sha1')
    .update(keyMatch[1].trim() + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11')
    .digest('base64')

  return [
    'HTTP/1.1 101 Switching Protocols',
    'Upgrade: websocket',
    'Connection: Upgrade',
    `Sec-WebSocket-Accept: ${acceptKey}`,
    '',
    ''
  ].join('\r\n')
}

function parseHttpRequest(data) {
  const str = data.toString('utf8')
  const lines = str.split('\r\n')
  if (lines.length === 0) return null

  const requestLine = lines[0].split(' ')
  if (requestLine.length < 2) return null

  let bodyStart = -1
  for (let i = 1; i < lines.length; i++) {
    if (lines[i] === '') {
      bodyStart = i + 1
      break
    }
  }

  let body = ''
  if (bodyStart > 0 && bodyStart < lines.length) {
    body = lines.slice(bodyStart).join('\r\n')
  }

  return {
    method: requestLine[0],
    path: requestLine[1],
    body: body
  }
}

function encodeFrame(text) {
  const payload = Buffer.from(text, 'utf8')
  const len = payload.length

  if (len < 126) {
    const buf = Buffer.alloc(2 + len)
    buf[0] = 0x81
    buf[1] = len
    payload.copy(buf, 2)
    return buf
  } else if (len < 65536) {
    const buf = Buffer.alloc(4 + len)
    buf[0] = 0x81
    buf[1] = 126
    buf.writeUInt16BE(len, 2)
    payload.copy(buf, 4)
    return buf
  } else {
    // 支持 > 65535 字节的超大帧 (8字节长度)
    const buf = Buffer.alloc(10 + len)
    buf[0] = 0x81
    buf[1] = 127
    buf.writeBigUInt64BE(BigInt(len), 2)
    payload.copy(buf, 10)
    return buf
  }
}

function httpResponse(statusCode, statusText, contentType, body) {
  const bodyBuffer = Buffer.isBuffer(body) ? body : Buffer.from(body)
  const headers = [
    `HTTP/1.1 ${statusCode} ${statusText}`,
    `Content-Type: ${contentType}`,
    `Content-Length: ${bodyBuffer.length}`,
    'Connection: close',
    '',
    ''
  ].join('\r\n')
  return Buffer.concat([Buffer.from(headers), bodyBuffer])
}

// ============== BCVE 帧数据管理 ==============

let latestBCVEData = null
const miniProgramClients = new Set()
const wsClients = new Set()
let realtimeInterval = null

function handleBCVEFrameData(data) {
  try {
    const frameData = typeof data === 'string' ? JSON.parse(data) : data

    // ★ BCVE 数据到达时，停止内置物理模拟（避免两个数据源冲突）
    if (realtimeInterval) {
      stopRealtimeStream()
      console.log('[BCVE] 检测到BCVE数据源，已停止内置模拟')
    }

    latestBCVEData = {
      type: 'frame',
      originalImage: frameData.originalImage || frameData.original || null,
      processedImage: frameData.processedImage || frameData.processed || null,
      balls: frameData.balls || [],
      tableInfo: frameData.tableInfo || {},
      frameNumber: frameData.frameNumber || frameData.frame || 0,
      timestamp: Date.now(),
      serverTimestamp: Date.now(),
      engineState: frameData.engineState || 'running'
    }

    // 广播给所有连接的客户端（包括小程序和BCVE模拟器）
    broadcastToAllClients(latestBCVEData)

    // 每60帧输出一次日志
    if (latestBCVEData.frameNumber % 60 === 0) {
      console.log(`[BCVE] 帧 #${latestBCVEData.frameNumber} | 原始: ${latestBCVEData.originalImage ? '有' : '无'} | 处理: ${latestBCVEData.processedImage ? '有' : '无'} | 球: ${latestBCVEData.balls.length}`)
    }

  } catch (e) {
    console.error('[BCVE] 数据解析错误:', e.message)
  }
}

// ============== 处理 billiard_system 识别结果数据 ==============
function handleDetectionResult(data) {
  try {
    const result = typeof data === 'string' ? JSON.parse(data) : data

    latestDetectionResult = {
      type: 'detection_result',
      ...result,
      serverReceivedAt: Date.now()
    }

    // 广播给所有小程序客户端
    broadcastToAllClients(latestDetectionResult)

    console.log(`[识别结果] 收到: ${result.gameType || result.name || '未知'}, ${result.totalFrames || result.frames?.length || 0} 帧`)

  } catch (e) {
    console.error('[识别结果] 解析错误:', e.message)
  }
}

function broadcastBCVEFrame() {
  if (!latestBCVEData) return
  broadcastToAllClients(latestBCVEData)
}

function broadcastToAllClients(data) {
  const message = JSON.stringify(data)
  const allClients = [...miniProgramClients, ...wsClients]
  
  allClients.forEach(client => {
    try {
      client.write(encodeFrame(message))
    } catch (e) {
      // 忽略发送失败
    }
  })
}

// ============== 实时帧推送 ==============

function broadcastFrame() {
  if (wsClients.size === 0) return

  const frameData = realtimePhysics.update()

  // 所有球停止后，自动执行下一杆随机击球
  if (realtimePhysics.isAllStopped() && realtimePhysics.frameCount > 10) {
    const activeBalls = realtimePhysics.balls.filter(b => !b.pocketed)
    if (activeBalls.length > 1) {
      const cueBall = realtimePhysics.balls[0]
      // 随机选一个非母球的球作为目标
      const otherBalls = activeBalls.filter(b => b.id !== 0)
      if (otherBalls.length > 0) {
        const target = otherBalls[Math.floor(Math.random() * otherBalls.length)]
        const dx = target.x - cueBall.x
        const dy = target.y - cueBall.y
        const dist = Math.sqrt(dx * dx + dy * dy)
        if (dist > 0) {
          const power = 6 + Math.random() * 8
          const offset = (Math.random() - 0.5) * 40
          const nx = (dx + offset) / Math.sqrt((dx + offset) ** 2 + dy * dy)
          const ny = dy / Math.sqrt((dx + offset) ** 2 + dy * dy)
          cueBall.vx = power * nx
          cueBall.vy = power * ny
        }
      }
    }
  }

  // ★ 只发给非小程序的 WS 客户端（小程序走 BCVE 数据通道）
  wsClients.forEach(client => {
    if (miniProgramClients.has(client)) return  // 跳过小程序
    try {
      client.write(encodeFrame(JSON.stringify({ type: 'frame', data: frameData })))
    } catch (e) {}
  })
}

function startRealtimeStream() {
  if (realtimeInterval) return
  // ★ 如果已有 BCVE 数据源，不启动内置物理模拟（避免两个数据源冲突）
  if (latestBCVEData) {
    console.log('[实时] 已有BCVE数据源，跳过内置模拟')
    return
  }
  console.log('[实时] 开始推送帧数据')

  // 自动执行开球：母球以一定角度和力度击向三角球堆
  autoShoot()

  realtimeInterval = setInterval(broadcastFrame, 50)
}

function autoShoot() {
  const cueBall = realtimePhysics.balls[0]
  const targetBall = realtimePhysics.balls.find(b => b.id === 1) // 瞄准1号球（三角顶点）
  if (!cueBall || !targetBall || targetBall.pocketed) return

  const dx = targetBall.x - cueBall.x
  const dy = targetBall.y - cueBall.y
  const dist = Math.sqrt(dx * dx + dy * dy)
  if (dist > 0) {
    // 开球力度 + 随机小偏移
    const offset = (Math.random() - 0.5) * 20
    const nx = (dx + offset) / Math.sqrt((dx + offset) * (dx + offset) + dy * dy)
    const ny = dy / Math.sqrt((dx + offset) * (dx + offset) + dy * dy)
    cueBall.vx = 12 * nx
    cueBall.vy = 12 * ny
    console.log('[实时] 自动开球: 力度=12, 方向≈' + (Math.atan2(ny, nx) * 180 / Math.PI).toFixed(1) + '°')
  }
}

function stopRealtimeStream() {
  if (realtimeInterval) {
    clearInterval(realtimeInterval)
    realtimeInterval = null
    console.log('[实时] 停止推送帧数据')
  }
}

// ============== WebSocket 消息解析 ==============

function parseWebSocketMessage(data) {
  const firstByte = data[0]
  const secondByte = data[1]

  if ((firstByte & 0x0f) === 0x01) {
    const isMasked = Boolean(secondByte & 0x80)
    let payloadLength = secondByte & 0x7f
    let offset = 2

    if (payloadLength === 126) {
      payloadLength = data.readUInt16BE(2)
      offset = 4
    } else if (payloadLength === 127) {
      payloadLength = Number(data.readBigUInt64BE(2))
      offset = 10
    }

    let msg
    if (isMasked) {
      const mask = data.slice(offset, offset + 4)
      offset += 4
      const payload = data.slice(offset, offset + payloadLength)
      const result = Buffer.alloc(payload.length)
      for (let i = 0; i < payload.length; i++) {
        result[i] = payload[i] ^ mask[i % 4]
      }
      msg = result.toString('utf8')
    } else {
      msg = data.slice(offset, offset + payloadLength).toString('utf8')
    }

    try {
      return JSON.parse(msg)
    } catch (e) {
      return null
    }
  }
  return null
}

// ============== 主服务器 ==============

const server = net.createServer(socket => {
  // 延迟日志，等第一次数据判断是 HTTP 还是 WebSocket
  let _logged = false
  function logConn() {
    if (!_logged) { console.log('[连接] 新客户端'); _logged = true }
  }

  let isWebSocket = false
  let isBCVEClient = false
  let wsBuffer = Buffer.alloc(0)  // WebSocket 帧缓冲

  socket.on('data', data => {
    // WebSocket 握手
    if (!isWebSocket) {
      const str = data.toString()
      if (str.includes('/billiard-vision') || str.includes('X-Client-Type: BCVE')) {
        isBCVEClient = true
      }

      const handshake = handleWebSocket(data)
      if (handshake) {
        logConn()
        socket.write(handshake)
        isWebSocket = true
        console.log(`[WebSocket] 握手成功 - ${isBCVEClient ? 'BCVE引擎' : '小程序'}`)

        wsClients.add(socket)

        if (isBCVEClient) {
          socket.write(encodeFrame(JSON.stringify({ type: 'connected', message: 'BCVE引擎已连接' })))
        } else {
          miniProgramClients.add(socket)
          socket.write(encodeFrame(JSON.stringify({
            type: 'connected',
            clientId: `mp_${Date.now()}`,
            message: '小程序已连接'
          })))

          // 如果有BCVE数据，立即发送
          if (latestBCVEData) {
            socket.write(encodeFrame(JSON.stringify(latestBCVEData)))
          }
        }
        return
      }

      // HTTP 请求
      const req = parseHttpRequest(data)
      if (req && req.path.startsWith('/api/')) {
        logConn()
        handleApiRequest(req, socket)
        return
      }

      if (req && req.method === 'GET') {
        // 视频/静态资源请求不输出连接日志（太频繁）
        let filePath = req.path === '/' ? '/external-control.html' : req.path
        const serverDir = __dirname
        const fileFullPath = path.join(serverDir, filePath.replace(/^\//, ''))

        if (fileFullPath.startsWith(serverDir) && fs.existsSync(fileFullPath)) {
          const ext = path.extname(fileFullPath).toLowerCase()
          const contentTypes = { 
            '.json': 'application/json', '.html': 'text/html', '.js': 'application/javascript', 
            '.css': 'text/css', '.mp4': 'video/mp4', '.webm': 'video/webm'
          }
          const contentType = contentTypes[ext] || 'application/octet-stream'

          // 视频文件支持 Range 请求（流式播放）
          if (ext === '.mp4' || ext === '.webm') {
            const stat = fs.statSync(fileFullPath)
            const fileSize = stat.size
            const rangeHeader = (data.toString().match(/Range:\s*bytes=(.*)/i) || [])[1]

            if (rangeHeader) {
              const [startStr, endStr] = rangeHeader.split('-')
              const start = parseInt(startStr, 10) || 0
              const end = endStr ? parseInt(endStr, 10) : fileSize - 1
              const chunkSize = Math.min(end - start + 1, 1024 * 1024 * 2) // 每次 max 2MB
              const actualEnd = Math.min(start + chunkSize - 1, fileSize - 1)
              const chunk = fs.createReadStream(fileFullPath, { start, end: actualEnd })

              const rangeResp = [
                `HTTP/1.1 206 Partial Content`,
                `Content-Type: ${contentType}`,
                `Content-Length: ${actualEnd - start + 1}`,
                `Accept-Ranges: bytes`,
                `Content-Range: bytes ${start}-${actualEnd}/${fileSize}`,
                `Connection: close`,
                '', ''
              ].join('\r\n')
              socket.write(Buffer.from(rangeResp))
              chunk.pipe(socket)
              return
            } else {
              // 无 Range 头，返回完整文件信息（但大文件用流）
              const headers = Buffer.from([
                `HTTP/1.1 200 OK`,
                `Content-Type: ${contentType}`,
                `Content-Length: ${fileSize}`,
                `Accept-Ranges: bytes`,
                `Connection: close`,
                '', ''
              ].join('\r\n'))
              socket.write(headers)
              fs.createReadStream(fileFullPath).pipe(socket)
              return
            }
          }

          socket.write(httpResponse(200, 'OK', contentType, fs.readFileSync(fileFullPath)))
        } else {
          socket.write(httpResponse(404, 'Not Found', 'text/plain', 'File not found'))
        }
        socket.end()
        return
      }

      // 演示文件请求 - /demos/*
      if (req && req.method === 'GET' && req.path.startsWith('/demos/')) {
        const serverDir = __dirname
        const fileFullPath = path.join(serverDir, req.path.replace(/^\//, ''))
        
        if (fileFullPath.startsWith(serverDir) && fs.existsSync(fileFullPath)) {
          const content = fs.readFileSync(fileFullPath, 'utf8')
          socket.write(httpResponse(200, 'OK', 'application/json', content))
        } else {
          socket.write(httpResponse(404, 'Not Found', 'text/plain', 'Demo file not found'))
        }
        socket.end()
        return
      }
      return
    }

    // WebSocket 消息处理 - 支持帧缓冲
    wsBuffer = Buffer.concat([wsBuffer, data])
    
    while (wsBuffer.length >= 2) {
      const firstByte = wsBuffer[0]
      const secondByte = wsBuffer[1]
      
      // 只处理文本帧 (opcode 0x01)
      if ((firstByte & 0x0f) !== 0x01) {
        console.log(`[WS-DEBUG] 非文本帧, opcode: 0x${(firstByte & 0x0f).toString(16)}`)
        wsBuffer = Buffer.alloc(0)
        break
      }
      
      const isMasked = Boolean(secondByte & 0x80)
      let payloadLength = secondByte & 0x7f
      let headerLen = 2
      
      if (payloadLength === 126) {
        if (wsBuffer.length < 4) break  // 等待更多数据
        payloadLength = wsBuffer.readUInt16BE(2)
        headerLen = 4
      } else if (payloadLength === 127) {
        if (wsBuffer.length < 10) break
        payloadLength = Number(wsBuffer.readBigUInt64BE(2))
        headerLen = 10
      }
      
      const maskLen = isMasked ? 4 : 0
      const totalLen = headerLen + maskLen + payloadLength
      
      if (wsBuffer.length < totalLen) {
        // 帧不完整，等待更多数据
        break
      }
      
      // 提取 payload
      let payload
      if (isMasked) {
        const mask = wsBuffer.slice(headerLen, headerLen + 4)
        const encPayload = wsBuffer.slice(headerLen + 4, totalLen)
        payload = Buffer.alloc(payloadLength)
        for (let i = 0; i < payloadLength; i++) {
          payload[i] = encPayload[i] ^ mask[i % 4]
        }
      } else {
        payload = wsBuffer.slice(headerLen, totalLen)
      }
      
      // 移除已处理的数据
      wsBuffer = wsBuffer.slice(totalLen)
      
      const msg = payload.toString('utf8')
      let cmd
      try {
        cmd = JSON.parse(msg)
      } catch (e) {
        console.log(`[BCVE-DEBUG] JSON解析失败, payload前100字符: ${msg.substring(0, 100)}`)
        continue
      }

    console.log(`[${isBCVEClient ? 'BCVE' : '小程序'}]`, JSON.stringify(cmd).substring(0, 100))

    // 帧数据处理：BCVE客户端或任何发送frame数据的客户端
    if (isBCVEClient || cmd.type === 'frame' || cmd.originalImage || cmd.processedImage) {
      if (cmd.type === 'frame' || cmd.originalImage || cmd.processedImage || cmd.balls) {
        handleBCVEFrameData(cmd)
      }
      if (cmd.type === 'ping') {
        socket.write(encodeFrame(JSON.stringify({ type: 'pong', timestamp: Date.now() })))
      }
    }
    
    // 处理识别结果数据（billiard_system 发送的完整 JSON）
    if (cmd.type === 'detection_result') {
      handleDetectionResult(cmd)
    }
    
    // 所有客户端都处理 subscribe 和 getLatestFrame
    if (cmd.type === 'ping') {
      socket.write(encodeFrame(JSON.stringify({ type: 'pong', timestamp: Date.now() })))
    }

    // 小程序实时仿真控制指令
    if (cmd.type === 'start_realtime') {
      console.log('[实时] 收到启动实时推送请求')
      realtimePhysics.reset()
      startRealtimeStream()
    }
    if (cmd.type === 'reset') {
      realtimePhysics.reset()
    }
    if (cmd.type === 'stop_realtime') {
      stopRealtimeStream()
    }
    // ====== 新增：小程序请求加载识别结果 ======
    if (cmd.type === 'load_detection') {
      if (latestDetectionResult) {
        socket.write(encodeFrame(JSON.stringify(latestDetectionResult)))
      } else {
        socket.write(encodeFrame(JSON.stringify({ 
          type: 'noData', 
          message: '暂无识别结果，请先在 billiard_system 中处理视频并提交结果' 
        })))
      }
    }

    if (cmd.type === 'subscribe' && cmd.channel === 'detection') {
      socket.write(encodeFrame(JSON.stringify({ type: 'subscribed', channel: 'detection' })))
      if (latestBCVEData) {
        socket.write(encodeFrame(JSON.stringify(latestBCVEData)))
      }
      // 同时发送最新的识别结果
      if (latestDetectionResult) {
        socket.write(encodeFrame(JSON.stringify(latestDetectionResult)))
      }
    }
    if (cmd.type === 'getLatestFrame') {
      if (latestBCVEData) {
        socket.write(encodeFrame(JSON.stringify(latestBCVEData)))
      } else {
        socket.write(encodeFrame(JSON.stringify({ type: 'noData', message: '暂无检测数据' })))
      }
    }
    // ====== 新增：获取最新识别结果 ======
    if (cmd.type === 'getDetectionResult') {
      if (latestDetectionResult) {
        socket.write(encodeFrame(JSON.stringify(latestDetectionResult)))
      } else {
        socket.write(encodeFrame(JSON.stringify({ type: 'noData', message: '暂无识别结果' })))
      }
    }
    }  // while循环结束
  })

  socket.on('close', () => {
    console.log('[断开] 客户端')
    wsClients.delete(socket)
    miniProgramClients.delete(socket)
    if (wsClients.size === 0) {
      stopRealtimeStream()
    }
  })

  socket.on('error', () => {})
})

const PORT = 8081

server.listen(PORT, () => {
  console.log('========================================')
  console.log('台球仿真 + BCVE 中转服务器')
  console.log(`监听端口: ${PORT}`)
  console.log(`WebSocket: ws://localhost:${PORT}`)
  console.log(`BCVE地址: ws://localhost:${PORT}/billiard-vision`)
  console.log('========================================')
})

// ============== 检测数据服务器 (端口 8082) ==============
const detectorServer = net.createServer(socket => {
  console.log('[检测] 客户端连接')
  
  socket.on('data', data => {
    try {
      // 数据格式：4字节长度 + JSON数据
      const length = data.readUInt32BE(0)
      const jsonData = data.slice(4, 4 + length).toString('utf8')
      const frameData = JSON.parse(jsonData)
      
      console.log(`[检测] 帧 #${frameData.frame} | 球数: ${frameData.balls.length}`)
      
      // 广播到小程序客户端
      miniProgramClients.forEach(client => {
        try {
          const msg = JSON.stringify({
            type: 'detection',
            ...frameData
          })
          client.write(encodeFrame(msg))
        } catch (e) {}
      })
    } catch (e) {
      console.error('[检测] 解析错误:', e.message)
    }
  })
  
  socket.on('close', () => {
    console.log('[检测] 客户端断开')
  })
  
  socket.on('error', () => {})
})

detectorServer.listen(8082, () => {
  console.log('========================================')
  console.log('检测数据服务器已启动')
  console.log('监听端口: 8082')
  console.log('等待检测程序连接...')
  console.log('========================================')
})

process.on('SIGINT', () => {
  console.log('\n[关闭] 服务器')
  server.close()
  process.exit(0)
})
