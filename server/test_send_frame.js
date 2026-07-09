/**
 * 实时监控数据注入工具 (纯Node.js内置模块，无需npm依赖)
 * 用于从终端发送模拟帧数据到小程序实时监控页面
 *
 * 使用方法：
 * 1. 先启动 server.js:  node server.js
 * 2. 运行本脚本:       node test_send_frame.js
 * 3. 输入命令:
 *    send        - 发送一帧比赛数据（含物理模拟）
 *    shoot <角度> <力度>  - 击球，例如 shoot 0 15
 *    status      - 查看当前球状态
 *    reset       - 重置球局
 *    help        - 帮助
 */

const net = require('net')
const crypto = require('crypto')
const readline = require('readline')

const CONFIG = {
  HOST: 'localhost',
  PORT: 8081,
  PATH: '/billiard-vision'
}

// ==================== WebSocket 客户端 (纯 net 实现) ====================

class SimpleWS {
  constructor(url) {
    // 解析 ws://host:port/path
    const u = new URL(url)
    this.host = u.hostname || 'localhost'
    this.port = parseInt(u.port) || 8081
    this.path = u.pathname || '/'
    this.socket = new net.Socket()
    this._buffer = Buffer.alloc(0)
    this._callbacks = { open: [], message: [], close: [], error: [] }
    this.readyState = 0 // 0=CONNECTING, 1=OPEN, 2=CLOSING, 3=CLOSED

    this.socket.connect(this.port, this.host, () => {
      // WebSocket 握手
      const key = crypto.randomBytes(16).toString('base64')
      const req = [
        `GET ${this.path} HTTP/1.1`,
        `Host: ${this.host}:${this.port}`,
        'Upgrade: websocket',
        'Connection: Upgrade',
        `Sec-WebSocket-Key: ${key}`,
        'Sec-WebSocket-Version: 13',
        '',
        ''
      ].join('\r\n')
      this.socket.write(req)
    })

    this.socket.on('data', (data) => {
      // 如果还没完成握手
      if (this.readyState === 0) {
        const str = data.toString()
        if (str.includes('101 Switching Protocols')) {
          this.readyState = 1
          this._emit('open')
        }
        return
      }

      // 解析 WebSocket 帧
      this._buffer = Buffer.concat([this._buffer, data])
      this._parseFrames()
    })

    this.socket.on('close', () => {
      this.readyState = 3
      this._emit('close')
    })

    this.socket.on('error', (err) => {
      this._emit('error', err)
    })
  }

  _parseFrames() {
    while (this._buffer.length >= 2) {
      const firstByte = this._buffer[0]
      const secondByte = this._buffer[1]

      // 只处理文本帧 (opcode 0x01)
      const opcode = firstByte & 0x0f
      if (opcode === 0x08) {
        // Close frame
        this.readyState = 3
        this._emit('close')
        return
      }
      if (opcode === 0x09) {
        // Ping -> Pong
        const pong = Buffer.from([0x8a, 0])
        this.socket.write(pong)
        this._buffer = this._buffer.slice(2)
        continue
      }

      let payloadLength = secondByte & 0x7f
      let offset = 2

      if (payloadLength === 126) {
        if (this._buffer.length < 4) return
        payloadLength = this._buffer.readUInt16BE(2)
        offset = 4
      } else if (payloadLength === 127) {
        if (this._buffer.length < 10) return
        payloadLength = Number(this._buffer.readBigUInt64BE(2))
        offset = 10
      }

      if (this._buffer.length < offset + payloadLength) return

      const payload = this._buffer.slice(offset, offset + payloadLength)
      this._buffer = this._buffer.slice(offset + payloadLength)

      this._emit('message', payload)
    }
  }

  on(event, cb) {
    if (this._callbacks[event]) this._callbacks[event].push(cb)
  }

  _emit(event, data) {
    (this._callbacks[event] || []).forEach(cb => cb(data))
  }

  send(data) {
    if (this.readyState !== 1) return
    const payload = Buffer.from(data, 'utf8')
    const len = payload.length

    if (len < 126) {
      const buf = Buffer.alloc(2 + len)
      buf[0] = 0x81 // FIN + text opcode
      buf[1] = len
      payload.copy(buf, 2)
      this.socket.write(buf)
    } else if (len < 65536) {
      const buf = Buffer.alloc(4 + len)
      buf[0] = 0x81
      buf[1] = 126
      buf.writeUInt16BE(len, 2)
      payload.copy(buf, 4)
      this.socket.write(buf)
    } else {
      const buf = Buffer.alloc(10 + len)
      buf[0] = 0x81
      buf[1] = 127
      buf.writeBigUInt64BE(BigInt(len), 2)
      payload.copy(buf, 10)
      this.socket.write(buf)
    }
  }

  close() {
    this.readyState = 2
    // 发送 close frame
    const buf = Buffer.from([0x88, 0x00])
    this.socket.write(buf)
    this.socket.end()
  }
}

// ==================== 台球桌配置 ====================
const TABLE_W = 800, TABLE_H = 400
const BALL_R = 14
const FRICTION = 0.985
const RESTITUTION = 0.82
const SPEED_THRESHOLD = 0.3
const POCKET_R = 20

const POCKETS = [
  { x: 22, y: 22 }, { x: 400, y: 8 }, { x: 778, y: 22 },
  { x: 22, y: 378 }, { x: 400, y: 392 }, { x: 778, y: 378 }
]

const BALL_COLORS = {
  0: '#ffffff',
  1: '#f1c40f', 2: '#3498db', 3: '#e74c3c', 4: '#9b59b6',
  5: '#e67e22', 6: '#27ae60', 7: '#c0392b', 8: '#1a1a1a',
  9: '#f1c40f', 10: '#3498db', 11: '#e74c3c', 12: '#9b59b6',
  13: '#e67e22', 14: '#27ae60', 15: '#c0392b'
}

// 中式八球标准初始摆位
function initBalls() {
  const footX = 600, footY = 200, ballDiam = 28
  const ballOrder = [1, 9, 2, 10, 8, 11, 3, 12, 4, 13, 5, 14, 6, 15, 7]

  const balls = [
    { id: 0, number: 0, x: 150, y: 200, vx: 0, vy: 0, speed: 0, pocketed: false }
  ]

  for (let i = 0; i < ballOrder.length; i++) {
    const row = Math.floor((Math.sqrt(8 * i + 1) - 1) / 2)
    const col = i - row * (row + 1) / 2
    balls.push({
      id: ballOrder[i],
      number: ballOrder[i],
      x: Math.round(footX + row * ballDiam * Math.cos(Math.PI / 6)),
      y: Math.round(footY + (col - row / 2) * ballDiam),
      vx: 0, vy: 0, speed: 0, pocketed: false
    })
  }

  return balls
}

// ==================== 状态 ====================
let ws = null
let balls = initBalls()
let frameCount = 0
let connected = false

function getSpeed(b) {
  return Math.sqrt(b.vx * b.vx + b.vy * b.vy)
}

function allStopped() {
  return balls.every(b => b.pocketed || getSpeed(b) < SPEED_THRESHOLD)
}

// ==================== 物理引擎 ====================
function updatePhysics() {
  // 袋口检测
  balls.forEach(b => {
    if (b.pocketed) return
    for (const p of POCKETS) {
      const dx = b.x - p.x, dy = b.y - p.y
      if (Math.sqrt(dx * dx + dy * dy) < POCKET_R) {
        b.pocketed = true
        b.vx = 0; b.vy = 0; b.speed = 0
        if (b.id === 0) {
          // 白球犯规，重置
          b.x = 150; b.y = 200; b.pocketed = false
          console.log(`   ⚠ 白球落袋！重置到开球线`)
        } else {
          console.log(`   🎱 ${b.number}号球入袋！`)
        }
        break
      }
    }
  })

  // 位置更新 + 摩擦 + 墙壁反弹
  balls.forEach(b => {
    if (b.pocketed) return
    b.x += b.vx
    b.y += b.vy
    b.vx *= FRICTION
    b.vy *= FRICTION
    b.speed = getSpeed(b)

    if (b.x < BALL_R) { b.x = BALL_R; b.vx = -b.vx * RESTITUTION }
    if (b.x > TABLE_W - BALL_R) { b.x = TABLE_W - BALL_R; b.vx = -b.vx * RESTITUTION }
    if (b.y < BALL_R) { b.y = BALL_R; b.vy = -b.vy * RESTITUTION }
    if (b.y > TABLE_H - BALL_R) { b.y = TABLE_H - BALL_R; b.vy = -b.vy * RESTITUTION }
  })

  // 球球碰撞
  for (let i = 0; i < balls.length; i++) {
    if (balls[i].pocketed) continue
    for (let j = i + 1; j < balls.length; j++) {
      if (balls[j].pocketed) continue
      const b1 = balls[i], b2 = balls[j]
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

// ==================== 数据发送 ====================
function buildFrameData() {
  return {
    type: 'frame',
    frameNumber: frameCount,
    timestamp: Date.now(),
    serverTimestamp: Date.now(),
    engineState: 'running',
    balls: balls.map(b => ({
      id: b.id,
      number: b.number,
      x: Math.round(b.x * 100) / 100,
      y: Math.round(b.y * 100) / 100,
      vx: Math.round(b.vx * 100) / 100,
      vy: Math.round(b.vy * 100) / 100,
      speed: getSpeed(b),
      moving: getSpeed(b) > 0.1,
      pocketed: b.pocketed || false,
      color: BALL_COLORS[b.number] || '#cccccc',
      confidence: 0.95
    }))
  }
}

function sendFrame() {
  if (!ws || ws.readyState !== 1) {
    console.log('[错误] 未连接')
    return false
  }
  const data = buildFrameData()
  ws.send(JSON.stringify(data))
  frameCount++
  return true
}

// 运行物理模拟并持续发送帧
function runSimulation(maxFrames = 300) {
  let sent = 0
  const interval = setInterval(() => {
    updatePhysics()
    if (!sendFrame()) {
      clearInterval(interval)
      return
    }
    sent++
    if (sent >= maxFrames || (allStopped() && sent > 10)) {
      clearInterval(interval)
      console.log(`\n✅ 模拟完成，共发送 ${sent} 帧`)
      console.log('   (如果球已全部停止，输入 shoot 继续击球)')
    }
  }, 100) // 每100ms一帧 = 10FPS
}

// ==================== 连接 ====================
function connect() {
  const url = `ws://${CONFIG.HOST}:${CONFIG.PORT}${CONFIG.PATH}`
  console.log(`正在连接: ${url}`)
  ws = new SimpleWS(url)

  ws.on('open', () => {
    connected = true
    console.log('✅ 已连接到服务器')
    // 发送初始状态
    sendFrame()
    console.log('已发送初始球局数据')
    console.log('\n可用命令:')
    console.log('  send         - 发送当前一帧')
    console.log('  run [帧数]   - 运行物理模拟（默认300帧）')
    console.log('  shoot <角度> <力度> - 击球 (如: shoot 0 12)')
    console.log('  status       - 查看球状态')
    console.log('  reset        - 重置球局')
    console.log('  quit         - 退出')
  })

  ws.on('message', (data) => {
    try {
      const msg = JSON.parse(data.toString())
      if (msg.type === 'connected') {
        console.log(`服务器: ${msg.message}`)
      }
    } catch (e) {}
  })

  ws.on('close', () => {
    connected = false
    console.log('连接已断开')
    process.exit(0)
  })

  ws.on('error', (err) => {
    console.error('连接错误:', err.message)
    console.log('请确保 server.js 已启动: node server.js')
    process.exit(1)
  })
}

// ==================== 命令处理 ====================
function shootCue(angleDeg, power) {
  if (!allStopped()) {
    console.log('⚠ 球还在运动中，请等待停止后再击球')
    return
  }
  const cue = balls[0]
  const angle = (angleDeg * Math.PI) / 180
  cue.vx = power * Math.cos(angle)
  cue.vy = power * Math.sin(angle)
  console.log(`🎯 击球！角度=${angleDeg}°, 力度=${power}`)
  runSimulation(400)
}

function showStatus() {
  const active = balls.filter(b => !b.pocketed).length
  const pocketed = balls.filter(b => b.pocketed).length
  console.log(`\n📊 球局状态: 帧#${frameCount}`)
  console.log(`   活跃球: ${active} | 已入袋: ${pocketed}`)
  console.log(`   球停止: ${allStopped() ? '是' : '否'}`)
  console.log(`\n   球位置:`)
  balls.forEach(b => {
    const status = b.pocketed ? '💀入袋' : (getSpeed(b) > 0.1 ? '🏃运动中' : '⚫静止')
    console.log(`   #${String(b.number).padStart(2)} (${BALL_COLORS[b.number]}) x=${b.x.toFixed(1)} y=${b.y.toFixed(1)} ${status}`)
  })
  console.log('')
}

// ==================== 主入口 ====================
connect()

// 读取终端输入
const rl = readline.createInterface({
  input: process.stdin,
  output: process.stdout
})

rl.on('line', (input) => {
  const parts = input.trim().split(/\s+/)
  const cmd = parts[0].toLowerCase()

  if (!connected) {
    console.log('未连接，请等待连接建立')
    return
  }

  switch (cmd) {
    case 'send':
      updatePhysics()
      sendFrame()
      console.log(`已发送帧 #${frameCount}`)
      break

    case 'run':
      const frames = parseInt(parts[1]) || 300
      console.log(`运行物理模拟 ${frames} 帧...`)
      runSimulation(frames)
      break

    case 'shoot':
      const angle = parseFloat(parts[1]) || 0
      const power = parseFloat(parts[2]) || 12
      shootCue(angle, power)
      break

    case 'status':
    case 's':
      showStatus()
      break

    case 'reset':
    case 'r':
      balls = initBalls()
      frameCount = 0
      sendFrame()
      console.log('🔄 球局已重置，已发送初始状态')
      break

    case 'quit':
    case 'q':
    case 'exit':
      console.log('再见！')
      ws.close()
      process.exit(0)
      break

    case 'help':
    case 'h':
    case '?':
      console.log('\n=== 实时监控数据注入工具 ===')
      console.log('send               - 发送当前一帧')
      console.log('run [帧数]          - 运行物理模拟（默认300帧）')
      console.log('shoot <角度> <力度>  - 击球，角度0=向右，90=向下')
      console.log('                     例如: shoot 0 15  (向右击打)')
      console.log('                     例如: shoot -30 10 (右上方向)')
      console.log('status             - 查看球状态')
      console.log('reset              - 重置球局')
      console.log('quit               - 退出')
      break

    default:
      if (cmd) {
        console.log(`未知命令: ${cmd}，输入 help 查看帮助`)
      }
  }
})

rl.on('close', () => {
  if (ws) ws.close()
  process.exit(0)
})
