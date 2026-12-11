import os


# Variables that can inject remote model/server configuration into llama.cpp or common
# model tooling. Exact CLI arguments still take precedence, but removing these makes the
# privacy boundary independent of the host shell configuration.
_EXACT_DROP = {
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
    "http_proxy", "https_proxy", "all_proxy",
    "LLAMA_ARG_MODEL_URL", "LLAMA_ARG_SERVER_BASE", "LLAMA_API_KEY",
}
_PREFIX_DROP = (
    "HF_", "HUGGINGFACE_", "LLAMA_ARG_HF", "LLAMA_ARG_MODEL_URL",
)


def sanitized_offline_env(source=None):
    env = dict(os.environ if source is None else source)
    for key in list(env):
        upper = key.upper()
        if key in _EXACT_DROP or upper in _EXACT_DROP or any(upper.startswith(prefix) for prefix in _PREFIX_DROP):
            env.pop(key, None)
    env["NO_PROXY"] = "*"
    env["no_proxy"] = "*"
    env["HF_HUB_OFFLINE"] = "1"
    env["TRANSFORMERS_OFFLINE"] = "1"
    env["LLAMA_ARG_OFFLINE"] = "1"
    return env
