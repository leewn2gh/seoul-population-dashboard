# 서울 인구 대시보드 (seoul-population-dashboard)

서울시 실시간 인구데이터의 특정 기간 기록을 활용해, 서울 주요 장소의 시간대·요일별 인구와 혼잡도를 보여주는 시각화 대시보드입니다. 객체지향프로그래밍 팀 프로젝트.

## 바로 보기 (배포 주소)

**https://seoul-population-4jo.streamlit.app**

설치 없이 브라우저로 열면 됩니다. 한동안 접속이 없으면 서버가 잠들어 "Yes, get this app back up!" 버튼이 나오는데, 누르고 1분 정도 기다리면 열립니다.

## 내 컴퓨터에서 실행하기

### 준비물
- [Python 3.10 이상](https://www.python.org/downloads/) (설치할 때 "Add python.exe to PATH" 체크)
- [Git](https://git-scm.com/downloads) — 실제 수집 데이터를 받을 때 필요
- 편집기는 VS Code 권장

### 1. 저장소 받기

```bash
git clone https://github.com/leewn2gh/seoul-population-dashboard.git
cd seoul-population-dashboard
```

Fork·GitHub Desktop을 쓰면 Clone 후 VS Code에서 `파일 > 폴더 열기`로 이 폴더를 열고 `터미널 > 새 터미널`을 엽니다.

### 2. 패키지 설치 (처음 한 번)

```bash
pip install -r requirements.txt
```

### 3. 실제 수집 데이터 받기 (선택)

```bash
git fetch origin data
git checkout origin/data -- data/raw data/raw_city
git restore --staged data
```

- 이 단계를 건너뛰어도 실행할 때 `data` 브랜치의 수집 데이터를 자동으로 내려받습니다 (`data/downloaded`). 인터넷이 없으면 `data/sample`의 **가짜 데이터**(장소 8곳 × 2주)로 실행됩니다.
- 받은 데이터는 `.gitignore`에 있어 커밋되지 않습니다. 최신 데이터가 필요할 때마다 다시 실행하면 됩니다.

### 4. 실행

```bash
python -m streamlit run app.py
```

브라우저에서 `http://localhost:8501` 이 열립니다. 종료는 터미널에서 `Ctrl + C`.

### 자주 나는 오류

| 증상 | 해결 |
|---|---|
| `git` 용어가 인식되지 않습니다 | Git 설치 후 VS Code를 완전히 껐다 켜기. 그래도 안 되면 터미널에 `$env:Path += ";C:\Program Files\Git\cmd"` 입력 후 다시 실행 |
| `streamlit` 용어가 인식되지 않습니다 | `streamlit run` 대신 `python -m streamlit run app.py` 사용 |
| `Import openpyxl failed` | `pip install -r requirements.txt` 다시 실행 |
| 지도가 비어 보임 | 지도 배경 파일을 인터넷에서 받아오므로 인터넷 연결 확인 |

## 폴더 구조

```
app.py                          대시보드 (DashboardApp)                 이준호
src/models.py                   PopulationRecord, CityRecord, Place, District   이준호
src/repository.py               PlaceRepository, load_repository()     이준호
src/recommend.py                Predictor, Recommender, Geocoder       이준호
src/charts/base.py              BaseChart (모든 차트의 부모)            이준호
src/charts/__init__.py          페이지 목록                             이준호
src/charts/congestion_map.py    지금 어디가 붐빌까? (혼잡도 지도)       김재겸
src/charts/recommend.py         근처 어디로 갈까? (근처 추천)           김재겸
src/charts/youth.py             누가 주로 올까? (연령 구성)             이다혜
src/charts/visitor.py           주민이 많을까, 방문객이 많을까?         장현규
src/charts/heatmap.py           언제 가면 한산할까? (요일 × 시간)       김경진
src/charts/hourly.py            참고용 예시 차트
collector/                      자동 수집: ApiCollector → PopulationCollector, CityDataCollector   이준호
data/sample/                    가짜 데이터 (scripts/make_sample.py로 생성)
data/places.xlsx                서울시 주요 121장소 목록
```

## 클래스 구조

```
ApiCollector «abstract» ◁── PopulationCollector, CityDataCollector        (수집)

DashboardApp ──▶ PlaceRepository ◆──▶ District ◆──▶ Place ◆──▶ PopulationRecord, CityRecord
     │                 ▲
     │      Recommender ──▶ Predictor,   Geocoder «abstract» ◁── PlaceGeocoder
     │
     └──▶ BaseChart «abstract»
            controls → summary_text → summary_cards → render → details
              △
   CongestionMapChart · RecommendChart · CongestionHeatmapChart · YouthChart · VisitorChart
```

## 팀원 작업 방법

1. 자기 브랜치로 전환 (`feat/map`, `feat/youth`, `feat/visitor`, `feat/heatmap`)
2. main 내용 가져오기 (Update from main / Merge main)
3. 자기 차트 파일의 `raise NotImplementedError` 부분 구현
4. `streamlit run app.py`로 자기 페이지 확인
5. Commit → Push → Pull Request

- 데이터는 `load_repository()`가 알아서 고른다: `data/raw`에 실제 데이터가 있으면 실제, 없으면 `data/sample` 가짜 데이터
- 자기 차트 파일 외에는 수정하지 않는다. 필요한 기능은 톡방에 요청
- 함수 이름·매개변수·반환형은 바꾸지 않는다

## 데이터 수집 (자동, 종료)

서울시 실시간 인구데이터 API는 현재 값만 제공하므로, GitHub Actions로 **1시간마다 자동 수집**해서 기간 데이터를 쌓았습니다.
**수집 기간: 2026-10-02 ~ 2026-12-01** (이후 예약 실행 해제, 필요하면 Actions 탭에서 직접 실행)

- 수집 코드: `collector/collect.py` (인구데이터), `collector/collect_city.py` (도시데이터 요약: 도로소통·주차장·지하철·버스·문화행사·사고통제)
- 자동 실행 설정: `.github/workflows/collect.yml` (매시 7분, 현재 꺼짐)
- 저장 위치: **`data` 브랜치**의 `data/raw/` (인구), `data/raw_city/` (도시데이터 요약), 한국 시간 기준 날짜별 CSV
- 장소 목록: `data/places.xlsx` (열린데이터광장 "서울시 주요 121장소 목록") — 장소 분류(관광특구, 공원 등)도 여기서 가져옵니다.

수집된 데이터를 내 컴퓨터로 가져오려면 저장소 폴더에서:

```bash
git fetch origin data
git checkout origin/data -- data/raw data/raw_city
git restore --staged data
```

받은 파일은 `.gitignore`에 등록되어 있어 커밋되지 않습니다.

## 사용 데이터

- 서울시 실시간 인구데이터 (서울 열린데이터광장 OA-21778)
- 서울시 실시간 도시데이터 (서울 열린데이터광장 OA-21285)
