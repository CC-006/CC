"""
4K视频标定工具 - 获取正确的球桌角点坐标
"""
import cv2
import numpy as np
import sys

class CalibrationTool:
    def __init__(self, video_path):
        self.video_path = video_path
        self.corners = []
        self.frame = None
        self.h, self.w = 0, 0
        self.window_w, self.window_h = 1920, 1080
        self.scale_x = 1
        self.scale_y = 1
        
    def load_video(self):
        cap = cv2.VideoCapture(self.video_path)
        ret, self.frame = cap.read()
        cap.release()
        
        if not ret:
            print(f"无法读取视频: {self.video_path}")
            return False
        
        self.h, self.w = self.frame.shape[:2]
        self.scale_x = self.w / self.window_w
        self.scale_y = self.h / self.window_h
        print(f"视频尺寸: {self.w}x{self.h}")
        return True
        
    def mouse_callback(self, event, x, y, flags, param):
        if event == cv2.EVENT_LBUTTONDOWN:
            # 转换窗口坐标到原图坐标
            orig_x = int(x * self.scale_x)
            orig_y = int(y * self.scale_y)
            self.corners.append((orig_x, orig_y))
            print(f"角点 {len(self.corners)}: ({orig_x}, {orig_y})")
    
    def reset(self):
        self.corners = []
        print("已重置")
    
    def draw(self):
        # 清空显示
        display = self.frame.copy()
        
        # 缩小到窗口尺寸
        display = cv2.resize(display, (self.window_w, self.window_h))
        
        # 绘制已点击的点（缩放坐标）
        for i, (x, y) in enumerate(self.corners):
            sx, sy = int(x / self.scale_x), int(y / self.scale_y)
            cv2.circle(display, (sx, sy), 30, (0, 255, 0), -1)
            cv2.putText(display, str(i + 1), (sx + 40, sy + 40),
                       cv2.FONT_HERSHEY_SIMPLEX, 3, (0, 255, 0), 5)
        
        # 连接各点
        if len(self.corners) >= 2:
            for i in range(len(self.corners) - 1):
                sx1, sy1 = int(self.corners[i][0] / self.scale_x), int(self.corners[i][1] / self.scale_y)
                sx2, sy2 = int(self.corners[i+1][0] / self.scale_x), int(self.corners[i+1][1] / self.scale_y)
                cv2.line(display, (sx1, sy1), (sx2, sy2), (0, 255, 0), 5)
        
        if len(self.corners) == 4:
            sx1, sy1 = int(self.corners[3][0] / self.scale_x), int(self.corners[3][1] / self.scale_y)
            sx2, sy2 = int(self.corners[0][0] / self.scale_x), int(self.corners[0][1] / self.scale_y)
            cv2.line(display, (sx1, sy1), (sx2, sy2), (0, 255, 0), 5)
        
        # 提示信息
        if len(self.corners) < 4:
            text = f"请点击第 {len(self.corners)+1} 个角点"
        else:
            text = "标定完成！按 q 退出"
        cv2.putText(display, text, 
                   (self.window_w//4, self.window_h-80), 
                   cv2.FONT_HERSHEY_SIMPLEX, 1.5, (0, 255, 255), 3)
        
        # 操作提示
        cv2.putText(display, "r=重置  q=退出", 
                   (20, 50), 
                   cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 0), 2)
        
        return display
    
    def run(self):
        if not self.load_video():
            return None
        
        print("=" * 50)
        print("4K视频角点标定工具")
        print("=" * 50)
        print("请按顺序点击台球桌的4个角：")
        print("1. 左上角  2. 右上角")
        print("3. 右下角  4. 左下角")
        print("=" * 50)
        
        window_name = "4K Calibration"
        cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
        cv2.resizeWindow(window_name, self.window_w, self.window_h)
        cv2.setMouseCallback(window_name, self.mouse_callback)
        
        while True:
            display = self.draw()
            cv2.imshow(window_name, display)
            
            key = cv2.waitKey(1) & 0xFF
            if key == ord('q'):
                break
            elif key == ord('r'):
                self.reset()
        
        cv2.destroyAllWindows()
        
        if len(self.corners) == 4:
            print("\n" + "=" * 50)
            print("标定完成！")
            print("=" * 50)
            print("\n请将以下内容替换到代码中：")
            print("\n--- TABLE_CORNERS ---")
            print(f"TABLE_CORNERS = np.array([")
            print(f"    [{self.corners[0][0]}, {self.corners[0][1]}],    # 左上")
            print(f"    [{self.corners[1][0]}, {self.corners[1][1]}],   # 右上")
            print(f"    [{self.corners[2][0]}, {self.corners[2][1]}],  # 右下")
            print(f"    [{self.corners[3][0]}, {self.corners[3][1]}]    # 左下")
            print(f"], dtype=np.int32)")
            
            # 计算球桌尺寸
            width = max(self.corners[1][0], self.corners[2][0]) - min(self.corners[0][0], self.corners[3][0])
            height = max(self.corners[2][1], self.corners[3][1]) - min(self.corners[0][1], self.corners[1][1])
            print(f"\n--- TABLE_SIZE ---")
            print(f"TABLE_WIDTH = {width}")
            print(f"TABLE_HEIGHT = {height}")
            
            return self.corners
        
        return None

if __name__ == '__main__':
    video_path = r"D:\CC\server\billiard.mp4"
    tool = CalibrationTool(video_path)
    corners = tool.run()
