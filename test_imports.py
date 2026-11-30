try:
    import websockets
    print(f"✓ websockets {websockets.__version__}")
except ImportError as e:
    print(f"✗ websockets: {e}")

try:
    import redis
    print(f"✓ redis {redis.__version__}")
except ImportError as e:
    print(f"✗ redis: {e}")

try:
    import openai
    print(f"✓ openai {openai.__version__}")
except ImportError as e:
    print(f"✗ openai: {e}")

try:
    import anthropic
    print(f"✓ anthropic {anthropic.__version__}")
except ImportError as e:
    print(f"✗ anthropic: {e}")

try:
    from google import genai
    print(f"✓ google-genai {genai.__version__}")
except ImportError as e:
    print(f"✗ google-genai: {e}")
