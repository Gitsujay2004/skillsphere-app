import google.generativeai as genai
from dotenv import load_dotenv
import os
from pathlib import Path

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))

print("=== All available models ===")
for m in genai.list_models():
    methods = m.supported_generation_methods
    if "generateContent" in methods:
        print(f"  {m.name}  ->  {methods}")

print("\n=== Models supporting generateContent ===")
flash_models = []
for m in genai.list_models():
    methods = m.supported_generation_methods
    if "generateContent" in methods:
        name = m.name.lower()
        if "flash" in name:
            flash_models.append(m.name)
            print(f"  FLASH: {m.name}")

if not flash_models:
    print("  No flash models found. All generateContent models:")
    for m in genai.list_models():
        if "generateContent" in m.supported_generation_methods:
            print(f"    {m.name}")
