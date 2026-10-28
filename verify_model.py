"""Smoke-test the local checkpoint, MCP knowledge search, and one generated response."""
from assistant import LocalAssistant
from knowledge import find_notes
from model import TinyGPT

engine=LocalAssistant()
if engine.model is None:
    raise SystemExit('No trained model.pt found. Run train_model.cmd.')
params=sum(p.numel() for p in engine.model.parameters())
print(f"Checkpoint: {engine.metadata.get('trained_steps')} steps, {engine.metadata.get('corpus_tokens'):,} byte tokens")
print(f"Parameters: {params:,}; device: {engine.device}")
print('\n--- Retrieval check ---')
print(find_notes('RemoteEvent validation server security')[:900])
print('\n--- Near-example check ---')
print(engine.ask('How do I safely validate a RemoteEvent request?')[:1400])
print('\n--- Generated answer check (not a benchmark) ---')
print(engine.ask('Write a short server-side Luau example using PathfindingService to make a guard follow a target.', max_new_tokens=350)[:1800])
