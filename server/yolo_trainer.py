"""
YOLO台球检测 - 完整方案
包含数据准备、模型训练和检测
"""
import cv2
import numpy as np
import os
from pathlib import Path

# ========== 配置 ==========
TEMPLATE_PATHS = {
    0:  r"C:\Users\86189\AppData\Local\Temp\image_1777464123954.png",
    1:  r"C:\Users\86189\AppData\Local\Temp\image_1777464196554.png",
    2:  r"C:\Users\86189\AppData\Local\Temp\image_1777464236383.png",
    3:  r"C:\Users\86189\AppData\Local\Temp\image_1777464256665.png",
    4:  r"C:\Users\86189\AppData\Local\Temp\image_1777464291886.png",
    5:  r"C:\Users\86189\AppData\Local\Temp\image_1777464313520.png",
    6:  r"C:\Users\86189\AppData\Local\Temp\image_1777464340522.png",
    7:  r"C:\Users\86189\AppData\Local\Temp\image_1777464360173.png",
    8:  r"C:\Users\86189\AppData\Local\Temp\image_1777464391100.png",
    9:  r"C:\Users\86189\AppData\Local\Temp\image_1777464443798.png",
    10: r"C:\Users\86189\AppData\Local\Temp\image_1777464472634.png",
    11: r"C:\Users\86189\AppData\Local\Temp\image_1777464507776.png",
    12: r"C:\Users\86189\AppData\Local\Temp\image_1777464542419.png",
    13: r"C:\Users\86189\AppData\Local\Temp\image_1777464591090.png",
    14: r"C:\Users\86189\AppData\Local\Temp\image_1777464632323.png",
    15: r"C:\Users\86189\AppData\Local\Temp\image_1777464662642.png",
}

BALL_NAMES = {
    0: 'cue', 1: 'yellow', 2: 'blue', 3: 'red', 4: 'purple',
    5: 'orange', 6: 'green', 7: 'brown', 8: 'black',
    9: 'yellow_stripe', 10: 'blue_stripe', 11: 'red_stripe',
    12: 'purple_stripe', 13: 'orange_stripe', 14: 'green_stripe',
    15: 'brown_stripe'
}


def prepare_yolo_dataset():
    """
    准备YOLO训练数据集
    从用户提供的球截图生成训练数据
    """
    dataset_dir = Path('D:/CC/server/yolo_dataset')
    images_dir = dataset_dir / 'images'
    labels_dir = dataset_dir / 'labels'
    
    # 创建目录
    for split in ['train', 'val']:
        (images_dir / split).mkdir(parents=True, exist_ok=True)
        (labels_dir / split).mkdir(parents=True, exist_ok=True)
    
    print("准备YOLO数据集...")
    
    # 生成合成训练图像
    for ball_id, img_path in TEMPLATE_PATHS.items():
        if not os.path.exists(img_path):
            print(f"  警告: 找不到 {img_path}")
            continue
        
        template = cv2.imread(img_path)
        if template is None:
            continue
        
        h, w = template.shape[:2]
        
        # 生成多个变换版本 (模拟不同角度/光照)
        for i in range(20):  # 每个球生成20个样本
            # 随机变换
            scale = 0.8 + np.random.random() * 0.4
            angle = np.random.uniform(-30, 30)
            brightness = 0.7 + np.random.random() * 0.6
            
            # 旋转和缩放
            M = cv2.getRotationMatrix2D((w/2, h/2), angle, scale)
            rotated = cv2.warpAffine(template, M, (w, h))
            
            # 亮度调整
            rotated = np.clip(rotated * brightness, 0, 255).astype(np.uint8)
            
            # 创建背景 (绿色桌布)
            bg = np.full((h+40, w+40, 3), (30, 100, 30), dtype=np.uint8)
            
            # 放置球到背景
            y_off, x_off = 20, 20
            roi = bg[y_off:y_off+h, x_off:x_off+w]
            mask = cv2.cvtColor(rotated, cv2.COLOR_BGR2GRAY)
            _, mask = cv2.threshold(mask, 10, 255, cv2.THRESH_BINARY)
            mask = cv2.medianBlur(mask, 5)
            
            try:
                fg = cv2.bitwise_and(rotated, rotated, mask=mask)
                bg_mask = cv2.bitwise_not(mask)
                bg_part = cv2.bitwise_and(roi, roi, mask=bg_mask)
                combined = cv2.add(fg, bg_part)
                bg[y_off:y_off+h, x_off:x_off+w] = combined
            except:
                bg[y_off:y_off+h, x_off:x_off+w] = rotated
            
            # 保存图像
            split = 'train' if i < 16 else 'val'
            img_name = f"{BALL_NAMES[ball_id]}_{i}.png"
            cv2.imwrite(str(images_dir / split / img_name), bg)
            
            # 生成标签 (YOLO格式: class x_center y_center width height)
            label_name = f"{BALL_NAMES[ball_id]}_{i}.txt"
            cx, cy = (x_off + w/2) / (w+40), (y_off + h/2) / (h+40)
            bw, bh = w / (w+40), h / (h+40)
            
            with open(labels_dir / split / label_name, 'w') as f:
                f.write(f"{ball_id} {cx:.6f} {cy:.6f} {bw:.6f} {bh:.6f}")
        
        print(f"  {ball_id}号 ({BALL_NAMES[ball_id]}) 已处理")
    
    # 创建数据集配置
    yaml_content = f"""
path: {dataset_dir}
train: images/train
val: images/val

nc: 16
names: {list(BALL_NAMES.values())}
"""
    
    with open(dataset_dir / 'dataset.yaml', 'w') as f:
        f.write(yaml_content)
    
    print(f"\n数据集已准备完成: {dataset_dir}")
    print(f"请运行以下命令训练YOLO模型:")
    print(f"  yolo detect train data={dataset_dir}/dataset.yaml model=yolov8n.pt epochs=50")


def train_yolo_model():
    """训练YOLO模型"""
    try:
        from ultralytics import YOLO
    except ImportError:
        print("错误: 请先安装 ultralytics")
        print("  pip install ultralytics")
        return None
    
    dataset_yaml = 'D:/CC/server/yolo_dataset/dataset.yaml'
    
    if not Path(dataset_yaml).exists():
        prepare_yolo_dataset()
    
    print("开始训练YOLO模型...")
    model = YOLO('yolov8n.pt')
    
    results = model.train(
        data=dataset_yaml,
        epochs=50,
        imgsz=320,
        batch=8,
        name='billiard_balls',
        patience=10,
        save=True
    )
    
    return model


def detect_with_yolo(model_path='yolo_dataset/train/weights/best.pt'):
    """使用YOLO模型检测"""
    try:
        from ultralytics import YOLO
    except ImportError:
        print("错误: 请先安装 ultralytics")
        return None
    
    TABLE_CORNERS = np.array([
        [1237, 165], [2597, 173], [3638, 1694], [13, 1655]
    ], dtype=np.int32)
    
    BALL_COLORS = {
        0: (255, 255, 255), 1: (0, 255, 255), 2: (255, 0, 0), 3: (0, 0, 255),
        4: (128, 0, 128), 5: (0, 165, 255), 6: (0, 255, 0), 7: (42, 42, 165),
        8: (0, 0, 0), 9: (0, 255, 255), 10: (255, 0, 0), 11: (0, 0, 255),
        12: (128, 0, 128), 13: (0, 165, 255), 14: (0, 255, 0), 15: (42, 42, 165)
    }
    
    if not Path(model_path).exists():
        print(f"模型文件不存在: {model_path}")
        return None
    
    model = YOLO(model_path)
    
    video_path = r"D:\CC\server\billiard.mp4"
    cap = cv2.VideoCapture(video_path)
    
    print("=" * 50)
    print("YOLO台球检测")
    print("=" * 50)
    
    import time
    frame_count = 0
    fps_start_time = time.time()
    fps = 0
    
    cv2.namedWindow('YOLO Billiard Detection', cv2.WINDOW_NORMAL)
    
    while True:
        ret, frame = cap.read()
        if not ret:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ret, frame = cap.read()
            if not ret:
                break
        
        frame_count += 1
        
        if frame_count % 30 == 0:
            elapsed = time.time() - fps_start_time
            fps = 30 / elapsed if elapsed > 0 else 0
            fps_start_time = time.time()
        
        display = frame.copy()
        cv2.polylines(display, [TABLE_CORNERS], True, (0, 255, 0), 3)
        
        # YOLO检测
        results = model(frame, verbose=False, conf=0.5)
        
        balls = []
        for result in results:
            boxes = result.boxes
            if boxes is None:
                continue
            
            for box in boxes:
                x1, y1, x2, y2 = box.xyxy[0].cpu().numpy()
                cls_id = int(box.cls[0])
                conf = float(box.conf[0])
                
                cx, cy = int((x1 + x2) / 2), int((y1 + y2) / 2)
                
                if cv2.pointPolygonTest(TABLE_CORNERS.astype(np.float32), (cx, cy), False) < 0:
                    continue
                
                color = BALL_COLORS.get(cls_id, (0, 255, 0))
                r = int(max(x2 - x1, y2 - y1) / 2)
                
                cv2.circle(display, (cx, cy), r, color, 2)
                cv2.putText(display, f"{cls_id}", (cx-10, cy+5),
                           cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
                cv2.putText(display, f"{conf:.0%}", (cx-20, cy-r-5),
                           cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 255), 1)
                
                balls.append({'id': cls_id, 'x': cx, 'y': cy})
        
        cv2.putText(display, f"帧: {frame_count} | 球数: {len(balls)} | FPS: {fps:.1f}",
                   (10, 40), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)
        
        cv2.imshow('YOLO Billiard Detection', display)
        
        key = cv2.waitKey(1) & 0xFF
        if key == ord('q'):
            break
        elif key == ord('s'):
            cv2.imwrite(f'D:/CC/server/yolo_detect_{frame_count}.png', display)
            print("截图已保存")
    
    cap.release()
    cv2.destroyAllWindows()


if __name__ == '__main__':
    import sys
    
    if len(sys.argv) < 2:
        print("YOLO台球检测方案")
        print("用法:")
        print("  python yolo_trainer.py prepare  - 准备数据集")
        print("  python yolo_trainer.py train     - 训练模型")
        print("  python yolo_trainer.py detect    - 使用模型检测")
        print("\n或者直接运行脚本进行完整流程")
        print()
        
        # 检查是否已有模型
        model_path = 'D:/CC/server/yolo_dataset/train/weights/best.pt'
        if Path(model_path).exists():
            print(f"发现已训练的模型: {model_path}")
            detect_with_yolo(model_path)
        else:
            # 先准备数据
            prepare_yolo_dataset()
    else:
        cmd = sys.argv[1]
        if cmd == 'prepare':
            prepare_yolo_dataset()
        elif cmd == 'train':
            train_yolo_model()
        elif cmd == 'detect':
            detect_with_yolo()
