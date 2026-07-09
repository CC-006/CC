"""
颜色标定工具 - 分析球样本，提取准确HSV范围
"""
import cv2
import numpy as np
from pathlib import Path

# 球样本文件路径（请替换为实际路径）
BALL_SAMPLES = {
    0:  r"C:\Users\86189\AppData\Local\Temp\image_1777464123954.png",   # 白色母球
    1:  r"C:\Users\86189\AppData\Local\Temp\image_1777464196554.png",   # 黄色
    2:  r"C:\Users\86189\AppData\Local\Temp\image_1777464236383.png",   # 蓝色
    3:  r"C:\Users\86189\AppData\Local\Temp\image_1777464256665.png",   # 红色
    4:  r"C:\Users\86189\AppData\Local\Temp\image_1777464291886.png",   # 紫色
    5:  r"C:\Users\86189\AppData\Local\Temp\image_1777464313520.png",   # 橙色
    6:  r"C:\Users\86189\AppData\Local\Temp\image_1777464340522.png",   # 绿色
    7:  r"C:\Users\86189\AppData\Local\Temp\image_1777464360173.png",   # 棕色
    8:  r"C:\Users\86189\AppData\Local\Temp\image_1777464391100.png",   # 黑色
    9:  r"C:\Users\86189\AppData\Local\Temp\image_1777464443798.png",   # 黄色条纹
    10: r"C:\Users\86189\AppData\Local\Temp\image_1777464472634.png",   # 蓝色条纹
    11: r"C:\Users\86189\AppData\Local\Temp\image_1777464507776.png",   # 红色条纹
    12: r"C:\Users\86189\AppData\Local\Temp\image_1777464542419.png",   # 紫色条纹
    13: r"C:\Users\86189\AppData\Local\Temp\image_1777464591090.png",   # 橙色条纹
    14: r"C:\Users\86189\AppData\Local\Temp\image_1777464632323.png",   # 绿色条纹
    15: r"C:\Users\86189\AppData\Local\Temp\image_1777464662642.png",   # 棕色条纹
}

BALL_NAMES = {
    0: '母球', 1: '1号黄', 2: '2号蓝', 3: '3号红', 4: '4号紫',
    5: '5号橙', 6: '6号绿', 7: '7号棕', 8: '8号黑',
    9: '9号黄条', 10: '10号蓝条', 11: '11号红条', 12: '12号紫条',
    13: '13号橙条', 14: '14号绿条', 15: '15号棕条'
}


def analyze_ball_color(image_path, ball_id):
    """分析单个球的颜色"""
    img = cv2.imread(image_path)
    if img is None:
        print(f"无法读取: {image_path}")
        return None
    
    # 转换为HSV
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    
    # 创建圆形掩码（排除边缘和背景）
    h, w = hsv.shape[:2]
    center = (w // 2, h // 2)
    radius = min(w, h) // 2 - 5
    
    mask = np.zeros((h, w), dtype=np.uint8)
    cv2.circle(mask, center, radius, 255, -1)
    
    # 排除绿色背景（桌布）
    # 绿色HSV范围
    green_lower = np.array([35, 40, 40])
    green_upper = np.array([85, 255, 255])
    green_mask = cv2.inRange(hsv, green_lower, green_upper)
    
    # 最终掩码 = 圆形 - 绿色
    final_mask = cv2.bitwise_and(mask, cv2.bitwise_not(green_mask))
    
    # 获取有效像素
    valid_pixels = hsv[final_mask > 0]
    
    if len(valid_pixels) < 10:
        print(f"  警告: {BALL_NAMES[ball_id]} 有效像素太少")
        return None
    
    # 统计HSV范围
    h_vals = valid_pixels[:, 0]
    s_vals = valid_pixels[:, 1]
    v_vals = valid_pixels[:, 2]
    
    # 计算统计值
    h_min, h_max = np.percentile(h_vals, [5, 95])
    s_min, s_max = np.percentile(s_vals, [5, 95])
    v_min, v_max = np.percentile(v_vals, [5, 95])
    
    # 处理色相环绕（红色）
    if h_max - h_min > 90:  # 跨越0/180边界
        h_vals_adjusted = np.where(h_vals < 90, h_vals + 180, h_vals)
        h_min, h_max = np.percentile(h_vals_adjusted, [5, 95])
        h_min = h_min % 180
        h_max = h_max % 180
    
    # 扩展范围增加容错
    h_range = (max(0, int(h_min) - 10), min(180, int(h_max) + 10))
    s_range = (max(0, int(s_min) - 20), min(255, int(s_max) + 20))
    v_range = (max(0, int(v_min) - 20), min(255, int(v_max) + 20))
    
    result = {
        'id': ball_id,
        'name': BALL_NAMES[ball_id],
        'hsv_range': ([h_range[0], s_range[0], v_range[0]], 
                      [h_range[1], s_range[1], v_range[1]]),
        'mean_hsv': (int(np.mean(h_vals)), int(np.mean(s_vals)), int(np.mean(v_vals))),
        'pixel_count': len(valid_pixels)
    }
    
    return result


def analyze_all_balls():
    """分析所有球样本"""
    results = {}
    
    print("=" * 60)
    print("球颜色标定分析")
    print("=" * 60)
    
    for ball_id, path in BALL_SAMPLES.items():
        print(f"\n分析 {BALL_NAMES[ball_id]}...")
        result = analyze_ball_color(path, ball_id)
        if result:
            results[ball_id] = result
            lower, upper = result['hsv_range']
            print(f"  HSV范围: H[{lower[0]:3d}-{upper[0]:3d}] S[{lower[1]:3d}-{upper[1]:3d}] V[{lower[2]:3d}-{upper[2]:3d}]")
            print(f"  平均HSV: {result['mean_hsv']}")
            print(f"  有效像素: {result['pixel_count']}")
    
    return results


def generate_config(results):
    """生成Python配置代码"""
    print("\n" + "=" * 60)
    print("生成的配置代码")
    print("=" * 60)
    
    print("\n# ========== 自动标定的球颜色配置 ==========")
    print("BALL_DEFS_CALIBRATED = {")
    
    for ball_id in sorted(results.keys()):
        result = results[ball_id]
        lower, upper = result['hsv_range']
        name = result['name']
        
        # 判断是否为条纹球
        is_stripe = ball_id >= 9
        base_id = ball_id - 8 if is_stripe else ball_id
        
        print(f"    {ball_id}: {{'name': '{name}', 'hsv': ({lower}, {upper}), 'stripe': {is_stripe}}},")
    
    print("}")
    
    # 生成简化版（只保留纯色球，条纹球通过检测判断）
    print("\n# ========== 简化版（纯色球 + 条纹检测） ==========")
    print("BALL_DEFS_SOLID = {")
    for ball_id in [0, 1, 2, 3, 4, 5, 6, 7, 8]:
        if ball_id in results:
            result = results[ball_id]
            lower, upper = result['hsv_range']
            print(f"    {ball_id}: {{'name': '{result['name']}', 'hsv': ({lower}, {upper})}},")
    print("}")


def visualize_results(results):
    """可视化分析结果"""
    # 创建HSV颜色分布图
    import matplotlib.pyplot as plt
    
    fig, axes = plt.subplots(4, 4, figsize=(16, 16))
    fig.suptitle('Ball Color HSV Analysis', fontsize=16)
    
    for idx, (ball_id, result) in enumerate(sorted(results.items())):
        row = idx // 4
        col = idx % 4
        ax = axes[row, col]
        
        # 读取原图
        img = cv2.imread(BALL_SAMPLES[ball_id])
        img_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        
        ax.imshow(img_rgb)
        ax.set_title(f"{result['name']}\nH:{result['hsv_range'][0][0]}-{result['hsv_range'][1][0]}")
        ax.axis('off')
    
    plt.tight_layout()
    plt.savefig('D:/CC/server/ball_color_analysis.png', dpi=150)
    print("\n可视化结果已保存到: D:/CC/server/ball_color_analysis.png")
    plt.close()


def main():
    results = analyze_all_balls()
    
    if results:
        generate_config(results)
        
        # 尝试可视化
        try:
            visualize_results(results)
        except Exception as e:
            print(f"可视化失败: {e}")
        
        # 保存到文件
        output_file = 'D:/CC/server/calibrated_colors.py'
        with open(output_file, 'w', encoding='utf-8') as f:
            f.write("# 自动标定的球颜色配置\n")
            f.write("# 生成时间: " + __import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M:%S') + "\n\n")
            f.write("BALL_DEFS_CALIBRATED = {\n")
            for ball_id in sorted(results.keys()):
                result = results[ball_id]
                lower, upper = result['hsv_range']
                is_stripe = ball_id >= 9
                f.write(f"    {ball_id}: {{'name': '{result['name']}', 'hsv': ({lower}, {upper}), 'stripe': {is_stripe}}},\n")
            f.write("}\n")
        
        print(f"\n配置已保存到: {output_file}")
    else:
        print("分析失败，请检查图片路径")


if __name__ == '__main__':
    main()
