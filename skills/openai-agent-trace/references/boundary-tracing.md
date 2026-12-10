# 실제 요청·시간·계측 비용 확인

0.3.0에는 실제 workspace 실행 수집을 추가했습니다. V3 launcher는 기본적으로 모델과 workspace를 모두 관측하며 `--model-only`로 이전 모델 경계 수집만 사용할 수 있습니다. [연결·파일 형식·실제 검증](v3-runtime.md)을 확인합니다. 과거 모델 경계 합성 시험의 시간 수치는 Docker 코드 읽기 비용까지 나타내는 수치가 아닙니다.

**이 기능은 runner가 만든 요청을 기존 전송 함수에 넘기는 위치에서 기록함.** 태스크 카드 준비와 구분함. 원래 전송 함수를 정확히 한 번 호출하고, 요청·응답·timeout·도구·재시도·예산·`store`·추론 설정을 변경하지 않음. 내부 CoT나 원격 모델 내부 시간을 제공하지 않음.

## 연결 위치

```mermaid
flowchart TB
  A[태스크·공통 지시·이전 결과] --> R[기존 runner가 payload 구성]
  R --> B[ObservedTransport · 요청 기록]
  B --> S[기존 전송 함수 · 한 번 호출]
  S --> E[ObservedTransport · 응답·시간 기록]
  E --> T[기존 도구 실행·피드백 구성]
  T --> R
  B --> P[비공개 본문 저장 · 해시 참조]
  E --> P
```

범용 연결은 `transport=ObservedTransport(original_transport, new_private_directory, run_id=...)`임. V3 전용 launcher는 원 코드의 `run_episode`의 `transport`와 `workspace_factory`를 감싸며, V3 소스 파일을 수정하지 않음. 실행 ID는 원래 runner가 쓴 manifest에서 첫 호출 시 읽음. 호출 번호의 대응은 검토한 V3 순차 루프에 한정해 사후 대조하며 임의 runner에서 자동 보장하지 않음.

## 팀원의 실행 명령

아래 경로는 실제 절대 경로로 바꿔 사용함. V3 loader/contract의 기존 호환성 문제는 별도이며, 이 launcher가 데이터를 변환하거나 문제를 고치지는 않음.

```text
<python> <skill>/scripts/v3_trace_launcher.py --v3-root <reviewed-v3-root> --source-manifest <source-manifest.json> --trace-out <new-private-observer-dir> -- run <기존 V3 인자 그대로>

<python> <skill>/scripts/boundary_trace.py audit --trace-dir <observer-dir> --harness-events <원래-run-dir>/events.jsonl

<python> <skill>/scripts/boundary_trace.py render --trace-dir <observer-dir> --out <새-비공개-보기-폴더>/first-request.md
```

V3 원본의 live opt-in은 그대로 필요함. launcher는 자격 정보를 읽거나 새 모델 요청을 추가하지 않음. 0.3.2 launcher는 live Luna 호출에 공통 Responses Logs 설정을 적용한 뒤 수동 관측기인 `ObservedTransport`로 전달함. 따라서 위의 무변경 설명은 관측기 자체에 대한 것임. 저장·요약을 포함해 원래 요청을 그대로 재현하려면 `--preserve-response-settings`를 사용함. [실제 전송 설정과 재조회 검증](responses-logs.md)을 확인함.

관측 장애는 원래 반환값·예외를 바꾸거나 모델 재시도를 만들지 않음. 저장 실패는 health 상태와 제한된 stderr 경고로 표시함. 디스크 전체가 쓸 수 없으면 진단 파일도 남지 않을 수 있으므로 호출자의 stderr·메모리 상태를 함께 확인함. 이 동기 observer를 async API에 그대로 적용하지 않음.

## 시간 필드 읽는 법

| 필드 | 무엇의 시간인지 | 해석 범위 |
| --- | --- | --- |
| 이벤트 `ts` | 실제 시각 | 타임라인 표시용 |
| 이벤트 `monotonic_ns` | 역행하지 않는 프로세스 시계 값 | 같은 실행 내 구간 차이 계산 |
| `span_end.elapsed_ns / elapsed_ms` | `TraceLog.span`의 with 내부 전체 | 내부 본문 저장 시간도 포함. 시작·종료 emit 자체는 제외 |
| `execution_ns` | 예시 실행 함수 호출의 경과 시간 | Python 프로세스 시작·대기·출력 수집 포함. 자식 CPU 시간과 다름 |
| `transport_ns` | 기존 전송 함수 한 번의 호출 시간 | 직렬화·네트워크 대기·응답 읽기 등 해당 함수에 포함된 일. 모델 내부 추론 시간과 다름 |
| health의 `observer_ns` | 관측 guard 내부의 기록 작업·락 대기 | 마지막 health 기록 자신의 비용 등은 완전 포함하지 않음. 전체 추가 비용은 on/off 외부 측정으로 판단 |

`elapsed_ms`의 유한한 소수 값과 ns 필드는 메타데이터 투영에도 유지함. 기존 필터에서 소수 값이 빠지던 부분을 수정함. 원격 서비스 저장·웹 표시까지 확인했다는 뜻은 아님. 부모 구간 시간과 그 안의 자식 실행 시간을 더하면 중복 계산임.

## with·result·outcome·stdout·stderr

```python
with trace.span("python_execution", call_id=call_id) as (span_id, outcome):
    started_ns = time.perf_counter_ns()
    try:
        result = existing_execute_python(code)
    finally:
        outcome["execution_ns"] = time.perf_counter_ns() - started_ns

    trace.body(span_id, code=code,
               stdout=result.get("stdout", ""),
               stderr=result.get("stderr", ""))
    outcome["status"] = result["status"]
```

- `with`: 구간에 들어갔다 나올 때 정리 동작을 실행하는 Python 문법임. 여기서는 `trace.span`이 시작 기록을 남기고, 끝날 때 finally로 종료 기록을 남기도록 구현돼 있음.
- `as (span_id, outcome)`: span이 건네준 구간 ID와 수정 가능한 로그용 사전을 받음.
- `result`: 기존 실행 함수가 반환한 결과임. 예시에서는 stdout/stderr/status/exit_code를 가진 사전이라고 가정함.
- `outcome`: 종료 로그에 적을 상태·시간임. 이를 수정해도 실행 결과 자체가 바뀌지는 않음.
- `stdout`: 일반 출력 통로임. 보통 print 결과가 담김.
- `stderr`: 오류·경고 등 진단 출력 통로임. 글이 있다는 것만으로 실패를 뜻하지 않음.
- 하위 Python이 오류로 끝나도 실행 함수가 이를 사전으로 반환했다면, 부모 코드에서는 예외가 안 날 수 있음. 그래서 `outcome["status"]`를 실제 반환 상태로 설정함. 부모 코드의 예외는 span이 기록한 뒤 원래대로 다시 발생시킴.

## 검증 체크리스트

다음 항목은 기능·배포마다 실제 증빙을 붙여 갱신함. 코드가 있다고 체크하지 않음.

- [ ] 실행 시간: on/off 입력·응답·호출 수가 같고, 반복 wall/CPU 측정이 있는가?
- [ ] 시간 경계: 실행 자체·전체 구간·수집 시간의 이름과 단위가 구분되는가?
- [ ] 시간 전달: 소수 경과 시간이 메타데이터 투영에서 빠지지 않는가?
- [ ] 저장: 본문별 해시·참조·저장량을 확인하고, 동일 본문만 중복 제거한다고 명시했는가?
- [ ] 비용: ID를 프롬프트에 넣지 않고 실제 응답 ID별 사용량을 한 번만 집계하는가? 가격 미측정을 0원으로 쓰지 않는가?
- [ ] 병렬: 실행별 디렉터리·ID·부모 연결, 중복 소유자 차단, 스레드/프로세스 실험이 있는가?
- [ ] 안정성: 누락·변조·중복·잘린 로그·프로세스 급종료가 실제로 탐지되는가?
- [ ] 실패 보존: 수집 실패 시 원래 호출을 재시도하거나 원래 반환값/예외를 바꾸지 않는가?
- [ ] 검색·집계: ID를 metric label로 쓰지 않고 operation/status 등으로만 집계하는가?
- [ ] 실제 환경: 장시간 실행·OpenAI 수신·HTTP request ID·외부 수집기·웹 표시·조회 규모를 별도 검증했는가?

전체 오프라인 검증은 `verify_trace_boundary.py --out <새-비공개-폴더> [--v3-root ... --source-manifest ...]`로 재현함. V3 검증은 원래 CLI·runner·provider를 사용하되 자격 정보·작업 공간을 fixture로 바꾸고 HTTP는 127.0.0.1로만 보냄. 원격 OpenAI 호출·Docker·제조 학습·최종 평가는 수행하지 않음. 정상/오류 Python 예시는 별도의 무해한 실제 subprocess임.

V3 fixture는 6호출 예산에서 의도적으로 멈춤. `call_limit`을 모델 실패 사례나 벤치마크 성능으로 집계하지 않음. 도구 피드백이 여러 후속 요청에 반복되면 전달 발생 횟수와 고유 원본 이벤트 수를 구분함.

큰 동일 본문 fixture의 절감률을 실제 모든 실험에 일반화하지 않음. 이 버전은 내용이 같은 전체 JSON만 중복 제거하며 서로 다른 요청의 공통 접두문은 제거하지 않음. 동기 파일 기록을 사용하므로 async queue 유실 검증은 해당 없음. 장시간 원격 실행·전원 차단·파일시스템 내구성·접근 권한·보존 정책은 별도 검증 대상임.

실제 로그·요청·코드·정답·호출 출력은 배포하지 않음. source ZIP·스킬에는 helper·합성 테스트·사용법만 포함함. 단계 결과를 보여준 뒤 사용자의 다음 단계 컨펌을 기다림.
