"""
부드러운 혼잡도 면 (메인 페이지 지도용, 담당: 김재겸)

장소 영역마다 혼잡도 점수가 딱 끊겨 보이지 않도록, 장소 점수를 주변으로 번지게 해서 한 장의 그림(PNG)으로 만든다.

  1) 서울을 약 60m 칸의 격자로 나눈다
  2) 장소 영역(+ 중심 주변 원)을 격자에 칠한다:  S += 점수 × 칸,  W += 칸
  3) S와 W를 똑같이 가우시안 블러 (흐리게 번지게)
  4) 칸마다 색 = 혼잡도 색(S / W),  투명도 = W가 클수록 진하게 (장소에서 멀어지면 자연스럽게 사라짐)
     → 가까운 장소끼리는 점수가 섞여 자연스럽게 이어진다 (가중 평균)
  5) 서울 경계 밖은 투명 (단, 서울대공원처럼 서울 밖에 있는 장소는 그 주변만 칠함)

numpy와 Pillow(streamlit 설치 시 같이 설치됨)만 사용한다.
"""
import base64
import io
import math
from typing import Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw

PX_M = 60.0        # 격자 한 칸 크기 (m)
SIGMA_M = 600.0    # 번지는 정도 (가우시안 표준편차, m)
SPREAD_M = 350.0   # 작은 장소도 보이도록 중심 주변에 더 칠할 반경 (m)
ALPHA_REF = 0.10   # 블러된 무게가 이 값 이상이면 가장 진하게
MAX_ALPHA = 0.50   # 가장 진한 불투명도 (색 너머로 배경 지도의 도로·공원이 보이게)


def _hex_rgb(color: str) -> Tuple[int, int, int]:
    color = color.lstrip("#")
    return tuple(int(color[i:i + 2], 16) for i in (0, 2, 4))


def _blur(a: np.ndarray, sigma_px: float) -> np.ndarray:
    """가우시안 블러 (가로·세로 따로, FFT 합성곱). 가장자리 밖은 0으로 본다"""
    r = int(math.ceil(3 * sigma_px))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma_px) ** 2)
    k /= k.sum()
    h, w = a.shape
    p = np.pad(a, r)
    n0, n1 = p.shape
    p = np.fft.irfft(np.fft.rfft(p, axis=1) * np.fft.rfft(k, n1), n1, axis=1)
    p = np.fft.irfft(np.fft.rfft(p, axis=0) * np.fft.rfft(k, n0)[:, None], n0, axis=0)
    return p[2 * r:2 * r + h, 2 * r:2 * r + w]


def _outer_rings(geometry: dict) -> List[List[List[float]]]:
    """Polygon / MultiPolygon의 바깥 고리 목록"""
    if geometry["type"] == "MultiPolygon":
        return [poly[0] for poly in geometry["coordinates"]]
    return [geometry["coordinates"][0]]


class CongestionField:
    """서울 격자 위의 부드러운 혼잡도 그림. 장소 영역 칸은 처음 한 번만 계산해 둔다"""

    def __init__(self, district_geo: dict, place_geo: dict, scale: List[Tuple[float, str]]):
        rings = [ring for f in district_geo["features"] for ring in _outer_rings(f["geometry"])]
        # 격자 범위: 서울 + 모든 장소 영역 (서울대공원처럼 서울 밖(과천)에 있는 장소도 잘리지 않게)
        place_rings = [ring for f in place_geo["features"] for ring in _outer_rings(f["geometry"])]
        lons = [x for ring in rings + place_rings for x, _ in ring]
        lats = [y for ring in rings + place_rings for _, y in ring]
        pad = 0.015
        self.lon0, self.lon1 = min(lons) - pad, max(lons) + pad
        self.lat0, self.lat1 = min(lats) - pad, max(lats) + pad
        m_lat = 111320.0
        m_lon = m_lat * math.cos(math.radians((self.lat0 + self.lat1) / 2))
        self.w = int(round((self.lon1 - self.lon0) * m_lon / PX_M))
        self.h = int(round((self.lat1 - self.lat0) * m_lat / PX_M))
        self.sigma_px = SIGMA_M / PX_M
        spread_px = SPREAD_M / PX_M

        # 서울 경계 안쪽 (가장자리는 살짝 부드럽게)
        seoul = np.clip(_blur(self._raster(rings), 1.0), 0, 1)

        # 장소별 칠할 칸: 영역 + 중심 주변 원
        self.masks: Dict[str, np.ndarray] = {}
        for f in place_geo["features"]:
            prs = _outer_rings(f["geometry"])
            cx = sum(x for x, _ in prs[0]) / len(prs[0])
            cy = sum(y for _, y in prs[0]) / len(prs[0])
            pts = [[self._px(x, y) for x, y in ring] for ring in prs]
            ccx, ccy = self._px(cx, cy)
            # 장소 영역 + 원을 감싸는 작은 사각형 안에서만 그린다 (전체 격자에 그리면 느림)
            xs = [x for ring in pts for x, _ in ring] + [ccx - spread_px, ccx + spread_px]
            ys = [y for ring in pts for _, y in ring] + [ccy - spread_px, ccy + spread_px]
            x0 = max(0, int(math.floor(min(xs))))
            y0 = max(0, int(math.floor(min(ys))))
            x1 = min(self.w, int(math.ceil(max(xs))) + 1)
            y1 = min(self.h, int(math.ceil(max(ys))) + 1)
            if x1 <= x0 or y1 <= y0:
                continue
            img = Image.new("L", (x1 - x0, y1 - y0), 0)
            draw = ImageDraw.Draw(img)
            for ring in pts:
                draw.polygon([(x - x0, y - y0) for x, y in ring], fill=255)
            draw.ellipse([ccx - spread_px - x0, ccy - spread_px - y0,
                          ccx + spread_px - x0, ccy + spread_px - y0], fill=255)
            self.masks[f["properties"]["AREA_CD"]] = (y0, x0, np.asarray(img, dtype=np.float32) / 255.0)

        # 색을 칠해도 되는 곳 = 서울 안 + 장소 영역 주변 (서울 밖 장소는 그 주변만 번지게)
        near = np.zeros((self.h, self.w), np.float32)
        for y0, x0, arr in self.masks.values():
            sub = near[y0:y0 + arr.shape[0], x0:x0 + arr.shape[1]]
            np.maximum(sub, arr, out=sub)
        near = np.clip(_blur(near, self.sigma_px) * 2.5, 0, 1)
        self.allowed = np.maximum(seoul, near)

        # 혼잡도 점수(1~4) → 색. scale은 [[0, 색], [1/3, 색], ...] (CONGESTION_SCALE)
        self._stops = np.array([s for s, _ in scale])
        self._rgb = np.array([_hex_rgb(c) for _, c in scale], dtype=np.float32)

    def _px(self, lon: float, lat: float) -> Tuple[float, float]:
        return ((lon - self.lon0) / (self.lon1 - self.lon0) * self.w,
                (self.lat1 - lat) / (self.lat1 - self.lat0) * self.h)

    def _raster(self, rings) -> np.ndarray:
        img = Image.new("L", (self.w, self.h), 0)
        draw = ImageDraw.Draw(img)
        for ring in rings:
            draw.polygon([self._px(x, y) for x, y in ring], fill=255)
        return np.asarray(img, dtype=np.float32) / 255.0

    def image(self, scores: Dict[str, float]) -> np.ndarray:
        """장소 코드 → 혼잡도 점수(1~4)로 RGBA 그림 (h × w × 4, uint8)"""
        s = np.zeros((self.h, self.w), np.float32)
        wt = np.zeros((self.h, self.w), np.float32)
        for code, score in scores.items():
            m = self.masks.get(code)
            if m is None:
                continue
            y0, x0, arr = m
            s[y0:y0 + arr.shape[0], x0:x0 + arr.shape[1]] += score * arr
            wt[y0:y0 + arr.shape[0], x0:x0 + arr.shape[1]] += arr
        sb, wb = _blur(s, self.sigma_px), _blur(wt, self.sigma_px)
        score = np.where(wb > 1e-6, sb / np.maximum(wb, 1e-6), 1.0)
        t = np.clip((score - 1) / 3, 0, 1)                       # 점수 1~4 → 0~1
        rgb = np.stack([np.interp(t, self._stops, self._rgb[:, c]) for c in range(3)], axis=-1)
        alpha = np.clip(wb / ALPHA_REF, 0, 1) ** 0.7 * MAX_ALPHA * self.allowed
        out = np.concatenate([rgb, alpha[..., None] * 255], axis=-1)
        return np.clip(out, 0, 255).astype(np.uint8)

    def data_uri(self, scores: Dict[str, float]) -> str:
        """지도 이미지 레이어에 바로 넣을 수 있는 PNG data URI"""
        buf = io.BytesIO()
        Image.fromarray(self.image(scores), "RGBA").save(buf, format="PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

    def corners(self) -> List[List[float]]:
        """이미지 네 모서리 [경도, 위도] (왼쪽 위부터 시계 방향)"""
        return [[self.lon0, self.lat1], [self.lon1, self.lat1], [self.lon1, self.lat0], [self.lon0, self.lat0]]

    def center(self) -> Dict[str, float]:
        return {"lon": (self.lon0 + self.lon1) / 2, "lat": (self.lat0 + self.lat1) / 2}
