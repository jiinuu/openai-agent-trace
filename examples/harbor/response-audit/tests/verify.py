"""Verify the synthetic saved-response exercise, not live API storage."""

import json
from pathlib import Path


def verify():
    report = json.loads(Path('/app/report.json').read_text())
    summary = json.loads(Path('/app/summary.json').read_text())
    span = json.loads(Path('/app/span.json').read_text())
    check = json.loads(Path('/app/span-check.json').read_text())
    assert report['response_id'] == 'resp_fixture_001'
    assert report['request_id'] == 'req_fixture_001'
    assert report['http_status'] == 200
    assert report['status'] == 'completed'
    assert report['store'] is None, 'Storage is unknown in this fixture.'
    assert report['usage'] == {
        'input_tokens': 12, 'output_tokens': 8, 'total_tokens': 20,
        'cached_input_tokens': 0, 'reasoning_tokens': 3,
    }
    assert report['summary_status'] == 'returned'
    assert report['summary_fragments'] == 1
    assert report['summary_written'] is True
    assert [item['type'] for item in report['output_items']] == ['reasoning', 'function_call']
    assert summary == {
        'response_id': 'resp_fixture_001',
        'fragments': ['The synthetic example checks an output format.'],
    }
    assert check == {
        'trace_id': 'trace_0123456789abcdef0123456789abcdef',
        'root_count': 0, 'span_count': 1,
    }
    assert len(span['data']) == 1
    item = span['data'][0]
    assert item['trace_id'] == check['trace_id']
    assert item['parent_id'] is None
    assert item['span_data']['name'] == 'reasoning_summary'
    assert item['span_data']['data']['response_id'] == 'resp_fixture_001'
    safe = json.dumps({'report': report, 'span': span})
    assert 'demo.csv' not in safe
    assert summary['fragments'][0] not in safe


try:
    verify()
except Exception:
    Path('/logs/verifier/reward.txt').write_text('0\n')
    raise
else:
    Path('/logs/verifier/reward.txt').write_text('1\n')
    print('PASS: saved-response metadata, usage, summary separation and span linkage.')
