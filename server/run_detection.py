"""
台球检测启动器 - 基于真实视频
运行此脚本开始检测 D:\CC\server\billiard.mp4
"""
import sys
import os

# 添加当前目录到路径
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from detector import BilliardDetector

if __name__ == '__main__':
    video_path = r"D:\CC\server\billiard.mp4"
    
    print("=" * 50)
    print("台球检测系统 - 视频模式")
    print("=" * 50)
    print(f"视频文件: {video_path}")
    print("按 'q' 退出")
    print("=" * 50)
    
    detector = BilliardDetector(video_path)
    
    try:
        for result in detector.run_video(video_path):
            # 每30帧打印一次状态
            if result['frame'] % 30 == 0:
                ball_count = len(result['balls'])
                print(f"帧 {result['frame']}: 检测到 {ball_count} 个球")
    except KeyboardInterrupt:
        print("\n检测已停止")
    except Exception as e:
        print(f"错误: {e}")