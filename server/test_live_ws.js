/**
 * 实时监控模拟测试工具
 * 用于模拟BCVE引擎发送数据，验证实时监控功能
 * 
 * 使用方法：
 * 1. 先启动WebSocket服务器: node server/server.js
 * 2. 运行此脚本: node server/test_live_ws.js
 * 
 * 脚本会自动：
 * - 连接服务器 (ws://localhost:8081)
 * - 每100ms发送一帧模拟数据
 * - 3秒后自动执行一次击球模拟
 */

const net = require('net');
const fs = require('fs');
const path = require('path');

// 配置
const CONFIG = {
  SERVER_HOST: 'localhost',
  SERVER_PORT: 8081,
  FRAME_INTERVAL: 100,  // 每100ms发送一帧 (10 FPS)
  TABLE_WIDTH: 800,
  TABLE_HEIGHT: 400,
  BALL_RADIUS: 14
};

// 台球初始位置 (标准三角形摆放)
const INITIAL_BALLS = [
  { id: 0, number: 0, x: 150, y: 200, vx: 0, vy: 0, speed: 0 },   // 白球
  { id: 1, number: 1, x: 500, y: 80, vx: 0, vy: 0, speed: 0 },   // 1号球
  { id: 2, number: 2, x: 600, y: 120, vx: 0, vy: 0, speed: 0 },  // 2号球
  { id: 3, number: 3, x: 680, y: 180, vx: 0, vy: 0, speed: 0 },  // 3号球
  { id: 4, number: 4, x: 680, y: 260, vx: 0, vy: 0, speed: 0 }, // 4号球
  { id: 5, number: 5, x: 600, y: 320, vx: 0, vy: 0, speed: 0 },  // 5号球
  { id: 6, number: 6, x: 500, y: 350, vx: 0, vy: 0, speed: 0 },  // 6号球
  { id: 7, number: 7, x: 400, y: 320, vx: 0, vy: 0, speed: 0 },   // 7号球
  { id: 8, number: 8, x: 400, y: 200, vx: 0, vy: 0, speed: 0 },  // 8号球
  { id: 9, number: 11, x: 300, y: 80, vx: 0, vy: 0, speed: 0 },  // 11号球
  { id: 10, number: 12, x: 220, y: 120, vx: 0, vy: 0, speed: 0 }, // 12号球
  { id: 11, number: 13, x: 150, y: 180, vx: 0, vy: 0, speed: 0 },// 13号球
  { id: 12, number: 14, x: 150, y: 280, vx: 0, vy: 0, speed: 0 },// 14号球
  { id: 13, number: 15, x: 220, y: 340, vx: 0, vy: 0, speed: 0 },// 15号球
  { id: 14, number: 16, x: 300, y: 360, vx: 0, vy: 0, speed: 0 },// 16号球
  { id: 15, number: 17, x: 380, y: 320, vx: 0, vy: 0, speed: 0 }, // 17号球
];

const BALL_COLORS = {
  0: '#ffffff',
  1: '#f1c40f', 2: '#3498db', 3: '#e74c3c', 4: '#9b59b6',
  5: '#e67e22', 6: '#27ae60', 7: '#6b2c1a', 8: '#1a1a1a',
  11: '#f1c40f', 12: '#3498db', 13: '#e74c3c', 14: '#9b59b6',
  15: '#e67e22', 16: '#27ae60', 17: '#6b2c1a'
};

// 缓存生成的图片
let cachedTableImage = null;

// 生成台球桌+球的SVG图片
function generateTableSVG(currentBalls) {
  const W = CONFIG.TABLE_WIDTH;
  const H = CONFIG.TABLE_HEIGHT;
  const R = CONFIG.BALL_RADIUS;
  const BORDER = 25;
  
  // 球颜色映射 (十六进制)
  const ballColors = {
    0: '#ffffff',   // 白球
    1: '#f1c40f',   // 黄
    2: '#3498db',   // 蓝
    3: '#e74c3c',   // 红
    4: '#9b59b6',   // 紫
    5: '#e67e22',   // 橙
    6: '#27ae60',   // 绿
    7: '#6b2c1a',   // 棕
    8: '#1a1a1a',   // 黑
    11: '#f1c40f',  // 黄条
    12: '#3498db',  // 蓝条
    13: '#e74c3c',  // 红条
    14: '#9b59b6',  // 紫条
    15: '#e67e22',  // 橙条
    16: '#27ae60',  // 绿条
    17: '#6b2c1a'   // 棕条
  };
  
  // SVG头部
  let svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">`;
  
  // 背景（边框+台面）
  svg += `
    <!-- 外边框（木质） -->
    <rect x="0" y="0" width="${W}" height="${H}" fill="#228B22" stroke="#1a6b1a" stroke-width="2"/>
    <!-- 台球桌面 -->
    <rect x="${BORDER}" y="${BORDER}" width="${W - BORDER * 2}" height="${H - BORDER * 2}" fill="#1e7b3e"/>
    <!-- 台面纹理 -->
    <rect x="${BORDER}" y="${BORDER}" width="${W - BORDER * 2}" height="${H - BORDER * 2}" fill="url(#feltPattern)" opacity="0.3"/>
  `;
  
  // 定义纹理
  svg += `
    <defs>
      <pattern id="feltPattern" patternUnits="userSpaceOnUse" width="4" height="4">
        <rect width="4" height="4" fill="#1a7035"/>
        <rect width="2" height="2" fill="#1e7b3e"/>
        <rect x="2" y="2" width="2" height="2" fill="#1e7b3e"/>
      </pattern>
      <radialGradient id="ball${i}Grad" cx="30%" cy="30%" r="70%">
        <stop offset="0%" style="stop-color:white;stop-opacity:0.4"/>
        <stop offset="100%" style="stop-color:black;stop-opacity:0.2"/>
      </radialGradient>
    </defs>
  `;
  
  // 袋口
  const pockets = [
    { x: 10, y: 10 },
    { x: W/2, y: 8 },
    { x: W-10, y: 10 },
    { x: 10, y: H-10 },
    { x: W/2, y: H-8 },
    { x: W-10, y: H-10 }
  ];
  pockets.forEach(p => {
    const rx = p.x === W/2 ? 16 : 14;
    svg += `<ellipse cx="${p.x}" cy="${p.y}" rx="${rx}" ry="12" fill="#111"/>`;
  });
  
  // 绘制球
  currentBalls.forEach(ball => {
    if (ball.pocketed) return;
    
    const x = Math.round(ball.x);
    const y = Math.round(ball.y);
    const color = ballColors[ball.number] || '#ffffff';
    const isStripe = ball.number > 10;
    const isBlack = ball.number === 8;
    const isWhite = ball.number === 0;
    
    // 球阴影
    svg += `<circle cx="${x + 2}" cy="${y + 2}" r="${R}" fill="rgba(0,0,0,0.3)"/>`;
    
    // 球主体
    if (isStripe) {
      // 条纹球
      svg += `<circle cx="${x}" cy="${y}" r="${R}" fill="${color}"/>`;
      svg += `<rect x="${x - R}" y="${y - R/2}" width="${R * 2}" height="${R}" fill="white"/>`;
      svg += `<circle cx="${x}" cy="${y}" r="${R}" fill="none" stroke="${color}" stroke-width="2"/>`;
    } else if (isBlack) {
      // 8号黑球
      svg += `<circle cx="${x}" cy="${y}" r="${R}" fill="${color}"/>`;
      svg += `<circle cx="${x}" cy="${y}" r="${R * 0.4}" fill="white"/>`;
    } else if (isWhite) {
      // 白球
      svg += `<circle cx="${x}" cy="${y}" r="${R}" fill="${color}"/>`;
      svg += `<circle cx="${x - 3}" cy="${y - 3}" r="${R * 0.35}" fill="rgba(255,255,255,0.6)"/>`;
    } else {
      // 全色球
      svg += `<circle cx="${x}" cy="${y}" r="${R}" fill="${color}"/>`;
    }
    
    // 球的高光
    svg += `<circle cx="${x - R * 0.3}" cy="${y - R * 0.3}" r="${R * 0.25}" fill="rgba(255,255,255,0.5)"/>`;
    
    // 球号（对于非白球）
    if (!isWhite && !isBlack) {
      svg += `<text x="${x}" y="${y + 4}" font-family="Arial" font-size="10" font-weight="bold" text-anchor="middle" fill="black">${ball.number > 10 ? ball.number - 10 : ball.number}</text>`;
    } else if (isBlack) {
      svg += `<text x="${x}" y="${y + 4}" font-family="Arial" font-size="10" font-weight="bold" text-anchor="middle" fill="white">8</text>`;
    }
  });
  
  svg += '</svg>';
  return svg;
}

// 获取台球桌图片数据
function getTableImageData(currentBalls) {
  try {
    const svg = generateTableSVG(currentBalls);
    return 'data:image/svg+xml;base64,' + Buffer.from(svg).toString('base64');
  } catch (e) {
    return null;
  }
}

// 物理参数
const BALL_RADIUS = 14;
const TABLE_WIDTH = 800;
const TABLE_HEIGHT = 400;
const POCKET_RADIUS = 22;
const FRICTION = 0.984;
const RESTITUTION = 0.85;

// 袋口位置
const POCKETS = [
  { x: 0, y: 0 },
  { x: TABLE_WIDTH / 2, y: 0 },
  { x: TABLE_WIDTH, y: 0 },
  { x: 0, y: TABLE_HEIGHT },
  { x: TABLE_WIDTH / 2, y: TABLE_HEIGHT },
  { x: TABLE_WIDTH, y: TABLE_HEIGHT }
];

let socket = null;
let frameCount = 0;
let balls = JSON.parse(JSON.stringify(INITIAL_BALLS));
let shooting = false;
let aimAngle = 0;
let aimPower = 0;

// WebSocket编码
function encodeFrame(text) {
  const payload = Buffer.from(text, 'utf8');
  const len = payload.length;
  
  if (len < 126) {
    const buf = Buffer.alloc(2 + len);
    buf[0] = 0x81;
    buf[1] = len;
    payload.copy(buf, 2);
    return buf;
  } else {
    const buf = Buffer.alloc(4 + len);
    buf[0] = 0x81;
    buf[1] = 126;
    buf.writeUInt16BE(len, 2);
    payload.copy(buf, 4);
    return buf;
  }
}

// 模拟击球
function shoot(angle, power) {
  if (shooting) return;
  shooting = true;
  const cueBall = balls[0];
  aimAngle = angle;
  aimPower = power;
  
  cueBall.vx = Math.cos(angle) * power;
  cueBall.vy = Math.sin(angle) * power;
  
  console.log(`[模拟] 击球! 角度: ${(angle * 180 / Math.PI).toFixed(1)}°, 力度: ${power.toFixed(1)}`);
}

// 更新球物理
function updateBalls() {
  balls.forEach(ball => {
    if (ball.pocketed) return;
    
    // 检测入袋
    for (const pocket of POCKETS) {
      const dx = ball.x - pocket.x;
      const dy = ball.y - pocket.y;
      const dist = Math.sqrt(dx * dx + dy * dy);
      if (dist < POCKET_RADIUS) {
        ball.pocketed = true;
        ball.vx = 0;
        ball.vy = 0;
        console.log(`[模拟] 球${ball.number}入袋!`);
        
        // 白球重置
        if (ball.id === 0) {
          setTimeout(() => {
            ball.pocketed = false;
            ball.x = 150;
            ball.y = 200;
            console.log('[模拟] 白球已重置');
          }, 2000);
        }
        return;
      }
    }
    
    // 更新位置
    ball.x += ball.vx;
    ball.y += ball.vy;
    
    // 摩擦力
    ball.vx *= FRICTION;
    ball.vy *= FRICTION;
    ball.speed = Math.sqrt(ball.vx * ball.vx + ball.vy * ball.vy);
    
    // 边界碰撞
    if (ball.x < BALL_RADIUS) { ball.x = BALL_RADIUS; ball.vx = -ball.vx * RESTITUTION; }
    if (ball.x > TABLE_WIDTH - BALL_RADIUS) { ball.x = TABLE_WIDTH - BALL_RADIUS; ball.vx = -ball.vx * RESTITUTION; }
    if (ball.y < BALL_RADIUS) { ball.y = BALL_RADIUS; ball.vy = -ball.vy * RESTITUTION; }
    if (ball.y > TABLE_HEIGHT - BALL_RADIUS) { ball.y = TABLE_HEIGHT - BALL_RADIUS; ball.vy = -ball.vy * RESTITUTION; }
  });
  
  // 球与球碰撞
  for (let i = 0; i < balls.length; i++) {
    if (balls[i].pocketed) continue;
    for (let j = i + 1; j < balls.length; j++) {
      if (balls[j].pocketed) continue;
      
      const dx = balls[j].x - balls[i].x;
      const dy = balls[j].y - balls[i].y;
      const dist = Math.sqrt(dx * dx + dy * dy);
      
      if (dist < BALL_RADIUS * 2 && dist > 0) {
        const nx = dx / dist;
        const ny = dy / dist;
        
        const dvx = balls[i].vx - balls[j].vx;
        const dvy = balls[i].vy - balls[j].vy;
        const dvn = dvx * nx + dvy * ny;
        
        if (dvn > 0) {
          balls[i].vx -= dvn * nx;
          balls[i].vy -= dvn * ny;
          balls[j].vx += dvn * nx;
          balls[j].vy += dvn * ny;
        }
        
        const overlap = BALL_RADIUS * 2 - dist;
        balls[i].x -= nx * overlap / 2;
        balls[i].y -= ny * overlap / 2;
        balls[j].x += nx * overlap / 2;
        balls[j].y += ny * overlap / 2;
      }
    }
  }
  
  // 检查停止
  const allStopped = balls.filter(b => !b.pocketed).every(b => Math.abs(b.vx) < 0.1 && Math.abs(b.vy) < 0.1);
  if (allStopped && shooting) {
    shooting = false;
  }
}

// 生成帧数据
function generateFrameData() {
  const timestamp = Date.now();
  
  // 生成台球桌SVG图片
  const tableImage = getTableImageData(balls);
  
  return {
    type: 'frame',
    frameNumber: frameCount,
    timestamp: timestamp,
    serverTimestamp: timestamp,
    originalWidth: 1920,
    originalHeight: 1080,
    processedWidth: CONFIG.TABLE_WIDTH,
    processedHeight: CONFIG.TABLE_HEIGHT,
    engineState: 'running',
    // 发送生成的台球桌图片
    originalImage: tableImage,  // 使用生成的图片
    processedImage: tableImage,
    balls: balls.map(ball => ({
      id: ball.id,
      number: ball.number,
      x: Math.round(ball.x * 100) / 100,
      y: Math.round(ball.y * 100) / 100,
      vx: Math.round(ball.vx * 100) / 100,
      vy: Math.round(ball.vy * 100) / 100,
      speed: Math.round(ball.speed * 100) / 100,
      moving: ball.speed > 0.1,
      pocketed: ball.pocketed || false,
      color: BALL_COLORS[ball.number] || '#ffffff',
      confidence: 0.95 + Math.random() * 0.05,
      isStripe: ball.number > 10
    }))
  };
}

// 发送帧（含自动循环击球）
let shotCount = 0;

function sendFrame() {
  if (!socket || !socket.writable) return;
  
  const wasShooting = shooting;
  
  updateBalls();
  const frameData = generateFrameData();
  const message = JSON.stringify(frameData);
  
  socket.write(encodeFrame(message));
  frameCount++;
  
  // 每60帧输出一次日志
  if (frameCount % 60 === 0) {
    const activeBalls = balls.filter(b => !b.pocketed).length;
    console.log(`[模拟] 帧 #${frameCount} | 活跃球: ${activeBalls} | 杆数: ${shotCount} | 状态: ${shooting ? '运动中' : '停止'}`);
  }
  
  // 检测: 刚才在运动 → 现在停止 → 自动击下一杆
  if (wasShooting && !shooting) {
    setTimeout(autoShoot, 800);
  }
}

// 重置球局（所有球入袋后）
function resetBalls() {
  balls = JSON.parse(JSON.stringify(INITIAL_BALLS));
  shooting = false;
  console.log('[模拟] 球局已重置');
  setTimeout(() => autoShoot(), 1000);
}

// 随机击球（自动循环）
function autoShoot() {
  if (shooting) return;

  // 检查白球是否在位（可能刚重置完）
  const cueBall = balls[0];
  if (cueBall.pocketed) return;

  // 找一个可见的目标球（非白球、未入袋的）
  const targets = balls.filter(b => b.id !== 0 && !b.pocketed);
  if (targets.length === 0) {
    console.log('[模拟] 所有球已入袋! 重置球局...');
    resetBalls();
    return;
  }

  // 随机选一个目标
  const target = targets[Math.floor(Math.random() * targets.length)];
  const dx = target.x - cueBall.x;
  const dy = target.y - cueBall.y;

  // 在目标方向上加一点随机偏移（-25° ~ +25°）
  const baseAngle = Math.atan2(dy, dx);
  const angleOffset = (Math.random() * 50 - 25) * Math.PI / 180;
  const finalAngle = baseAngle + angleOffset;

  // 力度 8~16 随机
  const power = Math.round(8 + Math.random() * 8);

  shoot(finalAngle, power);

  // 统计杆数
  shotCount++;
}

// 连接服务器
function connect() {
  console.log(`[连接] 正在连接 ${CONFIG.SERVER_HOST}:${CONFIG.SERVER_PORT}...`);
  
  socket = net.createConnection(CONFIG.SERVER_PORT, CONFIG.SERVER_HOST);
  
  socket.on('connect', () => {
    console.log('[连接] TCP连接已建立');
    
    // WebSocket握手 (模拟BCVE引擎)
    const handshake = [
      'GET /billiard-vision HTTP/1.1',
      'Host: localhost:' + CONFIG.SERVER_PORT,
      'Upgrade: websocket',
      'Connection: Upgrade',
      'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==',
      'Sec-WebSocket-Version: 13',
      'X-Client-Type: BCVE',
      '',
      ''
    ].join('\r\n');
    
    socket.write(handshake);
  });
  
  socket.on('data', data => {
    const str = data.toString();
    
    if (str.includes('101 Switching Protocols')) {
      console.log('[WebSocket] 握手成功! 开始发送模拟数据...');
      
      // 确认连接
      const confirmMsg = JSON.stringify({ type: 'connected', message: 'BCVE模拟器已连接' });
      socket.write(encodeFrame(confirmMsg));
      
      // 开始发送帧
      setInterval(sendFrame, CONFIG.FRAME_INTERVAL);
      
      // 3秒后自动击第一杆（之后会自动循环）
      setTimeout(() => {
        autoShoot();
      }, 3000);
    }
    
    // 解析WebSocket消息
    if (str.length > 10 && !str.includes('HTTP')) {
      try {
        const msgData = data.slice(-1024); // 简化处理
        // 这里可以处理服务器返回的消息
      } catch (e) {}
    }
  });
  
  socket.on('error', err => {
    console.error('[错误]', err.message);
  });
  
  socket.on('close', () => {
    console.log('[连接] 已断开，5秒后重连...');
    setTimeout(connect, 5000);
  });
}

// 启动
console.log('===========================================');
console.log('  实时监控模拟测试工具');
console.log('  (模拟BCVE引擎发送数据)');
console.log('===========================================');
console.log('');
console.log('提示:');
console.log('1. 确保 WebSocket 服务器已启动');
console.log('2. 在小程序中打开实时监控页面');
console.log('3. 连接服务器后会自动循环击球（球停→随机下一杆→无限循环）');
console.log('');
connect();
