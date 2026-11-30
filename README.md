# 실전 FastAPI 3 실습 코드

교재 [실전 FastAPI 3](https://text.ibetter.kr/fastapi-vol3)의 실습 코드입니다. 2권에서 만든 쇼핑몰(`shop-app`, 저장소 `textbook-fastapi-vol2`) 위에 WebSocket 채팅, Redis Pub/Sub, 실시간 알림, AI 챗봇·추천·리뷰 분석·콘텐츠 생성을 얹어 갑니다. 그래서 이 저장소의 코드는 2권 완성본 위에 3권에서 추가·수정한 파일이 쌓인 전체 프로젝트입니다.

이 저장소의 코드는 2026년 11월 30일 기준 교재 본문의 코드 블록을 장 순서대로 조립해 만들었습니다. 본문과 저장소가 다르면 본문을 기준으로 삼아 주세요.

## 기술 스택

- Python 3.12 (3.11 이상 필요)
- FastAPI 0.129.2, SQLModel 0.0.37, Alembic 1.18.4, PostgreSQL 17
- websockets 17.4, Redis 7 (redis-py 8.2.0)
- openai 3.60.0, anthropic 2.14.0, google-genai 3.6.1
- Docker, Docker Compose

라이브러리 판은 `requirements.txt`에 `==`로 고정했습니다.

## 브랜치 구조

장마다 브랜치가 하나씩 있고, 각 브랜치에는 그 장까지의 코드가 누적되어 있습니다.

- `part01/chapter-01` ~ `part12/chapter-04`: 장별 누적 코드 (64개)
- `main`: 마지막 장(`part12/chapter-04`)까지의 완성본

원하는 장의 코드를 받으려면 브랜치를 체크아웃합니다. 코드가 늘지 않는 장은 앞 장과 같은 코드입니다.

```bash
git clone https://github.com/sung2ne/textbook-fastapi-vol3.git
cd textbook-fastapi-vol3

# PART 03의 06장까지 완성된 코드 (실시간 채팅 완성)
git checkout part03/chapter-06
```

## 빠른 시작

`main`(완성본) 기준입니다. 앞쪽 브랜치에는 아직 만들지 않은 파일이 있습니다. `part01/chapter-04`보다 앞 브랜치에는 Redis 서비스가 없으므로 `docker compose up -d db`만 실행합니다.

```bash
# 1. 가상환경과 의존성 (Python 3.11 이상)
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate
pip install -r requirements.txt

# 2. 환경 변수
cp .env.example .env
python3 -c "import secrets; print(secrets.token_urlsafe(32))"  # 출력값을 .env의 SECRET_KEY에 붙여 넣습니다

# 3. PostgreSQL과 Redis 실행 (Docker 필요, 포트는 127.0.0.1에만 열립니다)
docker compose up -d db redis

# 4. 테이블 만들기
alembic upgrade head

# 5. 개발 서버 실행
uvicorn app.main:app --reload
```

브라우저에서 `http://localhost:8000`을 엽니다. `http://localhost:8000/health`는 `{"status":"ok"}`를 돌려줍니다. `part01/chapter-04` 이후 브랜치는 Redis가 꺼져 있으면 앱이 시작하지 않습니다.

## AI 키와 모델 이름

AI 기능(PART 06 이후)을 실제로 호출하려면 `.env`에 각 서비스의 키를 채웁니다. 키는 이 저장소에 없습니다.

```bash
OPENAI_API_KEY=
ANTHROPIC_API_KEY=
GOOGLE_API_KEY=
```

모델 이름은 자주 바뀝니다. 코드는 `app/config.py`의 `AI_MODEL_*` 값만 참조하므로 그 한 곳만 고치면 됩니다. `.env`에 같은 이름의 줄을 적어 덮어써도 됩니다.

푸시 알림(PART 05 Ch 05)은 Firebase 서비스 계정 키 파일이 필요합니다. 파일은 저장소에 없고 `FIREBASE_CREDENTIALS_PATH`(기본값 `firebase-credentials.json`)가 가리키는 곳에 직접 둡니다.

이 저장소의 AI 응답은 실제 호출로 확인하지 않았고, 응답 꼴을 흉내 내는 모의 서버로 확인했습니다. 실제 서비스에서는 응답이 다를 수 있습니다.

## 운영 배포

PART 12 브랜치(`part12/chapter-02` 이후)에 운영용 파일이 있습니다. `.env.prod.example`을 `.env.prod`로 복사해 값을 채운 뒤 교재 PART 12의 순서를 따릅니다. 인증서와 Nginx 설정도 교재를 따라 준비합니다.

```bash
cp .env.prod.example .env.prod
./deploy.sh
```
