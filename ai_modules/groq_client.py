import requests
import json
import time
import base64
from flask import current_app

class GroqClient:
    """Ultra-fast AI client using Groq API (OpenAI Compatible)."""
    
    _session = None

    def __init__(self, api_key=None, model=None):
        import os
        # Use provided key, or try current_app config, or fallback to environment variable
        # This prevents RuntimeError when instantiated outside app context at import time
        try:
            self.api_key = api_key or current_app.config.get('GROQ_API_KEY')
            self.model = model or current_app.config.get('GROQ_MODEL', 'openai/gpt-oss-120b')
        except RuntimeError:
            self.api_key = api_key or os.getenv('GROQ_API_KEY')
            self.model = model or os.getenv('GROQ_MODEL', 'openai/gpt-oss-120b')
            
        self.base_url = "https://api.groq.com/openai/v1/chat/completions"
        
        if GroqClient._session is None:
            GroqClient._session = requests.Session()

    def generate_content(self, prompt, system_instruction=None, temperature=0.7, image_path=None):
        """Execute ultra-fast inference on Groq."""
        if not self.api_key:
            return "Groq API Key is missing. Please check your .env file."

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }

        messages = []
        
        # Determine model - use vision model if image is provided
        current_model = self.model
        if image_path:
            current_model = "qwen/qwen3.8-27b"
            try:
                with open(image_path, "rb") as image_file:
                    base64_image = base64.b64encode(image_file.read()).decode('utf-8')
                    messages.append({
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"}}
                        ]
                    })
            except Exception as e:
                print(f"[Groq] Image Error: {e}")
                messages.append({"role": "user", "content": prompt})
        else:
            if system_instruction:
                messages.append({"role": "system", "content": system_instruction})
            messages.append({"role": "user", "content": prompt})

        # Candidate models: try configured model first, fall back on 404 (deprecated/retired IDs)
        fallback_models = ["qwen/qwen3.8-27b"] if image_path else [
            "openai/gpt-oss-120b",
            "openai/gpt-oss-20b",
            "qwen/qwen3.8-27b"
        ]
        model_queue = [current_model] + [m for m in fallback_models if m != current_model]

        for model_id in model_queue:
            start_time = time.time()
            try:
                payload = {
                    "model": model_id,
                    "messages": messages,
                    "temperature": temperature,
                    "max_completion_tokens": 2048
                }
                if model_id.startswith("openai/gpt-oss-"):
                    payload["reasoning_effort"] = "low"
                
                response = self._session.post(
                    self.base_url,
                    headers=headers,
                    data=json.dumps(payload),
                    timeout=20,
                    verify=True # Change to False ONLY if you have SSL certificate issues locally
                )
                
                if response.status_code == 200:
                    json_data = response.json()
                    latency = time.time() - start_time
                    print(f"[Groq Speed] {model_id} responded in {latency:.2f}s")
                    content = json_data['choices'][0]['message'].get('content')
                    return content if content else "AI Error: Groq returned an empty response."
                elif response.status_code == 401:
                    return "AI Error: Invalid Groq API Key. Please update your .env file."
                elif response.status_code == 429:
                    return "AI Error: Groq Rate Limit reached. Please wait a moment."
                elif response.status_code == 404:
                    print(f"[Groq Error] Model '{model_id}' not found (404). Trying fallback...")
                    continue
                else:
                    print(f"[Groq Error] {response.status_code}: {response.text}")
                    try:
                        err_msg = response.json().get('error', {}).get('message', '')
                    except Exception:
                        err_msg = ''
                    return f"AI Error: Groq returned {response.status_code}" + (f" ({err_msg})" if err_msg else "")
                    
            except Exception as e:
                print(f"[Groq Connection Error] {str(e)}")
                return "BHOOMITRA AI (Groq) is currently unreachable. Check your internet or API key."

        return "AI Error: Groq returned 404 (no supported model available). Check GROQ_MODEL in .env."
