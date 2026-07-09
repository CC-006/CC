const fs = require('fs');
const path = require('path');

// ============== 台球演示生成器 ==============

const TABLE = {
  width: 800,
  height: 400,
  wallLeft: 30,
  wallRight: 770,
  wallTop: 30,
  wallBottom: 370,
  friction: 0.985,
  wallDamping: 0.75
};

const BALL_RADIUS = 12;
const POCKET_RADIUS = 35;

const POCKETS = [
  { x: 25, y: 25 }, { x: 400, y: 15 }, { x: 775, y: 25 },
  { x: 25, y: 375 }, { x: 400, y: 385 }, { x: 775, y: 375 }
];

const BALL_COLORS = [
  '#ffffff', '#f1c40f', '#3498db', '#e74c3c', '#9b59b6', '#e67e22',
  '#27ae60', '#c0392b', '#2980b9', '#8e44ad', '#d35400',
  '#16a085', '#2ecc71', '#f39c12', '#1abc9c', '#e056fd'
];

// 球的类
class Ball {
  constructor(id, x, y, color, number) {
    this.id = id;
    this.x = x;
    this.y = y;
    this.vx = 0;
    this.vy = 0;
    this.spin = 0;
    this.color = color;
    this.number = number;
    this.pocketed = false;
  }
}

// 进球演示专用物理引擎（支持自定义球位置）
class PocketPhysics {
  constructor() {
    this.balls = [];
    this.hasShot = false;  // 是否已经击球
    this.customInit();
  }

  customInit() {
    this.balls = [];
    this.hasShot = false;
    this.balls.push(new Ball(0, 150, 200, BALL_COLORS[0], 0));
    // 1号球：靠近母球左上方
    this.balls.push(new Ball(1, 120, 160, BALL_COLORS[1], 1));
    // 2号球：靠近母球右方
    this.balls.push(new Ball(2, 220, 200, BALL_COLORS[2], 2));
    // 8号球：靠近母球下方
    this.balls.push(new Ball(8, 150, 300, '#1a1a1a', 8));
  }

  checkPockets() {
    for (const ball of this.balls) {
      if (ball.pocketed) continue;
      for (const pocket of POCKETS) {
        const dx = ball.x - pocket.x, dy = ball.y - pocket.y;
        if (Math.sqrt(dx * dx + dy * dy) < POCKET_RADIUS) {
          ball.pocketed = true;
          ball.vx = 0;
          ball.vy = 0;
          break;
        }
      }
    }
  }

  shoot(angle, power, spin = 0) {
    const cueBall = this.balls.find(b => b.id === 0 && !b.pocketed);
    if (!cueBall) return false;
    const rad = angle * Math.PI / 180;
    cueBall.vx = Math.cos(rad) * power / 5;
    cueBall.vy = Math.sin(rad) * power / 5;
    cueBall.spin = spin;
    this.hasShot = true;  // 标记已经击球
    return true;
  }

  resetCueBall() {
    const cue = this.balls.find(b => b.id === 0);
    if (cue) {
      cue.x = 150;
      cue.y = 200;
      cue.vx = 0;
      cue.vy = 0;
      cue.spin = 0;
      cue.pocketed = false;
    }
  }

  resetAllBalls() {
    // 重置母球
    this.resetCueBall();
    this.hasShot = false;  // 重置击球标志
    // 只重置未进袋的彩球到初始位置
    const positions = [
      { id: 1, x: 120, y: 160 },
      { id: 2, x: 220, y: 200 },
      { id: 8, x: 150, y: 300 }
    ];
    positions.forEach(pos => {
      const ball = this.balls.find(b => b.id === pos.id);
      if (ball && !ball.pocketed) {  // 只重置未进袋的球
        ball.x = pos.x;
        ball.y = pos.y;
        ball.vx = 0;
        ball.vy = 0;
        ball.spin = 0;
      }
    });
  }

  reset() {
    this.customInit();
  }

  update() {
    // 与Physics.update相同
    for (const ball of this.balls) {
      if (ball.pocketed) continue;

      if (ball.spin !== 0 && (Math.abs(ball.vx) > 0.3 || Math.abs(ball.vy) > 0.3)) {
        ball.vy += ball.spin * 0.006;
      }

      ball.x += ball.vx;
      ball.y += ball.vy;
      ball.vx *= TABLE.friction;
      ball.vy *= TABLE.friction;

      if (Math.abs(ball.vx) < 0.05 && Math.abs(ball.vy) < 0.05) {
        ball.vx = 0;
        ball.vy = 0;
      }

      const r = BALL_RADIUS;
      if (ball.x < TABLE.wallLeft + r) { ball.x = TABLE.wallLeft + r; ball.vx *= -TABLE.wallDamping; }
      if (ball.x > TABLE.wallRight - r) { ball.x = TABLE.wallRight - r; ball.vx *= -TABLE.wallDamping; }
      if (ball.y < TABLE.wallTop + r) { ball.y = TABLE.wallTop + r; ball.vy *= -TABLE.wallDamping; }
      if (ball.y > TABLE.wallBottom - r) { ball.y = TABLE.wallBottom - r; ball.vy *= -TABLE.wallDamping; }

      // 只有在击球后才检测进袋（防止初始位置靠近袋口的球被误判）
      if (this.hasShot) {
        for (const pocket of POCKETS) {
          const dx = ball.x - pocket.x, dy = ball.y - pocket.y;
          if (Math.sqrt(dx * dx + dy * dy) < POCKET_RADIUS) {
            ball.pocketed = true;
            ball.vx = 0;
            ball.vy = 0;
          }
        }
      }
    }

    for (let i = 0; i < this.balls.length; i++) {
      for (let j = i + 1; j < this.balls.length; j++) {
        const b1 = this.balls[i], b2 = this.balls[j];
        if (b1.pocketed || b2.pocketed) continue;

        const dx = b2.x - b1.x, dy = b2.y - b1.y;
        const dist = Math.sqrt(dx * dx + dy * dy);

        if (dist < BALL_RADIUS * 2 && dist > 0) {
          const nx = dx / dist, ny = dy / dist;
          const dvx = b1.vx - b2.vx, dvy = b1.vy - b2.vy;
          const dvn = dvx * nx + dvy * ny;

          if (dvn > 0) {
            b1.vx -= dvn * nx;
            b1.vy -= dvn * ny;
            b2.vx += dvn * nx;
            b2.vy += dvn * ny;
            b2.spin += b1.spin * 0.2;
            b1.spin *= 0.8;

            const overlap = BALL_RADIUS * 2 - dist;
            b1.x -= nx * overlap * 0.5;
            b1.y -= ny * overlap * 0.5;
            b2.x += nx * overlap * 0.5;
            b2.y += ny * overlap * 0.5;
          }
        }
      }
    }
  }

  isAllStopped() {
    return this.balls.every(b => b.pocketed || (Math.abs(b.vx) < 0.05 && Math.abs(b.vy) < 0.05));
  }

  getState() {
    return this.balls.map(b => ({
      id: b.id,
      x: Math.round(b.x * 10) / 10,
      y: Math.round(b.y * 10) / 10,
      vx: Math.round(b.vx * 100) / 100,
      vy: Math.round(b.vy * 100) / 100,
      spin: Math.round(b.spin * 100) / 100,
      color: b.color,
      number: b.number,
      pocketed: b.pocketed
    }));
  }
}

// 生成进球演示
function generatePocketDemo(name, shots) {
  const physics = new PocketPhysics();
  const frames = [];

  let currentShot = 0;
  let stopCounter = 0;
  const STOP_THRESHOLD = 30;

  console.log(`\n生成: ${name}`);
  console.log('-----------------------------------');

  for (let i = 0; i < 1500; i++) {
    if (physics.isAllStopped()) {
      stopCounter++;

      if (stopCounter >= STOP_THRESHOLD) {
        if (currentShot < shots.length) {
          const shot = shots[currentShot];

          // 每次都重置所有球位置
          physics.resetAllBalls();

          console.log(`  第${currentShot + 1}杆: 角度${shot.angle}° 力度${shot.power} 旋转${shot.spin || 0}`);
          physics.shoot(shot.angle, shot.power, shot.spin || 0);
          currentShot++;
          stopCounter = 0;
        }
      }
    } else {
      stopCounter = 0;
    }

    physics.update();

    frames.push({
      frame: frames.length,
      balls: physics.getState()
    });

    if (currentShot >= shots.length && physics.isAllStopped() && stopCounter >= STOP_THRESHOLD) {
      // 统计进球
      const pocketed = physics.balls.filter(b => b.pocketed && b.id !== 0);
      console.log(`  完成! 共${frames.length}帧，进球${pocketed.length}个`);
      console.log(`  进球球号: ${pocketed.map(b => b.number).join(', ')}`);
      break;
    }
  }

  return {
    name: name,
    description: `演示: ${name} - 击球进袋`,
    totalFrames: frames.length,
    fps: 20,
    balls: physics.balls.map(b => ({
      id: b.id,
      color: b.color,
      number: b.number
    })),
    frames: frames
  };
}

// 物理引擎
class Physics {
  constructor() {
    this.balls = [];
  }

  init() {
    this.balls = [];
    // 母球
    this.balls.push(new Ball(0, 150, 200, BALL_COLORS[0], 0));
    // 彩球三角形排列
    let id = 1;
    const startX = 520, startY = 200;
    for (let row = 0; row < 5 && id <= 15; row++) {
      for (let col = 0; col <= row && id <= 15; col++) {
        this.balls.push(new Ball(id, startX + row * 26, startY - row * 13 + col * 26, BALL_COLORS[id], id));
        id++;
      }
    }
  }

  // 击球：angle是角度，power是力度，spin是旋转
  shoot(angle, power, spin = 0) {
    const cueBall = this.balls.find(b => b.id === 0 && !b.pocketed);
    if (!cueBall) return false;
    const rad = angle * Math.PI / 180;
    cueBall.vx = Math.cos(rad) * power / 5;
    cueBall.vy = Math.sin(rad) * power / 5;
    cueBall.spin = spin;
    this.hasShot = true;  // 标记已经击球
    return true;
  }

  update() {
    // 更新每个球
    for (const ball of this.balls) {
      if (ball.pocketed) continue;

      // 旋转效应
      if (ball.spin !== 0 && (Math.abs(ball.vx) > 0.3 || Math.abs(ball.vy) > 0.3)) {
        ball.vy += ball.spin * 0.006;
      }

      ball.x += ball.vx;
      ball.y += ball.vy;
      ball.vx *= TABLE.friction;
      ball.vy *= TABLE.friction;

      if (Math.abs(ball.vx) < 0.05 && Math.abs(ball.vy) < 0.05) {
        ball.vx = 0;
        ball.vy = 0;
      }

      // 边界
      const r = BALL_RADIUS;
      if (ball.x < TABLE.wallLeft + r) { ball.x = TABLE.wallLeft + r; ball.vx *= -TABLE.wallDamping; }
      if (ball.x > TABLE.wallRight - r) { ball.x = TABLE.wallRight - r; ball.vx *= -TABLE.wallDamping; }
      if (ball.y < TABLE.wallTop + r) { ball.y = TABLE.wallLeft + r; ball.vy *= -TABLE.wallDamping; }
      if (ball.y > TABLE.wallBottom - r) { ball.y = TABLE.wallBottom - r; ball.vy *= -TABLE.wallDamping; }

      // 落袋检测（只有球速较低时才检测，让球先运动一段）
      const speed = Math.abs(ball.vx) + Math.abs(ball.vy);
      if (speed < 2.0) {
        for (const pocket of POCKETS) {
          const dx = ball.x - pocket.x, dy = ball.y - pocket.y;
          if (Math.sqrt(dx * dx + dy * dy) < POCKET_RADIUS) {
            ball.pocketed = true;
            ball.vx = 0;
            ball.vy = 0;
          }
        }
      }
    }

    // 球与球碰撞
    for (let i = 0; i < this.balls.length; i++) {
      for (let j = i + 1; j < this.balls.length; j++) {
        const b1 = this.balls[i], b2 = this.balls[j];
        if (b1.pocketed || b2.pocketed) continue;

        const dx = b2.x - b1.x, dy = b2.y - b1.y;
        const dist = Math.sqrt(dx * dx + dy * dy);

        if (dist < BALL_RADIUS * 2 && dist > 0) {
          const nx = dx / dist, ny = dy / dist;
          const dvx = b1.vx - b2.vx, dvy = b1.vy - b2.vy;
          const dvn = dvx * nx + dvy * ny;

          if (dvn > 0) {
            b1.vx -= dvn * nx;
            b1.vy -= dvn * ny;
            b2.vx += dvn * nx;
            b2.vy += dvn * ny;

            // 旋转转移
            b2.spin += b1.spin * 0.2;
            b1.spin *= 0.8;

            const overlap = BALL_RADIUS * 2 - dist;
            b1.x -= nx * overlap * 0.5;
            b1.y -= ny * overlap * 0.5;
            b2.x += nx * overlap * 0.5;
            b2.y += ny * overlap * 0.5;
          }
        }
      }
    }
  }

  isAllStopped() {
    return this.balls.every(b => b.pocketed || (Math.abs(b.vx) < 0.05 && Math.abs(b.vy) < 0.05));
  }

  resetCueBall() {
    const cue = this.balls.find(b => b.id === 0);
    if (cue) {
      cue.x = 150;
      cue.y = 200;
      cue.vx = 0;
      cue.vy = 0;
      cue.spin = 0;
      cue.pocketed = false;
    }
  }

  getState() {
    return this.balls.map(b => ({
      id: b.id,
      x: Math.round(b.x * 10) / 10,
      y: Math.round(b.y * 10) / 10,
      vx: Math.round(b.vx * 100) / 100,
      vy: Math.round(b.vy * 100) / 100,
      spin: Math.round(b.spin * 100) / 100,
      color: b.color,
      number: b.number,
      pocketed: b.pocketed
    }));
  }
}

// ============== 生成演示数据 =============

function generateDemo(name, shots) {
  const physics = new Physics();
  const frames = [];

  physics.init();

  let currentShot = 0;
  let stopCounter = 0;
  const STOP_THRESHOLD = 50;  // 连续50帧停止才认为真正停止

  console.log(`\n生成: ${name}`);
  console.log('-----------------------------------');

  for (let i = 0; i < 1200; i++) {
    // 检测是否所有球都停止
    if (physics.isAllStopped()) {
      stopCounter++;

      // 连续停止足够帧数后，执行下一杆
      if (stopCounter >= STOP_THRESHOLD) {
        if (currentShot < shots.length) {
          const shot = shots[currentShot];

          // 如果母球落袋，重置母球位置
          const cueBall = physics.balls.find(b => b.id === 0);
          if (cueBall && cueBall.pocketed) {
            physics.resetCueBall();
          }

          console.log(`  第${currentShot + 1}杆: 角度${shot.angle}° 力度${shot.power} 旋转${shot.spin || 0}`);
          physics.shoot(shot.angle, shot.power, shot.spin || 0);
          currentShot++;
          stopCounter = 0;
        }
      }
    } else {
      stopCounter = 0;
    }

    // 更新物理
    physics.update();

    // 记录帧
    frames.push({
      frame: frames.length,
      balls: physics.getState()
    });

    // 所有杆打完且球都停止
    if (currentShot >= shots.length && physics.isAllStopped() && stopCounter >= STOP_THRESHOLD) {
      console.log(`  完成! 共${frames.length}帧`);
      break;
    }
  }

  return {
    name: name,
    description: `演示: ${name}`,
    totalFrames: frames.length,
    fps: 20,
    balls: physics.balls.map(b => ({
      id: b.id,
      color: b.color,
      number: b.number
    })),
    frames: frames
  };
}

// ============== 演示配置 ==============

const demos = [
  {
    name: '直线击球',
    file: 'demo_straight.json',
    shots: [
      { angle: 0, power: 80, spin: 0 }
    ]
  },
  {
    name: '连续击球',
    file: 'demo_combo.json',
    shots: [
      { angle: 0, power: 75, spin: 0 },      // 第1杆: 直线击球
      { angle: 30, power: 60, spin: 0 },     // 第2杆: 根据第1杆后的位置调整
      { angle: -20, power: 55, spin: 0 },    // 第3杆
      { angle: 45, power: 50, spin: 1 },     // 第4杆: 带右塞
      { angle: -35, power: 45, spin: -1 }    // 第5杆: 带左塞
    ]
  },
  {
    name: '弧线效果',
    file: 'demo_curve.json',
    shots: [
      { angle: 0, power: 70, spin: 2 },      // 第1杆: 强右塞
      { angle: 15, power: 65, spin: -2 }     // 第2杆: 强左塞
    ]
  },
  {
    name: '精准落袋',
    file: 'demo_pocket.json',
    shots: [
      { angle: 25, power: 45, spin: 0 },     // 第1杆: 轻柔击球
      { angle: -30, power: 40, spin: 0 }     // 第2杆: 调整角度
    ]
  },
  {
    name: '击球进袋',
    file: 'demo_pocketing.json',
    isPocketDemo: true,
    shots: [
      // 第1杆: 母球向1号球方向击打
      { angle: -126, power: 70, spin: 0 },
      // 第2杆: 母球从下方向上击打2号球
      { angle: -5, power: 70, spin: 0 }
    ]
  }
];

// ============== 生成文件 ==============

const outputDir = path.join(__dirname, 'demos');
if (!fs.existsSync(outputDir)) {
  fs.mkdirSync(outputDir);
}

console.log('========================================');
console.log('台球演示生成器');
console.log('========================================');

demos.forEach(demo => {
  let data;
  if (demo.isPocketDemo) {
    data = generatePocketDemo(demo.name, demo.shots);
  } else {
    data = generateDemo(demo.name, demo.shots);
  }
  const filePath = path.join(outputDir, demo.file);
  fs.writeFileSync(filePath, JSON.stringify(data, null, 2));
  console.log(`已保存: ${demo.file}\n`);
});

console.log('========================================');
console.log('所有演示文件已生成!');
console.log('========================================');
