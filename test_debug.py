import cv2, sys, numpy as np
sys.path.insert(0, r'd:\CC\billiard_system')

cap = cv2.VideoCapture(r'd:\CC\2.mp4')
cap.set(cv2.CAP_PROP_POS_FRAMES, 2910)
ret, frame = cap.read()
hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)

# 分析 (436, 542) r=16
cx, cy, r = 436, 542, 16
y1, y2 = max(0, cy-r), min(frame.shape[0], cy+r)
x1, x2 = max(0, cx-r), min(frame.shape[1], cx+r)
roi = frame[y1:y2, x1:x2]
roi_hsv = hsv[y1:y2, x1:x2]
ball_h, ball_w = roi.shape[:2]
ball_cx, ball_cy = ball_w // 2, ball_h // 2
yy, xx = np.ogrid[:ball_h, :ball_w]
dist = np.sqrt((xx - ball_cx)**2 + (yy - ball_cy)**2)

# all_mask = dist <= r
all_mask = dist <= r
all_bgr = roi[all_mask]
print(f"all_mask pixels: {len(all_bgr)}")
print(f"all BGR median: B={np.median(all_bgr[:,0]):.0f} G={np.median(all_bgr[:,1]):.0f} R={np.median(all_bgr[:,2]):.0f}")

# center_mask = dist <= r*0.35 (中心区域)
center_mask = dist <= r * 0.35
center_bgr = roi[center_mask]
print(f"center BGR median: B={np.median(center_bgr[:,0]):.0f} G={np.median(center_bgr[:,1]):.0f} R={np.median(center_bgr[:,2]):.0f}")

# inner mask (r*0.80) 
inner_mask = dist <= r * 0.80
inner_bgr = roi[inner_mask]
print(f"inner80 BGR median: B={np.median(inner_bgr[:,0]):.0f} G={np.median(inner_bgr[:,1]):.0f} R={np.median(inner_bgr[:,2]):.0f}")

# 看看各区域的 G/R
ar = np.median(all_bgr[:,2]); ag = np.median(all_bgr[:,1])
cr = np.median(center_bgr[:,2]); cg = np.median(center_bgr[:,1])
ir = np.median(inner_bgr[:,2]); ig = np.median(inner_bgr[:,1])
print(f"\nG/R ratios: all={ag/max(ar,1):.2f} center={cg/max(cr,1):.2f} inner80={ig/max(ir,1):.2f}")

cap.release()
