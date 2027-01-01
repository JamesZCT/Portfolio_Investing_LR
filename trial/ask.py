"""Ask the local model the prompts of this part and keep the raw answers."""
import json, sys, time
from pathlib import Path
from portfolio_agent.earnings_reading import ANSWER_FORMAT
from portfolio_agent.sentiment import call_ollama_model

def schema(variant):
    if variant == "a":
        return ANSWER_FORMAT
    item = {"type": "object", "properties": {"sources": {"type": "array", "items": {"type": "string"}}, "en": {"type": "string"}, "zh": {"type": "string"}}, "required": ["sources", "en", "zh"]}
    return {**ANSWER_FORMAT, "properties": {topic: {"anyOf": [{"type": "null"}, item]} for topic in ANSWER_FORMAT["properties"]}}


part, parts = int(sys.argv[1]), int(sys.argv[2])
out = Path("trial/out"); out.mkdir(parents=True, exist_ok=True)
found = []
for item in json.loads(Path("trial/prompts.json").read_text())[part::parts]:
    start = time.time()
    answer = call_ollama_model(item["prompt"], model="qwen3:14b", answer_format=schema(item["variant"]), context_tokens=8192, max_tokens=1200, timeout=900)
    found.append({**{k: v for k, v in item.items() if k != "prompt"}, "answer": answer, "seconds": round(time.time() - start)})
    print(item["ticker"], item["variant"], found[-1]["seconds"], "s", answer, flush=True)
(out / f"answers-{part}.json").write_text(json.dumps(found, indent=1, ensure_ascii=False))
