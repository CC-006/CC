Page({
  data: {
    switchValue: false,
    clickCount: 0,
    hasCloud: false
  },

  onLoad() {
    this.setData({
      hasCloud: !!wx.cloud
    })
  },

  handleSwitchChange(e) {
    console.log('开关变化:', e.detail.value)
    this.setData({
      switchValue: e.detail.value
    })
  },

  handleClick() {
    console.log('按钮被点击')
    this.setData({
      clickCount: this.data.clickCount + 1
    })
  }
})
