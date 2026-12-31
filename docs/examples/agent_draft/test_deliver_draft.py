import json

import pytest

from deliver_draft import final_object


def test_antigravity_uses_the_structured_result_after_success():
    draft = {"source": "def test_control():\n    assert 2 + 2 == 4\n"}
    envelope = {
        "status": "SUCCESS",
        "structured_output": draft,
        "response": '```json\n{"source":"first","summary":"extra"}\n```\n{"source":"second"}',
    }
    assert final_object("agy", json.dumps(envelope)) == draft
    del envelope["structured_output"]
    with pytest.raises(ValueError, match="expected one structured object"):
        final_object("agy", json.dumps(envelope))
    envelope.update(status="ERROR", structured_output=draft)
    with pytest.raises(ValueError, match="did not report success"):
        final_object("agy", json.dumps(envelope))
