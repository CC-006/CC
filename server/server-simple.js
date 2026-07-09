// 台球仿真 WebSocket 服务器 - 简化版（无需npm install）
// 启动命令: node server-simple.js

const http = require('http');

// 简单的 WebSocket 实现
class SimpleWebSocketServer {
  constructor(port) {
    this.clients = new Set();
    this.server = http.createServer();
    
    this.server.on('upgrade', (request, socket) => {
      this.handleUpgrade(request, socket);
    });
    
    this.server.listen(port, () => {
      console.log('========================================');
      console.log('台球仿真 WebSocket 服务器已启动');
      console.log('地址: ws://localhost:' + port);
      console.log('========================================');
    });
  }
  
  handleUpgrade(request, socket) {
    const key = request.headers['sec-websocket-key'];
    const acceptKey = this.generateAcceptKey(key);
    
    const response = [
      'HTTP/1.1 101 Switching Protocols',
      'Upgrade: websocket',
      'Connection: Upgrade',
      'Sec-WebSocket-Accept: ' + acceptKey,
      '',
      ''
    ].join('\r\n');
    
    socket.write(response);
    
    const client = { socket, readyState: 1 };
    this.clients.add(client);
    
    if (this.onConnection) {
      this.onConnection(client);
    }
    
    socket.on('data', (data) => {
      const message = this.parseFrame(data);
      if (message && this.onMessage) {
        this.onMessage(client, message);
      }
    });
    
    socket.on('close', () => {
      this.clients.delete(client);
      if (this.onClose) {
        this.onClose(client);
      }
    });
    
    socket.on('error', () => {
      this.clients.delete(client);
    });
  }
  
  generateAcceptKey(key) {
    const crypto = require('crypto');
    const GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11';
    return crypto.createHash('sha1').update(key + GUID).digest('base64');
  }
  
  parseFrame(buffer) {
    if (buffer.length < 2) return null;
    const masked = buffer[1] & 0x80;
    let payloadLength = buffer[1] & 0x7F;
    let offset = 2;
    
    if (payloadLength === 126) {
      payloadLength = buffer.readUInt16BE(2);
      offset = 4;
    } else if (payloadLength === 127) {
      return null;
    }
    
    let maskingKey;
    if (masked) {
      maskingKey = buffer.slice(offset, offset + 4);
      offset += 4;
    }
    
    const payload = buffer.slice(offset, offset + payloadLength);
    
    if (masked) {
      for (let i = 0; i < payload.length; i++) {
        payload[i] ^= maskingKey[i % 4];
      }
    }
    
    return payload.toString('utf8');
  }
  
  send(client, data) {
    if (client.readyState !== 1) return;
    
    const payload = Buffer.from(data, 'utf8');
    let frame;
    
    if (payload.length < 126) {
      frame = Buffer.allocUnsafe(2);
      frame[0] = 0x81;
      frame[1] = payload.length;
    } else if (payload.length < 65536) {
      frame = Buffer.allocUnsafe(4);
      frame[0] = 0x81;
      frame[1] = 126;
      frame.writeUInt16BE(payload.length, 2);
    } else {
      return;
    }
    
    client.socket.write(Buffer.concat([frame, payload]));
  }
}

// ============== 台球游戏逻辑 ==============

const TABLE_WIDTH = 800;
const TABLE_HEIGHT = 400;
const BALL_RADIUS = 12;
const POCKET_RADIUS = 20;

const BALL_COLORS = [
  '#f1c40f', '#3498db', '#e74c3c', '#9b59b6',
  '#e67e22', '#27ae60', '#c0392b', '#2980b9',
  '#8e44ad', '#d35400', '#16a085', '#2ecc71',
  '#f39c12', '#1abc9c', '#e056fd', '#686de0'
];

const POCKETS = [
  { x: 25, y: 25 }, { x: 400, y: 12 }, { x: 775, y: 25 },
  { x: 25, y: 375 }, { x: 400, y: 388 }, { x: 775, y: 375 }
];

function createCueBall() {
  return { id: 0, color: '#ffffff', x: 150, y: 200, vx: 0, vy: 0, spin: 0 };
}

function createBalls() {
  const balls = [];
  let id = 1;
  const startX = 500, startY = 200, spacing = 26;
  
  for (let row = 0; row < 5 && id <= 15; row++) {
    for (let col = 0; col <= row && id <= 15; col++) {
      balls.push({
        id: id, number: id, color: BALL_COLORS[id - 1],
        x: startX + row * spacing,
        y: startY - row * spacing * 0.5 + col * spacing,
        vx: 0, vy: 0, spin: 0
      });
      id++;
    }
  }
  return balls;
}

function updateBall(ball) {
  ball.x += ball.vx;
  ball.y += ball.vy;
  
  // 边界
  if (ball.x < BALL_RADIUS + 15) { ball.x = BALL_RADIUS + 15; ball.vx *= -0.85; }
  if (ball.x > TABLE_WIDTH - BALL_RADIUS - 15) { ball.x = TABLE_WIDTH - BALL_RADIUS - 15; ball.vx *= -0.85; }
  if (ball.y < BALL_RADIUS + 15) { ball.y = BALL_RADIUS + 15; ball.vy *= -0.85; }
  if (ball.y > TABLE_HEIGHT - BALL_RADIUS - 15) { ball.y = TABLE_HEIGHT - BALL_RADIUS - 15; ball.vy *= -0.85; }
  
  // 摩擦
  ball.vx *= 0.992;
  ball.vy *= 0.992;
  if (Math.abs(ball.vx) < 0.02) ball.vx = 0;
  if (Math.abs(ball.vy) < 0.02) ball.vy = 0;
}

function checkBallCollision(b1, b2) {
  const dx = b2.x - b1.x, dy = b2.y - b1.y;
  const dist = Math.sqrt(dx * dx + dy * dy);
  
  if (dist < BALL_RADIUS * 2 && dist > 0) {
    const nx = dx / dist, ny = dy / dist;
    const dvx = b1.vx - b2.vx, dvy = b1.vy - b2.vy;
    const dvn = dvx * nx + dvy * ny;
    
    if (dvn > 0) {
      b1.vx -= dvn * nx; b1.vy -= dvn * ny;
      b2.vx += dvn * nx; b2.vy += dvn * ny;
      const overlap = BALL_RADIUS * 2 - dist;
      b1.x -= overlap * nx * 0.5; b1.y -= overlap * ny * 0.5;
      b2.x += overlap * nx * 0.5; b2.y += overlap * ny * 0.5;
    }
  }
}

function checkPocket(ball, pocketed) {
  for (const p of POCKETS) {
    const dx = ball.x - p.x, dy = ball.y - p.y;
    if (Math.sqrt(dx * dx + dy * dy) < POCKET_RADIUS) {
      pocketed.push(ball.id);
      return true;
    }
  }
  return false;
}

function shoot(cueBall, angle, power, spin) {
  const rad = angle * Math.PI / 180;
  const speed = power / 8;
  cueBall.vx = Math.cos(rad) * speed;
  cueBall.vy = Math.sin(rad) * speed;
  cueBall.spin = spin || 0;
}

// ============== 启动服务器 ==============

const wss = new SimpleWebSocketServer(8080);

wss.onConnection = (ws) => {
  console.log('✓ 小程序已连接');
  
  let cueBall = createCueBall();
  let balls = createBalls();
  let pocketed = [];
  let frameCount = 0;
  
  const timer = setInterval(() => {
    frameCount++;
    
    updateBall(cueBall);
    balls.forEach(b => updateBall(b));
    
    const all = [cueBall, ...balls];
    for (let i = 0; i < all.length; i++) {
      for (let j = i + 1; j < all.length; j++) {
        if (all[i].vx || all[j].vx || all[i].vy || all[j].vy) {
          checkBallCollision(all[i], all[j]);
        }
      }
    }
    
    balls = balls.filter(b => !checkPocket(b, pocketed));
    if (checkPocket(cueBall, pocketed)) {
      cueBall = createCueBall();
      pocketed = pocketed.filter(id => id !== 0);
    }
    
    wss.send(ws, JSON.stringify({
      timestamp: Date.now(),
      frame: frameCount,
      balls: [cueBall, ...balls],
      pocketed: pocketed
    }));
  }, 10);
  
  ws.timer = timer;
};

wss.onMessage = (ws, message) => {
  try {
    const cmd = JSON.parse(message);
    console.log('收到:', cmd.type);
  } catch (e) {}
};

wss.onClose = (ws) => {
  console.log('✗ 小程序已断开');
  if (ws.timer) clearInterval(ws.timer);
};
