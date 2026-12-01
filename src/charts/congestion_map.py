"""
메인 페이지: 서울 혼잡도 지도 (담당: 김재겸)

- 선택한 시각의 혼잡도 지도 (흑백 배경 지도[CARTO Positron, 대로·공원·한강] 위에 검은 자치구 경계 + 구 이름 + 혼잡도 색)
  · 장소 단위: 장소 혼잡도를 주변으로 부드럽게 번지게 칠함 (가까운 장소끼리 자연스럽게 이어짐, congestion_field.py) (기본)
  · 자치구 단위: 자치구별 평균 혼잡도로 색칠 (요약)
- 선택한 장소의 도시데이터 6종 카드

자치구 경계: data/seoul_districts.geojson (southkorea/seoul-maps, 2015 도로명주소 기준)
장소 영역:   data/seoul_places.geojson (열린데이터광장 "서울시 주요 121장소 영역")
장소 → 자치구: data/place_district.csv (장소 영역 중심점이 속한 구)
"""
import json
from typing import Dict, List, Optional

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from ..models import Place
from ..repository import DATA_DIR, PlaceRepository
from .congestion_field import CongestionField
from .base import CONGESTION_COLORS, CONGESTION_COLORBAR, CONGESTION_ORDER, CONGESTION_SCALE, BaseChart, term

DISTRICT_GEOJSON = DATA_DIR / "seoul_districts.geojson"
PLACE_GEOJSON = DATA_DIR / "seoul_places.geojson"

# 혼잡도 색은 히트맵과 같은 공통 색 사용 (점수 1~4 고정)
COLOR_SCALE = CONGESTION_SCALE
COLORBAR = CONGESTION_COLORBAR
SELECTED_COLOR = "#1E88E5"                     # 선택한 장소 테두리
UNITS = ["장소", "자치구"]

# 서울 흑백 지도 (메인·근처 페이지 공통): 흑백 배경 지도 + 검은 자치구 경계선 + 구 이름
MAP_LINE = "#8A8A8A"   # 자치구 경계선 (회색, 흐릿하게)
MAP_LABEL = "#1A1A1A"
PLACE_LINE = "#2B2B2B"   # 장소 단위에서 장소 영역 윤곽선
# 장소 점 크기: (이 확대 수준부터, 이 수준까지, 반지름 px). 서울 전체(10.1)에서는 작게, 확대할수록 크게
DOT_ZOOM_STEPS = [(0, 11, 2.5), (11, 12.5, 4), (12.5, 14, 6), (14, 24, 8)]
MAP_ZOOM = 10.1           # 서울 전체가 높이 760px에 들어오는 확대 수준
# 배경 지도: CARTO Positron (흑백에 가까운 밝은 지도 — 대로·공원·한강이 회색 톤으로 보임, 글자 없음)
MAP_STYLE = "carto-positron-nolabels"


def _ring_centroid(ring: List[List[float]]):
    """다각형 꼭짓점 목록의 무게중심 (넓이, 경도, 위도)"""
    a = cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]):
        cross = x0 * y1 - x1 * y0
        a += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    if a == 0:
        return 0.0, ring[0][0], ring[0][1]
    return abs(a) / 2, cx / (3 * a), cy / (3 * a)


def district_label_points(geo: dict):
    """자치구 이름을 놓을 위치 (이름 목록, 위도 목록, 경도 목록). 조각이 여러 개면 가장 큰 조각의 중심"""
    names, lats, lngs = [], [], []
    for f in geo["features"]:
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        _, lng, lat = max(_ring_centroid(p[0]) for p in polys)
        names.append(f["properties"]["name"])
        lats.append(lat)
        lngs.append(lng)
    return names, lats, lngs


def bw_district_outline_map(geo: dict) -> go.Choroplethmap:
    """[MapLibre 지도용] 맨 위에 그리는 검은 자치구 경계선 (속은 투명, 마우스 반응 없음)"""
    names = [f["properties"]["name"] for f in geo["features"]]
    return go.Choroplethmap(
        geojson=geo, featureidkey="properties.name", locations=names, z=[0] * len(names),
        colorscale=[[0, "rgba(0,0,0,0)"], [1, "rgba(0,0,0,0)"]], showscale=False,
        marker_line_color=MAP_LINE, marker_line_width=1.1, hoverinfo="skip",
        below="",                      # 배경 지도의 도로보다 위에
    )


def bw_district_labels_map(geo: dict, size: int = 12) -> go.Scattermap:
    """[MapLibre 지도용] 자치구 이름 글자"""
    names, lats, lngs = district_label_points(geo)
    return go.Scattermap(
        lat=lats, lon=lngs, text=names, mode="text", showlegend=False, hoverinfo="skip",
        textfont=dict(size=size, color=MAP_LABEL), below="",
    )


def _has_batchim(word: str) -> bool:
    """마지막 한글 글자에 받침이 있는지 (한글이 없으면 있다고 본다)"""
    for ch in reversed(word):
        if "가" <= ch <= "힣":
            return (ord(ch) - ord("가")) % 28 != 0
    return True


def subject_josa(word: str) -> str:
    """단어 뒤에 붙일 주격 조사 "이" / "가" """
    return "이" if _has_batchim(word) else "가"


def object_josa(word: str) -> str:
    """단어 뒤에 붙일 목적격 조사 "을" / "를" """
    return "을" if _has_batchim(word) else "를"


class CongestionMapChart(BaseChart):
    title = "서울 혼잡도 지도"
    owner = "김재겸"

    def __init__(self) -> None:
        self.hour: int = 18          # 지도에 표시할 시각 (0~23)
        self.unit: str = "장소"      # 표시 단위: 장소 / 자치구
        self._district_geo: Optional[dict] = None
        self._place_geo: Optional[dict] = None
        self._place_area: Dict[str, float] = {}
        self._place_center: Dict[str, tuple] = {}
        self._field_obj: Optional[CongestionField] = None
        self._field_cache: Dict[int, str] = {}      # 시각 → 부드러운 혼잡도 그림 (data URI)
        # 시각 → 장소별/자치구별 값. 데이터는 실행 중 바뀌지 않으므로 사이드바에서 장소만 바꿀 때 다시 계산하지 않는다
        self._place_cache: Dict[int, pd.DataFrame] = {}
        self._district_cache: Dict[int, pd.DataFrame] = {}
        self._summary_cache: Dict[int, str] = {}

    def controls(self, repo: PlaceRepository) -> None:
        """시각 슬라이더(0~23)와 표시 단위를 고르고 self.hour, self.unit에 저장"""
        left, right = st.columns([4, 1])
        self.hour = left.slider("시각", 0, 23, value=self.hour, key="map_hour", format="%d시")
        self.unit = right.radio("표시 단위", UNITS, index=UNITS.index(self.unit), key="map_unit", horizontal=True)

    def render(self, repo: PlaceRepository, place: Optional[Place]) -> List[go.Figure]:
        """흑백 서울 지도 위에 선택한 단위(장소/자치구)의 혼잡도를 칠한 지도 1개를 돌려준다
        - 장소 단위: 장소 점수를 주변으로 부드럽게 번지게 한 그림 (가까운 장소끼리 자연스럽게 이어짐)
        - 자치구 단위: 자치구별 평균 혼잡도로 색칠"""
        fig = go.Figure()
        layers = []
        if self.unit == "자치구":
            self._add_district_traces(fig, repo)
        else:
            layers.append(self._field_layer(repo))
            layers.extend(self._dot_layers(repo))
            self._add_place_traces(fig, repo, place)
        # 맨 위: 검은 자치구 경계선 (+ 자치구 단위일 때만 구 이름)
        geo = self._district_geojson()
        fig.add_trace(bw_district_outline_map(geo))
        if self.unit == "자치구":
            fig.add_trace(bw_district_labels_map(geo))
        field = self._field()
        fig.update_layout(map=dict(style=MAP_STYLE, center=field.center(), zoom=MAP_ZOOM, layers=layers),
                          uirevision="congestion-map")   # 장소만 바꿀 때 확대·이동한 화면 유지
        fig = self._apply_theme(fig, height=760, title=f"{self.title} · {self.unit} 단위 ({self.hour}시 기준)")
        return [fig]

    def summary_cards(self, place: Optional[Place]) -> Dict[str, str]:
        """place.latest_city()로 도시데이터 6종 카드 내용을 만든다
        키: "도로소통", "주차장", "지하철", "버스", "문화행사", "사고통제" """
        city = place.latest_city() if place else None
        if city is None:
            return {}
        # 카드 한 칸에 4~5글자만 보이므로 값은 짧게
        return {
            "도로소통": city.road_idx or "-",                                  # 원활 / 서행 / 정체
            "주차장": f"{city.parking_cnt}곳" if city.parking_cnt else "-",    # 주변 주차장 수
            "지하철": self._ride_text(city.subway_on, city.subway_off),       # 당일 누적 승하차 합
            "버스": self._ride_text(city.bus_on, city.bus_off),
            "문화행사": f"{city.event_cnt}건",
            "사고통제": f"{city.accident_cnt}건",
        }

    def summary_text(self, repo: PlaceRepository, place: Optional[Place]) -> str:
        """
        [기말] 고른 시각(self.hour)에 가장 붐비는 장소 3곳을 한 문장으로.
          "{시}시에는 {1등}, {2등}, {3등}이 가장 붐벼요"
        순서: 그 시각 평균 혼잡도 점수 높은 순, 같으면 그 시각 평균 인구 많은 순

        확인 (가짜 데이터, 18시): "18시에는 샘플_명동, 샘플_홍대, 샘플_여의도공원이 가장 붐벼요"
        """
        if self.hour in self._summary_cache:              # 장소와 무관 → 시각별로 한 번만 계산
            return self._summary_cache[self.hour]
        self._summary_cache[self.hour] = text = self._top3_text(repo)
        return text

    def _top3_text(self, repo: PlaceRepository) -> str:
        rows = []
        for p in repo.all():
            recs = [r for r in p.records if r.time.hour == self.hour]
            if recs:
                score = sum(r.congestion_score() for r in recs) / len(recs)
                pop = sum(r.avg_population() for r in recs) / len(recs)
                rows.append((score, pop, p.name))
        if not rows:
            return f"{self.hour}시 기록이 없어요"
        top = [name for _, _, name in sorted(rows, key=lambda r: (-r[0], -r[1]))[:3]]
        return f"{self.hour}시에는 {', '.join(top)}{subject_josa(top[-1])} 가장 붐벼요"

    def _district_layer(self, repo: PlaceRepository) -> pd.DataFrame:
        """repo.districts()로 자치구별 값 계산. 열: district, avg_congestion, total_population (self.hour 기준)
        그 시각 기록이 없는 구는 avg_congestion, total_population이 NaN"""
        if self.hour in self._district_cache:
            return self._district_cache[self.hour]
        rows = []
        for d in repo.districts():
            score = d.avg_congestion(self.hour)
            rows.append({
                "district": d.name,
                "avg_congestion": score if score > 0 else float("nan"),
                "total_population": d.total_population(self.hour) if score > 0 else float("nan"),
            })
        df = pd.DataFrame(rows, columns=["district", "avg_congestion", "total_population"])
        self._district_cache[self.hour] = df
        return df

    def _place_layer(self, repo: PlaceRepository) -> pd.DataFrame:
        """장소별 값 계산. 열: code, name, category, district, avg_congestion, avg_population (self.hour 기준)
        그 시각 기록이 없는 장소는 빠진다. 영역이 큰 장소부터 정렬 (작은 장소가 위에 그려지도록)"""
        if self.hour in self._place_cache:
            return self._place_cache[self.hour]
        rows = []
        for p in repo.all():
            recs = [r for r in p.records if r.time.hour == self.hour]
            if not recs:
                continue
            rows.append({
                "code": p.code, "name": p.name, "category": p.category, "district": p.district or "-",
                "avg_congestion": sum(r.congestion_score() for r in recs) / len(recs),
                "avg_population": sum(r.avg_population() for r in recs) / len(recs),
            })
        df = pd.DataFrame(rows, columns=["code", "name", "category", "district", "avg_congestion", "avg_population"])
        area = self._place_areas()
        df = df[df["code"].isin(area)]          # 영역 파일에 없는 장소(가짜 데이터 등)는 제외
        df = df.assign(area=df["code"].map(area)).sort_values("area", ascending=False).drop(columns="area")
        self._place_cache[self.hour] = df
        return df

    # ── 지도 레이어 ────────────────────────────────────
    def _field_layer(self, repo: PlaceRepository) -> dict:
        """장소 혼잡도를 부드럽게 번지게 한 그림 레이어 (시각별로 한 번만 만든다)"""
        if self.hour not in self._field_cache:
            scores = {r.code: r.avg_congestion for r in self._place_layer(repo).itertuples()}
            self._field_cache[self.hour] = self._field().data_uri(scores)
        # below="traces": 장소 테두리·경계선(트레이스) 바로 아래 = 배경 지도의 도로보다는 위
        return dict(sourcetype="image", source=self._field_cache[self.hour],
                    coordinates=self._field().corners(), below="traces")

    def _add_district_traces(self, fig: go.Figure, repo: PlaceRepository) -> None:
        geo = self._district_geojson()
        df = self._district_layer(repo).dropna(subset=["avg_congestion"])
        # 데이터가 있는 구만 혼잡도 점수로 반투명하게 색칠 (나머지는 배경 지도 그대로 = 데이터 없음)
        fig.add_trace(go.Choroplethmap(
            geojson=geo, featureidkey="properties.name",
            locations=df["district"], z=df["avg_congestion"], zmin=1, zmax=4,
            colorscale=COLOR_SCALE, colorbar=COLORBAR, marker_opacity=0.45, marker_line_width=0, below="",
            customdata=df[["total_population"]].assign(level=df["avg_congestion"].map(self._level)),
            hovertemplate=("<b>%{location}</b><br>평균 혼잡도 %{z:.2f} (%{customdata[1]})"
                           "<br>평균 인구 합 %{customdata[0]:,.0f}명<extra></extra>"),
        ))

    def _add_place_traces(self, fig: go.Figure, repo: PlaceRepository, place: Optional[Place]) -> None:
        df = self._place_layer(repo)
        geo = self._place_geojson()
        # 1) 장소 영역 윤곽선 (속은 투명, 선은 선명하게) — 장소가 어디인지 보이게
        fig.add_trace(go.Choroplethmap(
            geojson=geo, featureidkey="properties.AREA_CD",
            locations=df["code"], z=[0] * len(df), showscale=False, hoverinfo="skip",
            colorscale=[[0, "rgba(0,0,0,0)"], [1, "rgba(0,0,0,0)"]],
            marker_line_color=PLACE_LINE, marker_line_width=1.2, below="",
        ))
        # 2) 색은 아래 그림 레이어가 칠하고, 이 층은 거의 투명:
        #    마우스를 올리면 장소 정보, 오른쪽에 색 막대(범례)
        #    (marker_opacity는 선에도 적용되므로 윤곽선은 위 1)에서 따로 그린다)
        fig.add_trace(go.Choroplethmap(
            geojson=geo, featureidkey="properties.AREA_CD",
            locations=df["code"], z=df["avg_congestion"], zmin=1, zmax=4,
            colorscale=COLOR_SCALE, colorbar=COLORBAR, marker_opacity=0.02,
            marker_line_width=0, below="",
            customdata=df[["name", "category", "district", "avg_population"]]
                .assign(level=df["avg_congestion"].map(self._level)),
            hovertemplate=("<b>%{customdata[0]}</b> (%{customdata[1]} · %{customdata[2]})"
                           "<br>평균 혼잡도 %{z:.2f} (%{customdata[4]})"
                           "<br>평균 인구 %{customdata[3]:,.0f}명<extra></extra>"),
        ))
        # 3) 사이드바에서 고른 장소는 굵은 파란 테두리로 강조
        if place is not None and place.code in set(df["code"]):
            fig.add_trace(go.Choroplethmap(
                geojson=geo, featureidkey="properties.AREA_CD",
                locations=[place.code], z=[0], showscale=False, hoverinfo="skip",
                colorscale=[[0, "rgba(0,0,0,0)"], [1, "rgba(0,0,0,0)"]],
                marker_line_color=SELECTED_COLOR, marker_line_width=3, below="",
            ))
        # 4) 장소마다 점 — 보이는 점은 지도 레이어(_dot_layers, 확대할수록 커짐),
        #    여기서는 마우스 정보용 투명 점만 (겹치거나 작은 장소도 점으로 골라 볼 수 있게)
        centers = self._place_centers()
        dots = df[df["code"].isin(centers)]
        fig.add_trace(go.Scattermap(
            lat=[centers[c][0] for c in dots["code"]], lon=[centers[c][1] for c in dots["code"]],
            mode="markers", showlegend=False, below="",
            marker=dict(size=12, color="black", opacity=0.01),
            customdata=dots[["name", "category", "district", "avg_population", "avg_congestion"]]
                .assign(level=dots["avg_congestion"].map(self._level)),
            hovertemplate=("<b>%{customdata[0]}</b> (%{customdata[1]} · %{customdata[2]})"
                           "<br>평균 혼잡도 %{customdata[4]:.2f} (%{customdata[5]})"
                           "<br>평균 인구 %{customdata[3]:,.0f}명<extra></extra>"),
        ))

    def _dot_layers(self, repo: PlaceRepository) -> List[dict]:
        """장소 점을 지도 레이어로: 확대 구간마다 크기가 다른 점을 따로 두고 그 구간에서만 보이게 한다
        (plotly 점(trace)은 확대해도 화면 크기가 고정이라, 줄여 보면 점끼리 뭉쳐 지저분해짐)
        레이어는 점마다 색을 줄 수 없어서 혼잡도 단계(4가지)별로 묶는다. 흰 테두리 = 조금 큰 흰 점을 아래에"""
        centers = self._place_centers()
        df = self._place_layer(repo)
        df = df[df["code"].isin(centers)].assign(level=lambda d: d["avg_congestion"].map(self._level))

        def points(codes) -> dict:
            return {"type": "FeatureCollection", "features": [
                {"type": "Feature", "properties": {},
                 "geometry": {"type": "Point", "coordinates": [centers[c][1], centers[c][0]]}} for c in codes]}

        layers = []
        for minzoom, maxzoom, radius in DOT_ZOOM_STEPS:
            band = dict(minzoom=minzoom, maxzoom=maxzoom, below="")
            layers.append(dict(sourcetype="geojson", source=points(df["code"]), type="circle",
                               color="white", circle=dict(radius=radius + 1.5), **band))
            for level, part in df.groupby("level"):
                layers.append(dict(sourcetype="geojson", source=points(part["code"]), type="circle",
                                   color=CONGESTION_COLORS[level], circle=dict(radius=radius), **band))
        return layers

    # ── 내부 도우미 ────────────────────────────────────
    def _district_geojson(self) -> dict:
        if self._district_geo is None:
            self._district_geo = json.loads(DISTRICT_GEOJSON.read_text(encoding="utf-8"))
        return self._district_geo

    def _place_geojson(self) -> dict:
        if self._place_geo is None:
            self._place_geo = json.loads(PLACE_GEOJSON.read_text(encoding="utf-8"))
        return self._place_geo

    def _field(self) -> CongestionField:
        if self._field_obj is None:
            self._field_obj = CongestionField(self._district_geojson(), self._place_geojson(), COLOR_SCALE)
        return self._field_obj

    def _place_centers(self) -> Dict[str, tuple]:
        """장소 코드 → 점을 찍을 위치 (위도, 경도) = 영역(가장 큰 조각)의 무게중심"""
        if not self._place_center:
            for f in self._place_geojson()["features"]:
                g = f["geometry"]
                polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
                _, lng, lat = max(_ring_centroid(p[0]) for p in polys)
                self._place_center[f["properties"]["AREA_CD"]] = (lat, lng)
        return self._place_center

    def _place_areas(self) -> Dict[str, float]:
        """장소 코드 → 영역 넓이 (정렬용, 위경도 단위 그대로)"""
        if not self._place_area:
            for f in self._place_geojson()["features"]:
                ring = f["geometry"]["coordinates"][0]
                a = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(ring, ring[1:] + ring[:1]))
                self._place_area[f["properties"]["AREA_CD"]] = abs(a) / 2
        return self._place_area

    @staticmethod
    def _level(score: float) -> str:
        """평균 점수(1~4)에 가장 가까운 혼잡도 단계 이름"""
        return CONGESTION_ORDER[min(3, max(0, round(score) - 1))]

    @staticmethod
    def _ride_text(on: Optional[float], off: Optional[float]) -> str:
        """당일 누적 승차 + 하차 합 → "9,450" / "13.4만" (둘 다 없으면 "-")"""
        if on is None and off is None:
            return "-"
        total = (on or 0) + (off or 0)
        return f"{total:,.0f}" if total < 10000 else f"{total / 10000:.1f}만"
