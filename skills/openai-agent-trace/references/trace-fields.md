# 스킬 수집 필드와 읽는 방법 · 0.5.0

실험의 API 호출과 실행기에 스킬을 연결했을 때의 수집 범위입니다.
요청·응답 본문은 로컬에 저장하고 이벤트에서 파일 참조로 연결합니다.
API가 반환하지 않은 정보는 미반환·미확인으로 표시합니다.

## 1. Responses API

| 기록 | 실제 필드 | 해석 |
|---|---|---|
| 요청 | 본문의 `model`, `input`, `tools`, `reasoning`, `store`, `stream`, `max_output_tokens` | 실제 전송한 지시·도구·설정 |
| 응답 | 본문의 `id`, `status`, `output`, `error`, `incomplete_details` | 모델이 반환한 내용과 생성 상태 |
| 입력 토큰 | `usage.input_tokens` | 지시·대화·도구 설명·관측 결과 등 이번 호출의 입력량 |
| 출력 토큰 | `usage.output_tokens`, `usage.output_tokens_details.reasoning_tokens` | 추론 토큰은 출력 토큰에 포함. 합계에 다시 더하지 않음 |
| 캐시 | `usage.input_tokens_details.cached_tokens` 및 반환된 캐시 쓰기 필드 | 캐시 읽기는 입력 토큰의 일부. 적중률은 읽기 토큰 ÷ 입력 토큰 |
| 공식 요약 | `output[].summary[].text`, `summary_fragments`, `summary_returned` | fragments는 비어 있지 않은 summary_text 항목 수. 생각의 단계 수와 관계없음 |
| 호출 기록 | `boundary_request`, `boundary_response`, `response_status`, `error_type` | 전송 함수에 넘긴 요청과 함수가 반환한 응답. 호출 예외는 error_type에 기록 |
| 왕복 시간 | `transport_ns` | 전송 함수 진입부터 반환·예외까지. 네트워크·서버 처리·응답 읽기를 포함 |
| 저장 설정 | `store_requested`, `summary_requested`, `storage_verification` | 저장·요약 요청과 실제 저장 재조회 검증은 각각 확인 |

응답 상태는 `queued` 대기, `in_progress` 생성 중, `completed` 완료,
`incomplete` 미완성, `failed` 실패, `cancelled` 취소입니다.
응답 완료 후에도 생성된 Python 코드의 실행은 실패할 수 있습니다.
실제 비용은 토큰·캐시 구분과 단가를 사용하는 별도 계산입니다.

### 스트리밍 도착 기록

SDK의 `call_responses()`와 V3 실행기는 기본적으로 `stream=True`를 사용합니다.
수신한 조각은 즉시 기록하고 기존 하네스에는 최종 응답을 전달합니다.
한 번에 전체 응답을 받으려면 SDK에서 `stream=False`, V3에서 `--no-stream`을 지정합니다.

| 기록 | 실제 필드 | 해석 |
|---|---|---|
| 완전한 이벤트 수신 | `kind=stream_receipt`, `event_type` | 응답 시작·도구 인자 조각·요약 조각·생성 완료 등 |
| 클라이언트 도착 순서 | `received_index` | 해당 호출 안에서 1부터 증가 |
| 서버 순서 | `sequence_number` | 서버가 붙인 순번. 누락·중복·역전 검사에 사용 |
| 도착 시각 | `received_at`, 이벤트 `ts` | received_at은 클라이언트가 SSE 프레임을 읽은 시각. ts는 로그 기록 시각 |
| 요청 후 경과 | `arrival_ns` | HTTP 요청 전부터 해당 이벤트를 읽기까지 경과한 ns |
| 직전과 간격 | `gap_ns` | 직전 이벤트와의 경과 ns. 첫 이벤트는 요청 시작 기준 |
| 본문 연결 | `event_id`, `run_id`, `attempt_id`, `call_id`, `response_id` | 같은 이벤트와 비공개 본문 연결. 응답 ID는 확인된 시점부터 기록 |
| 출력 구분 | `item_id`, `output_index`, `summary_index`, `content_index` | 같은 호출의 서로 다른 요약·메시지를 분리 |
| 본문과 검증값 | `delta_kind`, `delta`, `delta_sha256` | 조각 종류와 실제 문자열. 본문과 해시는 로컬 전용 파일에 저장 |
| 조각 크기 | `delta_chars` | delta 텍스트의 문자 수. 토큰 수로 해석하지 않음 |
| HTTP 헤더 | `kind=http_response`, `http_status`, `request_id`, `headers_ns` | 응답 헤더 수신 시점과 HTTP 상태. x-request-id가 있을 때 저장 |
| 스트림 종료 | `kind=stream_end`, `received`, `status`, `stream_ns`, `error_type` | 이벤트 수·종료 이벤트·소요시간. 중간 단절은 terminal_unobserved |
| 감사 결과 | `streaming[].sequence_gaps / duplicate_receipts / out_of_order` | 서버 순번이 있을 때만 계산. 없으면 null |

서버 내부 생성 시각과 네트워크 패킷 도착 시각은 수집하지 않습니다.
여러 이벤트가 한꺼번에 읽히면 간격이 짧게 기록될 수 있습니다.
스트리밍의 transport_ns에는 중간 이벤트를 저장하는 관측 비용도 포함됩니다.
이벤트 원문은 로컬 본문 참조로 연결하고 최종 응답의 usage를 한 번 집계합니다.
연결이 끊겨도 이미 읽은 이벤트를 보존하며, 새 모델 호출로 자동 재시도하지 않습니다.

### 어느 파일에서 코드를 확인하나요?

`events.jsonl`에는 순서와 시간을 기록합니다.
같은 폴더의 **`stream-deltas.jsonl`**에는 본문을 한 줄에 한 조각씩 저장합니다.
`event_id`로 두 기록을 연결할 수 있습니다.

| API 이벤트 | `delta_kind` | 기록하는 내용 |
|---|---|---|
| `response.reasoning_summary_text.delta` | `reasoning_summary` | OpenAI가 반환한 공식 추론 요약 |
| `response.output_text.delta` | `output_text` | 답변과 Python 코드 블록의 들여쓰기·줄바꿈 |
| `response.code_interpreter_call_code.delta` | `code_interpreter_code` | Code Interpreter에 보낸 코드 |
| `response.function_call_arguments.delta` | `function_arguments` | 도구에 전달하는 인자. 조각을 합친 뒤 JSON 해석 |
| `response.custom_tool_call_input.delta` | `custom_tool_input` | 사용자 정의 도구에 전달하는 입력 |

예를 들어 공식 요약 하나가 100조각으로 도착할 수 있습니다.
`summary_fragments`는 최종 요약 항목 수이고 `chunks.reasoning_summary`는 조각 수입니다.
요약이 반환되지 않으면 개수를 늘리거나 추론 내용을 추정하지 않습니다.
생성한 코드의 실제 실행 여부와 표준 출력은 아래 Docker 실행 기록에서 확인합니다.

```sh
python SKILL/scripts/stream_deltas.py TRACE_DIR
python SKILL/scripts/stream_deltas.py TRACE_DIR --call-id CALL_ID --out PRIVATE.json
```

첫 명령은 본문을 출력하지 않고 개수와 상태를 확인합니다.
두 번째 명령은 지정한 호출을 항목별로 합쳐 새 로컬 파일에 저장합니다.
`TRACE_DIR`에는 SDK 로그 폴더, V3의 `observer` 폴더 또는 이벤트 파일 경로를 넣습니다.
서버 순번을 확인할 수 없거나 누락·중복·손상·중단이 있으면 `partial`로 표시합니다.
이전 버전은 원본 스트림 이벤트가 남은 경우에만 조각을 복원합니다.
요약과 도구 입력에는 민감한 정보가 포함될 수 있으므로 파일을 공개하거나 원격으로 공유하지 않습니다.

## 2. Docker 실행

| 기록 | 실제 필드 | 해석 |
|---|---|---|
| 작업 공간 시작·종료 | `span_start / span_end`, `operation=workspace_start / workspace_exit` | 감싼 실행기의 작업 공간 함수 시작·완료 |
| 실제 도구 | `operation=workspace_tool`, `tool_name`, `provider_tool_call_id` | 모델의 도구 요청과 실제 실행 연결 |
| 전달한 인자 | `parts.arguments.text` | 파일 경로·작성 내용·실행 인자를 담은 JSON 문자열 |
| Python 코드 | `parts.code.text`, `code_capture_status` | 실행 직전에 작업 컨테이너의 저장 파일에서 읽은 코드 |
| 코드 지문 | `code_sha256`, `recorded_code_sha256`, `code_redacted` | 원래 코드와 가려 저장한 코드의 지문 구분 |
| 실행 결과 | `parts.result.text` 안의 `stdout`, `stderr`, `status`, `exit_code` | 실행기가 반환한 출력·진단·상태·종료 코드 |
| 실행 시간 | `execution_ns`, `capture_ns` | 작업 실행과 실행 전 기록 수집 시간을 각각 측정 |

원래 실행기가 출력 상한으로 자른 내용은 복원하지 않습니다.
컨테이너 ID·이미지·마운트의 docker inspect 증빙은 프로젝트에서 추가한 연결입니다.

## 3. 러너 → Luna 입력 전달

| 기록 | 실제 필드 | 해석 |
|---|---|---|
| 최초 실제 입력 | `boundary_request`의 본문 `input`, `tools` | 전송 함수가 받은 실제 첫 요청. 원본 태스크와 함께 대조 |
| 다음 요청의 관측 결과 | `kind=feedback_in_transport_input`, `input_pointer` | function_call_output이 실제 요청의 어느 위치에 포함됐는지 |
| 결과를 요청한 호출 | `producer_call_id`, `provider_tool_call_id` | 이전 모델·도구 호출과 다음 요청 연결 |
| 원래 결과 일치 | `source_harness_event_id`, `feedback_sha256` | 원래 러너 로그의 도구 결과와 요청 본문을 대조 |
| 연결 검사 | 감사 결과 `status`, `issues`, `feedback_links` | 누락·잘못된 부모·결과 불일치. 같은 결과의 반복 전달도 각각 기록 |

## 공통 식별·보존

| 필드 | 해석 |
|---|---|
| `run_id / attempt_id / call_id` | 실험·시도·모델 호출 |
| `event_id / span_id / parent_span_id` | 개별 기록·시작 구간·부모 구간 |
| `ts / monotonic_ns` | 실제 시각·같은 프로세스에서 경과시간을 비교하는 시계 |
| `body_ref` | 저장 본문 파일의 상대 경로 |
| `body_sha256` | 저장한 본문의 64자리 SHA-256 지문. 내용을 복원하는 암호키가 아님 |
| `body_bytes / redacted` | 저장 크기·자격증명 형태 문자열 마스킹 여부 |
| `parts.*.chars / omittedAt` | 본문 길이와 수집 상한에 따른 생략 여부 |
| `health.json`의 `status / counts.write_errors` | 수집기 상태·쓰기 실패 |

## 2026-12-12 실제 V3 주조 검증

종민님의 PR #45 태스크와 가영님의 V3-D Docker 환경에서 Luna low로 1회 실행했습니다.
16개 호출 모두 store=true·stream=true로 요청했고, SSE 1,784개를 기록했습니다.
16개 스트림의 누락·중복·역전은 0이며, 모두 response.completed로 끝났습니다.
11번째 호출에서 공식 요약 텍스트 1개(453자)가 반환됐습니다.
저장 응답 16개를 API로 재조회해 ID·store·usage가 모두 일치함을 확인했습니다.
요청·응답 및 실제 Python·피드백 연결 감사는 verified입니다.

태스크 실행은 그룹 분할 검증을 통과하지 못하고 16회 호출 한도에서 종료됐습니다.
실행 완료 시 영수증 작성 코드의 AttributeError를 수정하고, 저장된 요청·응답으로 영수증을 복구했습니다.
같은 태스크를 재실행하거나 모델을 추가 호출하지 않았습니다.
해당 종료 경로를 포함한 오프라인 회귀 검증을 추가했습니다.

공용 API·DB·대시보드는 프로젝트의 별도 연결입니다.
API 스트리밍은 모델 이벤트 수신 방식이며, DB 실시간 전송 여부는 별도 검증합니다.

[실제 스트리밍 화면](https://scienceagentbench-research.vercel.app/team-trace.html?view=stream#run=v3-2bd828b4-778e-411e-92f4-2cb3c8426f47) ·
[OpenAI 스트리밍](https://developers.openai.com/api/docs/guides/streaming-responses) ·
[응답 상태](https://developers.openai.com/api/reference/resources/responses/methods/retrieve)
