"""
台球识别 → 微信小程序 集成启动脚本
一键启动：server.js + billiard_system 离线处理/实时推送
"""

import os
import sys
import json
import time
import subprocess
import argparse
from pathlib import Path

BASE_DIR = Path(__file__).parent


def start_server():
    """启动 Node.js 中继服务器"""
    server_path = BASE_DIR / "server" / "server.js"
    if not server_path.exists():
        print(f"[错误] server.js 不存在: {server_path}")
        return None

    print("[启动] Node.js 中继服务器...")
    proc = subprocess.Popen(
        ["node", str(server_path)],
        cwd=str(BASE_DIR / "server"),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True
    )
    time.sleep(2)  # 等待服务器启动
    return proc


def process_video(video_path, output_dir, process_every=3, preview=False, game_type="auto",
                  init_frames=20, tracking_mode=False, use_yolo=False):
    """离线处理视频"""
    sys.path.insert(0, str(BASE_DIR / "billiard_system"))
    from billiard_system import BilliardRecognitionSystem

    system = BilliardRecognitionSystem(video_path, output_dir=output_dir, game_type=game_type,
                                       init_frames=init_frames, tracking_mode=tracking_mode,
                                       use_yolo=use_yolo)
    session = system.process(
        process_every_n_frames=process_every,
        show_preview=preview
    )

    # 导出小程序兼容格式
    mp_path = system.export_miniprogram_json()

    # 通过 HTTP 提交到 server.js
    print("\n[提交] 将识别结果发送到 server.js...")
    try:
        import urllib.request
        with open(mp_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        req = urllib.request.Request(
            "http://127.0.0.1:8081/api/detection-result",
            data=json.dumps(data).encode('utf-8'),
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        resp = urllib.request.urlopen(req, timeout=5)
        result = json.loads(resp.read().decode())
        print(f"  [提交成功] {result.get('message', '')}")
    except Exception as e:
        print(f"  [提交失败] {e}")
        print(f"  文件已保存到: {mp_path}")
        print(f"  可通过 HTTP 直接加载该文件")

    return session


def stream_video(video_path, server_host="127.0.0.1", server_port=8081,
                 process_every=3, preview=False, max_fps=15, game_type="auto",
                 init_frame_offset=0, init_frames=20, tracking_mode=False, use_yolo=False):
    """实时推送视频到小程序"""
    sys.path.insert(0, str(BASE_DIR / "billiard_system"))

    # 斯诺克模式：使用追踪系统（初始帧识别 + 光流追踪 + 红球编号）
    if game_type == "snooker":
        from snooker_tracker import SnookerTrackingSystem
        system = SnookerTrackingSystem(video_path, output_dir="output")
        system.stream_to_server(
            server_host=server_host,
            server_port=server_port,
            process_every_n_frames=process_every,
            show_preview=preview,
            max_fps=max_fps,
            init_frame_offset=init_frame_offset,
            init_frames=init_frames,
            tracking_mode=tracking_mode
        )
    else:
        from billiard_system import BilliardRecognitionSystem
        system = BilliardRecognitionSystem(video_path, output_dir="output", game_type=game_type,
                                           init_frames=init_frames, tracking_mode=tracking_mode,
                                           use_yolo=use_yolo)
        system.stream_to_server(
            server_host=server_host,
            server_port=server_port,
            process_every_n_frames=process_every,
            show_preview=preview,
            max_fps=max_fps
        )


def main():
    parser = argparse.ArgumentParser(
        description="台球识别 → 微信小程序 集成启动器",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
使用示例:
  # 离线处理 + 自动提交到小程序
  python run_integration.py video.mp4 --offline

  # 实时推送到小程序（自动检测玩法）
  python run_integration.py video.mp4 --stream

  # 斯诺克视频实时推送
  python run_integration.py snooker.mp4 --stream --game-type snooker

  # 中式八球视频实时推送（强制指定）
  python run_integration.py video.mp4 --stream --game-type chinese_eight

  # 只启动 server.js（手动连接）
  python run_integration.py --server-only

  # 完整流程：启动服务器 + 离线处理 + 提交
  python run_integration.py video.mp4 --offline --with-server
        """
    )
    parser.add_argument("video", nargs="?", help="输入视频文件路径")
    parser.add_argument("-o", "--output", default="output", help="输出目录")
    parser.add_argument("-n", "--every", type=int, default=2, help="处理间隔帧数")
    parser.add_argument("--offline", action="store_true", help="离线处理模式")
    parser.add_argument("--stream", action="store_true", help="实时推送模式")
    parser.add_argument("--with-server", action="store_true", help="自动启动 server.js")
    parser.add_argument("--server-only", action="store_true", help="只启动 server.js")
    parser.add_argument("--preview", action="store_true", help="显示预览窗口")
    parser.add_argument("--max-fps", type=float, default=15, help="实时推送最大帧率")
    parser.add_argument("--server-host", default="127.0.0.1", help="服务器地址")
    parser.add_argument("--server-port", type=int, default=8081, help="服务器端口")
    parser.add_argument("--game-type", default="auto", choices=["auto", "snooker", "chinese_eight"],
                       help="游戏类型: auto=自动检测, snooker=斯诺克, chinese_eight=中式八球 (默认: auto)")
    parser.add_argument("--init-frame", type=int, default=0,
                       help="初始帧偏移，跳过多余开头帧（斯诺克追踪模式专用，默认: 0）")
    parser.add_argument("--init-frames", type=int, default=20,
                       help="记忆追踪模式初始化帧数（默认: 20，推荐15-30以获得更稳定记忆）")
    parser.add_argument("--no-tracking", action="store_true",
                       help="禁用记忆追踪模式，每帧都做完整颜色识别")
    parser.add_argument("--yolo", action="store_true",
                       help="启用 YOLOv8 加速球体检测（需 pip install ultralytics）")

    args = parser.parse_args()

    # --- 只启动 server ---
    if args.server_only:
        print("=" * 60)
        print("  只启动 Node.js 中继服务器")
        print("  小程序连接: ws://localhost:8081")
        print("=" * 60)
        proc = start_server()
        if proc:
            print("\n服务器已启动，按 Ctrl+C 停止...")
            try:
                proc.wait()
            except KeyboardInterrupt:
                print("\n[停止] 关闭服务器...")
                proc.terminate()
        return

    # --- 需要视频文件 ---
    if not args.video or not os.path.exists(args.video):
        print("错误: 请提供有效的视频文件路径")
        parser.print_help()
        sys.exit(1)

    server_proc = None

    try:
        # --- 启动服务器 ---
        if args.with_server:
            server_proc = start_server()
            time.sleep(1)

        # --- 离线处理 ---
        if args.offline:
            process_video(
                args.video,
                output_dir=args.output,
                process_every=args.every,
                preview=args.preview,
                game_type=args.game_type,
                init_frames=args.init_frames,
                tracking_mode=not args.no_tracking,
                use_yolo=args.yolo
            )
            print("\n✅ 离线处理完成！")
            print("  小程序可通过以下方式加载:")
            print("  1. WebSocket 连接后自动接收")
            print(f"  2. HTTP 请求: GET http://{args.server_host}:{args.server_port}/api/latest-detection")
            print(f"  3. 下载 JSON 文件: {args.output}/miniprogram_data.json")

        # --- 实时推送 ---
        elif args.stream:
            stream_video(
                args.video,
                server_host=args.server_host,
                server_port=args.server_port,
                process_every=args.every,
                preview=args.preview,
                max_fps=args.max_fps,
                game_type=args.game_type,
                init_frame_offset=args.init_frame,
                init_frames=args.init_frames,
                tracking_mode=not args.no_tracking,
                use_yolo=args.yolo
            )

        else:
            print("请指定 --offline 或 --stream 模式")
            parser.print_help()

    except KeyboardInterrupt:
        print("\n[中断] 用户停止")
    finally:
        if server_proc:
            print("[停止] 关闭 server.js...")
            server_proc.terminate()
            server_proc.wait()


if __name__ == "__main__":
    main()
