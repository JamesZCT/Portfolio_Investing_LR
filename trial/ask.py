"""Ask the local model the prompts of this part and keep the raw answers."""
import json, sys, time
from pathlib import Path
from portfolio_agent.sentiment import call_ollama_model

part, parts = int(sys.argv[1]), int(sys.argv[2])
out = Path("trial/out"); out.mkdir(parents=True, exist_ok=True)
found = []
for item in json.loads(Path("trial/prompts.json").read_text())[part::parts]:
    start = time.time()
    answer = call_ollama_model(item["prompt"], "qwen3:14b", answer_format=item["format"], context_tokens=8192, max_tokens=1200, timeout=900)
    found.append({"ticker": item["ticker"], "variant": item["variant"], "answer": answer, "seconds": round(time.time() - start)})
    print(item["ticker"], item["variant"], found[-1]["seconds"], "s", answer, flush=True)
(out / f"answers-{part}.json").write_text(json.dumps(found, indent=1, ensure_ascii=False))
