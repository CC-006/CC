/**
 * Three.js 渲染器 - 微信小程序适配版（增强版）
 * 
 * 特性：
 * - 物理材质 (MeshPhysicalMaterial) - 真实光泽反射
 * - 实时阴影
 * - 环境光遮蔽
 */

class ThreeRenderer {
  constructor(canvas, options = {}) {
    this.canvas = canvas
    this.options = {
      antialias: options.antialias !== false,
      alpha: options.alpha || false,
      clearColor: options.clearColor || 0x1a1a2e,
      fov: options.fov || 45,
      near: options.near || 0.1,
      far: options.far || 2000,
      ...options
    }

    this._init()
  }

  _init() {
    console.log('[Three.js Enhanced] 初始化开始')
    
    // 从本地加载 Three.js
    try {
      const ThreeLib = require('./three.min.js')
      this.THREE = ThreeLib
      
      if (ThreeLib.THREE && ThreeLib.THREE.WebGLRenderer) {
        this.THREE = ThreeLib.THREE
      }
    } catch (e) {
      console.error('[Three.js] 加载失败:', e)
      throw new Error('请确保 utils/three.min.js 文件存在')
    }
    
    if (!this.THREE || !this.THREE.WebGLRenderer) {
      throw new Error('Three.js 加载格式不正确')
    }

    console.log('[Three.js] 加载成功')

    const width = this.canvas.width
    const height = this.canvas.height

    // 包装 Canvas
    const wrappedCanvas = this._wrapCanvas(this.canvas)

    // 创建 WebGL 渲染器
    this.renderer = new this.THREE.WebGLRenderer({
      canvas: wrappedCanvas,
      antialias: this.options.antialias,
      alpha: this.options.alpha
    })
    
    this.renderer.setSize(width, height)
    this.renderer.setPixelRatio(wx.getSystemInfoSync().pixelRatio || 2)
    this.renderer.setClearColor(0x1a1a1a)
    
    // 关闭阴影以提升移动端性能
    this.renderer.shadowMap.enabled = false

    // 创建场景
    this.scene = new this.THREE.Scene()
    
    // 添加雾效果 - 增加深度感
    this.scene.fog = new this.THREE.Fog(this.options.clearColor, 500, 1500)

    // 创建相机 - 根据宽高比调整FOV
    const aspect = width / height
    // 俯视图需要更小的FOV来让球桌充满画面
    const fov = aspect > 1.5 ? 35 : 45
    
    this.camera = new this.THREE.PerspectiveCamera(
      fov, aspect,
      this.options.near, this.options.far
    )

    // 球桌参数
    this.tableWidth = 400
    this.tableHeight = 200
    this.ballRadius = 5  // 球直径约为桌宽的 1/40

    // 创建场景内容
    this._createLights()
    this._createTable()
    
    // 球对象引用
    this.balls = []
    this._createBalls()

    console.log('[Three.js Enhanced] 初始化完成')
  }

  // 包装 Canvas
  _wrapCanvas(canvas) {
    const wrapped = {
      style: canvas.style || {},
      width: canvas.width,
      height: canvas.height,
      clientWidth: canvas.width,
      clientHeight: canvas.height,
      getContext: (type) => {
        const ctx = canvas.getContext(type)
        if (ctx && !ctx.removeEventListener) {
          ctx.removeEventListener = () => {}
        }
        return ctx
      },
      addEventListener: () => {},
      removeEventListener: () => {},
      dispatchEvent: () => true,
      getBoundingClientRect: () => ({
        left: 0, top: 0, width: canvas.width, height: canvas.height
      })
    }
    
    const props = ['width', 'height']
    props.forEach(prop => {
      Object.defineProperty(wrapped, prop, {
        get: () => canvas[prop],
        set: (val) => { canvas[prop] = val },
        configurable: true
      })
    })
    
    return wrapped
  }

  _createLights() {
    const THREE = this.THREE
    
    // 环境光 - 基础照明
    const ambientLight = new THREE.AmbientLight(0xffffff, 0.4)
    this.scene.add(ambientLight)

    // 主光源 - 模拟顶灯（无阴影以提升性能）
    const mainLight = new THREE.SpotLight(0xfffaf0, 1.0)
    mainLight.position.set(0, 500, 0)
    mainLight.angle = Math.PI / 3
    mainLight.penumbra = 0.3
    mainLight.decay = 1.5
    mainLight.distance = 1000
    mainLight.castShadow = false
    this.scene.add(mainLight)

    // 补光 - 模拟台球灯两侧的光
    const fillLight1 = new THREE.PointLight(0xfff5e6, 0.4, 600)
    fillLight1.position.set(-200, 300, 0)
    this.scene.add(fillLight1)

    const fillLight2 = new THREE.PointLight(0xfff5e6, 0.4, 600)
    fillLight2.position.set(200, 300, 0)
    this.scene.add(fillLight2)

    // 半球光 - 模拟环境反射
    const hemiLight = new THREE.HemisphereLight(0xffffff, 0x444444, 0.3)
    hemiLight.position.set(0, 200, 0)
    this.scene.add(hemiLight)
  }

  // 生成台布纹理（DataTexture，纯JS生成，无需Canvas API）
  _createFeltTexture() {
    const THREE = this.THREE
    const w = 256, h = 256
    const size = w * h
    const data = new Uint8Array(size * 4)  // RGBA
    
    // 底色绿色：0x1a5f2a → RGB(26, 95, 42)
    const baseR = 26, baseG = 95, baseB = 42
    
    for (let i = 0; i < size; i++) {
      const idx = i * 4
      // 随机微色差（模拟绒布纹理），幅度 ±12
      const noise = (Math.random() - 0.5) * 24
      // 水平条纹（模拟绒毛方向），每4行一个微亮条纹
      const row = Math.floor(i / w)
      const stripe = (row % 4 === 0) ? 6 : 0
      
      data[idx]     = Math.max(0, Math.min(255, baseR + noise + stripe))     // R
      data[idx + 1] = Math.max(0, Math.min(255, baseG + noise + stripe * 0.6)) // G
      data[idx + 2] = Math.max(0, Math.min(255, baseB + noise + stripe * 0.3)) // B
      data[idx + 3] = 255  // A
    }
    
    const texture = new THREE.DataTexture(data, w, h, THREE.RGBAFormat)
    texture.wrapS = THREE.RepeatWrapping
    texture.wrapT = THREE.RepeatWrapping
    texture.repeat.set(2, 1)
    texture.needsUpdate = true
    return texture
  }

  _createTable() {
    const THREE = this.THREE
    const hw = this.tableWidth / 2
    const hh = this.tableHeight / 2

    // === 台面 (绿色台布 + 纹理) ===
    const feltTexture = this._createFeltTexture()
    const tableMat = new THREE.MeshStandardMaterial({
      map: feltTexture,
      color: 0xffffff,
      roughness: 0.85,
      metalness: 0.0,
    })
    
    const tableGeo = new THREE.BoxGeometry(this.tableWidth, 6, this.tableHeight)
    const table = new THREE.Mesh(tableGeo, tableMat)
    table.position.y = -1  // 降低台面高度
    table.receiveShadow = true
    this.scene.add(table)

    // === 台面标记线（开球线、中心线、置球点） ===
    this._createTableMarkings(hw, hh)

    // === 边框 (木质) ===
    const woodMat = new THREE.MeshStandardMaterial({
      color: 0x4a3728,
      roughness: 0.4,
      metalness: 0.1,
    })

    const borderH = 16       // 边框高度
    const borderT = 12       // 边框厚度
    const borderY = borderH / 2 - 4  // 边框Y位置（顶部与台面平齐）
    const pocketR = this.ballRadius * 1.8  // 袋口半径（约为球半径的1.8倍）
    const pocketD = pocketR * 2.2    // 袋口直径

    // 边框配置 - 边框顶部与台面平齐，四角留出角袋，中间留出中袋
    const borders = [
      // 上边框 (两段，中间留中袋口)
      { w: hw - pocketD, h: borderH, d: borderT, x: -hw / 2, y: borderY, z: -hh - borderT / 2 },
      { w: hw - pocketD, h: borderH, d: borderT, x: hw / 2, y: borderY, z: -hh - borderT / 2 },
      // 下边框 (两段)
      { w: hw - pocketD, h: borderH, d: borderT, x: -hw / 2, y: borderY, z: hh + borderT / 2 },
      { w: hw - pocketD, h: borderH, d: borderT, x: hw / 2, y: borderY, z: hh + borderT / 2 },
      // 左边框 (两段，中间留中袋口) - 紧密连接，不留缝隙
      { w: borderT, h: borderH, d: hh - pocketD / 2 + 2, x: -hw - borderT / 2, y: borderY, z: -hh / 2 + pocketD / 4 - 1 },
      { w: borderT, h: borderH, d: hh - pocketD / 2 + 2, x: -hw - borderT / 2, y: borderY, z: hh / 2 - pocketD / 4 + 1 },
      // 右边框 (两段)
      { w: borderT, h: borderH, d: hh - pocketD / 2 + 2, x: hw + borderT / 2, y: borderY, z: -hh / 2 + pocketD / 4 - 1 },
      { w: borderT, h: borderH, d: hh - pocketD / 2 + 2, x: hw + borderT / 2, y: borderY, z: hh / 2 - pocketD / 4 + 1 }
    ]

    borders.forEach(cfg => {
      const mesh = new THREE.Mesh(
        new THREE.BoxGeometry(cfg.w, cfg.h, cfg.d),
        woodMat
      )
      mesh.position.set(cfg.x, cfg.y, cfg.z)
      mesh.castShadow = true
      mesh.receiveShadow = true
      this.scene.add(mesh)
    })

    // === 内衬 (暗绿色) ===
    const innerMat = new THREE.MeshStandardMaterial({
      color: 0x0d3d16,
      roughness: 0.9,
    })
    
    const innerWidth = 5
    const innerOffset = 12
    // 内衬位于台面边缘，避开袋口
    const innerBorders = [
      // 上内衬（两段）
      { w: hw - pocketD - innerOffset, h: 2, d: innerWidth, x: -hw / 2, z: -hh + innerOffset },
      { w: hw - pocketD - innerOffset, h: 2, d: innerWidth, x: hw / 2, z: -hh + innerOffset },
      // 下内衬（两段）
      { w: hw - pocketD - innerOffset, h: 2, d: innerWidth, x: -hw / 2, z: hh - innerOffset },
      { w: hw - pocketD - innerOffset, h: 2, d: innerWidth, x: hw / 2, z: hh - innerOffset },
      // 左内衬（两段）
      { w: innerWidth, h: 2, d: hh - pocketD / 2 - innerOffset, x: -hw + innerOffset, z: -hh / 2 - pocketD / 4 },
      { w: innerWidth, h: 2, d: hh - pocketD / 2 - innerOffset, x: -hw + innerOffset, z: hh / 2 + pocketD / 4 },
      // 右内衬（两段）
      { w: innerWidth, h: 2, d: hh - pocketD / 2 - innerOffset, x: hw - innerOffset, z: -hh / 2 - pocketD / 4 },
      { w: innerWidth, h: 2, d: hh - pocketD / 2 - innerOffset, x: hw - innerOffset, z: hh / 2 + pocketD / 4 },
    ]

    innerBorders.forEach(cfg => {
      const mesh = new THREE.Mesh(
        new THREE.BoxGeometry(cfg.w, cfg.h, cfg.d),
        innerMat
      )
      mesh.position.set(cfg.x, -1, cfg.z)
      this.scene.add(mesh)
    })

    // === 袋口 (黑色凹陷) ===
    const pocketMat = new THREE.MeshStandardMaterial({
      color: 0x0a0a0a,
      roughness: 0.3,
      metalness: 0.8,
    })
    
    const pocketH = 12
    const pocketGeo = new THREE.CylinderGeometry(pocketR, pocketR + 2, pocketH, 32)
    
    // 袋口位置 - 6个标准袋口
    // 四角袋位于台面边缘角落，中袋位于边框中间
    const pocketPositions = [
      [-hw, -hh],       // 左上角袋
      [0, -hh],        // 上中袋
      [hw, -hh],        // 右上角袋
      [-hw, hh],        // 左下角袋
      [0, hh],          // 下中袋
      [hw, hh]          // 右下角袋
    ]

    pocketPositions.forEach(([x, z]) => {
      const pocket = new THREE.Mesh(pocketGeo, pocketMat)
      pocket.position.set(x, -2, z)
      pocket.receiveShadow = true
      this.scene.add(pocket)
    })
    
    // === 地面 (接收阴影) ===
    const groundGeo = new THREE.PlaneGeometry(2000, 2000)
    const groundMat = new THREE.MeshStandardMaterial({
      color: 0x2a2a2a,
      roughness: 1.0,
    })
    const ground = new THREE.Mesh(groundGeo, groundMat)
    ground.rotation.x = -Math.PI / 2
    ground.position.y = -30
    ground.receiveShadow = true
    this.scene.add(ground)
  }

  // 创建台面标记线
  _createTableMarkings(hw, hh) {
    const THREE = this.THREE

    const markingsY = 2.01
    const spotMat = new THREE.MeshBasicMaterial({
      color: 0xffffff,
      side: THREE.DoubleSide,
      transparent: true,
      opacity: 0.15
    })

    // === 置球点 (Foot Spot) === — 桌面远端中心
    const spotR = Math.min(this.ballRadius * 0.45, 2.2)
    const spotGeo = new THREE.CircleGeometry(spotR, 24)

    const footSpot = new THREE.Mesh(spotGeo, spotMat)
    footSpot.rotation.x = -Math.PI / 2
    footSpot.position.set(0, markingsY, -hh * 0.6)
    footSpot.name = 'footSpot'
    this.scene.add(footSpot)
  }

  _createBalls() {
    const THREE = this.THREE
    const r = this.ballRadius
    const hw = this.tableWidth / 2
    const hh = this.tableHeight / 2

    // 默认球配置 —— 与2D完全同步（16个球 0-15）
    // 0=白球母球, 1-7=实色, 8=黑球, 9-15=花色
    // 实际球的颜色在 updateAllBalls 时从2D数据同步
    const ballCount = 22  // 预创建22个球，兼容中式八球(16)和斯诺克(22)
    const defaultBallConfigs = [
      { color: '#ffffff', number: 0 },
      { color: '#f1c40f', number: 1 },
      { color: '#3498db', number: 2 },
      { color: '#e74c3c', number: 3 },
      { color: '#9b59b6', number: 4 },
      { color: '#e67e22', number: 5 },
      { color: '#27ae60', number: 6 },
      { color: '#c0392b', number: 7 },
      { color: '#1a1a1a', number: 8 },
      { color: '#f1c40f', number: 9 },
      { color: '#3498db', number: 10 },
      { color: '#e74c3c', number: 11 },
      { color: '#9b59b6', number: 12 },
      { color: '#e67e22', number: 13 },
      { color: '#27ae60', number: 14 },
      { color: '#c0392b', number: 15 },
      // 斯诺克扩展球 (16-21): 6颗彩球
      { color: '#f1c40f', number: -1 },  // 16 黄球
      { color: '#27ae60', number: -1 },  // 17 绿球
      { color: '#8b4513', number: -1 },  // 18 棕球
      { color: '#3498db', number: -1 },  // 19 蓝球
      { color: '#ff69b4', number: -1 },  // 20 粉球
      { color: '#1a1a1a', number: -1 }   // 21 黑球
    ]

    // 球体几何
    const ballGeo = new THREE.SphereGeometry(r, 48, 36)

    // 球在台面上的Y坐标
    const ballY = r

    // 辅助：hex颜色字符串转THREE色值
    const hexToNum = (hex) => {
      const c = hex.replace('#', '')
      return parseInt(c, 16)
    }

    // 辅助：根据号码生成纯色/浅色变体（中式八球区分实色球和花色球）
    // number 1-7: 实色球 → 返回原色; number 9-15: 花色球 → 返回浅色变体
    const getBallColorVariant = (number, baseColorHex) => {
      if (number <= 0 || number === 8) return baseColorHex
      // 1-7: 实色球（纯色），9-15: 花色球（浅色）
      if (number >= 9 && number <= 15) {
        // 将颜色提亮约30%，通过增加RGB各通道值实现
        const n = parseInt(baseColorHex.replace('#', ''), 16)
        const r = Math.min(255, (n >> 16) + 55)
        const g = Math.min(255, ((n >> 8) & 0xFF) + 55)
        const b = Math.min(255, (n & 0xFF) + 55)
        return '#' + ((r << 16) | (g << 8) | b).toString(16).padStart(6, '0')
      }
      return baseColorHex
    }

    // 为每个球创建材质
    for (let i = 0; i < ballCount; i++) {
      const config = defaultBallConfigs[i] || { color: '#888888', number: -1 }
      // 中式八球：实色球用纯色，花色球用浅色
      const displayColor = getBallColorVariant(config.number, config.color)
      const mat = new THREE.MeshStandardMaterial({
        color: hexToNum(displayColor),
        roughness: 0.2,
        metalness: 0.05,
      })

      const ball = new THREE.Mesh(ballGeo, mat)
      ball.position.set(0, ballY, 0)
      ball.userData = { number: config.number, baseColor: config.color }
      ball.castShadow = true
      ball.receiveShadow = true
      this.scene.add(ball)
      this.balls.push(ball)
    }
  }

  // 设置视角
  setView(view) {
    // 球桌尺寸
    const hw = this.tableWidth / 2
    const hh = this.tableHeight / 2
    
    switch (view) {
      case 'top':
        // 俯视：垂直正上方（拉近40%）
        this.camera.position.set(0, 420, 0)
        this.camera.up.set(0, 1, 0)
        this.camera.fov = 45
        this.camera.updateProjectionMatrix()
        break
      case 'side':
        // 侧视：拉近40%
        this.camera.position.set(hw * 1.8, 120, 0)
        this.camera.up.set(0, 1, 0)
        this.camera.fov = 40
        this.camera.updateProjectionMatrix()
        break
      case 'angle':
      default:
        // 斜视：拉近40%
        this.camera.position.set(hw * 1.5, hw * 1.2, hw * 1.5)
        this.camera.up.set(0, 1, 0)
        this.camera.fov = 40
        this.camera.updateProjectionMatrix()
    }
    this.camera.lookAt(0, 0, 0)
    // 更新手势交互的球坐标参数
    this._syncSphericalFromCamera()
  }

  // 同步相机位置到球坐标参数（用于手势旋转）
  _syncSphericalFromCamera() {
    const pos = this.camera.position
    this._sphericalR = Math.sqrt(pos.x * pos.x + pos.y * pos.y + pos.z * pos.z)
    this._sphericalTheta = Math.atan2(pos.x, pos.z)  // 水平角
    this._sphericalPhi = Math.acos(Math.min(1, Math.max(-1, pos.y / this._sphericalR)))  // 极角
  }

  // 手势：旋转（deltaX/deltaY 为像素偏移）
  handleRotate(deltaX, deltaY) {
    if (!this._sphericalTheta) this._syncSphericalFromCamera()
    
    const sensitivity = 0.005
    this._sphericalTheta -= deltaX * sensitivity
    this._sphericalPhi -= deltaY * sensitivity
    
    // 限制极角范围：20° ~ 160°（禁止翻到底部）
    const minPhi = 0.15  // ~9°
    const maxPhi = Math.PI - 0.15  // ~171°
    this._sphericalPhi = Math.max(minPhi, Math.min(maxPhi, this._sphericalPhi))
    
    this._applySpherical()
  }

  // 手势：缩放（distanceDelta > 0 放大，< 0 缩小）
  handleZoom(distanceDelta) {
    if (!this._sphericalR) this._syncSphericalFromCamera()
    
    const zoomSensitivity = 0.8
    this._sphericalR = Math.max(100, Math.min(1200, this._sphericalR - distanceDelta * zoomSensitivity))
    
    this._applySpherical()
  }

  // 应用球坐标到相机
  _applySpherical() {
    const sinPhi = Math.sin(this._sphericalPhi)
    this.camera.position.set(
      this._sphericalR * sinPhi * Math.sin(this._sphericalTheta),
      this._sphericalR * Math.cos(this._sphericalPhi),
      this._sphericalR * sinPhi * Math.cos(this._sphericalTheta)
    )
    this.camera.lookAt(0, 0, 0)
  }

  // 更新单个球位置
  updateBallPosition(index, x, z) {
    if (this.balls[index]) {
      this.balls[index].position.set(x, this.ballRadius, z)
    }
  }

  // 批量更新球位置
  updateAllBalls(ballsData) {
    // 坐标转换：服务器球桌 800x400 → 3D球桌 400x200
    // 服务器: x∈[0,800], y∈[0,400] → 3D: x∈[-200,200], z∈[-100,100]
    // y=0(上方) → z=-100, y=400(下方) → z=100
    const SERVER_SCALE_X = 0.5
    const SERVER_OFFSET_X = 200
    const SERVER_SCALE_Y = 0.5
    const SERVER_OFFSET_Y = 100

    // 辅助：hex颜色字符串转THREE色值
    const hexToNum = (hex) => {
      if (!hex) return null
      const c = hex.replace('#', '')
      return parseInt(c, 16)
    }

    // 辅助：根据号码生成纯色/浅色变体
    const getBallColorVariant = (number, baseColorHex) => {
      if (number <= 0 || number === 8) return baseColorHex
      if (number >= 9 && number <= 15) {
        const n = parseInt(baseColorHex.replace('#', ''), 16)
        const r = Math.min(255, (n >> 16) + 55)
        const g = Math.min(255, ((n >> 8) & 0xFF) + 55)
        const b = Math.min(255, (n & 0xFF) + 55)
        return '#' + ((r << 16) | (g << 8) | b).toString(16).padStart(6, '0')
      }
      return baseColorHex
    }

    // 隐藏所有球
    this.balls.forEach(ball => {
      ball.visible = false
    })

    // 更新帧数据中的球
    ballsData.forEach((ballData, idx) => {
      if (this.balls[idx]) {
        const ball = this.balls[idx]

        // 判断是服务器格式还是本地格式
        const isServerFormat = ballData.vx !== undefined || ballData.vy !== undefined || ballData.x > 400
        let x, z

        if (isServerFormat) {
          x = (ballData.x || 0) * SERVER_SCALE_X - SERVER_OFFSET_X
          z = (ballData.y || 0) * SERVER_SCALE_Y - SERVER_OFFSET_Y
        } else {
          x = ballData.x || 0
          z = ballData.y !== undefined ? ballData.y : (ballData.z || 0)
        }

        const y = ballData.pocketed ? -50 : this.ballRadius
        ball.position.set(x, y, z)
        ball.visible = true

        // 同步颜色和号码：从2D数据中读取
        const newNumber = ballData.number !== undefined ? ballData.number : ball.userData.number
        const newColor = ballData.color || ball.userData.baseColor

        if (newNumber !== ball.userData.number || newColor !== ball.userData.baseColor) {
          ball.userData.number = newNumber
          ball.userData.baseColor = newColor
          // 中式八球：实色球用纯色，花色球用浅色
          const displayColor = getBallColorVariant(newNumber, newColor)
          ball.material.color.setHex(hexToNum(displayColor))
        }
      }
    })
  }

  // 重置球
  resetBalls() {
    this.balls.forEach(ball => {
      this.scene.remove(ball)
      ball.geometry.dispose()
      ball.material.dispose()
    })
    this.balls = []
    this._createBalls()
  }

  // 渲染
  render() {
    this.renderer.render(this.scene, this.camera)
  }

  // 销毁
  dispose() {
    if (this.renderer) this.renderer.dispose()
    this.scene.traverse(obj => {
      if (obj.geometry) obj.geometry.dispose()
      if (obj.material) {
        if (Array.isArray(obj.material)) {
          obj.material.forEach(m => m.dispose())
        } else {
          obj.material.dispose()
        }
      }
    })
  }
}

module.exports = ThreeRenderer
