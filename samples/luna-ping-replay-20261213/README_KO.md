# OpenAI Agent Trace 샘플

실제 Luna low의 `ping` 요청·응답 2개를 `openai-agent-trace` 수집기에 재생해 만든 파일 형식 샘플입니다. 두 번째 요청에는 첫 번째 도구 호출의 결과가 포함되어 있습니다.

샘플을 준비하며 모델을 추가 호출한 횟수는 0회입니다. `events.jsonl`의 시각과 `transport_ns`는 로컬 재생을 측정한 값입니다. 원래 API 요청 시간과 지연은 원본 실행 기록에서 확인해야 합니다.

```text
events.jsonl
blobs/
  <sha256>.json      4개 본문 파일
health.json
provenance.json
verification.json
verify_sample.py
```

| 파일 | 확인할 내용 |
|---|---|
| `events.jsonl` | 요청·응답 순서와 ID, 본문 참조, 첫 도구 결과가 다음 요청에 전달된 연결 |
| `blobs/*.json` | 모델 설정과 입력, 실제 반환된 응답·도구 호출·토큰 사용량. 이벤트의 `body_ref`로 찾습니다. |
| `health.json` | 수집 종료 여부와 요청·응답 수, 기록 실패 수 |
| `provenance.json` | 샘플 생성 방식, 원래 응답 ID, 사용한 수집기 코드 해시 |
| `verification.json` | 기존 스킬 검사기의 본문 참조·해시·호출 연결 검사 결과 |

압축을 푼 폴더에서 아래 명령으로 확인할 수 있습니다. Python 3.10 이상을 사용하며 추가 패키지는 필요하지 않습니다.

```sh
python verify_sample.py
```

이 명령은 샘플 파일을 읽어 JSON 형식, 본문 해시와 크기, 수집기 상태, 요청·응답 및 도구 결과 연결을 검사합니다.

실제 V3 실행에서는 모델 수집 파일이 `<실행 폴더>/observer/`에 생성됩니다. Python·작업공간 실행은 `observer-execution/` 아래의 `events.jsonl`, `bodies.jsonl`, `health.json`에 기록하며 모델 기록과 `call_id`로 연결합니다.

기존 스킬 소스는 [GitHub main 브랜치](https://github.com/jiinuu/openai-agent-trace/tree/main)에서 확인할 수 있습니다.
