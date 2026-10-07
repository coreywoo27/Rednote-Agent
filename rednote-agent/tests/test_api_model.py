import json

import httpx

from rednote_agent.config import ModelConfig
from rednote_agent.models import OpenAIModel
from rednote_agent.schema import Note


def test_langchain_compatible_api_and_fresh_messages():
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "id": "test",
                "object": "chat.completion",
                "created": 0,
                "model": "test-qwen",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": json.dumps(
                                {
                                    "action": "comment",
                                    "reason": "可以互动",
                                    "confidence": 0.9,
                                    "comment": "测试评论",
                                },
                                ensure_ascii=False,
                            ),
                        },
                    }
                ],
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    cfg = ModelConfig(name="test-qwen", api_base="http://test.local/v1", max_images=1)
    model = OpenAIModel(cfg, "fake-local-key", http_client=client)
    try:
        first = model.decide(
            Note(
                "a",
                "FIRST-TITLE",
                "first text",
                images=(
                    "https://example.com/first.jpg",
                    "https://example.com/unused.jpg",
                ),
            )
        )
        model.reset()
        second = model.decide(Note("b", "SECOND-TITLE", "second text"))
        assert first.action == second.action == "comment"
        assert all(len(request["messages"]) == 2 for request in requests)
        assert "FIRST-TITLE" not in json.dumps(requests[1])
        assert len(requests[0]["messages"][1]["content"]) == 2
        assert requests[0]["max_completion_tokens"] == cfg.max_new_tokens
    finally:
        model.close()
    assert client.is_closed
