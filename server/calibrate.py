"""
标定工具 - 用于获取台球桌4个角点坐标
"""
import cv2
import sys

def click_and_crop(event, x, y, flags, param):
    """鼠标点击获取坐标"""
    if event == cv2.EVENT_LBUTTONDOWN:
        param.append((x, y))
        print(f"角点 {len(param)}: ({x}, {y})")

if __name__ == '__main__':
    if len(sys.argv) < 2:
        print("用法: python calibrate.py <视频文件路径>")
        sys.exit(1)

    video_path = sys.argv[1]
    cap = cv2.VideoCapture(video_path)

    # 读取第一帧
    ret, frame = cap.read()
    if not ret:
        print("无法读取视频")
        sys.exit(1)

    print("=" * 50)
    print("台球桌角点标定工具")
    print("=" * 50)
    print("请按顺序点击台球桌的4个角：")
    print("1. 左上角")
    print("2. 右上角")
    print("3. 右下角")
    print("4. 左下角")
    print("按 'r' 重新开始，按 'q' 退出")
    print("=" * 50)

    corners = []

    # 复制帧用于显示
    display = frame.copy()
    window_name = "Calibration - Click 4 Corners"
    cv2.namedWindow(window_name)
    cv2.setMouseCallback(window_name, click_and_crop, corners)

    while True:
        display = frame.copy()

        # 画出已点击的点
        for i, (x, y) in enumerate(corners):
            cv2.circle(display, (x, y), 5, (0, 255, 0), -1)
            cv2.putText(display, str(i + 1), (x + 10, y + 10),
                       cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)

        # 连接各点
        if len(corners) >= 2:
            for i in range(len(corners) - 1):
                cv2.line(display, corners[i], corners[i + 1], (0, 255, 0), 2)
        if len(corners) == 4:
            cv2.line(display, corners[3], corners[0], (0, 255, 0), 2)
            # 填充区域
            pts = [[corners[0]], [corners[1]], [corners[2]], [corners[3]]]
            cv2.fillPoly(display, [pts], (0, 100, 0))

        cv2.imshow(window_name, display)

        key = cv2.waitKey(1) & 0xFF
        if key == ord('q'):
            break
        elif key == ord('r'):
            corners = []
            print("重新开始...")

    cap.release()
    cv2.destroyAllWindows()

    if len(corners) == 4:
        print("\n" + "=" * 50)
        print("标定完成！请将以下坐标添加到 detector.py:")
        print("=" * 50)
        print(f"\nself.table_corners = [")
        print(f"    [{corners[0][0]}, {corners[0][1]}],  # 左上")
        print(f"    [{corners[1][0]}, {corners[1][1]}],  # 右上")
        print(f"    [{corners[2][0]}, {corners[2][1]}],  # 右下")
        print(f"    [{corners[3][0]}, {corners[3][1]}],  # 左下")
        print(f"]")
        print("\n添加到 detector.py 第44-46行附近")
