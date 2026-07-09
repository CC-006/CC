/**
 * 实时监控WebSocket测试客户端
 * 用于模拟BCVE引擎发送数据，验证实时监控功能
 * 
 * 使用方法：
 * node test_realtime_ws.js
 * 
 * 需要先启动WebSocket服务器：
 * node server/websocket-server.js
 */

const WebSocket = require('ws');

const CONFIG = {
  SERVER_URL: 'ws://localhost:8081',
  FRAME_INTERVAL: 100,  // 每100ms发送一帧 (10 FPS)
};

// 台球初始位置 (标准三角形摆放)
const INITIAL_BALLS = [
  { id: 0, number: 0, x: 400, y: 200, vx: 0, vy: 0, speed: 0 },  // 白球
  { id: 1, number: 1, x: 250, y: 200, vx: 0, vy: 0, speed: 0 },  // 1号球(黄)
  { id: 2, number: 2, x: 275, y: 183, vx: 0, vy: 0, speed: 0 },  // 2号球(蓝)
  { id: 3, number: 3, x: 275, y: 217, vx: 0, vy: 0, speed: 0 },  // 3号球(红)
  { id: 4, number: 4, x: 300, y: 166, vx: 0, vy: 0, speed: 0 },  // 4号球(紫)
  { id: 5, number: 5, x: 300, y: 234, vx: 0, vy: 0, speed: 0 },  // 5号球(橙)
  { id: 6, number: 6, x: 325, y: 150, vx: 0, vy: 0, speed: 0 },  // 6号球(绿)
  { id: 7, number: 7, x: 325, y: 250, vx: 0, vy: 0, speed: 0 },  // 7号球(棕)
  { id: 8, number: 8, x: 300, y: 200, vx: 0, vy: 0, speed: 0 },  // 8号球(黑)
  { id: 9, number: 9, x: 500, y: 183, vx: 0, vy: 0, speed: 0 },  // 9号球(黄条)
  { id: 10, number: 10, x: 525, y: 166, vx: 0, vy: 0, speed: 0 }, // 10号球(蓝条)
  { id: 11, number: 11, x: 525, y: 234, vx: 0, vy: 0, speed: 0 }, // 11号球(红条)
  { id: 12, number: 12, x: 550, y: 150, vx: 0, vy: 0, speed: 0 }, // 12号球(紫条)
  { id: 13, number: 13, x: 550, y: 250, vx: 0, vy: 0, speed: 0 }, // 13号球(橙条)
  { id: 14, number: 14, x: 575, y: 166, vx: 0, vy: 0, speed: 0 }, // 14号球(绿条)
  { id: 15, number: 15, x: 575, y: 234, vx: 0, vy: 0, speed: 0 }, // 15号球(棕条)
];

const BALL_COLORS = {
  0: '#ffffff',
  1: '#f1c40f', 2: '#3498db', 3: '#e74c3c', 4: '#9b59b6',
  5: '#e67e22', 6: '#27ae60', 7: '#6b2c1a', 8: '#1a1a1a',
  9: '#f1c40f', 10: '#3498db', 11: '#e74c3c', 12: '#9b59b6',
  13: '#e67e22', 14: '#27ae60', 15: '#6b2c1a'
};

// 球的半径和台球桌边界
const BALL_RADIUS = 12;
const TABLE_WIDTH = 800;
const TABLE_HEIGHT = 400;
const POCKET_RADIUS = 20;

// 6个袋口位置
const POCKETS = [
  { x: POCKET_RADIUS, y: POCKET_RADIUS },                                    // 左下
  { x: TABLE_WIDTH / 2, y: POCKET_RADIUS - 5 },                               // 中下
  { x: TABLE_WIDTH - POCKET_RADIUS, y: POCKET_RADIUS },                       // 右下
  { x: POCKET_RADIUS, y: TABLE_HEIGHT - POCKET_RADIUS },                     // 左上
  { x: TABLE_WIDTH / 2, y: TABLE_HEIGHT - POCKET_RADIUS + 5 },                // 中上
  { x: TABLE_WIDTH - POCKET_RADIUS, y: TABLE_HEIGHT - POCKET_RADIUS },        // 右上
];

let ws = null;
let frameCount = 0;
let balls = JSON.parse(JSON.stringify(INITIAL_BALLS));
let shooting = false;
let cueBall = null;
let aimAngle = 0;
let aimPower = 0;

// 模拟白球击打
function shoot(angle, power) {
  if (shooting) return;
  shooting = true;
  cueBall = balls[0];
  aimAngle = angle;
  aimPower = power;
  
  // 设置白球速度
  cueBall.vx = Math.cos(angle) * power * 0.1;
  cueBall.vy = Math.sin(angle) * power * 0.1;
  cueBall.speed = power * 0.1;
  
  console.log(`[Test] 击球! 角度: ${(angle * 180 / Math.PI).toFixed(1)}°, 力度: ${power}`);
}

// 更新球位置
function updateBalls() {
  const friction = 0.985;  // 摩擦力
  const cushionLoss = 0.8; // 边框反弹损失
  
  balls.forEach((ball, index) => {
    if (ball.pocketed) return;
    
    // 更新位置
    ball.x += ball.vx;
    ball.y += ball.vy;
    
    // 施加摩擦力
    ball.vx *= friction;
    ball.vy *= friction;
    ball.speed = Math.sqrt(ball.vx * ball.vx + ball.vy * ball.vy);
    
    // 边界碰撞检测
    if (ball.x < BALL_RADIUS) {
      ball.x = BALL_RADIUS;
      ball.vx = -ball.vx * cushionLoss;
    }
    if (ball.x > TABLE_WIDTH - BALL_RADIUS) {
      ball.x = TABLE_WIDTH - BALL_RADIUS;
      ball.vx = -ball.vx * cushionLoss;
    }
    if (ball.y < BALL_RADIUS) {
      ball.y = BALL_RADIUS;
      ball.vy = -ball.vy * cushionLoss;
    }
    if (ball.y > TABLE_HEIGHT - BALL_RADIUS) {
      ball.y = TABLE_HEIGHT - BALL_RADIUS;
      ball.vy = -ball.vy * cushionLoss;
    }
    
    // 检测是否入袋
    POCKETS.forEach(pocket => {
      const dx = ball.x - pocket.x;
      const dy = ball.y - pocket.y;
      const dist = Math.sqrt(dx * dx + dy * dy);
      if (dist < POCKET_RADIUS) {
        ball.pocketed = true;
        ball.vx = 0;
        ball.vy = 0;
        ball.speed = 0;
        console.log(`[Test] 球${ball.number}入袋!`);
      }
    });
  });
  
  // 球与球碰撞检测
  for (let i = 0; i < balls.length; i++) {
    if (balls[i].pocketed) continue;
    for (let j = i + 1; j < balls.length; j++) {
      if (balls[j].pocketed) continue;
      
      const dx = balls[j].x - balls[i].x;
      const dy = balls[j].y - balls[i].y;
      const dist = Math.sqrt(dx * dx + dy * dy);
      
      if (dist < BALL_RADIUS * 2) {
        // 碰撞响应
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
        
        // 分离重叠的球
        const overlap = BALL_RADIUS * 2 - dist;
        balls[i].x -= overlap / 2 * nx;
        balls[i].y -= overlap / 2 * ny;
        balls[j].x += overlap / 2 * nx;
        balls[j].y += overlap / 2 * ny;
      }
    }
  }
  
  // 检查是否所有球都停止
  const allStopped = balls.every(b => b.speed < 0.1);
  if (allStopped && shooting) {
    shooting = false;
    console.log('[Test] 所有球停止，等待下一次击球...');
  }
}

// 生成帧数据
function generateFrameData() {
  const timestamp = Date.now();
  
  const frameData = {
    type: 'frame',
    frameNumber: frameCount,
    timestamp: timestamp,
    serverTimestamp: timestamp,
    originalWidth: 1920,
    originalHeight: 1080,
    processedWidth: TABLE_WIDTH,
    processedHeight: TABLE_HEIGHT,
    engineState: 'running',
    originalImage: 'PLACEHOLDER_ORIGINAL',  // 实际使用时请替换为真实图片数据
    processedImage: 'PLACEHOLDER_PROCESSED', // 实际使用时请替换为真实图片数据
    balls: balls.map(ball => ({
      id: ball.id,
      number: ball.number,
      x: ball.x,
      y: ball.y,
      vx: ball.vx,
      vy: ball.vy,
      speed: ball.speed,
      moving: ball.speed > 0.1,
      pocketed: ball.pocketed || false,
      color: BALL_COLORS[ball.number],
      confidence: 0.95 + Math.random() * 0.05,
      isStripe: ball.number > 8
    }))
  };
  
  return frameData;
}

// 发送帧数据
function sendFrame() {
  if (ws && ws.readyState === WebSocket.OPEN) {
    updateBalls();
    const frameData = generateFrameData();
    ws.send(JSON.stringify(frameData));
    frameCount++;
  }
}

// 连接服务器
function connect() {
  console.log(`[Test] 正在连接服务器: ${CONFIG.SERVER_URL}`);
  
  ws = new WebSocket(CONFIG.SERVER_URL);
  
  ws.on('open', () => {
    console.log('[Test] WebSocket连接已建立');
    
    // 订阅检测数据
    ws.send(JSON.stringify({
      type: 'subscribe',
      channel: 'detection'
    }));
    
    // 开始发送帧数据
    setInterval(sendFrame, CONFIG.FRAME_INTERVAL);
    
    // 3秒后自动击球
    setTimeout(() => {
      shoot(Math.PI, 50);  // 向右击球
    }, 3000);
    
    // 6秒后再击球
    setTimeout(() => {
      shoot(Math.PI * 0.75, 40);  // 向右上击球
    }, 6000);
  });
  
  ws.on('message', (data) => {
    try {
      const msg = JSON.parse(data);
      console.log('[Test] 收到消息:', msg.type);
      
      if (msg.type === 'connected') {
        console.log('[Test] 服务器确认连接');
      }
      if (msg.type === 'subscribed') {
        console.log('[Test] 已订阅检测数据');
      }
    } catch (e) {
      console.error('[Test] 消息解析错误:', e);
    }
  });
  
  ws.on('error', (err) => {
    console.error('[Test] WebSocket错误:', err.message);
  });
  
  ws.on('close', () => {
    console.log('[Test] WebSocket连接已关闭');
    // 5秒后重新连接
    setTimeout(connect, 5000);
  });
}

// 命令行控制
const readline = require('readline');
const rl = readline.createInterface({
  input: process.stdin,
  output: process.stdout
});

rl.on('line', (input) => {
  const cmd = input.trim().toLowerCase();
  
  if (cmd === 'shoot' || cmd === 's') {
    // 随机击球
    const angle = Math.random() * Math.PI * 2;
    const power = 30 + Math.random() * 50;
    shoot(angle, power);
  } else if (cmd === 'reset' || cmd === 'r') {
    // 重置球位置
    balls = JSON.parse(JSON.stringify(INITIAL_BALLS));
    shooting = false;
    frameCount = 0;
    console.log('[Test] 球位置已重置');
  } else if (cmd === 'status' || cmd === 'st') {
    // 显示状态
    const activeBalls = balls.filter(b => !b.pocketed);
    const pocketedBalls = balls.filter(b => b.pocketed);
    console.log(`[Test] 状态: 帧=${frameCount}, 活跃球=${activeBalls.length}, 入袋=${pocketedBalls.length}, 击球中=${shooting}`);
  } else if (cmd === 'help' || cmd === 'h') {
    console.log('[Test] 可用命令:');
    console.log('  shoot/s    - 随机方向击球');
    console.log('  reset/r    - 重置球位置');
    console.log('  status/st  - 显示状态');
    console.log('  help/h     - 显示帮助');
    console.log('  exit/q     - 退出');
  } else if (cmd === 'exit' || cmd === 'q') {
    console.log('[Test] 正在退出...');
    if (ws) ws.close();
    process.exit(0);
  } else {
    console.log('[Test] 未知命令，输入 "help" 查看可用命令');
  }
});

// 启动
console.log('===========================================');
console.log('  实时监控WebSocket测试客户端');
console.log('===========================================');
console.log('输入 "help" 查看可用命令');
console.log('');
connect();
