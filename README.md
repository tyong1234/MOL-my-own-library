# MOL — My Own Library (독립 웹 버전)

피클(Pickle) 앱 없이도 **링크 하나로 접속**해서 회원가입·로그인·랭킹·서재 구경까지 쓸 수 있는 MOL 독립 웹 배포 패키지입니다.

- 프론트엔드: `index.html` + `books-*.js` (약 4만 3천 권 도서 데이터)
- 백엔드: `app.py` (Flask, SQLite)
- 회원가입 / 로그인 / 로그아웃 / 데이터 저장 / 랭킹 / 친구 / 서재 방문 / 계정 삭제 API 포함

## Render 배포 3단계

1. **저장소 연결** — [Render](https://render.com) 로그인 후 **New → Blueprint**를 고르고 이 GitHub 저장소(`tyong1234/MOL-my-own-library`)를 연결합니다. 루트의 `render.yaml`이 자동으로 인식됩니다.
   (Blueprint 대신 **New → Web Service**로 직접 만들어도 됩니다. 그 경우 Runtime은 Python, Build Command는 `pip install -r requirements.txt`, Start Command는 `gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --threads 4 --timeout 60` 입니다.)
2. **무료 플랜 확인 후 배포** — 인스턴스 타입은 **Free**를 선택하고 **Deploy**를 누릅니다. 첫 배포는 도서 데이터 용량 때문에 1~3분 정도 걸릴 수 있습니다.
3. **링크 공유** — 배포가 끝나면 `https://mol-library.onrender.com` 형태의 주소가 나옵니다. 이 주소를 친구에게 보내면 바로 접속·가입·이용할 수 있습니다.

## 환경 변수

| 변수 | 기본값 | 설명 |
| --- | --- | --- |
| `PORT` | `5000` | 서버가 열 포트. Render가 자동으로 넣어 줍니다. |
| `DATA_DIR` | 앱 폴더의 `./data` | SQLite DB(`book_taste.db`)를 저장할 폴더. 없으면 자동 생성됩니다. |

## ⚠️ 무료 플랜 SQLite 주의사항

Render 무료 플랜은 **영구 디스크가 없어서** 서비스가 재배포·재시작·유휴 후 슬립 해제될 때 컨테이너 파일시스템이 초기화됩니다. 즉 `./data/book_taste.db`에 쌓인 회원 계정과 서재 데이터가 **초기화될 수 있습니다**.

- 가볍게 체험하거나 링크를 공유해 보는 용도라면 무료 플랜 그대로 괜찮습니다.
- 가입한 계정과 서재를 **오래 보존**하려면 Render **Persistent Disk**를 추가(유료)하고, 환경 변수 `DATA_DIR`를 디스크 마운트 경로(예: `/var/data`)로 지정하세요. 그러면 DB가 `$DATA_DIR/book_taste.db`에 저장되어 재배포 후에도 남습니다.

## 로컬 실행

```bash
pip install -r requirements.txt
PORT=5000 python3 app.py
# 브라우저에서 http://localhost:5000
```

## 참고

- 개인정보가 담긴 `*.db` 파일과 `data/` 폴더는 `.gitignore`로 제외되어 있습니다. DB는 절대 저장소에 올리지 마세요.
- 정적 파일 서빙은 `index.html`과 `.js/.css/.png/.svg/.ico` 등 허용된 확장자만 같은 폴더에서 제공하며, 디렉터리 트래버설을 차단합니다.
