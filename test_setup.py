import os
from dotenv import load_dotenv

load_dotenv()

anthropic_key = os.getenv("ANTHROPIC_API_KEY")
massive_key = os.getenv("MASSIVE_API_KEY")

print("Claude key loaded:", bool(anthropic_key))
print("Massive key loaded:", bool(massive_key))