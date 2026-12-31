import os
import sys

from qikly.agent_api.providers.timeouts import request_timeout
from qikly.agent_api.providers import keys
from qikly.agent_api.usage import record_usage


from openai import APIError, OpenAI

from qikly.agent_api.providers.defaults import DEFAULT_MODELS

# Kept as a module attribute because this is where a reader looks
# for it, and read from the shared table so a plain install can
# still answer "what model would this provider use" without the
# SDK that only an extra installs.
DEFAULT_MODEL = DEFAULT_MODELS["openai"]


def call_openai(prompt, seed=None):
    api_key = os.environ.get("API_KEY")
    if not api_key:
        raise RuntimeError(
            "API_KEY environment variable is not set (required for LLM_PROVIDER=openai)"
        )

    model = os.environ.get("LLM_MODEL", DEFAULT_MODEL)
    client = OpenAI(api_key=api_key, timeout=request_timeout())

    kwargs = {}
    if seed is not None:
        # Best-effort reproducibility only, applied the same way across
        # every provider -- see README.
        kwargs["temperature"] = 0
        kwargs["seed"] = seed

    try:
        response = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            **kwargs,
        )
    except APIError as e:
        raise RuntimeError(
            f"OpenAI API rejected the request: {e}. {keys.auth_hint('openai')} "
            f"It must be an active key."
        ) from e
    # Counted here rather than in the router: the router only sees the
    # text, and the token counts live on the SDK response object.
    record_usage(model, response)
    choice = response.choices[0]
    if getattr(choice, "finish_reason", None) == "length":
        print(
            f"Warning: OpenAI request to {model} reached the token limit. "
            "Check the end of the response for missing content.",
            file=sys.stderr,
        )
    return choice.message.content
