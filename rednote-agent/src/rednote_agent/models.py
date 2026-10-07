from __future__ import annotations

import json
from importlib.resources import files

from .config import ModelConfig
from .schema import Decision, Note


def prompt(cfg: ModelConfig) -> str:
    return (
        files("rednote_agent")
        .joinpath("prompts/decision.md")
        .read_text(encoding="utf-8")
        .replace("{max_comment_chars}", str(cfg.max_comment_chars))
    )


def note_text(note: Note, cfg: ModelConfig) -> str:
    # JSON makes the distinction between prompt and untrusted document explicit.
    return json.dumps(
        {
            "title": note.title[:500],
            "text": note.text[: cfg.max_text_chars],
            "tags": list(note.tags)[:20],
            "type": note.note_type,
            "images_provided": min(len(note.images), cfg.max_images),
        },
        ensure_ascii=False,
    )


def parse_decision(text: str) -> Decision:
    text = text.strip()
    if text.startswith("```json\n") and text.endswith("```"):
        text = text[8:-3].strip()
    elif text.startswith("```\n") and text.endswith("```"):
        text = text[4:-3].strip()
    return Decision.model_validate_json(text)


class OpenAIModel:
    """Fresh messages per invocation; suitable for vLLM/SGLang HF serving."""

    def __init__(
        self,
        cfg: ModelConfig,
        api_key: str,
        api_base: str | None = None,
        *,
        http_client=None,
    ):
        import httpx
        from langchain_openai import ChatOpenAI

        self.cfg = cfg
        self.http = http_client if http_client is not None else httpx.Client(timeout=cfg.timeout)
        self.client = ChatOpenAI(
            model=cfg.name,
            base_url=api_base or cfg.api_base,
            api_key=api_key,
            temperature=cfg.temperature,
            max_tokens=cfg.max_new_tokens,
            timeout=cfg.timeout,
            max_retries=0,
            http_client=self.http,
        )

    def decide(self, note: Note) -> Decision:
        from langchain_core.messages import HumanMessage, SystemMessage

        content = [{"type": "text", "text": note_text(note, self.cfg)}]
        for url in note.images[: self.cfg.max_images]:
            content.append({"type": "image_url", "image_url": {"url": url}})
        response = self.client.invoke(
            [
                SystemMessage(content=prompt(self.cfg)),
                HumanMessage(content=content),
            ]
        )
        text = response.content
        if isinstance(text, list):
            text = "".join(block.get("text", "") for block in text if isinstance(block, dict))
        return parse_decision(text)

    def reset(self):
        # No local chat history or KV cache is maintained by this API client.
        pass

    def close(self):
        self.http.close()


class HuggingFaceModel:
    """Lazy local Qwen VL loading; no past_key_values are kept across notes."""

    def __init__(self, cfg: ModelConfig):
        self.cfg = cfg
        self.model = None
        self.processor = None

    def _load(self):
        if self.model is not None:
            return
        try:
            import torch
            import transformers
        except ImportError as error:
            raise RuntimeError("本地 HF 推理需要安装 rednote-agent[hf]") from error
        config = transformers.AutoConfig.from_pretrained(self.cfg.name, trust_remote_code=False)
        model_classes = {
            "qwen2_vl": transformers.Qwen2VLForConditionalGeneration,
            "qwen2_5_vl": transformers.Qwen2_5_VLForConditionalGeneration,
            "qwen3_vl": transformers.Qwen3VLForConditionalGeneration,
        }
        model_class = model_classes.get(config.model_type)
        if model_class is None:
            raise ValueError("本地后端支持 Qwen2-VL / Qwen2.5-VL / Qwen3-VL")
        device = self.cfg.device
        if device == "auto":
            device = (
                "cuda"
                if torch.cuda.is_available()
                else ("mps" if torch.backends.mps.is_available() else "cpu")
            )
        dtype = torch.float32 if device == "cpu" else torch.float16
        self.processor = transformers.AutoProcessor.from_pretrained(
            self.cfg.name,
            trust_remote_code=False,
            min_pixels=256 * 28 * 28,
            max_pixels=1024 * 28 * 28,
        )
        self.model = model_class.from_pretrained(
            self.cfg.name,
            dtype=dtype,
            device_map=device,
            trust_remote_code=False,
        ).eval()

    def decide(self, note: Note) -> Decision:
        self._load()
        import torch

        content = [{"type": "text", "text": note_text(note, self.cfg)}]
        for url in note.images[: self.cfg.max_images]:
            content.append({"type": "image", "image": url})
        messages = [
            {"role": "system", "content": [{"type": "text", "text": prompt(self.cfg)}]},
            {"role": "user", "content": content},
        ]
        inputs = self.processor.apply_chat_template(
            messages,
            tokenize=True,
            add_generation_prompt=True,
            return_dict=True,
            return_tensors="pt",
        ).to(self.model.device)
        with torch.inference_mode():
            output = self.model.generate(
                **inputs,
                max_new_tokens=self.cfg.max_new_tokens,
                do_sample=self.cfg.temperature > 0,
                **({"temperature": self.cfg.temperature} if self.cfg.temperature > 0 else {}),
                use_cache=False,
                max_time=self.cfg.timeout,
            )
        text = self.processor.batch_decode(
            output[:, inputs["input_ids"].shape[1] :],
            skip_special_tokens=True,
            clean_up_tokenization_spaces=False,
        )[0]
        return parse_decision(text)

    def reset(self):
        # Generation tensors are local variables; use_cache=False creates no reusable KV state.
        pass

    def close(self):
        self.model = None
        self.processor = None


class DemoModel:
    """Deterministic smoke-test model; its output is not an LLM evaluation."""

    def decide(self, note: Note) -> Decision:
        comments = {
            "demo-coffee": "这杯咖啡的拉花，已经比我的周计划更有条理了。",
            "demo-cat": "键盘归它，工作归你，分工十分明确。",
        }
        if note.note_id in comments:
            return Decision(
                action="comment",
                reason="帖子主题明确，可轻松互动",
                confidence=0.9,
                comment=comments[note.note_id],
            )
        return Decision(action="exit", reason="信息不足，跳过", confidence=0.9)

    def reset(self):
        pass

    def close(self):
        pass
