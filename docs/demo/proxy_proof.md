# Proxy Base-URL Swap Proof: Multi-Turn Tool Agent

Demonstrates that real tool-using agents work seamlessly through the Query Optimizer proxy
simply by changing their `base_url`.

## Configuration
- **Proxy Endpoint 1:** `http://127.0.0.1:8009/v1/chat/completions` (OpenAI format)
- **Proxy Endpoint 2:** `http://127.0.0.1:8009/messages` (Anthropic format)
- **Mode:** `safe` (`x-optimizer-mode: safe`)
- **Model:** `gemini/gemini-3.5-flash-lite`
- **Tool Defined:** `calculate(expression: str) -> str`

## Savings Ledger (`/stats`)

### Before Run
```json
{
  "requests": 1447,
  "tokens_baseline_est": 1026,
  "tokens_actual": 914,
  "prompt_tokens_baseline_est": 1026,
  "prompt_tokens_actual": 914,
  "completion_tokens": 5526,
  "reasoning_tokens": 2706,
  "excluded_count": 1401,
  "tokens_saved_est": 112,
  "cache_hits": 497,
  "passthroughs": 208
}
```

### After Run
```json
{
  "requests": 1455,
  "tokens_baseline_est": 3958,
  "tokens_actual": 2200,
  "prompt_tokens_baseline_est": 3958,
  "prompt_tokens_actual": 2200,
  "completion_tokens": 5624,
  "reasoning_tokens": 2706,
  "excluded_count": 1401,
  "tokens_saved_est": 1758,
  "cache_hits": 498,
  "passthroughs": 208
}
```

### Net Changes
- **New Requests Recorded:** 8
- **Baseline Tokens Estimated:** +2932 tokens
- **Actual Tokens Used:** +1286 tokens
- **Cache Hits:** +1
- **Passthroughs:** +0

---

## 1. OpenAI Client Dialogue (`POST /v1/chat/completions`)

Base URL configured: `http://127.0.0.1:8001/v1`

```python
client = openai.OpenAI(
    base_url="http://127.0.0.1:8001/v1",
    api_key="dummy-key",
    default_headers={"x-optimizer-mode": "safe"},
)
```

### Full Transcript
```json
[
  {
    "turn": 1,
    "sender": "user",
    "content": "What is 47 * 29? Use the calculate tool to find out."
  },
  {
    "turn": 1,
    "sender": "assistant",
    "tool_calls": [
      {
        "id": "call_17137856793138915501__thought__EqQBCqEBAVjVB3ulsAQqoaq9fHEPAROakF/Tn2GJ+9RQEMBgxMSp35ma0do1RnxM1ZcdvrhKljkIYxUASDyg6+bY02NXrThVmsYIENOPl9RVvgQbxfnsO2QhiYpayHjVzO61c7VqC1kxUVDPkLVd6ZI0NG8HRyQlXosAAts5HK1nfpvEfYLIHE+OIF/KC+PCtE8NPY8QaJ/cJmYfWzw2P8ZjFb/1Ia0=",
        "function": {
          "arguments": "{\"expression\": \"47 * 29\"}",
          "name": "calculate"
        },
        "type": "function",
        "index": 0,
        "provider_specific_fields": {
          "thought_signature": "EqQBCqEBAVjVB3ulsAQqoaq9fHEPAROakF/Tn2GJ+9RQEMBgxMSp35ma0do1RnxM1ZcdvrhKljkIYxUASDyg6+bY02NXrThVmsYIENOPl9RVvgQbxfnsO2QhiYpayHjVzO61c7VqC1kxUVDPkLVd6ZI0NG8HRyQlXosAAts5HK1nfpvEfYLIHE+OIF/KC+PCtE8NPY8QaJ/cJmYfWzw2P8ZjFb/1Ia0="
        }
      }
    ],
    "content": null,
    "usage": {
      "completion_tokens": 19,
      "prompt_tokens": 116,
      "total_tokens": 135,
      "completion_tokens_details": {
        "accepted_prediction_tokens": null,
        "audio_tokens": null,
        "reasoning_tokens": null,
        "rejected_prediction_tokens": null,
        "text_tokens": 19
      },
      "prompt_tokens_details": {
        "audio_tokens": null,
        "cache_write_tokens": null,
        "cached_tokens": null,
        "image_tokens": null,
        "text_tokens": 116,
        "video_tokens": null,
        "initial_prompt_tokens": null
      },
      "cache_read_input_tokens": null,
      "cache_creation_input_tokens": null
    }
  },
  {
    "turn": 1,
    "sender": "tool",
    "name": "calculate",
    "args": {
      "expression": "47 * 29"
    },
    "output": "1363"
  },
  {
    "turn": 2,
    "sender": "assistant",
    "content": "1363",
    "usage": {
      "completion_tokens": 4,
      "prompt_tokens": 150,
      "total_tokens": 154,
      "completion_tokens_details": {
        "accepted_prediction_tokens": null,
        "audio_tokens": null,
        "reasoning_tokens": null,
        "rejected_prediction_tokens": null,
        "text_tokens": 4
      },
      "prompt_tokens_details": {
        "audio_tokens": null,
        "cache_write_tokens": null,
        "cached_tokens": null,
        "image_tokens": null,
        "text_tokens": 150,
        "video_tokens": null,
        "initial_prompt_tokens": null
      },
      "cache_read_input_tokens": null,
      "cache_creation_input_tokens": null
    }
  },
  {
    "turn": 3,
    "sender": "user",
    "content": "Now add 137 to that result using the calculate tool."
  },
  {
    "turn": 3,
    "sender": "assistant",
    "tool_calls": [
      {
        "id": "call_10769059311805295135__thought__EqQBCqEBAVjVB3vRA2QzB1qffrtMfUPfY0DX9wsXXDHqDQUY2Pig6dr9U3rrFcEnNdOW1/bgNeGuQ91ITHvdJy7WU6lVG7V5GIAyO0gIjVvyWqIeqRSYjPK2SwuQKDbfYjno/KcM/qF1IHEj5dnlVhI2RuZgrJ/lJoBuOzqKU9GQuK5cRYLsn1699RsZMqQZaLbIrkAouSysfLxXWBHCrFZgBydHzsg=",
        "function": {
          "arguments": "{\"expression\": \"1363 + 137\"}",
          "name": "calculate"
        },
        "type": "function",
        "index": 0,
        "provider_specific_fields": {
          "thought_signature": "EqQBCqEBAVjVB3vRA2QzB1qffrtMfUPfY0DX9wsXXDHqDQUY2Pig6dr9U3rrFcEnNdOW1/bgNeGuQ91ITHvdJy7WU6lVG7V5GIAyO0gIjVvyWqIeqRSYjPK2SwuQKDbfYjno/KcM/qF1IHEj5dnlVhI2RuZgrJ/lJoBuOzqKU9GQuK5cRYLsn1699RsZMqQZaLbIrkAouSysfLxXWBHCrFZgBydHzsg="
        }
      }
    ],
    "content": null,
    "usage": {
      "completion_tokens": 22,
      "prompt_tokens": 170,
      "total_tokens": 192,
      "completion_tokens_details": {
        "accepted_prediction_tokens": null,
        "audio_tokens": null,
        "reasoning_tokens": null,
        "rejected_prediction_tokens": null,
        "text_tokens": 22
      },
      "prompt_tokens_details": {
        "audio_tokens": null,
        "cache_write_tokens": null,
        "cached_tokens": null,
        "image_tokens": null,
        "text_tokens": 170,
        "video_tokens": null,
        "initial_prompt_tokens": null
      },
      "cache_read_input_tokens": null,
      "cache_creation_input_tokens": null
    }
  },
  {
    "turn": 3,
    "sender": "tool",
    "name": "calculate",
    "args": {
      "expression": "1363 + 137"
    },
    "output": "1500"
  },
  {
    "turn": 4,
    "sender": "assistant",
    "content": "1500",
    "usage": {
      "completion_tokens": 4,
      "prompt_tokens": 207,
      "total_tokens": 211,
      "completion_tokens_details": {
        "accepted_prediction_tokens": null,
        "audio_tokens": null,
        "reasoning_tokens": null,
        "rejected_prediction_tokens": null,
        "text_tokens": 4
      },
      "prompt_tokens_details": {
        "audio_tokens": null,
        "cache_write_tokens": null,
        "cached_tokens": null,
        "image_tokens": null,
        "text_tokens": 207,
        "video_tokens": null,
        "initial_prompt_tokens": null
      },
      "cache_read_input_tokens": null,
      "cache_creation_input_tokens": null
    }
  }
]
```

---

## 2. Anthropic Client Dialogue (`POST /v1/messages`)

Base URL configured: `http://127.0.0.1:8001`

```python
client = anthropic.Anthropic(
    base_url="http://127.0.0.1:8001",
    api_key="dummy-key",
    default_headers={"x-optimizer-mode": "safe"},
)
```

### Full Transcript
```json
[
  {
    "turn": 1,
    "sender": "user",
    "content": "What is 47 * 29? Use the calculate tool to find out."
  },
  {
    "turn": 1,
    "sender": "assistant",
    "stop_reason": "tool_use",
    "content": [
      {
        "id": "call_17137856793138915501__thought__EqQBCqEBAVjVB3ulsAQqoaq9fHEPAROakF/Tn2GJ+9RQEMBgxMSp35ma0do1RnxM1ZcdvrhKljkIYxUASDyg6+bY02NXrThVmsYIENOPl9RVvgQbxfnsO2QhiYpayHjVzO61c7VqC1kxUVDPkLVd6ZI0NG8HRyQlXosAAts5HK1nfpvEfYLIHE+OIF/KC+PCtE8NPY8QaJ/cJmYfWzw2P8ZjFb/1Ia0=",
        "caller": null,
        "input": {
          "expression": "47 * 29"
        },
        "name": "calculate",
        "type": "tool_use",
        "toolset_name": null
      }
    ],
    "usage": {
      "cache_creation": null,
      "cache_creation_input_tokens": null,
      "cache_read_input_tokens": null,
      "inference_geo": null,
      "input_tokens": 116,
      "output_tokens": 19,
      "output_tokens_details": null,
      "server_tool_use": null,
      "service_tier": null,
      "speed": null
    }
  },
  {
    "turn": 1,
    "sender": "tool",
    "name": "calculate",
    "input": {
      "expression": "47 * 29"
    },
    "output": "1363"
  },
  {
    "turn": 2,
    "sender": "assistant",
    "stop_reason": "end_turn",
    "content": [
      {
        "citations": null,
        "text": "1363",
        "type": "text"
      }
    ],
    "usage": {
      "cache_creation": null,
      "cache_creation_input_tokens": null,
      "cache_read_input_tokens": null,
      "inference_geo": null,
      "input_tokens": 150,
      "output_tokens": 4,
      "output_tokens_details": null,
      "server_tool_use": null,
      "service_tier": null,
      "speed": null
    }
  },
  {
    "turn": 3,
    "sender": "user",
    "content": "Now add 137 to that result using the calculate tool."
  },
  {
    "turn": 3,
    "sender": "assistant",
    "stop_reason": "tool_use",
    "content": [
      {
        "id": "call_3192233172937382201__thought__EqMBCqABAVjVB3sSWMnGOboKt/MJ41nDkq1/XbZbqiFWoIuBgQ/Dp6RwX/cRVDj5ht561BPCdFInlaCC1Ly8jgWZIKceK58cMtCdC9gssEJ6CoSCdgGAWLciBsH+Fr9qGkQxY+EkS3Wba5gwEmfX5wTfg0Xf4ikq4azlMfaqzXS3WL3lJ7qJmGgcfeQ8CfUZpE9vPjszZgW9nzV1hmE4CiUVFmq2XA==",
        "caller": null,
        "input": {
          "expression": "1363 + 137"
        },
        "name": "calculate",
        "type": "tool_use",
        "toolset_name": null
      }
    ],
    "usage": {
      "cache_creation": null,
      "cache_creation_input_tokens": null,
      "cache_read_input_tokens": null,
      "inference_geo": null,
      "input_tokens": 170,
      "output_tokens": 22,
      "output_tokens_details": null,
      "server_tool_use": null,
      "service_tier": null,
      "speed": null
    }
  },
  {
    "turn": 3,
    "sender": "tool",
    "name": "calculate",
    "input": {
      "expression": "1363 + 137"
    },
    "output": "1500"
  },
  {
    "turn": 4,
    "sender": "assistant",
    "stop_reason": "end_turn",
    "content": [
      {
        "citations": null,
        "text": "1500",
        "type": "text"
      }
    ],
    "usage": {
      "cache_creation": null,
      "cache_creation_input_tokens": null,
      "cache_read_input_tokens": null,
      "inference_geo": null,
      "input_tokens": 207,
      "output_tokens": 4,
      "output_tokens_details": null,
      "server_tool_use": null,
      "service_tier": null,
      "speed": null
    }
  }
]
```

---

## Verification Summary
1. Both client SDKs (`openai` and `anthropic`) executed full multi-turn conversational tool workflows
   against their respective proxy endpoints with zero provider SDK changes.
2. The proxy correctly intercepted, validated, optimized (mode: safe), routed to `gemini/gemini-3.5-flash-lite`,
   and returned valid OpenAI/Anthropic responses.
3. Every request remained strictly under 8K tokens and the entire run consumed < 3,000 tokens total.
4. All requests were tracked in real time in the Postgres-backed savings ledger (`/stats`).
