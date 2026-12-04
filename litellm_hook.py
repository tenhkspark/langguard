"""langguard の LiteLLM 入口フック（pre-call）。

何をするか: OpenAI 互換のゲートウェイ（LiteLLM など）を通る全リクエストの先頭 system に、出力言語の行を1本足す。
どのクライアント（エージェント、自作スクリプト、CLI）から来ても必ず付くので、多言語モデルを替えても指示が抜けない。

実装は langguard.inject_language_line（litellm 非依存・単体試験あり）。ここは薄い包みだけ。

遅延: メッセージを組み立て直すだけなので実質ゼロ。post-call ゲートのように応答を
バッファしないので streaming も壊さない。

配線（LiteLLM の config.yaml）:
    litellm_settings:
      callbacks:
        - langguard_hook.proxy_handler_instance
無効化: 環境変数 LANGGUARD_DISABLE=1。文言変更: LANGGUARD_SYSTEM_LINE。
"""
import os

try:                                   # LiteLLM の外（試験・素の Python）でも import できるようにする
    from litellm.integrations.custom_logger import CustomLogger
except Exception:                       # pragma: no cover
    class CustomLogger:                 # type: ignore[no-redef]
        """LiteLLM が無い環境の最小の代替（呼び出し口を合わせるだけ）。"""
        def __init__(self, *args, **kwargs):
            pass

from langguard import SYSTEM_LINE, TAIL_LINE, inject_language_line


class LanguageGuard(CustomLogger):
    async def async_pre_call_hook(self, user_api_key_dict, cache, data, call_type):
        if os.environ.get("LANGGUARD_DISABLE", "").lower() in ("1", "true", "yes"):
            return data
        line = os.environ.get("LANGGUARD_SYSTEM_LINE") or SYSTEM_LINE
        # LANGGUARD_TAIL=1: 生成の直前に短い再掲を1本足す（長い文脈で先頭の1行が薄まる時の保険）。
        # 末尾の system を受け付けない chat template があるので既定は無効。
        tail = TAIL_LINE if os.environ.get("LANGGUARD_TAIL", "").lower() in ("1", "true", "yes") else ""
        if inject_language_line(data, line, tail) and isinstance(data, dict):
            print(f"[langguard] injected model={data.get('model')} stream={data.get('stream')} tail={bool(tail)}", flush=True)
        return data


proxy_handler_instance = LanguageGuard()
