from services.ai_observation_service import ensure_ai_observation_schema


if __name__ == "__main__":
    ensure_ai_observation_schema()
    print("Unified AI observation schema is ready. No AI inference was run.")
