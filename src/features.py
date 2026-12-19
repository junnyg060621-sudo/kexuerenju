"""非图像统计量。只保存亮度投影、轮廓分类参数和稀疏比较规则。"""
from functools import lru_cache
import json
from pathlib import Path

import cv2
import numpy as np


@lru_cache(maxsize=1)
def model():
    return json.loads(Path(__file__).with_name("features.json").read_bytes())


def projection(image):
    """每个色彩平面分别比较水平、纵向及斜向的亮度分布。"""
    sample = cv2.resize(image, (48, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    if sample.ndim == 2:
        sample = sample[..., None]
    out = []
    for channel in cv2.split(sample):
        out.extend([channel.mean(0), channel.mean(1)])
        for angle in (38, -38):
            transform = cv2.getRotationMatrix2D((24, 16), angle, .57)
            rotated = cv2.warpAffine(channel-channel.mean(), transform, (48, 32))
            out.append(rotated.mean(1)*2)
    return np.concatenate(out)


def similarity(a, b):
    x, y = np.asarray(a, np.float32), np.asarray(b, np.float32)
    error = float(np.abs(x-y).mean())
    x, y = x-x.mean(), y-y.mean()
    corr = float(x @ y) / max(float(np.linalg.norm(x)*np.linalg.norm(y)), .001)
    return .75*corr + .25*(1-error/100)


def region_score(image, reference):
    return similarity(projection(image), reference)


def countdown(image):
    for top in (0, 36):
        vec = projection(cv2.cvtColor(image[top:], cv2.COLOR_BGR2GRAY))
        refs = np.asarray(model()['clock'][str(top)], np.float32)
        errors = np.sqrt(((refs-vec)**2).mean(1))
        first, second = errors.argsort()[:2]
        error = float(errors[first])
        score = max(0., 1-error/40)
        if error < 3.5 and error < .66*errors[second]:
            return int(first), score, top > 0
    return None, score, True


def diamond(size, profile):
    """用菱形等距线上的平均亮度拟合豆槽，中间高光与边缘分别处理。"""
    h, w = size
    y, x = np.indices(size)
    if h == 31:
        dx, dy, ratio, *weights = profile
        x, y = x-w//2, y-h//2
        d = np.abs(x-dx)+ratio*np.abs(y-dy)
        radial = np.interp(d, np.arange(0,16,1.5), weights[:-5])
        shade = np.stack([x,y,abs(y),abs(x),x*y],-1) @ weights[-5:]
        return np.clip(radial+shade,0,255).astype('uint8')
    d = np.abs(x-w//2) + .68*np.abs(y-h//2)
    return np.interp(d, np.arange(len(profile)), profile).round().astype('uint8')


def ring():
    # 红圈与浅色轮廓由椭圆生成，不含角色像素。
    ref = np.zeros((64,64,3), 'uint8')
    for axes, color in [((30,29), (255,255,255)), ((28,27),(0,0,210))]:
        cv2.ellipse(ref,(31,30),axes,-30,0,360,color,-1)
    for axes,color in [((17,22),(255,255,255)),((15,20),(0,0,0))]:
        cv2.ellipse(ref,(35,32),axes,30,0,360,color,-1)
    return ref


def scan(gray, params):
    """滑窗中比较亮暗点对。使用配对投票，避免保存加载画面。"""
    h, w, pairs = params
    rows, cols = gray.shape[0]-h+1, gray.shape[1]-w+1
    if min(rows, cols) < 1:
        return np.zeros((1,1), np.float32)
    votes = np.zeros((rows,cols), np.float32)
    src = gray.astype(np.int16)
    for y,x,v,u in pairs:
        votes += (src[y:y+rows,x:x+cols] - src[v:v+rows,u:u+cols]) > 32
    return votes/len(pairs)

