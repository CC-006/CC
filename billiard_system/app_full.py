"""
台球识别系统 Web 服务 —— Flask API
支持：上传视频 → 后台处理 → 返回 JSON + 可视化视频
"""

import os
import sys
import json
import uuid
import threading
from pathlib import Path
from flask import (
    Flask, render_template, request, jsonify,
    send_from_directory, send_file
)

# 导入识别系统
from billiard_system import BilliardRecognitionSystem

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 500 * 1024 * 1024  # 500MB
app.config['UPLOAD_FOLDER'] = 'uploads'
app.config['OUTPUT_FOLDER'] = 'output'

# 任务状态存储
tasks = {}

os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
os.makedirs(app.config['OUTPUT_FOLDER'], exist_ok=True)


@app.route('/')
def index():
    return render_template('index_new.html')


@app.route('/api/upload', methods=['POST'])
def upload_video():
    """上传视频并开始处理"""
    if 'video' not in request.files:
        return jsonify({'error': '请上传视频文件'}), 400

    file = request.files['video']
    if file.filename == '':
        return jsonify({'error': '未选择文件'}), 400

    # 保存视频
    ext = Path(file.filename).suffix.lower()
    if ext not in ('.mp4', '.avi', '.mov', '.mkv', '.webm', '.flv'):
        return jsonify({'error': f'不支持的视频格式: {ext}'}), 400

    task_id = str(uuid.uuid4())[:8]
    filename = f"{task_id}{ext}"
    video_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    file.save(video_path)

    # 创建输出目录
    output_dir = os.path.join(app.config['OUTPUT_FOLDER'], task_id)

    # 每N帧参数
    process_every = int(request.form.get('every_n', 5))

    # 初始化任务状态
    tasks[task_id] = {
        'status': 'processing',
        'progress': 0,
        'video_path': video_path,
        'output_dir': output_dir,
        'result': None
    }

    # 异步处理
    thread = threading.Thread(
        target=_process_video,
        args=(task_id, video_path, output_dir, process_every),
        daemon=True
    )
    thread.start()

    return jsonify({
        'task_id': task_id,
        'status': 'processing',
        'message': '视频已上传，正在处理中...'
    })


@app.route('/api/status/<task_id>')
def task_status(task_id):
    """查询任务状态"""
    task = tasks.get(task_id)
    if not task:
        return jsonify({'error': '任务不存在'}), 404

    resp = {
        'task_id': task_id,
        'status': task['status'],
        'progress': task['progress']
    }

    if task['status'] == 'completed' and task.get('result'):
        resp['game_type'] = task['result'].get('game_type', 'unknown')
        resp['total_frames'] = task['result'].get('total_frames', 0)
        resp['duration_sec'] = task['result'].get('duration_sec', 0)

    if task['status'] == 'error':
        resp['error'] = task.get('error', '未知错误')

    return jsonify(resp)


@app.route('/api/result/<task_id>')
def get_result(task_id):
    """获取完整 JSON 结果"""
    task = tasks.get(task_id)
    if not task:
        return jsonify({'error': '任务不存在'}), 404
    if task['status'] != 'completed':
        return jsonify({'error': '任务尚未完成'}), 400

    result_path = os.path.join(task['output_dir'], 'recognition_summary.json')
    if os.path.exists(result_path):
        with open(result_path, 'r', encoding='utf-8') as f:
            return jsonify(json.load(f))

    return jsonify({'error': '结果文件不存在'}), 404


@app.route('/api/table/<task_id>')
def get_table_info(task_id):
    """获取球桌静态信息 JSON"""
    task = tasks.get(task_id)
    if not task:
        return jsonify({'error': '任务不存在'}), 404
    if task['status'] != 'completed':
        return jsonify({'error': '任务尚未完成'}), 400

    table_path = os.path.join(task['output_dir'], 'table_info.json')
    if os.path.exists(table_path):
        with open(table_path, 'r', encoding='utf-8') as f:
            return jsonify(json.load(f))

    return jsonify({'error': '球桌信息文件不存在'}), 404


@app.route('/api/video/<task_id>')
def get_video(task_id):
    """获取可视化输出视频"""
    task = tasks.get(task_id)
    if not task:
        return jsonify({'error': '任务不存在'}), 404

    video_path = os.path.join(task['output_dir'], 'annotated_output.mp4')
    if os.path.exists(video_path):
        return send_file(video_path, mimetype='video/mp4')

    return jsonify({'error': '视频文件不存在'}), 404


@app.route('/api/download/<task_id>/<filetype>')
def download_file(task_id, filetype):
    """下载结果文件"""
    task = tasks.get(task_id)
    if not task:
        return jsonify({'error': '任务不存在'}), 404

    file_map = {
        'summary': 'recognition_summary.json',
        'full': 'recognition_result.json',
        'table': 'table_info.json',
        'video': 'annotated_output.mp4',
        'miniprogram': 'miniprogram_data.json'
    }

    filename = file_map.get(filetype)
    if not filename:
        return jsonify({'error': '无效的文件类型'}), 400

    filepath = os.path.join(task['output_dir'], filename)
    if not os.path.exists(filepath):
        return jsonify({'error': '文件不存在'}), 404

    return send_file(filepath, as_attachment=True, download_name=filename)


@app.route('/api/miniprogram/<task_id>')
def get_miniprogram_json(task_id):
    """获取小程序兼容格式的 JSON 数据"""
    task = tasks.get(task_id)
    if not task:
        return jsonify({'error': '任务不存在'}), 404
    if task['status'] != 'completed':
        return jsonify({'error': '任务尚未完成'}), 400

    # 如果还没有生成小程序格式数据，则现在生成
    mp_path = os.path.join(task['output_dir'], 'miniprogram_data.json')
    if not os.path.exists(mp_path):
        try:
            # 重新构建识别系统来导出
            from billiard_system import BilliardRecognitionSystem
            system = BilliardRecognitionSystem(task['video_path'], output_dir=task['output_dir'])
            # 从已有结果重建 session
            result_path = os.path.join(task['output_dir'], 'recognition_result.json')
            if os.path.exists(result_path):
                with open(result_path, 'r', encoding='utf-8') as f:
                    result_data = json.load(f)
                # 从完整结果重建 frames
                from billiard_system import SessionResult, FrameResult
                session = SessionResult(
                    video_path=result_data.get('video_path', ''),
                    total_frames=result_data.get('total_frames', 0),
                    fps=result_data.get('fps', 20),
                    duration_sec=result_data.get('duration_sec', 0),
                    game_type=result_data.get('game_type', 'unknown')
                )
                for fr_data in result_data.get('frames', []):
                    fr = FrameResult(
                        frame_index=fr_data.get('frame_index', 0),
                        timestamp_sec=fr_data.get('timestamp_sec', 0),
                        game_type=fr_data.get('game_type', 'unknown'),
                        table_info=fr_data.get('table_info', {}),
                        balls=fr_data.get('balls', []),
                        pockets=fr_data.get('pockets', [])
                    )
                    session.frames.append(fr)
                system.session = session
                system.export_miniprogram_json(output_path=mp_path)
        except Exception as e:
            return jsonify({'error': f'生成小程序数据失败: {str(e)}'}), 500

    if os.path.exists(mp_path):
        with open(mp_path, 'r', encoding='utf-8') as f:
            return jsonify(json.load(f))

    return jsonify({'error': '小程序数据文件不存在'}), 404


def _process_video(task_id, video_path, output_dir, process_every):
    """后台处理视频"""
    try:
        system = BilliardRecognitionSystem(video_path, output_dir=output_dir)
        session = system.process(process_every_n_frames=process_every, show_preview=False)

        # 构建精简结果
        tasks[task_id]['result'] = {
            'game_type': session.game_type,
            'total_frames': session.total_frames,
            'fps': session.fps,
            'duration_sec': session.duration_sec,
            'processed_frames': len(session.frames)
        }
        tasks[task_id]['status'] = 'completed'
        tasks[task_id]['progress'] = 100

    except Exception as e:
        tasks[task_id]['status'] = 'error'
        tasks[task_id]['error'] = str(e)
        import traceback
        traceback.print_exc()


if __name__ == '__main__':
    print("\n" + "=" * 50)
    print("  台球识别系统 Web 服务")
    print("  访问 http://localhost:5000")
    print("=" * 50 + "\n")
    app.run(host='0.0.0.0', port=5000, debug=False)
