# V3 실행기·Docker 기록 연결 · 0.5.0

기존 실행 인자와 모델·도구·예산을 유지하면서 전송 함수와 workspace를 감쌉니다. 0.3.2부터 live Luna 요청에는 Responses Logs 설정을 적용합니다. 설치만으로 임의 실행기가 자동 계측되지는 않습니다. 이 연결은 동기식 V3 실행기에 해당하며, 비동기·다중 모델 호출 실행기는 별도 어댑터 검증이 필요합니다.

## 설치와 실행

```sh
npx skills add jiinuu/openai-agent-trace --skill openai-agent-trace -a codex -y
python -m pip install -r SKILL/scripts/task-input-requirements.txt
```

`SKILL`은 설치된 스킬 폴더, `REPO`는 팀의 비공개 저장소 경로입니다. Git clone 안에 검토한 V3 커밋 `a6fb4832a647aae7af215d20601c4719e1e86c47`이 있어야 합니다. launcher가 로컬 Git 객체의 파일 해시를 읽어 현재 코드와 대조합니다. Git checkout의 LF/CRLF 변환만 허용하며 실제 코드 변경은 계속 거부합니다. 자동으로 네트워크 fetch·checkout·코드 수정을 하지 않습니다. 커밋이 없거나 코드가 달라졌으면 시작 전에 중단하며, 해당 버전의 소스와 manifest를 별도로 제공할 수도 있습니다.

기존 명령의 `run` 이후 인자는 그대로 전달합니다.

```sh
python SKILL/scripts/v3_trace_launcher.py --v3-root REPO --trace-out NEW_TRACE/observer -- run --data DATA --task TASK --image IMAGE --output NEW_RUN --config CONFIG --transport luna --allow-live --env-file ENV_FILE
```

Docker daemon과 신뢰하는 로컬 이미지가 실행 가능해야 합니다. `ENV_FILE`의 키와 모델 설정은 기존 Runner가 읽습니다. 키는 컨테이너에 전달하거나 로그에 기록하지 않습니다. live Luna 호출은 실제 전송 전에 `store=true`, 추론 설정이 있고 effort가 `none`이 아니면 `summary=auto`를 적용합니다. 명시한 다른 summary 값은 유지합니다. 모의 실행은 변경하지 않습니다. [공통 설정·저장 재조회 검증](responses-logs.md)을 확인합니다.

과거 설정 그대로 재현하거나 명시적인 로컬 전용 정책이 필요하면 launcher 인자에 `--preserve-response-settings`를 추가합니다. 기존 요청의 저장·요약 설정을 유지하는 옵션이며, 모델 API 호출 자체를 오프라인으로 바꾸지는 않습니다. 이번 변경은 과거 0.3.1 실행 기록에 소급 적용되지 않습니다.

Git clone이 아닌 검토 소스 snapshot에서는 `--source-manifest SOURCE_MANIFEST.json`을 추가합니다. 재실행할 때는 기존 결과를 보존하도록 새 `NEW_TRACE`·`NEW_RUN` 경로를 사용합니다. 모델만 관측하려면 `--model-only`를 추가합니다.

## 하나의 실행에 연결되는 파일

V3 실행기는 Luna 호출에서 스트리밍을 기본으로 사용합니다.
`--stream`은 계속 사용할 수 있으며, 끄려면 `--no-stream`을 지정합니다.
`--preserve-response-settings`는 저장·요약 설정에만 적용됩니다.
도구와 실행 예산은 기존 하네스가 관리합니다.
한 호출당 POST는 한 번이며, 끊긴 스트림을 새 모델 요청으로 재시도하지 않습니다.

각 `stream_receipt`는 `received_at`, `received_index`, `sequence_number`,
`arrival_ns`, `gap_ns`, `event_type`과 로컬 본문 참조를 갖습니다.
시각은 클라이언트가 완전한 SSE 프레임을 읽은 시점입니다.
실제 서버 내부 생성 시각이나 네트워크 패킷 도착 시각을 의미하지 않습니다.
`boundary_response`는 마지막 이벤트에 담긴 전체 응답을 기록합니다.
토큰·요약 개수는 그 최종 응답을 기준으로 집계합니다.
`transport_ns`는 스트림 전체를 읽고 중간 기록을 남기는 시간도 포함합니다.

감사 명령은 `streaming[]`에 수신 개수·순번 누락·중복·역전·종료 상태를 보고합니다.
서버 순번이 없으면 누락 검증은 미확인으로 표시합니다.
본문 조각은 `observer/stream-deltas.jsonl`에 저장합니다.
`python SKILL/scripts/stream_deltas.py NEW_TRACE/observer`로 검증할 수 있습니다.
원문 이벤트는 로컬 `blobs/*.json`에 저장되며, 원격 전송에는 별도 허용 필드가 필요합니다.
[필드 설명과 검증 결과](trace-fields.md)를 확인합니다.

| 파일 | 내용 |
|---|---|
| `observer.bundle.json` | 같은 `run_id`의 모델·workspace·원래 Runner 로그 경로. 경로 기준은 이 파일의 폴더 |
| `observer.responses-logs.json` | 실제 요청의 저장·요약 설정, 응답 ID·반환 요약 여부. 기본 상태는 재조회 미검증 |
| `observer/events.jsonl` | 요청·응답 ID, 도구 결과의 다음 입력 위치, 전송 함수 시간 |
| `observer/blobs/*.json` | 비공개 요청·응답 본문. 이벤트의 `body_ref`로 연결 |
| `observer/health.json` | 모델 수집기의 종료·기록 실패 상태 |
| `observer-execution/events.jsonl` | workspace 시작·종료·도구·Python 실행 구간. `call_id`·`provider_tool_call_id`로 모델 호출에 연결 |
| `observer-execution/bodies.jsonl` | 구간 시작의 `event_id`에 연결된 arguments·code·result. 같은 ID의 여러 행에서 `parts`를 합쳐 읽음 |
| `observer-execution/health.json` | 실행 수집기의 종료·기록 실패 상태 |
| 원래 `NEW_RUN/events.jsonl` | Runner가 실제로 받아 다음 모델 입력에 보낸 도구 결과 |

`result` 본문에 원래 stdout·stderr·종료 코드가 들어 있습니다. 파일 snapshot의 bytes는 `encoding: base64`로 표현합니다. workspace 시작 시 반환되는 Python 객체는 직렬화하지 않고 유형·시작 성공만 기록합니다. `call_id`가 없는 시작·종료 로그도 정상입니다.

자격 증명 형태의 문자열을 가린 코드는 `code_redacted`로 표시하며, 실제 파일의 `code_sha256`과 저장된 코드의 `recorded_code_sha256`을 구분합니다.

## 검증

```sh
python SKILL/scripts/boundary_trace.py audit --trace-dir NEW_TRACE/observer --harness-events NEW_RUN/events.jsonl
python SKILL/scripts/execution_trace.py --trace-dir NEW_TRACE/observer-execution
```

두 결과의 `status`와 `issues`를 확인합니다. 정상 실행, 모델 요청의 도구 사용, 실제 Python 실행, 최종 제출·평가 점수는 각각 구분합니다. 실패한 도구 실행도 로그가 올바르게 수집됐다면 수집 감사는 통과할 수 있습니다.

## 실제 호출이 필요한 작은 진단

아래 명령은 명시적인 `--allow-live`가 있어야 모델을 호출합니다. 새 경로를 사용하며, API 오류가 나면 같은 진단 요청을 자동 반복하지 않습니다.

```sh
python SKILL/scripts/live_v3_trace_smoke.py --allow-live --v3-root REPO --source-manifest SOURCE_MANIFEST.json --env-file ENV_FILE --image python:3.11-slim --out NEW_DIAGNOSTIC
```

합성 데이터에서 모델에게 의도한 오류 코드와 수정 코드를 생성하도록 지시합니다. V3가 재사용하는 원래 실행 루프·provider·DockerWorkspace를 사용합니다. 제조 벤치마크, V3 과학 검증 Gate, 최종 평가기를 검증하는 실험은 아닙니다. 결과는 `verification.json`에 기록됩니다.

2026-12-05 실제 Luna low 진단에서 요청·응답 2쌍, Python 실행 2회, 오류 전달 1건과 수정 성공을 확인했습니다. 두 Python 결과 모두 원래 Runner가 받은 결과와 정확히 일치했습니다. [검증 범위와 결과](https://github.com/jiinuu/openai-agent-trace/blob/v0.3.1/docs/verification/v3-trace-20261205.md)를 확인합니다.

## 시간·보존 범위

실행 코드는 실행 직전 추가적인 읽기 전용 `docker exec` 1회로 가져옵니다. 원래 에이전트 도구는 한 번만 실행하지만, 이 관측용 읽기에는 추가 시간과 프로세스 비용이 있습니다. `capture_ns`와 원래 도구의 `execution_ns`를 구분합니다. 이전 0.2.0 모델 전송 합성 시험의 2.4ms를 전체 Docker 계측 비용으로 사용하지 않습니다.

원래 workspace가 잘라 반환한 stdout·stderr는 이 수집기가 복원하지 않습니다. 파일 읽기 실패는 `code_capture_status`에 표시하며 원래 코드를 대신 만들지 않습니다. 수집 장애가 원래 반환값·예외·timeout을 바꾸거나 재시도를 추가하지 않도록 검증합니다.

원문은 비공개 로컬 파일입니다. 이 연결만으로 SDK·Weave 등 외부 수집기나 DB·대시보드에 자동 전송되지는 않습니다. 필요한 저장소·권한에 맞춰 별도 연결하고 수신·조회까지 검증합니다.
