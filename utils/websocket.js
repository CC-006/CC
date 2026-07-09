/**
 * WebSocket 服务封装
 * 用于微信小程序的WebSocket连接管理
 */

class WsService {
  constructor(url, callbacks = {}) {
    this.url = url
    this.callbacks = callbacks
    this.socketTask = null
    this._isConnected = false
    this._reconnectTimer = null
    this._heartbeatTimer = null
    this._heartbeatInterval = 30000 // 30秒心跳
    this._reconnectDelay = 3000 // 3秒重连延迟
    this._maxReconnectAttempts = 5
    this._reconnectAttempts = 0
  }

  /**
   * 连接WebSocket服务器
   */
  connect() {
    if (this.socketTask) {
      console.warn('[WsService] 已有连接存在')
      return
    }

    console.log(`[WsService] 正在连接: ${this.url}`)

    this.socketTask = wx.connectSocket({
      url: this.url,
      success: () => {
        console.log('[WsService] 连接请求已发送')
      },
      fail: (err) => {
        console.error('[WsService] 连接失败:', err)
        this._handleError(err)
        if (this.callbacks.onError) {
          this.callbacks.onError(err)
        }
      }
    })

    // 监听连接打开
    this.socketTask.onOpen(() => {
      console.log('[WsService] 连接已打开')
      this._isConnected = true
      this._reconnectAttempts = 0
      this._startHeartbeat()
      if (this.callbacks.onOpen) {
        this.callbacks.onOpen()
      }
    })

    // 监听消息
    this.socketTask.onMessage((res) => {
      // console.log('[WsService] 收到消息:', res.data)
      if (this.callbacks.onMessage) {
        this.callbacks.onMessage(res.data)
      }
    })

    // 监听连接关闭
    this.socketTask.onClose((res) => {
      console.log('[WsService] 连接已关闭:', res)
      this._isConnected = false
      this._stopHeartbeat()
      if (this.callbacks.onClose) {
        this.callbacks.onClose(res)
      }
      this.socketTask = null
      this._tryReconnect()
    })

    // 监听错误
    this.socketTask.onError((err) => {
      console.error('[WsService] WebSocket错误:', err)
      this._isConnected = false
      if (this.callbacks.onError) {
        this.callbacks.onError(err)
      }
    })
  }

  /**
   * 发送消息
   * @param {Object|string} data 要发送的数据
   */
  send(data) {
    if (!this.socketTask || !this._isConnected) {
      console.warn('[WsService] 未连接，无法发送消息')
      return false
    }

    try {
      const message = typeof data === 'string' ? data : JSON.stringify(data)
      this.socketTask.send({
        data: message,
        success: () => {
          // console.log('[WsService] 消息发送成功:', message.substring(0, 100))
        },
        fail: (err) => {
          console.error('[WsService] 消息发送失败:', err)
        }
      })
      return true
    } catch (e) {
      console.error('[WsService] 发送消息异常:', e)
      return false
    }
  }

  /**
   * 关闭连接
   */
  close() {
    console.log('[WsService] 主动关闭连接')
    this._stopHeartbeat()
    this._clearReconnect()
    
    if (this.socketTask) {
      wx.closeSocket()
      this.socketTask = null
    }
    this._isConnected = false
  }

  /**
   * 是否已连接
   */
  isConnected() {
    return this._isConnected
  }

  /**
   * 获取当前URL
   */
  getUrl() {
    return this.url
  }

  // ==================== 私有方法 ====================

  /**
   * 启动心跳
   */
  _startHeartbeat() {
    this._stopHeartbeat()
    this._heartbeatTimer = setInterval(() => {
      if (this._isConnected) {
        this.send({ type: 'ping', timestamp: Date.now() })
      }
    }, this._heartbeatInterval)
  }

  /**
   * 停止心跳
   */
  _stopHeartbeat() {
    if (this._heartbeatTimer) {
      clearInterval(this._heartbeatTimer)
      this._heartbeatTimer = null
    }
  }

  /**
   * 尝试重连
   */
  _tryReconnect() {
    if (this._reconnectAttempts >= this._maxReconnectAttempts) {
      console.log('[WsService] 达到最大重连次数，停止重连')
      return
    }

    this._reconnectAttempts++
    console.log(`[WsService] ${this._reconnectDelay/1000}秒后尝试第${this._reconnectAttempts}次重连...`)

    this._reconnectTimer = setTimeout(() => {
      console.log(`[WsService] 开始第${this._reconnectAttempts}次重连`)
      this.connect()
    }, this._reconnectDelay)
  }

  /**
   * 清除重连定时器
   */
  _clearReconnect() {
    if (this._reconnectTimer) {
      clearTimeout(this._reconnectTimer)
      this._reconnectTimer = null
    }
  }

  /**
   * 处理错误
   */
  _handleError(err) {
    if (err && err.errMsg) {
      if (err.errMsg.includes('url')) {
        console.error('[WsService] URL格式错误')
      } else if (err.errMsg.includes('not found')) {
        console.error('[WsService] 页面未找到')
      }
    }
  }
}

module.exports = WsService
