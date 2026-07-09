/**
 * WebGL 3D 渲染器 - 简化版
 * 使用列主序矩阵，与 WebGL 标准一致
 */

class WebGLRenderer3D {
  constructor(canvas) {
    this.canvas = canvas
    this.gl = canvas.getContext('webgl') || canvas.getContext('experimental-webgl')
    
    if (!this.gl) {
      throw new Error('WebGL not supported')
    }

    this.width = canvas.width
    this.height = canvas.height
    
    // 场景物体
    this.meshes = []
    
    // 相机 - 俯视能看到球桌
    this.camera = {
      eye: [0, 500, 300],
      center: [0, 0, 0],
      up: [0, 1, 0]
    }
    
    this.projection = {
      fov: 45,
      aspect: this.width / this.height,
      near: 1,
      far: 2000
    }
    
    this._init()
  }

  _init() {
    console.log('[WebGL] 初始化开始')
    const gl = this.gl
    
    gl.enable(gl.DEPTH_TEST)
    gl.enable(gl.CULL_FACE)
    
    gl.clearColor(0.1, 0.1, 0.15, 1.0)
    
    // 创建着色器
    this._createShaders()
    
    // 创建球桌
    this._createTable()
    
    // 创建球
    this._createBalls()
    
    console.log('[WebGL] 初始化完成')
  }

  _createShaders() {
    const gl = this.gl
    
    // 简单顶点着色器
    const vsSource = `
      attribute vec3 aPosition;
      attribute vec4 aColor;
      
      uniform mat4 uMVP;
      
      varying vec4 vColor;
      
      void main() {
        gl_Position = uMVP * vec4(aPosition, 1.0);
        vColor = aColor;
      }
    `
    
    // 简单片段着色器
    const fsSource = `
      precision mediump float;
      varying vec4 vColor;
      
      void main() {
        gl_FragColor = vColor;
      }
    `
    
    // 编译着色器
    const vs = this._compileShader(gl.VERTEX_SHADER, vsSource)
    const fs = this._compileShader(gl.FRAGMENT_SHADER, fsSource)
    
    // 创建程序
    this.program = gl.createProgram()
    gl.attachShader(this.program, vs)
    gl.attachShader(this.program, fs)
    gl.linkProgram(this.program)
    
    if (!gl.getProgramParameter(this.program, gl.LINK_STATUS)) {
      throw new Error('Program link failed: ' + gl.getProgramInfoLog(this.program))
    }
    
    gl.useProgram(this.program)
    
    this.attribs = {
      position: gl.getAttribLocation(this.program, 'aPosition'),
      color: gl.getAttribLocation(this.program, 'aColor')
    }
    
    this.uniforms = {
      mvp: gl.getUniformLocation(this.program, 'uMVP')
    }
    
    console.log('[WebGL] 着色器编译成功')
  }

  _compileShader(type, source) {
    const gl = this.gl
    const shader = gl.createShader(type)
    gl.shaderSource(shader, source)
    gl.compileShader(shader)
    
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
      throw new Error('Shader compile failed: ' + gl.getShaderInfoLog(shader))
    }
    
    return shader
  }

  // 创建球桌
  _createTable() {
    const gl = this.gl
    
    // 球桌尺寸 (国际标准比例)
    this.tableWidth = 400      // X方向总长
    this.tableHeight = 200     // Z方向总长 (2:1比例)
    this.wallHeight = 20
    this.wallThickness = 12
    this.pocketRadius = 18
    
    const hw = this.tableWidth / 2   // 200
    const hh = this.tableHeight / 2  // 100
    
    // 台面 - 绿色平面 (中心在原点)
    const tableMesh = this._createBox(this.tableWidth, 4, this.tableHeight, [0.2, 0.5, 0.2, 1])
    tableMesh.position = [0, 0, 0]
    this.meshes.push(tableMesh)
    
    // 边框颜色
    const borderColor = [0.45, 0.28, 0.12, 1]
    
    // 上边框 (分两段，中间留袋口)
    let mesh = this._createBox(hw - 30, this.wallHeight, this.wallThickness, borderColor)
    mesh.position = [-hw/2 - 15, this.wallHeight/2, -hh - this.wallThickness/2]
    this.meshes.push(mesh)
    
    mesh = this._createBox(hw - 30, this.wallHeight, this.wallThickness, borderColor)
    mesh.position = [hw/2 + 15, this.wallHeight/2, -hh - this.wallThickness/2]
    this.meshes.push(mesh)
    
    // 下边框
    mesh = this._createBox(hw - 30, this.wallHeight, this.wallThickness, borderColor)
    mesh.position = [-hw/2 - 15, this.wallHeight/2, hh + this.wallThickness/2]
    this.meshes.push(mesh)
    
    mesh = this._createBox(hw - 30, this.wallHeight, this.wallThickness, borderColor)
    mesh.position = [hw/2 + 15, this.wallHeight/2, hh + this.wallThickness/2]
    this.meshes.push(mesh)
    
    // 左边框
    mesh = this._createBox(this.wallThickness, this.wallHeight, this.tableHeight - 60, borderColor)
    mesh.position = [-hw - this.wallThickness/2, this.wallHeight/2, 0]
    this.meshes.push(mesh)
    
    // 右边框
    mesh = this._createBox(this.wallThickness, this.wallHeight, this.tableHeight - 60, borderColor)
    mesh.position = [hw + this.wallThickness/2, this.wallHeight/2, 0]
    this.meshes.push(mesh)
    
    // 袋口 - 黑色凹陷
    const pocketColor = [0.02, 0.02, 0.02, 1]
    this.pocketPositions = [
      [-hw + 5, 0, -hh + 5],   // 左袋角
      [0, 0, -hh - 2],         // 中袋(上)
      [hw - 5, 0, -hh + 5],    // 右袋角
      [-hw + 5, 0, hh - 5],    // 左袋角(下)
      [0, 0, hh + 2],          // 中袋(下)
      [hw - 5, 0, hh - 5]      // 右袋角(下)
    ]
    
    this.pocketPositions.forEach(pos => {
      const pocket = this._createCylinder(this.pocketRadius, this.wallHeight + 2, pocketColor)
      pocket.position = pos
      this.meshes.push(pocket)
    })
  }

  // 创建球
  _createBalls() {
    this.balls = []
    
    const BALL_RADIUS = 14
    
    const colors = [
      [1, 1, 1, 1],      [0.95, 0.77, 0.06, 1], [0.2, 0.6, 0.86, 1],
      [0.91, 0.3, 0.24, 1], [0.61, 0.35, 0.71, 1], [0.9, 0.5, 0.13, 1],
      [0.15, 0.68, 0.38, 1], [0.42, 0.17, 0.1, 1], [0.1, 0.1, 0.1, 1]
    ]
    
    // 母球 - 球桌左端
    this.cueBall = this._createBall(BALL_RADIUS, colors[0])
    this.cueBall.position = [-140, BALL_RADIUS, 0]
    this.balls.push(this.cueBall)
    this.meshes.push(this.cueBall)
    
    // 彩球三角形 - 球桌右端
    const startX = 100
    const spacing = BALL_RADIUS * 2.1
    
    let idx = 0
    for (let row = 0; row < 5; row++) {
      for (let col = 0; col <= row; col++) {
        const x = startX + row * spacing * 0.866
        const z = (col - row / 2) * spacing
        const ball = this._createBall(BALL_RADIUS, colors[(idx % 8) + 1])
        ball.position = [x, BALL_RADIUS, z]
        ball.number = idx + 1
        this.balls.push(ball)
        this.meshes.push(ball)
        idx++
      }
    }
  }

  // 创建球体
  _createBall(radius, color) {
    const gl = this.gl
    const latBands = 16
    const longBands = 24
    
    const positions = []
    const colors = []
    const indices = []
    
    for (let lat = 0; lat <= latBands; lat++) {
      const theta = lat * Math.PI / latBands
      const sinTheta = Math.sin(theta)
      const cosTheta = Math.cos(theta)
      
      for (let lon = 0; lon <= longBands; lon++) {
        const phi = lon * 2 * Math.PI / longBands
        const sinPhi = Math.sin(phi)
        const cosPhi = Math.cos(phi)
        
        const x = cosPhi * sinTheta
        const y = cosTheta
        const z = sinPhi * sinTheta
        
        positions.push(radius * x, radius * y, radius * z)
        colors.push(color[0], color[1], color[2], color[3])
      }
    }
    
    for (let lat = 0; lat < latBands; lat++) {
      for (let lon = 0; lon < longBands; lon++) {
        const first = lat * (longBands + 1) + lon
        const second = first + longBands + 1
        
        indices.push(first, second, first + 1)
        indices.push(second, second + 1, first + 1)
      }
    }
    
    return this._createMesh(positions, colors, indices)
  }

  // 创建立方体
  _createBox(w, h, d, color) {
    const hw = w / 2, hh = h / 2, hd = d / 2
    
    const positions = [
      // 前面
      -hw, -hh, hd,  hw, -hh, hd,  hw, hh, hd,  -hw, hh, hd,
      // 后面
      -hw, -hh, -hd, -hw, hh, -hd,  hw, hh, -hd,  hw, -hh, -hd,
      // 顶面
      -hw, hh, -hd, -hw, hh, hd,  hw, hh, hd,  hw, hh, -hd,
      // 底面
      -hw, -hh, -hd,  hw, -hh, -hd,  hw, -hh, hd, -hw, -hh, hd,
      // 右面
      hw, -hh, -hd,  hw, hh, -hd,  hw, hh, hd,  hw, -hh, hd,
      // 左面
      -hw, -hh, -hd, -hw, -hh, hd, -hw, hh, hd, -hw, hh, -hd
    ]
    
    const colors = []
    for (let i = 0; i < 24; i++) {
      colors.push(color[0], color[1], color[2], color[3])
    }
    
    const indices = [
      0, 1, 2, 0, 2, 3,       // 前
      4, 5, 6, 4, 6, 7,       // 后
      8, 9, 10, 8, 10, 11,   // 顶
      12, 13, 14, 12, 14, 15, // 底
      16, 17, 18, 16, 18, 19, // 右
      20, 21, 22, 20, 22, 23  // 左
    ]
    
    return this._createMesh(positions, colors, indices)
  }

  // 创建圆柱体 (袋口)
  _createCylinder(radius, height, color) {
    const segments = 24
    const positions = []
    const colors = []
    const indices = []
    
    // 顶面和底面中心
    const topCenter = 0
    const bottomCenter = 1
    positions.push(0, height, 0)  // 顶面中心
    positions.push(0, 0, 0)        // 底面中心
    colors.push(color[0], color[1], color[2], color[3])
    colors.push(color[0], color[1], color[2], color[3])
    
    // 侧面顶点
    for (let i = 0; i <= segments; i++) {
      const angle = (i / segments) * Math.PI * 2
      const x = Math.cos(angle) * radius
      const z = Math.sin(angle) * radius
      
      positions.push(x, 0, z)
      positions.push(x, height, z)
      
      const light = 0.6 + 0.4 * Math.abs(Math.cos(angle))
      colors.push(color[0] * light, color[1] * light, color[2] * light, color[3])
      colors.push(color[0] * light, color[1] * light, color[2] * light, color[3])
    }
    
    // 侧面索引
    for (let i = 0; i < segments; i++) {
      const base = 2 + i * 2
      indices.push(base, base + 1, base + 2)
      indices.push(base + 1, base + 3, base + 2)
    }
    
    // 顶面索引
    for (let i = 0; i < segments; i++) {
      indices.push(topCenter, 2 + i * 2 + 2, 2 + i * 2)
    }
    
    // 底面索引
    for (let i = 0; i < segments; i++) {
      indices.push(bottomCenter, 2 + i * 2, 2 + i * 2 + 2)
    }
    
    return this._createMesh(positions, colors, indices)
  }

  _createMesh(positions, colors, indices) {
    const gl = this.gl
    
    const posBuffer = gl.createBuffer()
    gl.bindBuffer(gl.ARRAY_BUFFER, posBuffer)
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(positions), gl.STATIC_DRAW)
    
    const colorBuffer = gl.createBuffer()
    gl.bindBuffer(gl.ARRAY_BUFFER, colorBuffer)
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(colors), gl.STATIC_DRAW)
    
    const indexBuffer = gl.createBuffer()
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, indexBuffer)
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint16Array(indices), gl.STATIC_DRAW)
    
    return {
      positionBuffer: posBuffer,
      colorBuffer: colorBuffer,
      indexBuffer: indexBuffer,
      indexCount: indices.length,
      position: [0, 0, 0],
      rotation: [0, 0, 0],
      scale: [1, 1, 1]
    }
  }

  // 列主序矩阵乘法
  _mat4Mul(a, b) {
    const result = new Float32Array(16)
    for (let col = 0; col < 4; col++) {
      for (let row = 0; row < 4; row++) {
        let sum = 0
        for (let k = 0; k < 4; k++) {
          sum += a[k * 4 + row] * b[col * 4 + k]
        }
        result[col * 4 + row] = sum
      }
    }
    return result
  }

  // 透视投影矩阵 (列主序)
  _perspective(fov, aspect, near, far) {
    const f = 1.0 / Math.tan(fov * Math.PI / 360)
    const nf = 1 / (near - far)
    
    return new Float32Array([
      f / aspect, 0, 0, 0,
      0, f, 0, 0,
      0, 0, (far + near) * nf, -1,
      0, 0, 2 * far * near * nf, 0
    ])
  }

  // 视图矩阵 (列主序 lookAt)
  _lookAt(eye, center, up) {
    let fx = center[0] - eye[0]
    let fy = center[1] - eye[1]
    let fz = center[2] - eye[2]
    let len = 1 / Math.sqrt(fx*fx + fy*fy + fz*fz)
    fx *= len; fy *= len; fz *= len
    
    // right = up × forward (叉积)
    let sx = up[1] * fz - up[2] * fy
    let sy = up[2] * fx - up[0] * fz
    let sz = up[0] * fy - up[1] * fx
    len = Math.sqrt(sx*sx + sy*sy + sz*sz)
    if (len > 0.0001) { sx /= len; sy /= len; sz /= len }
    
    // up = forward × right (重新正交化)
    let ux = fy * sz - fz * sy
    let uy = fz * sx - fx * sz
    let uz = fx * sy - fy * sx
    
    // eye 位置
    const [ex, ey2, ez] = eye
    
    // 列主序视图矩阵
    // 列0=right, 列1=up, 列2=-forward, 列3=平移
    return new Float32Array([
      sx, sy, sz, 0,       // 列0: right向量
      ux, uy, uz, 0,       // 列1: up向量
      -fx, -fy, -fz, 0,    // 列2: -forward向量
      -(sx*ex + sy*ey2 + sz*ez),  // 列3: 平移
      -(ux*ex + uy*ey2 + uz*ez),
      (fx*ex + fy*ey2 + fz*ez),
      1
    ])
  }

  // 模型矩阵 (列主序) - 简化版：仅平移+缩放
  _modelMatrix(mesh) {
    const [tx, ty, tz] = mesh.position
    const [sx, sy, sz] = mesh.scale
    
    // 简单缩放+平移矩阵（列主序）
    // 列0: X轴缩放, 列1: Y轴缩放, 列2: Z轴缩放, 列3: 平移
    return new Float32Array([
      sx, 0, 0, 0,   // 列0
      0, sy, 0, 0,   // 列1
      0, 0, sz, 0,   // 列2
      tx, ty, tz, 1  // 列3
    ])
  }

  // MVP矩阵
  _getMVP(mesh) {
    const proj = this._perspective(this.projection.fov, this.projection.aspect, this.projection.near, this.projection.far)
    const view = this._lookAt(this.camera.eye, this.camera.center, this.camera.up)
    const model = this._modelMatrix(mesh)
    return this._mat4Mul(this._mat4Mul(proj, view), model)
  }

  // 渲染
  render() {
    const gl = this.gl
    
    gl.viewport(0, 0, this.width, this.height)
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT)
    
    this.meshes.forEach(mesh => {
      this._drawMesh(mesh)
    })
    
    // 渲染球
    this.balls.forEach(ball => {
      this._drawMesh(ball)
    })
  }

  _drawMesh(mesh) {
    const gl = this.gl
    
    gl.bindBuffer(gl.ARRAY_BUFFER, mesh.positionBuffer)
    gl.vertexAttribPointer(this.attribs.position, 3, gl.FLOAT, false, 0, 0)
    gl.enableVertexAttribArray(this.attribs.position)
    
    gl.bindBuffer(gl.ARRAY_BUFFER, mesh.colorBuffer)
    gl.vertexAttribPointer(this.attribs.color, 4, gl.FLOAT, false, 0, 0)
    gl.enableVertexAttribArray(this.attribs.color)
    
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, mesh.indexBuffer)
    
    const mvp = this._getMVP(mesh)
    gl.uniformMatrix4fv(this.uniforms.mvp, false, mvp)
    
    gl.drawElements(gl.TRIANGLES, mesh.indexCount, gl.UNSIGNED_SHORT, 0)
  }

  // 更新球位置
  updateBallPosition(index, x, z) {
    if (this.balls[index]) {
      this.balls[index].position = [x, 14, z]
    }
  }

  updateAllBalls(ballsData) {
    ballsData.forEach((ball, idx) => {
      if (this.balls[idx]) {
        this.balls[idx].position = [ball.x, 14, ball.y]
      }
    })
  }

  // 重置球
  resetBalls() {
    this.balls = []
    this.meshes = this.meshes.filter(m => !this.balls.includes(m))
    
    const colors = [
      [1, 1, 1, 1], [0.95, 0.77, 0.06, 1], [0.2, 0.6, 0.86, 1],
      [0.91, 0.3, 0.24, 1], [0.61, 0.35, 0.71, 1], [0.9, 0.5, 0.13, 1],
      [0.15, 0.68, 0.38, 1], [0.42, 0.17, 0.1, 1], [0.1, 0.1, 0.1, 1]
    ]
    
    this.cueBall = this._createBall(14, colors[0])
    this.cueBall.position = [-120, 14, 0]
    this.balls.push(this.cueBall)
    this.meshes.push(this.cueBall)
    
    const startX = 80
    const spacing = 30
    let idx = 0
    for (let row = 0; row < 5; row++) {
      for (let col = 0; col <= row; col++) {
        const x = startX + row * spacing * 0.866
        const z = (col - row / 2) * spacing
        const ball = this._createBall(14, colors[(idx % 8) + 1])
        ball.position = [x, 14, z]
        this.balls.push(ball)
        this.meshes.push(ball)
        idx++
      }
    }
  }

  // 设置视角
  setView(view) {
    switch (view) {
      case 'top':
        // 正俯视：Y轴向上，看向原点
        this.camera.eye = [0, 800, 0]
        this.camera.center = [0, 0, 0]
        this.camera.up = [0, 0, -1]  // 俯视时，Z轴向下为"上"
        break
      case 'side':
        // 侧视：从X轴方向看
        this.camera.eye = [600, 100, 0]
        this.camera.center = [0, 0, 0]
        this.camera.up = [0, 1, 0]
        break
      case 'angle':
      default:
        // 斜视：经典45度角
        this.camera.eye = [400, 400, 400]
        this.camera.center = [0, 0, 0]
        this.camera.up = [0, 1, 0]
    }
  }
}

module.exports = WebGLRenderer3D
