import os
import json, re
from .groq_client import GroqClient
from flask import current_app

def _parse_number(value, default=0.0):
    """Safely convert AI-returned numbers (including formatted strings) to float."""
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return default
    # Remove currency symbols, commas, and units after the first numeric token
    cleaned = text.replace(',', '').replace('₹', '').replace('$', '')
    match = re.search(r'-?\d+(?:\.\d+)?', cleaned)
    if match:
        try:
            return float(match.group(0))
        except ValueError:
            return default
    return default


class YieldPredictor:
    """Harvest yield estimation using Groq."""

    def __init__(self):
        import joblib
        model_path = os.path.join(os.getcwd(), 'ml_models', 'yield_model.pkl')
        if os.path.exists(model_path):
            self.model = joblib.load(model_path)
        else:
            self.model = None

    def predict(self, crop, area, state, district, soil_type, irrigation):
        """Yield Prediction using Groq."""
        client = GroqClient()

        system_instruction = (
            "You are a PhD Agronomy Expert for Indian agriculture. "
            "Respond with a single raw JSON object ONLY (no markdown, no explanation, no currency symbols, no commas in numbers)."
        )
        user_prompt = f"""
        Predict realistic harvest yield and economics for:
        - Crop: {crop}
        - Area: {area} acres
        - Location: {district}, {state}
        - Soil: {soil_type}
        - Irrigation: {irrigation}

        Return strictly valid JSON with these exact keys and plain numeric values (units: yield in tonnes, money in INR):
        {{
          "yield_per_acre": 0,
          "total_yield": 0,
          "cost_of_cultivation": 0,
          "estimated_market_price": 0,
          "total_revenue": 0,
          "estimated_profit": 0,
          "confidence_score": 85
        }}
        Ensure:
        - total_yield = yield_per_acre * {area}
        - total_revenue = total_yield * estimated_market_price
        - estimated_profit = total_revenue - cost_of_cultivation
        """

        response_text = client.generate_content(
            prompt=user_prompt,
            system_instruction=system_instruction,
            temperature=0.2
        )

        if not response_text:
            return {"_error": "Empty response from AI engine."}

        # Surface API errors directly instead of silently returning zeros
        if response_text.startswith(("AI Error:", "Groq API Key is missing", "BHOOMITRA AI")):
            print(f"[YieldPredictor] AI error: {response_text}")
            return {"_error": response_text}

        cleaned_text = re.sub(r'```(?:json)?|```', '', response_text, flags=re.IGNORECASE).strip()
        match = re.search(r'\{.*\}', cleaned_text, re.DOTALL)
        if not match:
            print(f"[YieldPredictor] No JSON found in response: {response_text[:300]}")
            return {"_error": "AI did not return valid JSON for yield estimation. Please try again."}

        raw_json = match.group(0)
        # Strip currency symbols right after ':' and trailing commas before '}'
        raw_json = re.sub(r'([:])\s*[₹$]\s*', r'\1 ', raw_json)
        raw_json = re.sub(r',\s*\}', '}', raw_json)
        # Strip thousands commas inside unquoted numbers (e.g. 1,20,000 -> 120000)
        raw_json = re.sub(r'(?<=[:\s])(\d{1,3}(?:,\d{2,3})+)(?=[,\s\}])', lambda m: m.group(1).replace(',', ''), raw_json)

        try:
            parsed = json.loads(raw_json)
        except json.JSONDecodeError as e:
            print(f"[YieldPredictor] JSON parse failed ({e}): {raw_json[:300]}")
            return {"_error": "Failed to parse AI prediction response. Please try again."}

        area_val = _parse_number(area, 1.0)
        yield_per_acre = _parse_number(parsed.get('yield_per_acre'))
        total_yield = _parse_number(parsed.get('total_yield'))
        if total_yield <= 0 and yield_per_acre > 0:
            total_yield = round(yield_per_acre * area_val, 2)
        elif yield_per_acre <= 0 and total_yield > 0 and area_val > 0:
            yield_per_acre = round(total_yield / area_val, 2)

        market_price = _parse_number(parsed.get('estimated_market_price'))
        cost = _parse_number(parsed.get('cost_of_cultivation'))
        revenue = _parse_number(parsed.get('total_revenue'))
        if revenue <= 0 and total_yield > 0 and market_price > 0:
            revenue = round(total_yield * market_price, 0)

        profit = _parse_number(parsed.get('estimated_profit'))
        if profit == 0 and (revenue > 0 or cost > 0):
            profit = round(revenue - cost, 0)

        raw_conf = parsed.get('confidence_score', '80%')
        conf_str = str(raw_conf).strip()
        if conf_str and not conf_str.endswith('%'):
            conf_str = f"{int(_parse_number(conf_str, 80))}%"

        return {
            'yield_per_acre': yield_per_acre,
            'total_yield': total_yield,
            'cost_of_cultivation': cost,
            'estimated_market_price': market_price,
            'total_revenue': revenue,
            'estimated_profit': profit,
            'confidence_score': conf_str
        }

    def get_improvement_suggestions(self, crop, soil, irrigation):
        """Get 3 expert tips using Groq."""
        client = GroqClient()
        prompt = f"Provide 3 professional agronomy tips to improve {crop} yield on {soil} soil with {irrigation}. Short & actionable."
        
        response_text = client.generate_content(prompt=prompt)

        if response_text:
            tips = [tip.strip() for tip in response_text.split('\n') if tip.strip() and (tip[0].isdigit() or tip[0] == '-' or tip[0] == '*')]
            if tips: return tips[:3]

        return ["Sample soil every season", "Use certified seeds", "Manage water efficiently"]
