// ws-demo.js - 外部程序连接指南页面
Page({
  data: {
    steps: [
      { num: '1', title: '启动WebSocket服务器', desc: '外部程序启动WebSocket服务，监听端口如8080' },
      { num: '2', title: '配置服务器地址', desc: '在小程序输入服务器IP和端口' },
      { num: '3', title: '建立连接', desc: '点击连接按钮，等待状态变为已连接' },
      { num: '4', title: '发送数据', desc: '外部程序每10ms发送一次JSON数据' }
    ],
    fields: [
      { key: 'id', val: '0=母球, 其他=彩球' },
      { key: 'color', val: '球颜色，如 #fff' },
      { key: 'x, y', val: '坐标 (宽800 x 高400)' },
      { key: 'vx, vy', val: '速度（可选）' },
      { key: 'spin', val: '-1=左塞, 0=无, 1=右塞' }
    ],
    params: [
      { label: '宽度', value: '800' },
      { label: '高度', value: '400' },
      { label: '球半径', value: '12' },
      { label: '袋口半径', value: '18' }
    ],
    pockets: ['(25, 25)', '(400, 10)', '(775, 25)', '(25, 375)', '(400, 390)', '(775, 375)']
  },

  onLoad() {
    console.log('ws-demo 页面加载')
  }
})
