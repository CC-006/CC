/**
 * Three.js 远程加载版本 - 开发测试用
 * 生产环境建议使用本地文件
 */

class ThreeRemoteRenderer {
  constructor(canvas, options = {}) {
    this.canvas = canvas
    this.options = {
      fov: options.fov || 45,
      near: options.near || 0.1,
      far: options.far || 2000,
      ...options
    }
    this._ready = false
    this._queue = []
    this._init()
  }

  async _init() {
    console.log('[Three.js Remote] 初始化')

    // 尝试从本地加载
    try {
      const ThreeLib = require('./three.min.js')
      this._setup(ThreeLib.THREE || ThreeLib)
      return
    } catch (e) {
      console.log('[Three.js Remote] 本地加载失败，尝试CDN')
    }

    // CDN加载
    const that = this
    wx.request({
      url: 'https://cdn.jsdelivr.net/npm/three@0.128.0/build/three.min.js',
      success: (res) => {
        if (res.statusCode === 200) {
          try {
            const fn = new Function(res.data + '; return THREE;')
            const THREE = fn()
            that._setup(THREE)
          } catch (e) {
            console.error('[Three.js Remote] CDN加载执行失败:', e)
          }
        }
      },
      fail: (e) => {
        console.error('[Three.js Remote] CDN下载失败:', e)
      }
    })
  }

  _setup(THREE) {
    this.THREE = THREE
    const width = this.canvas.width
    const height = this.canvas.height

    this.renderer = new THREE.WebGLRenderer({
      canvas: this.canvas,
      antialias: true
    })
    this.renderer.setSize(width, height)
    this.renderer.setPixelRatio(wx.getSystemInfoSync().pixelRatio || 2)
    this.renderer.setClearColor(0x1a1a2e)

    this.scene = new THREE.Scene()
    this.camera = new THREE.PerspectiveCamera(
      this.options.fov, width / height,
      this.options.near, this.options.far
    )
    this.camera.position.set(400, 400, 400)
    this.camera.lookAt(0, 0, 0)

    this.tableWidth = 400
    this.tableHeight = 200
    this.ballRadius = 14

    this._createLights()
    this._createTable()
    this._createBalls()

    this._ready = true
    console.log('[Three.js Remote] 初始化完成')

    // 执行队列中的命令
    this._queue.forEach(fn => fn())
    this._queue = []
  }

  _whenReady(fn) {
    if (this._ready) {
      fn()
    } else {
      this._queue.push(fn)
    }
  }

  _createLights() {
    const THREE = this.THREE
    this.scene.add(new THREE.AmbientLight(0xffffff, 0.6))

    const main = new THREE.DirectionalLight(0xffffff, 0.8)
    main.position.set(200, 400, 200)
    this.scene.add(main)

    const fill = new THREE.DirectionalLight(0xffffff, 0.3)
    fill.position.set(-200, 200, -200)
    this.scene.add(fill)
  }

  _createTable() {
    const THREE = this.THREE
    const hw = this.tableWidth / 2
    const hh = this.tableHeight / 2

    // 桌面
    const table = new THREE.Mesh(
      new THREE.BoxGeometry(this.tableWidth, 8, this.tableHeight),
      new THREE.MeshPhongMaterial({ color: 0x2e7d32 })
    )
    table.position.y = -4
    this.scene.add(table)

    // 边框
    const borderMat = new THREE.MeshPhongMaterial({ color: 0x8d6e63 })
    const bw = hw - 30, bh = 15, bt = 12

    const borders = [
      [-hw/2-15-bw/2, bh/2, -hh-bt/2, bw, bh, bt],
      [hw/2+15+bw/2, bh/2, -hh-bt/2, bw, bh, bt],
      [-hw/2-15-bw/2, bh/2, hh+bt/2, bw, bh, bt],
      [hw/2+15+bw/2, bh/2, hh+bt/2, bw, bh, bt],
      [-hw-bt/2, bh/2, 0, bt, bh, this.tableHeight-60],
      [hw+bt/2, bh/2, 0, bt, bh, this.tableHeight-60]
    ]

    borders.forEach(([x, y, z, w, h, d]) => {
      const mesh = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), borderMat)
      mesh.position.set(x, y, z)
      this.scene.add(mesh)
    })

    // 袋口
    const pocketGeo = new THREE.CylinderGeometry(18, 18, 5, 32)
    const pocketMat = new THREE.MeshPhongMaterial({ color: 0x111111 })
    const pockets = [[-hw+5,-hh+5],[0,-hh-2],[hw-5,-hh+5],[-hw+5,hh-5],[0,hh+2],[hw-5,hh-5]]

    pockets.forEach(([x, z]) => {
      const p = new THREE.Mesh(pocketGeo, pocketMat)
      p.position.set(x, -2, z)
      this.scene.add(p)
    })
  }

  _createBalls() {
    const THREE = this.THREE
    const r = this.ballRadius
    const colors = [0xffffff,0xf1c40f,0x3498db,0xe74c3c,0x9b59b6,0xe67e22,0x27ae60,0x6b4423,0x111111]
    const ballGeo = new THREE.SphereGeometry(r, 32, 24)

    this.balls = []

    // 母球
    this.cueBall = new THREE.Mesh(ballGeo, new THREE.MeshPhongMaterial({ color: colors[0], shininess: 100 }))
    this.cueBall.position.set(-140, r, 0)
    this.scene.add(this.cueBall)
    this.balls.push(this.cueBall)

    // 彩球
    const startX = 100, spacing = r * 2.2
    let idx = 0
    for (let row = 0; row < 5; row++) {
      for (let col = 0; col <= row; col++) {
        const x = startX + row * spacing * 0.866
        const z = (col - row / 2) * spacing
        const ball = new THREE.Mesh(ballGeo, new THREE.MeshPhongMaterial({ color: colors[(idx%8)+1], shininess: 100 }))
        ball.position.set(x, r, z)
        this.scene.add(ball)
        this.balls.push(ball)
        idx++
      }
    }
  }

  setView(view) {
    this._whenReady(() => {
      switch (view) {
        case 'top': this.camera.position.set(0, 800, 0); this.camera.up.set(0, 0, -1); break
        case 'side': this.camera.position.set(600, 100, 0); this.camera.up.set(0, 1, 0); break
        default: this.camera.position.set(400, 400, 400); this.camera.up.set(0, 1, 0)
      }
      this.camera.lookAt(0, 0, 0)
    })
  }

  updateBallPosition(index, x, z) {
    this._whenReady(() => {
      if (this.balls[index]) {
        this.balls[index].position.set(x, this.ballRadius, z)
      }
    })
  }

  updateAllBalls(ballsData) {
    this._whenReady(() => {
      ballsData.forEach((ball, idx) => {
        if (this.balls[idx]) {
          this.balls[idx].position.set(ball.x, ball.pocketed ? -50 : this.ballRadius, ball.y)
        }
      })
    })
  }

  resetBalls() {
    this._whenReady(() => {
      this.balls.forEach(b => { this.scene.remove(b); b.geometry.dispose(); b.material.dispose() })
      this.balls = []
      this._createBalls()
    })
  }

  render() {
    if (!this._ready) return
    this.renderer.render(this.scene, this.camera)
  }

  dispose() {
    if (this.renderer) this.renderer.dispose()
  }
}

module.exports = ThreeRemoteRenderer
