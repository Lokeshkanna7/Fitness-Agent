"""Local-only Ollama HTTP adapter; injectable for testing."""
import json
from urllib.request import Request, build_opener, ProxyHandler

class OllamaProvider:
    def __init__(self, model='qwen3:4b', timeout=120):
        if model not in ('qwen3:4b','qwen3:8b'): raise ValueError('Select a supported local model')
        self.model, self.timeout = model, timeout
    def chat(self, messages, tools):
        body=dict(model=self.model,messages=messages,tools=tools,stream=False,think=False,options={'temperature':0,'num_ctx':8192,'num_predict':2048})
        req=Request('http://127.0.0.1:11434/api/chat',data=json.dumps(body).encode(),headers={'Content-Type':'application/json'})
        with build_opener(ProxyHandler({})).open(req,timeout=self.timeout) as res:
            data = json.loads(res.read(4_000_000))
            message = data['message']
            # Preserve completion metadata, but never expose the thinking field.
            return {'content': message.get('content', ''),
                    'tool_calls': message.get('tool_calls') or [],
                    'done_reason': data.get('done_reason')}


class RuleOnlyProvider:
    """Deterministic meal/weekly routes run first; never call an LLM from hosted default mode."""
    def chat(self, messages, tools):
        return {'content':'This hosted workspace has no AI model enabled. Try an explicit meal log or weekly progress request, or use the manual Nutrition and Workouts pages.', 'tool_calls':[]}
