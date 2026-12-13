# Luna 요청·응답 트레이스 샘플

[샘플 ZIP 다운로드](https://github.com/jiinuu/openai-agent-trace/raw/refs/heads/codex/trace-samples-20261213/samples/openai-agent-trace-samples-20261213-r01.zip)

실제 Luna low의 ping 요청·응답 2건을 기존 수집기로 재생한 파일 형식 샘플입니다. 샘플 생성 시 추가 모델 호출은 0회이며, 이벤트 시각과 전송 시간은 재생 중에 측정했습니다.

| 파일 | 내용 |
|---|---|
| [events.jsonl](events.jsonl) | 이벤트 12건, 요청·응답 및 다음 요청에 전달된 도구 결과의 연결 |
| [blobs/](blobs/) | 요청·응답 본문 JSON 4개. 이벤트의 body_ref로 연결합니다. |
| [health.json](health.json) | 수집 종료 상태와 기록 실패 수 |
| [README_KO.md](README_KO.md) | 파일 구조, 실제 V3의 저장 위치와 사용 방법 |
| [provenance.json](provenance.json) | 원래 응답 ID와 재생 방식, 수집기 해시 |
| [verification.json](verification.json) | 기존 스킬 검사기의 결과 |

압축을 푼 뒤 아래 명령으로 본문 해시, 파일 연결과 수집 상태를 검사할 수 있습니다. Python 3.10 이상을 사용하며 추가 패키지는 필요하지 않습니다.

```sh
python verify_sample.py
```

예상 출력은 status=verified, events=12, blobs=4, model_responses=2, feedback_links=1, write_errors=0입니다.
