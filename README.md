# Marvis Bot
> **A must-have Personal AI for people who keep forgetting ideas or find scheduling annoying.**  
> **My + Jarvis = Marvis**
Marvis Bot is a personal Telegram-based AI assistant running on a Mac mini (it ran on an Oracle Cloud Ubuntu server until 2026-09).
---
## 🇺🇸 English
## Introduction
**Marvis Bot** is a personal Telegram-based AI assistant running on a Mac mini (it ran on an Oracle Cloud Ubuntu server until 2026-09).
When the user sends a message through Telegram, Marvis generates a response using the Gemini API, converts the answer into a Korean mp3 voice file using gTTS, and sends both the text and audio response back through Telegram.
> A must-have Personal AI for people who keep forgetting ideas or find scheduling annoying.  
> **My + Jarvis = Marvis**
## Project Goal
The goal of this project is to build a lightweight personal AI assistant that can be used quickly from Telegram.
Main workflow:
```txt
Send a Telegram message
→ Generate an answer with Gemini API
→ Convert the answer into Korean speech with gTTS
→ Send both text and mp3 audio back to Telegram
→ Listen with AirPods while moving

Features

* Receive Telegram text messages
* Generate responses with Gemini API
* Convert Korean text into mp3 speech
* Send both text and audio responses
* Run continuously on a Mac mini
* Background execution with a macOS LaunchDaemon
* Automatic start at boot and restart after a crash

Tech Stack

Area	Technology
Server	Mac mini (since 2026-09)
OS	macOS
Bot Framework	python-telegram-bot
AI Model	Google Gemini API (google-genai, function calling)
TTS	gTTS
Process Manager	launchd (LaunchDaemon)
Language	Python

Server Environment (history)

Until 2026-09 the bot ran on an Oracle Cloud Always Free instance
(VM.Standard.E2.1.Micro, Ubuntu 22.04, systemd). It now runs on the Mac mini;
see "Running on the Mac mini" below. The Oracle-era setup notes further down
(server installation, systemd, cost notes, current status) are kept as a record
of the earlier deployment.

Data Storage

All state lives in a single SQLite file, `marvis.db`, created next to `bot.py`.
Set `MARVIS_DB_FILE` to use a different path (tests, a second instance).

* Every record has a permanent UUID plus a stable display number (`seq`) that is
  never reassigned, so `/done 12` always refers to the same item.
* Nothing is deleted. Past schedules and `/forget_all_marvis` set an `archived`
  flag, so history is preserved.
* An append-only `events` table records every incoming utterance and every state
  change.

On first start, `marvis/migrate.py` moves existing `marvis_*.json` files into the
database and leaves a `.bak` copy of each. It is safe to run more than once, and
can be run on its own:

```bash
# macOS has no bare `python`; activate the shared AI venv first.
source /Users/jinwoong_kim/Desktop/project/Project_AI/_venvs/ai/bin/activate
python -m marvis.migrate
```

Run the regression tests with:

```bash
source /Users/jinwoong_kim/Desktop/project/Project_AI/_venvs/ai/bin/activate
python -m unittest discover -s tests
```

Running on the Mac mini

Marvis runs as a `LaunchDaemon`, so it starts at boot without anyone logging in
and restarts if it crashes. It uses its own virtualenv at
`_venvs/marvis` (Python 3.12) rather than the shared `ai` environment — another
project's `pip install` should not be able to break a service that runs all day.

Moving from the Ubuntu server:

```bash
./deploy/migrate-from-oracle.sh ubuntu@<server-ip> ~/.ssh/<key>
sudo ./deploy/install-macos.sh
```

The first script stops the remote bot, checkpoints its WAL, copies `.env` and
`marvis.db` over, and verifies the database. It leaves the Oracle instance
alive — only stopped — so you can go back. The second installs the daemon and
sets `pmset` so the machine never sleeps and comes back after a power cut.

```bash
sudo launchctl print system/com.marvis.bot | head -20   # status
tail -f ~/Library/Logs/marvis/bot.log                   # logs
sudo ./deploy/uninstall-macos.sh                        # stop and remove
```

Three things that silently break an always-on Mac:

* **Sleep** — handled by the installer (`pmset`).
* **FileVault** — a reboot leaves the disk locked until someone logs in, and the
  daemon will not start until then. Check with `fdesetup status`.
* **Privacy protection** — the project lives under `~/Desktop`, which macOS
  guards. A LaunchDaemon has no GUI session to answer the permission prompt, so
  it hangs inside `getcwd()` before running a single line, writing no logs and
  opening no sockets. Grant Full Disk Access to the Python binary that actually
  runs (`ps aux | grep bot.py` shows its path — the real Homebrew binary, not
  the venv symlink) in System Settings → Privacy & Security → Full Disk Access.

When restarting by hand, wait for the old process to go before bootstrapping the
new one. A daemon stuck in a kernel call does not die immediately, and
bootstrapping while it is still unloading fails with `Input/output error 5`:

```bash
sudo launchctl bootout system/com.marvis.bot; sleep 8
sudo launchctl bootstrap system /Library/LaunchDaemons/com.marvis.bot.plist
```

Siri Shortcut

The Shortcut posts to the local webhook over Tailscale, so there is no tunnel to
run and the address never changes:

```
http://100.96.86.10:8081/capture
```

Plain `http`, not `https` — the webhook speaks HTTP, and an `https://` URL fails
the TLS handshake. Keep the `X-Marvis-Secret` header. Set `SIRI_WEBHOOK_HOST` in
`.env` to the machine's Tailscale address; the server retries the bind until the
interface is up, so boot order does not matter.

Starting Over

`/forget_all_marvis` in Telegram archives: items drop out of every query and
answer, but the rows stay and can be brought back. To actually delete them, use
the CLI — it is deliberately not a bot command, because a mistyped Telegram
message should not be able to destroy the database.

```bash
source /Users/jinwoong_kim/Desktop/project/Project_AI/_venvs/ai/bin/activate
python -m marvis.reset --dry-run     # show what would go, delete nothing
python -m marvis.reset               # memories and schedules only
python -m marvis.reset --projects    # those, plus projects
python -m marvis.reset --all         # everything, including the event log
```

It asks you to type `RESET` before proceeding, and always writes a JSON copy of
the affected tables to `backups/` first. Display numbers (`seq`) restart from 1.

The event log is excluded by default on purpose: it holds every utterance the
bot has received and is the source material for the eval golden set. `--events`
and `--all` delete it, and the command warns before doing so.

Routing

Marvis has two routers. `MARVIS_ROUTER` decides which one answers the user.

| Mode | Behaviour |
|---|---|
| `regex` | Keyword and regex routing only. |
| `shadow` | Regex answers the user; the LLM runs alongside and only writes to the event log. Disagreements are recorded as `router.disagreed`. |
| `llm` | The LLM router answers, using function calling. |

`shadow` is the default: deploying changes nothing the user sees, and the
disagreements it records become the eval golden set. Switch with one env var.

Provider is selected with `MARVIS_LLM_PROVIDER` (`gemini` by default) and the
model with `GEMINI_MODEL`. Tool definitions live in one place,
`marvis/llm/tools.py`, so adapters only translate schemas.

Evaluation

The router is scored on which tool it calls with which arguments — reply
wording is not graded.

```bash
source /Users/jinwoong_kim/Desktop/project/Project_AI/_venvs/ai/bin/activate
python -m evals.run_eval                 # all cases
python -m evals.run_eval --tag 상대날짜   # one category
python -m evals.run_eval --no-cache      # ignore the response cache
```

Cases live in `evals/golden.jsonl`, one JSON object per line. A case may pin
`today`, so absolute dates in the expected arguments stay correct over time.
Each case runs against a throwaway database, and responses are cached by prompt
hash so re-runs cost nothing unless the prompt changed.

While `shadow` is running, the two routers' judgements pile up as
`router.agreed` and `router.disagreed` events. Review them with:

```bash
python -m marvis.shadow_report              # summary and disagreement patterns
python -m marvis.shadow_report --detail     # every disagreement in full
python -m marvis.shadow_report --since 7    # last 7 days only
python -m marvis.shadow_report --export     # write golden-set candidates
```

`--export` writes to `evals/candidates.jsonl`, never to the golden set. Each
candidate carries `_review.confirmed: false` and the expected tool is only what
the LLM happened to choose. Grading a model against its own answers is not a
score, so read each one, correct it, add tags, then move it into
`evals/golden.jsonl` by hand.

Project Structure

marvis-bot/
├── bot.py                 # Application entry point
├── marvis/
│   ├── app.py             # Telegram application setup
│   ├── core.py            # Single processing path shared by every input
│   ├── handlers.py        # Telegram adapter (sending only)
│   ├── webhook.py         # Siri Shortcut adapter (sending only)
│   ├── agent.py           # Tool-calling loop with validation and retry
│   ├── llm/
│   │   ├── base.py        # Provider-neutral message and tool-call types
│   │   ├── tools.py       # Tool schemas and implementations, in one place
│   │   ├── gemini.py      # google-genai adapter
│   │   └── factory.py     # Provider selection
│   ├── ai.py              # Single-shot prompt (regex router and briefing)
│   ├── db.py              # SQLite connection, schema, event log
│   ├── migrate.py         # One-time JSON to SQLite migration
│   ├── reset.py           # Destructive reset CLI, with backup
│   ├── shadow_report.py   # Router disagreement review
│   ├── memory.py          # Memory management and formatting
│   ├── projects.py        # Side project status
│   ├── schedule_parser.py # Date/time parsing and classification
│   ├── reminders.py       # Proactive reminder loop
│   ├── voice.py           # Korean TTS responses
│   ├── storage.py         # Settings stored in SQLite
│   ├── settings.py        # Environment and path settings
│   └── time_utils.py      # Korea-time helpers
├── deploy/
│   ├── com.marvis.bot.plist   # macOS LaunchDaemon
│   ├── install-macos.sh       # Install the daemon and power settings
│   ├── uninstall-macos.sh
│   └── migrate-from-oracle.sh # Move data off the Ubuntu server
├── evals/
│   ├── golden.jsonl       # Router golden set
│   └── run_eval.py        # Scores tool choice and argument accuracy
├── tests/
│   ├── test_phase0.py     # Regression tests for the storage rewrite
│   ├── test_phase1.py     # Tool validation and agent loop
│   ├── test_reset.py      # Reset scope and backup
│   └── test_shadow_report.py  # Candidate export safety
├── requirements.txt
├── README.md
├── .env.example
├── .gitignore
└── voices/

Environment Variables

Create a .env file in the project root.

TELEGRAM_BOT_TOKEN=your_telegram_bot_token_here
GEMINI_API_KEY=your_gemini_api_key_here

Do not commit the .env file to GitHub because it contains sensitive credentials.

Installation

Local development on this Mac uses the shared AI environment:

```bash
source /Users/jinwoong_kim/Desktop/project/Project_AI/_venvs/ai/bin/activate
python bot.py
```

VS Code is configured to select this interpreter automatically. Do not create a
project-local `venv` or `.venv` directory.

Server installation (Oracle-era record; the current deployment is the LaunchDaemon above):

1. Connect to the server

ssh -i "/path/to/private-key.key" ubuntu@your-server-ip

2. Move to the project directory

cd ~/marvis-bot

3. Create and activate a Python virtual environment

python3 -m venv venv
source venv/bin/activate

4. Install dependencies

pip install -r requirements.txt

Or install them manually:

pip install python-telegram-bot google-generativeai gTTS python-dotenv

5. Create .env

nano .env

Add the following values:

TELEGRAM_BOT_TOKEN=your_telegram_bot_token_here
GEMINI_API_KEY=your_gemini_api_key_here

Save with:

Ctrl + O
Enter
Ctrl + X

Manual Run (Oracle-era record)

source venv/bin/activate
python bot.py

If the bot starts correctly, the terminal shows:

Marvis bot is running...

Then send a message to the Telegram bot.

systemd Service Setup (Oracle-era record; now a macOS LaunchDaemon)

To keep the bot running after closing the SSH session, register it as a systemd service.

1. Create the service file

sudo nano /etc/systemd/system/marvis-bot.service

2. Paste the service configuration

[Unit]
Description=Marvis Telegram Gemini Bot
After=network.target
[Service]
User=ubuntu
WorkingDirectory=/home/ubuntu/marvis-bot
Environment="PATH=/home/ubuntu/marvis-bot/venv/bin"
ExecStart=/home/ubuntu/marvis-bot/venv/bin/python /home/ubuntu/marvis-bot/bot.py
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target

3. Enable and start the service

sudo systemctl daemon-reload
sudo systemctl enable marvis-bot
sudo systemctl start marvis-bot

4. Check status

sudo systemctl status marvis-bot

Expected result:

Active: active (running)

Exit the status screen with:

q

Useful Service Commands (Oracle-era record)

Check status:

sudo systemctl status marvis-bot

Restart the bot:

sudo systemctl restart marvis-bot

Stop the bot:

sudo systemctl stop marvis-bot

View logs:

journalctl -u marvis-bot -f

Troubleshooting (Oracle-era notes)

SSH key permission error

If SSH shows a key permission error, run:

chmod 600 "/path/to/private-key.key"

Then connect again:

ssh -i "/path/to/private-key.key" ubuntu@your-server-ip

Gemini model 404 error

The initial model name was:

model = genai.GenerativeModel("gemini-1.5-flash")

It caused the following error:

404 models/gemini-1.5-flash is not found

The issue was resolved by changing the model to:

model = genai.GenerativeModel("gemini-2.5-flash")

google.generativeai FutureWarning

The bot may show a warning that the google.generativeai package is deprecated.

This is currently only a warning. The bot still works.
The code can be migrated to the newer google.genai SDK in the future.

Cost Notes (Oracle-era record)

This project was designed for free-tier usage.

Status when checked on Oracle (the Oracle instance is no longer used):

* Oracle instance: VM.Standard.E2.1.Micro
* Gemini API: Free tier
* Google Cloud Billing: disabled / no active billing account
* Telegram Bot API: free
* gTTS library: free to use in this setup

Important precautions:

* Do not enable Google Cloud Billing unless needed
* Do not expose the Gemini API key
* Do not expose the Telegram Bot Token
* Do not commit .env
* Do not create paid Oracle resources such as Load Balancer, NAT Gateway, paid database, or extra block volumes

Current Status (as of the first Oracle deployment, not current)

* Oracle server created
* SSH connection completed
* Python virtual environment created
* Required packages installed
* Telegram Bot Token configured
* Gemini API Key configured
* Gemini 2.5 Flash response tested successfully
* Text and mp3 audio response tested successfully
* systemd service registered
* Service status confirmed as active (running)

Future Improvements

* iPhone Shortcuts integration
* Direct voice input workflow
* Chat history memory
* Schedule management
* Idea memo feature
* More natural TTS
* Migration from google.generativeai to google.genai
* Local mini PC deployment after testing

⸻

🇰🇷 Korean

Marvis Bot 소개

Marvis Bot은 Mac mini 위에서 실행되는 개인용 Telegram AI 비서입니다. (2026-09까지는 Oracle Cloud Ubuntu 서버에서 실행했습니다.)

사용자가 Telegram으로 메시지를 보내면, Marvis는 Gemini API를 통해 답변을 생성하고, gTTS를 이용해 답변을 한국어 음성 mp3 파일로 변환한 뒤, 텍스트 답변과 음성 답변을 함께 Telegram으로 전송합니다.

자꾸 아이디어를 까먹거나 스케쥴링이 귀찮은 사람에게 필수인 Personal AI,
My + Jarvis = Marvis

프로젝트 목표

이 프로젝트의 목표는 이동 중에도 빠르게 사용할 수 있는 개인 AI 비서를 만드는 것입니다.

주요 사용 흐름은 다음과 같습니다.

Telegram 메시지 입력
→ Gemini API 답변 생성
→ gTTS로 한국어 음성 변환
→ Telegram으로 텍스트 + mp3 음성 답변 전송
→ AirPods로 이동 중 청취

주요 기능

* Telegram 텍스트 메시지 수신
* Gemini API 기반 답변 생성
* 한국어 음성 mp3 변환
* 텍스트 답변 + 음성 답변 동시 전송
* Mac mini에서 24시간 대기
* macOS LaunchDaemon을 통한 백그라운드 실행
* 부팅 시 자동 시작, 비정상 종료 시 자동 재시작

기술 스택

구분	기술
Server	Mac mini (2026-09부터)
OS	macOS
Bot Framework	python-telegram-bot
AI Model	Google Gemini API (google-genai, function calling)
TTS	gTTS
Process Manager	launchd (LaunchDaemon)
Language	Python

서버 환경 (이력)

2026-09까지는 Oracle Cloud Always Free 인스턴스(VM.Standard.E2.1.Micro,
Ubuntu 22.04, systemd)에서 실행했고, 지금은 Mac mini에서 실행합니다. 위의
"Running on the Mac mini" 절을 참고하세요. 아래 Oracle 시절의 설치·systemd·비용·
진행 상태 내용은 이전 배포의 기록으로 남겨 둡니다.

프로젝트 구조

marvis-bot/
├── bot.py                 # 실행 진입점
├── marvis/
│   ├── app.py             # Telegram 애플리케이션 구성
│   ├── core.py            # 모든 입력이 지나가는 단일 처리 경로
│   ├── handlers.py        # Telegram 어댑터 (전송만 담당)
│   ├── webhook.py         # Siri 단축어 어댑터 (전송만 담당)
│   ├── agent.py           # 검증·재시도가 있는 도구 호출 루프
│   ├── llm/
│   │   ├── base.py        # 프로바이더 중립 메시지·도구호출 타입
│   │   ├── tools.py       # 도구 스키마와 구현을 한 자리에
│   │   ├── gemini.py      # google-genai 어댑터
│   │   └── factory.py     # 프로바이더 선택
│   ├── ai.py              # 단발 프롬프트 (정규식 라우터·브리핑)
│   ├── db.py              # SQLite 연결·스키마·이벤트 로그
│   ├── migrate.py         # JSON → SQLite 1회성 마이그레이션
│   ├── reset.py           # 실제 삭제 CLI (백업 후 진행)
│   ├── shadow_report.py   # 라우터 불일치 검토
│   ├── memory.py          # 기억 관리 및 출력 형식
│   ├── projects.py        # 사이드 프로젝트 진행 상태
│   ├── schedule_parser.py # 일정 분류와 날짜·시간 파싱
│   ├── reminders.py       # 능동 알림 루프
│   ├── voice.py           # 한국어 음성 답변
│   ├── storage.py         # 설정 값 저장 (SQLite)
│   ├── settings.py        # 환경 변수 및 경로 설정
│   └── time_utils.py      # 한국 시간 유틸리티
├── deploy/
│   ├── com.marvis.bot.plist   # macOS LaunchDaemon
│   ├── install-macos.sh       # 데몬·전원 설정 설치
│   ├── uninstall-macos.sh
│   └── migrate-from-oracle.sh # 우분투 서버에서 데이터 이전
├── evals/
│   ├── golden.jsonl       # 라우터 골든셋
│   └── run_eval.py        # 도구 선택·인자 정확도 채점
├── tests/
│   ├── test_phase0.py     # 저장소 재작성 회귀 테스트
│   ├── test_phase1.py     # 도구 검증과 에이전트 루프
│   ├── test_reset.py      # 초기화 범위와 백업
│   └── test_shadow_report.py  # 후보 내보내기 안전장치
├── requirements.txt
├── README.md
├── .env.example
├── .gitignore
└── voices/

환경 변수 설정

프로젝트 루트에 .env 파일을 생성합니다.

TELEGRAM_BOT_TOKEN=your_telegram_bot_token_here
GEMINI_API_KEY=your_gemini_api_key_here

.env 파일에는 민감한 API 키가 들어가므로 GitHub에 올리면 안 됩니다.

설치 방법 (Oracle 시절 기록, 현재 배포는 위의 LaunchDaemon)

1. 서버 접속

ssh -i "/path/to/private-key.key" ubuntu@your-server-ip

2. 프로젝트 폴더 이동

cd ~/marvis-bot

3. Python 가상환경 생성 및 활성화

python3 -m venv venv
source venv/bin/activate

4. 패키지 설치

pip install -r requirements.txt

또는 직접 설치합니다.

pip install python-telegram-bot google-generativeai gTTS python-dotenv

5. .env 파일 생성

nano .env

아래 내용을 입력합니다.

TELEGRAM_BOT_TOKEN=your_telegram_bot_token_here
GEMINI_API_KEY=your_gemini_api_key_here

저장 방법:

Ctrl + O
Enter
Ctrl + X

수동 실행 (Oracle 시절 기록)

source venv/bin/activate
python bot.py

정상 실행 시 아래 문구가 출력됩니다.

Marvis bot is running...

이후 Telegram 봇에게 메시지를 보내면 텍스트 답변과 음성 mp3 파일을 받을 수 있습니다.

systemd 서비스 등록 (Oracle 시절 기록, 현재는 macOS LaunchDaemon)

SSH 터미널을 닫아도 봇이 계속 실행되도록 systemd 서비스로 등록합니다.

1. 서비스 파일 생성

sudo nano /etc/systemd/system/marvis-bot.service

2. 서비스 설정 입력

[Unit]
Description=Marvis Telegram Gemini Bot
After=network.target
[Service]
User=ubuntu
WorkingDirectory=/home/ubuntu/marvis-bot
Environment="PATH=/home/ubuntu/marvis-bot/venv/bin"
ExecStart=/home/ubuntu/marvis-bot/venv/bin/python /home/ubuntu/marvis-bot/bot.py
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target

3. 서비스 실행

sudo systemctl daemon-reload
sudo systemctl enable marvis-bot
sudo systemctl start marvis-bot

4. 상태 확인

sudo systemctl status marvis-bot

정상 상태:

Active: active (running)

상태 화면에서 나올 때는 q를 누릅니다.

자주 쓰는 명령어 (Oracle 시절 기록)

상태 확인:

sudo systemctl status marvis-bot

재시작:

sudo systemctl restart marvis-bot

중지:

sudo systemctl stop marvis-bot

로그 확인:

journalctl -u marvis-bot -f

트러블슈팅 (Oracle 시절 기록)

SSH 키 권한 오류

SSH 접속 시 키 권한 오류가 발생하면 아래 명령어를 실행합니다.

chmod 600 "/path/to/private-key.key"

이후 다시 접속합니다.

ssh -i "/path/to/private-key.key" ubuntu@your-server-ip

Gemini 모델 404 오류

초기 모델명으로 아래를 사용했을 때 오류가 발생했습니다.

model = genai.GenerativeModel("gemini-1.5-flash")

오류 내용:

404 models/gemini-1.5-flash is not found

해결 방법은 모델명을 아래처럼 변경하는 것이었습니다.

model = genai.GenerativeModel("gemini-2.5-flash")

google.generativeai FutureWarning

google.generativeai 패키지가 deprecated 예정이라는 경고가 출력될 수 있습니다.

현재는 경고일 뿐이며 봇은 정상 실행됩니다.
추후 google.genai SDK로 마이그레이션할 예정입니다.

비용 관련 주의사항 (Oracle 시절 기록)

이 프로젝트는 무료 티어 사용을 기준으로 구성했습니다.

Oracle 사용 당시 확인한 상태 (지금은 Oracle 인스턴스를 쓰지 않음):

* Oracle instance: VM.Standard.E2.1.Micro
* Gemini API: Free tier
* Google Cloud Billing: disabled / no active billing account
* Telegram Bot API: free
* gTTS library: free to use in this setup

주의사항:

* Google Cloud Billing을 활성화하지 않기
* Gemini API Key를 공개하지 않기
* Telegram Bot Token을 공개하지 않기
* .env 파일을 GitHub에 올리지 않기
* Oracle에서 Load Balancer, NAT Gateway, 유료 DB, 추가 Block Volume 같은 유료 리소스를 만들지 않기

현재 진행 상태 (첫 Oracle 배포 시점 기록, 현재 상태 아님)

* Oracle 서버 생성 완료
* SSH 접속 완료
* Python 가상환경 생성 완료
* 필요한 패키지 설치 완료
* Telegram Bot Token 설정 완료
* Gemini API Key 설정 완료
* Gemini 2.5 Flash 모델로 정상 응답 확인
* 텍스트 답변 및 음성 mp3 전송 테스트 완료
* systemd 서비스 등록 완료
* 서비스 상태 active (running) 확인 완료

향후 개선 계획

* iPhone Shortcuts 연동
* 음성 입력 자동화
* 대화 히스토리 저장
* 일정 관리 기능 추가
* 아이디어 메모 기능 추가
* 더 자연스러운 TTS 적용
* google.generativeai에서 google.genai로 마이그레이션
* 로컬 미니 PC 환경으로 이전 테스트

---

## SECRETARY 연동 — 프로젝트 상태 자동 반영

Marvis의 `projects` 테이블은 더 이상 손으로 채우지 않습니다. 각 프로젝트
저장소의 `_STATUS.md`가 유일한 원본이고, Marvis는 그 사본을 들고 있습니다.

```
~/Desktop/project/<프로젝트>/_STATUS.md      원본 (사람이 씀)
        ↓  SECRETARY/render.py — 파서는 여기 하나뿐
~/Desktop/project/SECRETARY/_index/all_status.json   기계용 색인
        ↓  marvis/secretary.py
Marvis projects 테이블 (사본)
```

두 도구는 같은 맥미니, 같은 디스크에 있습니다. 네트워크로 받아오는 게 아니라
파일을 여는 것이라, 옮기는 타이머도 감시할 데몬도 없습니다.

### 언제 당겨오나

`marvis.secretary.sync()`가 호출되는 곳은 세 군데입니다.

| 시점 | 이유 |
|---|---|
| 봇 시작 (`app.main`) | 켜지자마자 최신. 로그 한 줄로 연동 생존 확인 |
| 아침 브리핑 직전 (`reminders`) | 브리핑이 어제 상태를 읽지 않도록 |
| 프로젝트 조회 (`list_projects`, `ask_gemini`) | 물어본 순간이 최신 |

28개 재생성이 0.1초라 미리 만들어 둘 이유가 없습니다. 다만 메시지마다
`render.py`를 새로 띄우지 않도록 재생성에는 60초 하한을 둡니다
(`_MIN_REFRESH_INTERVAL_SECONDS`).

### 규칙

* **조인 키는 이름이 아니라 경로**(`projects.status_path`)입니다. 이름은 사람이
  언제든 바꾸고 괄호가 붙지만 경로는 안정적입니다.
* **`muted_from_briefing`은 동기화가 건드리지 않습니다.** "브리핑에서 빼줘"는
  SECRETARY가 모르는 Marvis 쪽 취향이라, 매번 되살리면 안 됩니다.
* **`_STATUS.md`가 사라져도 지우지 않고 보관**(`archived = 1`)합니다. 파일이
  돌아오면 보관이 풀립니다.
* **손으로 만든 프로젝트**(`status_path IS NULL`)는 동기화 대상이 아닙니다.
* SECRETARY의 4단계(진행중/관찰중/멈춤/종료)를 Marvis의 2단계로 좁히되, 원래
  상태는 `sub_status`에 남깁니다. 아침 브리핑은 `진행중`만 읽어줍니다.
* `blockers`가 있으면 `next`보다 그것을 보여줍니다. 소리로 듣는 한 줄이라
  둘을 이어 붙이지 않습니다.

### 고치면 파일에 씁니다 (write-back)

텔레그램에서 "다음할일은 ~", "중단할게" 라고 하면 DB가 아니라 **`_STATUS.md`가
고쳐집니다.** DB만 고치면 다음 동기화가 파일 내용으로 덮어써서, 사용자에게는
저장된 것처럼 보이는데 실제로는 사라집니다.

```
update_project()
   ├ status_path 있음 → _STATUS.md 수정 → render.py 재생성 → 검증 → sync()
   └ status_path 없음 → 예전대로 DB 수정 (손으로 만든 프로젝트)
```

| 고치는 것 | 어디에 |
|---|---|
| `status` | 프론트매터 `status:` |
| `next_steps` | 프론트매터 `next:` **맨 앞에 추가** (나머지는 남음, 빈 문자열이면 비움) |
| `blockers` | 프론트매터 `blockers:` (빈 배열을 주면 비움) |
| `note` | 본문 `## 한 줄 요약` 절 |
| `muted_from_briefing` | **DB에만.** SECRETARY가 모르는 값입니다 |

쓰고 나면 `updated:`를 오늘 날짜로 올립니다. 사람이 손으로 고칠 때 하는 것과
같습니다. `status:` 뒤에 붙은 주석은 그대로 둡니다.

**검증이 핵심입니다.** 프론트매터를 고치는 건 텍스트 수술이지 파싱이 아닙니다.
우리가 쓴 것과 `render.py`가 읽는 것이 같다는 보장은, 쓴 뒤에 색인을 다시
만들어 **그 단일 파서가 무엇을 읽었는지 확인하는 것**뿐입니다. 어긋나면
파일을 원래대로 되돌리고 `WriteBackError`를 올립니다. 쓰기는 같은 디렉터리에
임시 파일로 한 뒤 바꿔치기하므로, 중간에 죽어도 반쯤 쓰다 만 `_STATUS.md`는
남지 않습니다.

`WriteBackError`가 나면 **DB는 건드리지 않고** 사용자에게 그대로 알립니다.
저장된 척하지 않습니다.

되돌릴 수 없는 정보가 하나 있습니다. Marvis의 `중단`은 SECRETARY의
관찰중/멈춤/종료가 합쳐진 것이라, `sub_status`가 그 셋 중 하나일 때만 그대로
쓰고 아니면(`일시정지` 같은 Marvis 고유 태그) `멈춤`으로 적습니다. 그래서
응답은 요청한 말이 아니라 **실제로 파일에 남은 값**을 알려줍니다.

### 갑자기 떠오른 것은 따로 적습니다

`next:` 는 하기로 정리된 계획입니다. 샤워하다 떠오른 착상을 거기 넣으면 둘이
섞여서 아침 브리핑이 "정해진 일"인지 "그냥 든 생각"인지 구분되지 않습니다.

그래서 본문 맨 아래에 별도 절을 둡니다.

```markdown
## [텔레그램 전송]
<!-- 진웅이 텔레그램으로 그때그때 보낸 것.
     코드나 git 이력에서 나온 내용이 아니라 즉흥적으로 떠오른 착상이다.
     ... 여기 있다는 이유만으로 합의된 계획이 아니다. -->
- 2026-09-03 10:58 — 유저정보 수집
```

주석은 나중에 이 파일을 여는 사람이나 에이전트(Claude Code, Codex)를 위한
표지입니다. 마크다운 렌더링에는 안 보이고 원문을 읽는 쪽에는 반드시 보입니다.
`_STATUS.md` 의 다른 내용은 코드와 커밋에서 나온 사실이지만 이 절은 아니라는
것을, 읽는 쪽이 물어보지 않고도 알아야 합니다.

```
텔레그램: "소곤.zip 아이디어 유저정보 수집"
       → '소곤.zip (Sogon.zip)' _STATUS.md에 적었습니다.
         - 2026-09-03 10:58 — 유저정보 수집
```

* **`프로젝트` 라는 낱말을 요구하지 않습니다.** 갑자기 떠올라 던지는 말에
  격식을 요구하면 결국 안 쓰게 됩니다. 대신 **이름이 실제 프로젝트로 풀릴 때만**
  이 경로로 갑니다. "좋은 아이디어가 있어" 는 여기 걸리지 않습니다.
* 키워드는 `아이디어` 또는 `메모`, 뒤에 `:` 는 있어도 없어도 됩니다.
* **덧붙이기만 합니다.** 기존 항목을 지우거나 바꾸지 않습니다.
* **`updated:` 를 올리지 않습니다.** 떠오른 걸 적어둔 것은 상태 갱신이 아니고,
  올리면 대시보드의 "며칠 전" 이 거짓말이 됩니다. 대신 항목마다 날짜를 답니다.
* 응답은 "적어뒀습니다" 가 아니라 **파일에 실제로 적힌 줄을 그대로** 돌려줍니다.
* `render.py` 는 이 절을 읽지 않습니다(프론트매터와 `## 한 줄 요약` 만 봅니다).
  그래서 검증도 색인이 아니라 파일을 다시 읽어서 합니다.

정리해서 `next` 로 올릴지는 사람이 판단합니다. Marvis 는 옮기지 않습니다.

### 실패해도 브리핑은 나갑니다

SECRETARY가 없거나 `render.py`가 깨져도 `sync()`는 예외를 올리지 않고
경고만 남깁니다. 재생성에 실패하면 마지막으로 성공한 색인을 씁니다.

### 다른 위치에 두려면

```bash
MARVIS_SECRETARY_DIR=/path/to/SECRETARY
```

기본값은 `BASE_DIR.parents[2] / "SECRETARY"`입니다. 테스트는 이 값을 없는
경로로 돌려 실제 SECRETARY를 건드리지 않습니다.

## 개인 비서와 프로젝트 봇으로 전환

두 봇은 `bot.py` 한 프로세스에서 실행합니다. 같은 SQLite 데이터와 프로젝트 처리 코드를 공유하며, 알림 루프·SECRETARY 시작 동기화·Siri·StackChan 서버는 한 번만 시작합니다. 같은 DB의 두 번째 새 프로세스는 파일 잠금으로 거부됩니다. **기존 버전은 이 잠금을 모릅니다. 전환 시 기존 프로세스를 먼저 중단해야 합니다.** 서비스 두 개를 설치하지 마세요.

1. Telegram의 BotFather에서 `/newbot`으로 프로젝트 봇을 생성합니다. 기존 봇은 개인 비서로 사용하거나, 개인용도 새로 생성할 수 있습니다. 토큰은 로컬 `.env`에만 입력하세요. 대화나 Git에 붙이지 마세요.
2. `.env.example`의 `PERSONAL_TELEGRAM_*`, `PROJECT_TELEGRAM_*`를 참고해 두 토큰과 각각의 허용 사용자 ID를 설정합니다. 사용자 ID는 숫자입니다. 개인 설정의 빈 값은 기존 `TELEGRAM_*`에서 승계합니다. 프로젝트 토큰과 허용 사용자 ID는 별도로 필수입니다. 같은 토큰은 거부합니다.
3. 전환·기동 후 각 봇에 `/start`를 보냅니다. 각 대화 ID가 별도 config 키로 저장됩니다. 환경변수 CHAT_ID가 있으면 그것을 우선합니다. 프로젝트 봇은 기존 대화 ID를 승계하지 않습니다. 허용 사용자의 `/start`만 등록할 수 있습니다. 고정 알림 대상이 필요하면 CHAT_ID를 명시하세요.
4. 배포 승인 후 기존 서비스를 중단하고 SQLite backup API로 DB를 백업합니다(WAL 파일을 무시하고 DB만 복사하지 마세요). 같은 DB 경로를 유지하고 `python bot.py` 또는 기존 `com.marvis.bot` 서비스 한 개로 시작합니다. `deploy/install-macos.sh`는 서비스를 재시작하므로 승인 전에 실행하지 마세요.

새 토큰 변수가 하나라도 있으면 분리 모드로 전환됩니다. 둘 다 없으면 기존 단일 봇 모드를 유지합니다. 되돌릴 때는 서비스를 중단한 뒤 새 토큰 변수를 제거하고 기존 설정으로 재시작합니다. DB를 초기화하거나 JSON을 다시 가져올 필요가 없습니다. 기억·일정·반복 규칙·프로젝트 번호와 기존 발송 상태는 유지됩니다.

개인 봇: `/schedule`, `/memory`, `/done`, `/forget_all_marvis`. 자연어로 일정 등록·조회·수정·삭제와 반복 알림을 처리합니다. 프로젝트 봇: `/projects`, `/project_update`, `/ideas`. 프로젝트별 다음 할 일·막힘·아이디어는 기존 SECRETARY writeback으로 `_STATUS.md` 또는 `_STATE.md` 원본에 기록합니다. 다른 역할의 명령은 담당 봇을 안내합니다. 자연어는 분리 모드에서 역할별로 제한한 LLM 도구를 사용하므로 `MARVIS_ROUTER`의 기존 regex/shadow 설정과 무관하게 LLM 연결이 필요합니다. 도구 실행 단계에서도 역할 밖의 호출을 거부합니다.

프로젝트 마감은 프로젝트에 유지합니다. 마감이 있다는 이유만으로 개인 일정을 생성하지 않습니다. 사용자가 알림을 명시적으로 원하면 **개인 비서 봇**에 “프로젝트 A 마감을 10월 20일 오전 9시에 알려줘”처럼 요청하세요. 프로젝트 봇은 시간 알림을 생성하지 않습니다. 개인 리마인더는 개인 토큰/대화에만 보내며 프로젝트 브리핑에는 개인 일정이 포함되지 않습니다. 브리핑 날짜도 역할별로 기록합니다. 전환 당일 기존 통합 브리핑을 이미 보냈으면 두 브리핑 모두 다음 날부터 시작합니다.

Siri 입력은 분리 모드에서 개인 역할을 사용합니다. StackChan의 기존 읽기 기능은 공유 데이터를 사용합니다. 정기 알림은 단일 작업자로 중복을 막지만 Telegram 응답 직후 프로세스가 비정상 종료되면 발송 기록 전에 재전송될 수 있습니다(API와 DB 사이의 원자적 전송은 지원하지 않습니다).

로컬 검증: `.venv/bin/python -m unittest discover -s tests -q`. 테스트는 임시 DB와 가짜 Telegram/LLM 전송을 사용합니다. 실제 토큰으로 polling하거나 운영 DB를 수정하지 않습니다. 운영 전에는 승인 후 두 봇의 `/start`, 역할별 조회, 개인 시험 알림과 다음 아침 브리핑을 확인하세요.

프론트매터 없는 상세 `_STATE.md`의 상태/다음 할 일을 처음 수정할 때는 SECRETARY 색인에서 읽은 메타데이터를 같은 파일의 프론트매터로 승계합니다. 기존 인수인계 본문과 마감 문구는 보존하고, 동일한 SECRETARY 파서로 재검증합니다. 검증 실패 시 원본으로 되돌립니다. 아이디어 추가는 프론트매터 전환 없이 원본에 덧붙입니다. `/ideas`는 원본 메모와 막힘을 LLM 없이 조회합니다.
