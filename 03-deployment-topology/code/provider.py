"""LLMProvider 抽象：模型解耦的工程落点——换模型只改配置，管道零改动。

与 transport/vault 同层可插拔：云端大模型与本地小模型走同一套脱敏管道。
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class LLMProvider:
    name: str
    endpoint: str
    key_env: str      # API key 从环境变量读，不落盘
    notes: str = ""   # 该模型的占位符鲁棒性/模板微调备注


REGISTRY = {
    "cloud-general": LLMProvider(
        "cloud-general", "https://api.example-llm.com/v1", "LLM_API_KEY",
        "通用云端模型：preamble 模板按模型微调"),
    "local-small": LLMProvider(
        "local-small", "http://127.0.0.1:8000/v1", "LOCAL_LLM_KEY",
        "本地小模型：同一套管道，出域=出本机但不出内网"),
}


def get_provider(name: str) -> LLMProvider:
    if name not in REGISTRY:
        raise KeyError(f"未注册的 provider: {name}（可选: {list(REGISTRY)}）")
    return REGISTRY[name]
